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
        db = MagicMock()
        db.__getitem__.side_effect = {
            "users": self.users, "listings": self.listings, "site_data": self.site_data, "limits": self.limits,
            "listings_trash": self.trash,
        }.__getitem__
        mongo = MagicMock()
        mongo.__getitem__.return_value = db
        patcher = patch("manager_core.MongoClient", return_value=mongo)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.limits.find_one_and_update.return_value = {"count": 1}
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

    def test_listing_writes_need_header_and_valid_revision(self):
        self.login()
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a"}}).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "Bad Id"}}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "$set": 1}}, headers=AJAX).status_code, 400)
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "_order": 1}}, headers=AJAX).status_code, 400)
        self.listings.insert_one.assert_not_called()

        self.listings.find_one.return_value = {"_id": "z", "_order": 4}
        self.assertEqual(self.client.post("/api/listings", json={"document": {"id": "a", "address": "A"}}, headers=AJAX).status_code, 201)
        self.listings.insert_one.assert_called_once_with({"_id": "a", "id": "a", "address": "A", "_order": 5})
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
        self.listings.delete_one.assert_not_called()
        self.trash.replace_one.assert_not_called()
        self.listings.delete_one.return_value.deleted_count = 0
        self.assertEqual(self.client.delete("/api/listings/a", json=good, headers=AJAX).status_code, 409)
        self.trash.delete_one.assert_called_once_with({"_id": "a"})
        self.listings.delete_one.return_value.deleted_count = 1
        self.assertEqual(self.client.delete("/api/listings/a", json=good, headers=AJAX).status_code, 200)
        saved = self.trash.replace_one.call_args.args[1]
        self.assertEqual((saved["_id"], saved["record"], saved["deleted_by"]), ("a", record, "agent"))
        self.assertEqual(saved["expires_at"] - saved["deleted_at"], timedelta(days=30))

    def test_trash_restore_and_purge(self):
        self.login()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        entry = {"_id": "a", "record": {"_id": "a", "id": "a", "address": "Old", "_order": 2},
                 "deleted_at": now, "deleted_by": "agent", "expires_at": now + timedelta(days=10)}
        self.trash.find.return_value.limit.return_value = []
        self.trash.find.return_value.sort.return_value.limit.return_value = [entry]
        items = self.client.get("/api/trash").get_json()["items"]
        self.assertEqual((items[0]["id"], items[0]["daysLeft"]), ("a", 10))

        self.trash.find_one.return_value = {**entry, "expires_at": now - timedelta(days=1)}
        self.assertEqual(self.client.post("/api/trash/a/restore", json={}, headers=AJAX).status_code, 404)
        self.trash.find_one.return_value = entry
        self.listings.insert_one.side_effect = DuplicateKeyError("duplicate")
        self.assertEqual(self.client.post("/api/trash/a/restore", json={}, headers=AJAX).status_code, 409)
        self.trash.delete_one.assert_not_called()
        self.listings.insert_one.side_effect = None
        self.assertEqual(self.client.post("/api/trash/a/restore", json={}, headers=AJAX).status_code, 200)
        self.listings.insert_one.assert_called_with(entry["record"])
        self.trash.delete_one.assert_called_once_with({"_id": "a"})

        self.assertEqual(self.client.get("/api/purge").status_code, 501)
        config = {**self.config, "CRON_SECRET": "c" * 40, "CLOUDINARY_CLOUD_NAME": "demo",
                  "CLOUDINARY_API_KEY": "1", "CLOUDINARY_API_SECRET": "s"}
        client = create_app(config).test_client()
        self.assertEqual(client.get("/api/purge", headers={"Authorization": "Bearer nope"}).status_code, 401)
        self.trash.find.return_value.limit.return_value = [{**entry, "expires_at": now - timedelta(days=1)}]
        self.listings.find_one.return_value = None
        self.trash.delete_one.reset_mock()
        self.trash.delete_one.return_value.deleted_count = 1
        with patch("manager_core.urllib.request.urlopen") as urlopen:
            response = client.get("/api/purge", headers={"Authorization": f"Bearer {'c' * 40}"})
        self.assertEqual(response.get_json(), {"purged": 1})
        remove = urlopen.call_args.args[0]
        self.assertEqual(remove.method, "DELETE")
        self.assertIn("prefix=listings%2Fa%2F", remove.full_url)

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

    def test_rate_limit_and_database_errors(self):
        self.limits.find_one_and_update.return_value = {"count": 61}
        self.assertEqual(self.login().status_code, 429)
        self.limits.find_one_and_update.side_effect = ServerSelectionTimeoutError("secret details")
        response = self.login()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret", response.get_data(as_text=True))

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

    def test_configuration_fails_closed(self):
        for key, value in (("MONGODB_URI", "mongodb://REPLACE_WITH_HOST"), ("MANAGER_SECRET_KEY", "short"),
                           ("BUILD_API_TOKEN", "s" * 40), ("MONGODB_LISTINGS_COLLECTION", "users"),
                           ("MONGODB_USERS_COLLECTION", "<collection for users>")):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                manager_core.load_config({**self.config, key: value})
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(RuntimeError):
            create_app()


class HostedImageTests(unittest.TestCase):
    def test_build_accepts_hosted_urls_without_local_folder(self):
        import app as site
        url = "https://res.cloudinary.com/demo/image/upload/f_auto,q_auto/v1/listings/a-1/landing.jpg"
        media = site._listing_images({"id": "a-1", "images": {"landing": url, "interiors": [url], "gallery": [url]}})
        self.assertEqual(media["image"], url)
        self.assertEqual(media["interior_images"], [url])
        with self.assertRaises(ValueError):
            site._listing_images({"id": "a-1", "images": {"landing": "https://evil.example/a.jpg"}})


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
        empty = json.dumps({"listings": {"schemaVersion": 1, "listings": []}, "siteData": {}}).encode()
        response = MagicMock()
        response.__enter__.return_value.read.return_value = empty
        with patch.dict("os.environ", {"SITE_DATA_API_URL": "https://example.com/api/export", "BUILD_API_TOKEN": "t"}):
            with patch("site_data_source.urllib.request.urlopen", return_value=response):
                with self.assertRaises(RuntimeError):
                    site_data_source.fetch_export()


if __name__ == "__main__":
    unittest.main()
