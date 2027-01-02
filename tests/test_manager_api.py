import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError
from werkzeug.security import generate_password_hash

import manager_core
import site_data_source
from manager_core import create_app, revision

AJAX = {"X-Requested-With": "manager-ui"}
BUILD_TOKEN = "b" * 40


class ManagerApiTests(unittest.TestCase):
    def setUp(self):
        self.users, self.listings = MagicMock(), MagicMock()
        self.site_data, self.limits, self.trash = MagicMock(), MagicMock(), MagicMock()
        self.image_state = MagicMock()
        self.image_state.find_one.return_value = None
        db = MagicMock()
        db.__getitem__.side_effect = {
            "users": self.users, "listings": self.listings, "site_data": self.site_data, "limits": self.limits,
            "listings_trash": self.trash, "manager_image_state": self.image_state,
        }.__getitem__
        mongo = MagicMock()
        mongo.__getitem__.return_value = db
        session = mongo.start_session.return_value.__enter__.return_value
        session.with_transaction.side_effect = lambda callback: callback(session)
        patcher = patch("manager_core.MongoClient", return_value=mongo)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.limits.find_one_and_update.return_value = {"count": 1}
        self.limits.find_one.return_value = None
        self.user = {"username": "agent", "password_hash": generate_password_hash("correct-password"), "enabled": True}
        self.users.find_one.side_effect = lambda query: (
            self.user if self.user["enabled"] and query["username"] == "agent" else None
        )
        self.config = {
            "MONGODB_URI": "mongodb://localhost",
            "MONGODB_DATABASE": "testdb",
            "MONGODB_USERS_COLLECTION": "users",
            "MONGODB_LISTINGS_COLLECTION": "listings",
            "MONGODB_SITE_DATA_COLLECTION": "site_data",
            "MONGODB_RATE_LIMIT_COLLECTION": "limits",
            "MANAGER_SECRET_KEY": "s" * 40,
            "BUILD_API_TOKEN": BUILD_TOKEN,
            "MANAGER_ALLOW_INSECURE_HTTP": "1",
        }
        self.client = create_app(self.config).test_client()

    def login(self, password="correct-password"):
        return self.client.post("/api/login", json={"username": "agent", "password": password}, headers=AJAX)

    def test_login_and_revocation(self):
        for method, path in (("get", "/api/listings"), ("get", "/api/listings/x"), ("get", "/api/session")):
            self.assertEqual(getattr(self.client, method)(path).status_code, 401)
        for method, path in (("post", "/api/listings"), ("put", "/api/listings/x"), ("delete", "/api/listings/x"),
                             ("put", "/api/site-data/schools"), ("post", "/api/publish")):
            self.assertEqual(getattr(self.client, method)(path, json={}, headers=AJAX).status_code, 401)
        self.assertEqual(self.login("wrong-password").status_code, 401)
        self.assertEqual(self.client.post("/api/login", json={"username": "agent", "password": "correct-password"}).status_code, 400)
        response = self.login()
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertEqual(self.client.get("/api/session").status_code, 200)
        self.user["password_hash"] = generate_password_hash("changed-password")
        self.assertEqual(self.client.get("/api/session").status_code, 401)
        self.user["password_hash"] = generate_password_hash("correct-password")
        self.assertEqual(self.login().status_code, 200)
        self.user["enabled"] = False
        self.assertEqual(self.client.get("/api/session").status_code, 401)

    def test_forged_cookie_is_rejected(self):
        self.client.set_cookie("manager_session", "not-a-valid-token")
        self.assertEqual(self.client.get("/api/session").status_code, 401)

    def test_password_reset_uses_verified_email_and_single_use_code(self):
        self.user.update({
            "email": "agent@example.com",
            "email_verified": True,
            "must_change_password": True,
            "setup_required": True,
        })
        challenges = {}
        self.limits.insert_one.side_effect = lambda document: challenges.__setitem__(document["_id"], dict(document))

        def find_one_and_update(query, update, **kwargs):
            challenge_id = query.get("_id", "")
            if challenge_id.startswith("password-reset-code:"):
                pending = challenges.get(challenge_id)
                if not pending:
                    return None
                expiry = query["expires_at"]["$gt"]
                if pending["expires_at"] <= expiry or pending["attempts"] >= query["attempts"]["$lt"]:
                    return None
                pending["attempts"] += update["$inc"]["attempts"]
                return dict(pending)
            return {"count": 1}

        def find_one_and_delete(query):
            pending = challenges.get(query["_id"])
            if (pending and pending["code_hash"] == query["code_hash"]
                    and pending["expires_at"] > query["expires_at"]["$gt"]):
                return challenges.pop(query["_id"])
            return None

        self.limits.find_one_and_update.side_effect = find_one_and_update
        self.limits.find_one_and_delete.side_effect = find_one_and_delete

        def update_user(query, update, **kwargs):
            for key, value in update["$set"].items():
                self.user[key] = value
            for key in update["$unset"]:
                self.user.pop(key, None)
            return MagicMock(matched_count=1)

        self.users.update_one.side_effect = update_user
        client = create_app({**self.config, "SMTP_HOST": "mail.test", "SMTP_FROM": "no-reply@test"}).test_client()
        sent = []
        with patch("manager_core.smtplib.SMTP") as smtp:
            smtp.return_value.send_message.side_effect = lambda message: sent.append(message)
            requested = client.post("/api/password-reset/request", json={"username": "agent"}, headers=AJAX)
            self.assertEqual(requested.status_code, 200)
            self.assertEqual(len(sent), 1)
            challenge = requested.get_json()["challenge"]
            code = sent[0].get_content().split("code is ")[1][:6]
            wrong_code = "000000" if code != "000000" else "111111"
            confirm_path = "/api/password-reset/confirm"
            payload = {"challenge": challenge, "code": wrong_code, "new_password": "a-brand-new-password"}
            self.assertEqual(client.post(confirm_path, json=payload, headers=AJAX).status_code, 400)
            payload["code"] = code
            self.assertEqual(client.post(confirm_path, json=payload, headers=AJAX).get_json(), {"ok": True})
            self.assertEqual(client.post(confirm_path, json=payload, headers=AJAX).status_code, 400)

            self.assertTrue(manager_core.check_password_hash(self.user["password_hash"], payload["new_password"]))
            self.assertNotIn("must_change_password", self.user)
            self.assertNotIn("setup_required", self.user)

            expired = client.post("/api/password-reset/request", json={"username": "agent"}, headers=AJAX)
            expired_challenge = expired.get_json()["challenge"]
            challenges[f"password-reset-code:{expired_challenge}"]["expires_at"] = datetime.now(timezone.utc) - timedelta(minutes=1)
            self.assertEqual(client.post(confirm_path, json={
                "challenge": expired_challenge, "code": "123456", "new_password": "another-brand-new-password",
            }, headers=AJAX).status_code, 400)

    def test_password_reset_request_does_not_disclose_unverified_or_missing_users(self):
        missing = self.client.post("/api/password-reset/request", json={"username": "missing"}, headers=AJAX)
        self.user.update({"email": "agent@example.com", "email_verified": False})
        unverified = self.client.post("/api/password-reset/request", json={"username": "agent"}, headers=AJAX)
        self.assertEqual(missing.status_code, 200)
        self.assertEqual(unverified.status_code, 200)
        self.assertIn("challenge", missing.get_json())
        self.assertIn("challenge", unverified.get_json())
        self.limits.insert_one.assert_not_called()

    def test_cross_origin_session_and_logout(self):
        origin = "https://ssproperty.sg"
        client = create_app({**self.config, "MANAGER_ALLOWED_ORIGIN": origin}).test_client(use_cookies=False)
        headers = {**AJAX, "Origin": origin}
        preflight = client.options("/api/listings", headers={
            "Origin": origin, "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,x-requested-with",
        })
        self.assertEqual(preflight.headers["Access-Control-Allow-Origin"], origin)
        self.assertIn("Authorization", preflight.headers["Access-Control-Allow-Headers"])
        rejected = client.options("/api/listings", headers={"Origin": "https://other.example"})
        self.assertNotIn("Access-Control-Allow-Origin", rejected.headers)
        response = client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Set-Cookie", response.headers)
        token = response.get_json()["token"]
        authorized = {**headers, "Authorization": f"Bearer {token}"}
        self.assertEqual(client.get("/api/session", headers=authorized).status_code, 200)
        self.assertEqual(client.get("/api/session", headers={**authorized, "Origin": "https://other.example"}).status_code, 401)
        self.assertEqual(client.post("/api/logout", headers=authorized).status_code, 200)
        self.assertTrue(self.limits.update_one.called)
        self.limits.find_one.return_value = {"revoked": True}
        self.assertEqual(client.get("/api/session", headers=authorized).status_code, 401)

    def test_listing_summary_includes_tag_for_market_filters(self):
        self.login()
        cursor = self.listings.find.return_value.sort.return_value.skip.return_value
        cursor.limit.return_value = [{"_id": "a", "_order": 1, "id": "a", "tag": "Brand new", "listingType": "rent"}]

        response = self.client.get("/api/listings")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["listings"], [{"id": "a", "tag": "Brand new", "listingType": "rent"}])
        self.assertEqual(self.listings.find.call_args.args[1]["tag"], 1)
        self.assertEqual(self.listings.find.call_args.args[1]["listingType"], 1)

    def test_listing_writes_need_header_and_valid_revision(self):
        self.login()
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a"}}).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "Bad Id"}}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "$set": 1}}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "_order": 1}}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "_deleted": {}}}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "listingType": "invalid"}}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={
            "document": {"id": "a", "images": {"landing": "landing.jpg"}}
        }, headers=AJAX).status_code, 400)
        self.listings.insert_one.assert_not_called()

        self.listings.find_one.return_value = {"_id": "z", "_order": 4}
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "address": "A", "listingType": "rent"}}, headers=AJAX).status_code, 201)
        self.assertEqual(self.listings.insert_one.call_args.args[0], {"_id": "a", "id": "a", "address": "A", "listingType": "rent", "_order": 5})
        self.listings.insert_one.side_effect = DuplicateKeyError("duplicate")
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a"}}, headers=AJAX).status_code, 409)

        record = {"_id": "a", "id": "a", "address": "Old", "_order": 2}
        self.listings.find_one.return_value = record
        read = self.client.get("/api/listings/a").get_json()
        self.assertEqual(read["document"], {"id": "a", "address": "Old"})
        body = {"document": {"id": "a", "address": "New"}, "revision": read["revision"]}
        self.assertEqual(self.client.put("/api/listings/a", json={**body, "revision": "stale"}, headers=AJAX).status_code, 409)
        self.listings.find_one.return_value = None
        self.assertEqual(self.client.put("/api/listings/b", json=body, headers=AJAX).status_code, 404)
        self.listings.find_one.return_value = record
        self.assertEqual(self.client.put("/api/listings/a", json={**body, "document": {"id": "other"}}, headers=AJAX).status_code, 400)
        self.listings.replace_one.assert_not_called()
        self.listings.replace_one.return_value.matched_count = 1
        self.assertEqual(self.client.put("/api/listings/a", json=body, headers=AJAX).status_code, 200)
        replacement = self.listings.replace_one.call_args.args[1]
        self.assertEqual(replacement, {"_id": "a", "id": "a", "address": "New", "_order": 2})
        self.listings.replace_one.return_value.matched_count = 0
        self.assertEqual(self.client.put("/api/listings/a", json=body, headers=AJAX).status_code, 409)

        good = {"revision": revision(record), "confirmId": "a", "password": "correct-password"}
        self.assertEqual(self.client.delete("/api/listings/a", json={**good, "revision": "stale"}, headers=AJAX).status_code, 409)
        self.assertEqual(self.client.delete("/api/listings/a", json={**good, "confirmId": "b"}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.delete("/api/listings/a", json={**good, "password": "wrong-password"}, headers=AJAX).status_code, 403)
        self.listings.update_one.assert_not_called()
        self.listings.update_one.return_value.matched_count = 0
        self.assertEqual(self.client.delete("/api/listings/a", json=good, headers=AJAX).status_code, 409)
        self.listings.update_one.return_value.matched_count = 1
        self.assertEqual(self.client.delete("/api/listings/a", json=good, headers=AJAX).status_code, 200)
        match, update = self.listings.update_one.call_args.args
        self.assertEqual(match["_id"], "a")
        saved = update["$set"]["_deleted"]
        self.assertEqual(saved["deleted_by"], "agent")
        self.assertEqual(saved["expires_at"] - saved["deleted_at"], timedelta(days=30))
        self.listings.delete_one.assert_not_called()
        self.trash.replace_one.assert_not_called()

    def test_trash_restore_and_purge(self):
        self.login()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        entry = {"_id": "a", "record": {"_id": "a", "id": "a", "address": "Old", "_order": 2},
                 "deleted_at": now, "deleted_by": "agent", "expires_at": now + timedelta(days=10)}
        self.listings.find.return_value.sort.return_value = []
        self.trash.find.return_value.sort.return_value = [entry]
        items = self.client.get("/api/trash").get_json()["items"]
        self.assertEqual((items[0]["id"], items[0]["daysLeft"]), ("a", 10))

        self.listings.find_one.return_value = None
        self.trash.find_one.return_value = None
        self.assertEqual(self.client.post("/api/trash/a/restore", json={}, headers=AJAX).status_code, 404)
        self.listings.find_one.return_value = {"_id": "a", "id": "a"}
        self.assertEqual(self.client.post("/api/trash/a/restore", json={}, headers=AJAX).status_code, 200)
        self.assertEqual(self.listings.update_one.call_args.args[1], {"$unset": {"_deleted": ""}})
        self.listings.find_one.return_value = None
        self.trash.find_one.return_value = entry
        self.listings.insert_one.side_effect = DuplicateKeyError("duplicate")
        self.assertEqual(self.client.post("/api/trash/a/restore", json={}, headers=AJAX).status_code, 409)
        self.trash.delete_one.assert_not_called()
        self.listings.insert_one.side_effect = None
        self.assertEqual(self.client.post("/api/trash/a/restore", json={}, headers=AJAX).status_code, 200)
        self.assertEqual(self.listings.insert_one.call_args.args[0], entry["record"])
        self.assertEqual(self.trash.delete_one.call_args.args[0], {"_id": "a"})

        self.assertEqual(self.client.get("/api/purge").status_code, 501)
        config = {**self.config, "CRON_SECRET": "c" * 40}
        client = create_app(config).test_client()
        self.assertEqual(client.get("/api/purge", headers={"Authorization": "Bearer nope"}).status_code, 401)
        self.listings.delete_many.return_value.deleted_count = 2
        self.trash.delete_many.return_value.deleted_count = 1
        self.trash.find_one.return_value = None
        response = client.get("/api/purge", headers={"Authorization": f"Bearer {'c' * 40}"})
        self.assertEqual(response.get_json(), {"purged": 3, "imagesDeleted": 0, "imageCleanupPending": False})
        self.assertIn("_deleted.expires_at", self.listings.delete_many.call_args.args[0])
        self.assertIn("expires_at", self.trash.delete_many.call_args.args[0])

    def test_deleted_listed_and_unlisted_records_are_only_in_trash(self):
        self.login()
        for listed in (True, False):
            with self.subTest(listed=listed):
                record = {"_id": "a", "id": "a", "address": "Example Road", "listed": listed, "_order": 1, "images": {}}
                state = {"record": record}

                def find_one(query, *args, **kwargs):
                    current = state["record"]
                    if "_deleted" in query and "_deleted" in current:
                        return None
                    return current

                def update_one(query, update, **kwargs):
                    state["record"] = {**state["record"], **update["$set"]}
                    return MagicMock(matched_count=1)

                def find(query, *args, **kwargs):
                    current = state["record"]
                    matches = [current] if "_deleted" not in current else []
                    if "_deleted.expires_at" in query:
                        matches = [current] if "_deleted" in current else []
                    if "listed" in query and not listed:
                        matches = []
                    cursor = MagicMock()
                    cursor.sort.return_value = cursor
                    cursor.skip.return_value = cursor
                    cursor.limit.return_value = matches
                    cursor.__iter__.return_value = iter(matches)
                    return cursor

                self.listings.find_one.side_effect = find_one
                self.listings.find.side_effect = find
                self.listings.update_one.side_effect = update_one
                self.trash.find.return_value.sort.return_value = []
                data = {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}
                self.site_data.find_one.side_effect = lambda query: {"payload": data[query["_id"]]}
                response = self.client.delete("/api/listings/a", json={
                    "revision": revision(record), "confirmId": "a", "password": "correct-password",
                }, headers=AJAX)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.client.get("/api/listings").get_json()["listings"], [])
                self.assertEqual(self.client.get("/api/listings/a").status_code, 404)
                self.assertEqual(self.client.get("/api/public/page?path=/property/a").status_code, 404)
                self.assertNotIn(b"Example Road", self.client.get("/api/public/page?path=/all-listings").data)
                self.assertEqual([item["id"] for item in self.client.get("/api/trash").get_json()["items"]], ["a"])

    def test_trash_does_not_hide_older_recoverable_listings(self):
        self.login()
        now = datetime.now(timezone.utc)
        deleted = {"deleted_at": now, "expires_at": now + timedelta(days=10)}
        self.listings.find.return_value.sort.return_value = [
            {"_id": f"listing-{i}", "_deleted": deleted} for i in range(201)
        ]
        self.trash.find.return_value.sort.return_value = []
        self.assertEqual(len(self.client.get("/api/trash").get_json()["items"]), 201)

    def test_trash_includes_images_for_current_and_legacy_listings(self):
        self.login()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        deleted = {"deleted_at": now, "expires_at": now + timedelta(days=10)}
        current_images = {"landing": "https://res.cloudinary.com/demo/image/upload/house.jpg"}
        legacy_images = {"folder": "old-house", "gallery": ["front.jpg"]}
        self.listings.find.return_value.sort.return_value = [
            {"_id": "current", "images": current_images, "_deleted": deleted},
            {"_id": "no-photo", "_deleted": deleted},
        ]
        self.trash.find.return_value.sort.return_value = [
            {"record": {"_id": "legacy", "images": legacy_images}, **deleted},
        ]

        items = {item["id"]: item for item in self.client.get("/api/trash").get_json()["items"]}
        self.assertEqual(items["current"]["images"], current_images)
        self.assertEqual(items["legacy"]["images"], legacy_images)
        self.assertEqual(items["no-photo"]["images"], {})

    def test_site_data_and_export(self):
        self.login()
        self.assertEqual(self.client.get("/api/site-data/other").status_code, 404)
        self.site_data.find_one.return_value = None
        self.assertEqual(self.client.get("/api/site-data/schools").get_json(), {"payload": None, "revision": ""})
        self.assertEqual(self.client.put("/api/site-data/schools", json={"payload": [1], "revision": "x"}, headers=AJAX).status_code, 409)
        self.assertEqual(self.client.put("/api/site-data/schools", json={"payload": "no", "revision": ""}, headers=AJAX).status_code, 400)
        self.site_data.find_one.side_effect = [None, {"_id": "schools", "payload": [1]}]
        self.assertEqual(self.client.put("/api/site-data/schools", json={"payload": [1], "revision": ""}, headers=AJAX).status_code, 200)
        self.site_data.insert_one.assert_called_once_with({"_id": "schools", "payload": [1]})

        self.site_data.find_one.side_effect = lambda query: {"_id": query["_id"], "payload": {"n": query["_id"]}}
        self.listings.find.return_value.sort.return_value = [{"_id": "a", "id": "a", "_order": 1}]
        fresh = self.client.application.test_client()
        self.assertEqual(fresh.get("/api/export").status_code, 401)
        self.assertEqual(fresh.get("/api/export", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        data = fresh.get("/api/export", headers={"Authorization": f"Bearer {BUILD_TOKEN}"}).get_json()
        self.assertEqual(data["listings"], {"schemaVersion": 1, "listings": [{"id": "a"}]})
        self.assertEqual(set(data["siteData"]), {"schools", "mrt_lines", "psf_benchmarks"})
        self.listings.find.assert_called_with({"_deleted": {"$exists": False}})

    def test_rate_limit_and_database_errors(self):
        self.limits.find_one_and_update.return_value = {"count": 61}
        self.assertEqual(self.login().status_code, 429)
        self.limits.find_one_and_update.side_effect = ServerSelectionTimeoutError("secret details")
        response = self.login()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret", response.get_data(as_text=True))

    def test_public_page_uses_current_public_data_without_admin_session(self):
        documents = [{"_id": "a", "id": "a", "address": "First Road", "listed": True,
                      "images": {"landing": "https://res.cloudinary.com/demo/image/upload/a.jpg"}}]
        self.listings.find.return_value.sort.return_value = documents
        reference = {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}
        self.site_data.find_one.side_effect = lambda query: {
            "_id": query["_id"], "payload": reference[query["_id"]]
        }
        response = self.client.get("/api/public/page", query_string={"path": "/property/a/"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("First Road", response.get_data(as_text=True))
        self.listings.find.assert_called_with({"_deleted": {"$exists": False}, "listed": {"$ne": False}})
        documents[0]["address"] = "Second Road"
        response = self.client.get("/api/public/page", query_string={"path": "/property/a/"})
        self.assertIn("Second Road", response.get_data(as_text=True))
        self.assertNotIn("First Road", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/api/session").status_code, 401)

    def test_public_page_rejects_manager_and_external_paths(self):
        for path in ("/listing-manager-preview", "https://example.test/", "//example.test/"):
            with self.subTest(path=path):
                response = self.client.get("/api/public/page", query_string={"path": path})
                self.assertIn(response.status_code, (400, 404))
        self.listings.find.assert_not_called()

    def test_publish_dispatches_workflow_only_when_configured(self):
        self.login()
        self.assertEqual(self.client.post("/api/publish", json={}, headers=AJAX).status_code, 501)
        config = {**self.config, "GITHUB_DISPATCH_TOKEN": "t" * 20, "GITHUB_REPOSITORY": "owner/repo"}
        client = create_app(config).test_client()
        client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=AJAX)
        with patch("manager_core.urllib.request.urlopen") as urlopen:
            self.assertEqual(client.post("/api/publish", json={}, headers=AJAX).status_code, 202)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/owner/repo/actions/workflows/pages.yml/dispatches")
        self.assertEqual(json.loads(request.data), {"ref": "main"})

    def test_image_signing_and_url_validation(self):
        self.assertEqual(self.client.post("/api/images/sign", json={"listingId": "a-1"}, headers=AJAX).status_code, 401)
        self.login()
        self.assertEqual(self.client.post("/api/images/sign", json={"listingId": "a-1"}, headers=AJAX).status_code, 501)
        config = {**self.config, "CLOUDINARY_CLOUD_NAME": "demo", "CLOUDINARY_API_KEY": "123", "CLOUDINARY_API_SECRET": "topsecret"}
        client = create_app(config).test_client()
        client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=AJAX)
        self.assertEqual(client.post("/api/images/sign", json={"listingId": "Bad Id"}, headers=AJAX).status_code, 400)
        data = client.post("/api/images/sign", json={"listingId": "a-1"}, headers=AJAX).get_json()
        self.assertEqual(data["folder"], "listings/a-1")
        params = {k: data[k] for k in ("allowed_formats", "folder", "timestamp")}
        self.assertEqual(data["signature"], manager_core.cloudinary_signature(params, "topsecret"))
        self.assertNotIn("topsecret", json.dumps(data))
        good = "https://res.cloudinary.com/demo/image/upload/f_auto,q_auto/v1/listings/a-1/x.jpg"
        manager_core.validate_listing({"id": "a-1", "images": {"landing": good, "interiors": [good, "interior 1.jpg"]}})
        for bad in ("https://evil.example/x.jpg", "http://res.cloudinary.com/demo/image/upload/x.jpg"):
            with self.assertRaises(ValueError):
                manager_core.validate_listing({"id": "a-1", "images": {"interiors": [bad]}})

    def test_removed_image_is_recoverable_only_for_its_listing(self):
        config = {**self.config, "CLOUDINARY_CLOUD_NAME": "demo"}
        client = create_app(config).test_client()
        client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=AJAX)
        url = "https://res.cloudinary.com/demo/image/upload/v1/listings/a/photo.jpg"
        record = {"_id": "a", "id": "a", "_order": 1,
                  "images": {"landing": url, "gallery": [url]}}
        self.listings.find_one.return_value = record
        self.listings.replace_one.return_value.matched_count = 1
        response = client.put("/api/listings/a", json={
            "revision": revision(record), "document": {"id": "a", "images": {"landing": "", "gallery": []}},
        }, headers=AJAX)
        self.assertEqual(response.status_code, 200)
        replacement = self.listings.replace_one.call_args.args[1]
        self.assertEqual(len(replacement["_image_trash"]), 1)
        self.assertEqual(replacement["_image_trash"][0]["url"], url)
        self.assertNotIn("_image_trash", manager_core.strip_internal(replacement))
        self.listings.find_one.return_value = replacement
        result = client.get("/api/listings/a").get_json()
        self.assertEqual(result["imageTrash"][0]["url"], url)
        restored = client.put("/api/listings/a", json={
            "revision": result["revision"], "document": {"id": "a", "images": {"landing": url}},
        }, headers=AJAX)
        self.assertEqual(restored.status_code, 200)
        self.assertNotIn("_image_trash", self.listings.replace_one.call_args.args[1])

    def test_default_password_forces_password_change_and_email_verification(self):
        self.user["password_hash"] = generate_password_hash("Password1234")

        def update_one(query, update, **kwargs):
            for key, value in update.get("$set", {}).items():
                self.user[key] = value
            for key in update.get("$unset", {}):
                self.user.pop(key, None)
            for key, value in update.get("$inc", {}).items():
                _, attempt_key = key.split(".")
                self.user["email_pending"][attempt_key] += value
        self.users.update_one.side_effect = update_one
        sent = []
        with patch("manager_core.smtplib.SMTP") as smtp:
            smtp.return_value.send_message.side_effect = lambda message: sent.append(message)
            response = self.login("Password1234")
            self.assertEqual(response.get_json()["setup"], "password")
            self.assertEqual(self.client.get("/api/listings").status_code, 403)
            self.assertEqual(self.client.get("/api/session").get_json()["setup"], "password")
            self.assertEqual(self.client.post("/api/account/email", json={"email": "a@b.co"}, headers=AJAX).status_code, 403)
            for bad in ("Password1234", "short"):
                self.assertEqual(self.client.post("/api/account/password", json={
                    "current_password": "Password1234", "new_password": bad}, headers=AJAX).status_code, 400)
            self.assertEqual(self.client.post("/api/account/password", json={
                "current_password": "wrong", "new_password": "a-brand-new-password"}, headers=AJAX).status_code, 403)
            changed = self.client.post("/api/account/password", json={
                "current_password": "Password1234", "new_password": "a-brand-new-password"}, headers=AJAX)
            self.assertEqual(changed.get_json()["setup"], "email")
            self.assertEqual(self.client.get("/api/listings").status_code, 403)
            self.assertEqual(self.client.post("/api/account/email", json={"email": "bad"}, headers=AJAX).status_code, 400)
            client = create_app({**self.config, "SMTP_HOST": "mail.test", "SMTP_FROM": "no-reply@test"}).test_client()
            client.post("/api/login", json={"username": "agent", "password": "a-brand-new-password"}, headers=AJAX)
            self.assertEqual(client.post("/api/account/email", json={"email": "Admin@Example.com"}, headers=AJAX).status_code, 200)
            code = sent[0].get_content().split("code is ")[1][:6]
            wrong = "000000" if code != "000000" else "111111"
            self.assertEqual(client.post("/api/account/email/verify", json={"code": wrong}, headers=AJAX).status_code, 400)
            self.assertEqual(client.post("/api/account/email/verify", json={"code": code}, headers=AJAX).status_code, 200)
        self.assertEqual(self.user["email"], "admin@example.com")
        self.assertTrue(self.user["email_verified"])
        self.assertNotIn("setup_required", self.user)
        self.assertIsNone(client.get("/api/session").get_json()["setup"])

    def test_regular_login_skips_setup(self):
        self.assertIsNone(self.login().get_json()["setup"])
        self.users.update_one.assert_not_called()

    def configure_login_challenges(self):
        challenges = {}

        def insert(document):
            challenges[document["_id"]] = dict(document)

        def update(query, changes, **kwargs):
            if not query["_id"].startswith("login-code:"):
                return {"count": 1}
            entry = challenges.get(query["_id"])
            if not entry or entry["expires_at"] <= query["expires_at"]["$gt"] or entry["attempts"] >= 5:
                return None
            entry["attempts"] += 1
            return dict(entry)

        def consume(query):
            entry = challenges.get(query["_id"])
            if not entry or entry["code_hash"] != query["code_hash"] or entry["expires_at"] <= query["expires_at"]["$gt"]:
                return None
            return challenges.pop(query["_id"])

        self.limits.insert_one.side_effect = insert
        self.limits.find_one_and_update.side_effect = update
        self.limits.find_one_and_delete.side_effect = consume
        self.limits.delete_one.side_effect = lambda query: challenges.pop(query["_id"], None)
        return challenges

    def test_verified_email_requires_single_use_code_and_invalidates_old_sessions(self):
        self.login()
        self.user.update(email="admin@example.com", email_verified=True)
        self.assertEqual(self.client.get("/api/session").status_code, 401)
        challenges = self.configure_login_challenges()
        client = create_app({**self.config, "SMTP_HOST": "mail.test", "SMTP_FROM": "no-reply@test"}).test_client()
        with patch("manager_core.smtplib.SMTP") as smtp:
            response = client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=AJAX)
            self.assertTrue(response.get_json()["two_factor_required"])
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertNotIn("token", response.get_json())
            challenge = response.get_json()["challenge"]
            message = smtp.return_value.send_message.call_args.args[0]
            self.assertEqual(message["To"], "admin@example.com")
            code = message.get_content().split("code is ")[1][:6]
            self.assertEqual(client.get("/api/session").status_code, 401)
            self.assertEqual(client.get("/api/listings").status_code, 401)
            wrong = "000000" if code != "000000" else "111111"
            self.assertEqual(client.post("/api/login/verify", json={"challenge": challenge, "code": wrong}, headers=AJAX).status_code, 400)
            verified = client.post("/api/login/verify", json={"challenge": challenge, "code": code}, headers=AJAX)
            self.assertEqual(verified.status_code, 200)
            self.assertEqual(client.get("/api/session").status_code, 200)
            self.assertEqual(client.post("/api/login/verify", json={"challenge": challenge, "code": code}, headers=AJAX).status_code, 400)
            self.assertFalse(challenges)
            self.user["email"] = "new@example.com"
            self.assertEqual(client.get("/api/session").status_code, 401)

    def test_login_code_limits_expiry_and_account_changes(self):
        self.user.update(email="admin@example.com", email_verified=True)
        challenges = self.configure_login_challenges()
        client = create_app({**self.config, "SMTP_HOST": "mail.test", "SMTP_FROM": "no-reply@test"}).test_client()
        with patch("manager_core.smtplib.SMTP") as smtp:
            def start():
                result = client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=AJAX)
                message = smtp.return_value.send_message.call_args.args[0]
                return result.get_json()["challenge"], message.get_content().split("code is ")[1][:6]

            challenge, code = start()
            wrong = "000000" if code != "000000" else "111111"
            for _ in range(5):
                self.assertEqual(client.post("/api/login/verify", json={"challenge": challenge, "code": wrong}, headers=AJAX).status_code, 400)
            self.assertEqual(client.post("/api/login/verify", json={"challenge": challenge, "code": code}, headers=AJAX).status_code, 400)
            challenge, code = start()
            challenges[f"login-code:{challenge}"]["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
            self.assertEqual(client.post("/api/login/verify", json={"challenge": challenge, "code": code}, headers=AJAX).status_code, 400)
            challenge, code = start()
            self.user["password_hash"] = generate_password_hash("changed-password")
            self.assertEqual(client.post("/api/login/verify", json={"challenge": challenge, "code": code}, headers=AJAX).status_code, 400)
            self.assertEqual(client.get("/api/session").status_code, 401)

    def test_two_factor_cross_origin_and_email_failure(self):
        self.user.update(email="admin@example.com", email_verified=True)
        challenges = self.configure_login_challenges()
        origin = "https://ssproperty.sg"
        headers = {**AJAX, "Origin": origin}
        client = create_app({**self.config, "MANAGER_ALLOWED_ORIGIN": origin, "SMTP_HOST": "mail.test",
                             "SMTP_FROM": "no-reply@test"}).test_client(use_cookies=False)
        with patch("manager_core.smtplib.SMTP") as smtp:
            smtp.side_effect = OSError("connection failed")
            self.assertEqual(client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=headers).status_code, 503)
            self.assertFalse(challenges)
            smtp.side_effect = None
            response = client.post("/api/login", json={"username": "agent", "password": "correct-password"}, headers=headers)
            challenge = response.get_json()["challenge"]
            code = smtp.return_value.send_message.call_args.args[0].get_content().split("code is ")[1][:6]
            response = client.post("/api/login/verify", json={"challenge": challenge, "code": code}, headers=headers)
            self.assertEqual(response.status_code, 200)
            token = response.get_json()["token"]
            self.assertEqual(client.get("/api/session", headers={**headers, "Authorization": f"Bearer {token}"}).status_code, 200)

    def test_configuration_fails_closed(self):
        for key, value in (("MONGODB_URI", "mongodb://REPLACE_WITH_HOST"), ("MANAGER_SECRET_KEY", "short"),
                           ("BUILD_API_TOKEN", "s" * 40), ("MONGODB_LISTINGS_COLLECTION", "users"),
                           ("MONGODB_USERS_COLLECTION", "<collection for users>"),
                           ("MANAGER_ALLOWED_ORIGIN", "https://example.com/")):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                manager_core.load_config({**self.config, key: value})
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(RuntimeError):
            create_app()


class HostedImageTests(unittest.TestCase):
    def test_live_page_rejects_unmigrated_local_images(self):
        import public_site as site
        data = {"listings": {"schemaVersion": 1, "listings": [
            {"id": "a", "address": "Example", "listed": True,
             "images": {"folder": "d10-1-example", "landing": "landing.jpg"}}
        ]}, "siteData": {"psf_benchmarks": {}}}
        with site.live_data(data), self.assertRaisesRegex(ValueError, "not been migrated"):
            site.load_listings()

    def test_build_accepts_hosted_urls_without_local_folder(self):
        import public_site as site
        url = "https://res.cloudinary.com/demo/image/upload/f_auto,q_auto/v1/listings/a-1/landing.jpg"
        media = site._listing_images({"id": "a-1", "images": {"landing": url, "interiors": [url], "gallery": [url]}})
        self.assertEqual(media["image"], url)
        self.assertEqual(media["interior_images"], [url])
        with self.assertRaises(ValueError):
            site._listing_images({"id": "a-1", "images": {"landing": "https://evil.example/a.jpg"}})

    def test_customer_page_uses_saved_hosted_images(self):
        import public_site as site
        url = "https://res.cloudinary.com/demo/image/upload/v1/listings/a-1/landing.jpg"
        document = {"id": "a-1", "address": "Example Road", "listed": True, "images": {"landing": url}}
        data = {"listings": {"schemaVersion": 1, "listings": [document]},
                "siteData": {"psf_benchmarks": {}}}
        with patch.object(site, "REMOTE_DATA", data):
            with patch.object(site, "LISTINGS", site.load_listings()), site.app.test_client() as client:
                response = client.get("/property/a-1")
                self.assertEqual(response.status_code, 200)
                self.assertIn(url, response.get_data(as_text=True))
            document["images"]["landing"] = ""
            with patch.object(site, "LISTINGS", site.load_listings()), site.app.test_client() as client:
                response = client.get("/property/a-1")
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(url, response.get_data(as_text=True))
        with patch.object(site, "LISTINGS", []), site.app.test_client() as client:
            self.assertEqual(client.get("/all-listings").status_code, 200)


class SiteDataSourceTests(unittest.TestCase):
    def test_unset_url_uses_local_files(self):
        with patch.dict("os.environ", {"SITE_DATA_API_URL": ""}):
            self.assertIsNone(site_data_source.fetch_export())

    def test_rejects_insecure_or_empty_sources(self):
        with patch.dict("os.environ", {"SITE_DATA_API_URL": "http://example.com/api/export", "BUILD_API_TOKEN": "t"}):
            with self.assertRaises(RuntimeError):
                site_data_source.fetch_export()
        with patch.dict("os.environ", {"SITE_DATA_API_URL": "https://example.com/api/export", "BUILD_API_TOKEN": ""}):
            with self.assertRaises(RuntimeError):
                site_data_source.fetch_export()
        empty = json.dumps({"listings": {"schemaVersion": 1, "listings": []}, "siteData": {
            "schools": [], "mrt_lines": [], "psf_benchmarks": [],
        }}).encode()
        response = MagicMock()
        response.__enter__.return_value.read.return_value = empty
        with patch.dict("os.environ", {"SITE_DATA_API_URL": "https://example.com/api/export", "BUILD_API_TOKEN": "t"}):
            with patch("site_data_source.urllib.request.urlopen", return_value=response):
                self.assertEqual(site_data_source.fetch_export()["listings"]["listings"], [])


if __name__ == "__main__":
    unittest.main()
