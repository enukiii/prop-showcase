"""Recoverable listing images and safe, retryable Cloudinary cleanup."""

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

IMAGE_KEYS = ("landing", "interiors", "floorPlans", "gallery")
IMAGE_SUFFIX = re.compile(r"\.(?:jpg|jpeg|png|webp|gif)$", re.IGNORECASE)
PUBLIC_ID = re.compile(r"^listings/[a-z0-9][a-z0-9-]{0,119}/[A-Za-z0-9_./-]+$")
TRASH_DAYS = 30


def image_positions(images):
    positions = {}
    if not isinstance(images, dict):
        return positions
    for key in IMAGE_KEYS:
        values = [images.get(key)] if key == "landing" else images.get(key, [])
        if not isinstance(values, list):
            raise ValueError(f"Invalid images.{key} field.")
        for index, value in enumerate(values):
            if isinstance(value, str) and value:
                positions.setdefault(value, []).append({"field": key, "index": index})
    return positions


def asset_id(url, cloud_name):
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != "res.cloudinary.com"
            or parts.query or parts.fragment):
        raise ValueError("Only images from the configured Cloudinary account can be deleted.")
    prefix = f"/{cloud_name}/image/upload/"
    path = urllib.parse.unquote(parts.path)
    if not path.startswith(prefix):
        raise ValueError("Only images from the configured Cloudinary account can be deleted.")
    path = path[len(prefix):]
    if path.startswith("f_auto,q_auto/"):
        path = path[len("f_auto,q_auto/"):]
    path = re.sub(r"^v[0-9]+/", "", path)
    if not IMAGE_SUFFIX.search(path):
        raise ValueError("The Cloudinary image URL has an unsupported format.")
    public_id = IMAGE_SUFFIX.sub("", path)
    if not PUBLIC_ID.fullmatch(public_id) or any(part in ("", ".", "..") for part in public_id.split("/")):
        raise ValueError("The Cloudinary image URL has an unsupported public ID.")
    return public_id


def asset_key(public_id):
    return hashlib.sha256(public_id.encode("utf-8")).hexdigest()


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def destroy_image(config, public_id):
    cloud = config.get("CLOUDINARY_CLOUD_NAME")
    key = config.get("CLOUDINARY_API_KEY")
    secret = config.get("CLOUDINARY_API_SECRET")
    if not all(isinstance(value, str) and value and "REPLACE_WITH_" not in value for value in (cloud, key, secret)):
        raise RuntimeError("Cloudinary image deletion is not configured.")
    params = {"invalidate": "true", "public_id": public_id, "timestamp": str(int(time.time()))}
    signature = hashlib.sha1(
        ("&".join(f"{name}={params[name]}" for name in sorted(params)) + secret).encode()
    ).hexdigest()
    data = urllib.parse.urlencode({**params, "api_key": key, "signature": signature}).encode()
    request = urllib.request.Request(
        f"https://api.cloudinary.com/v1_1/{cloud}/image/destroy", data=data
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Cloudinary image deletion failed (HTTP {exc.code}); check delete permissions.") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"Cloudinary image deletion failed ({type(exc).__name__}).") from None
    if not isinstance(result, dict) or result.get("result") not in ("ok", "not found"):
        raise RuntimeError("Cloudinary did not confirm image deletion.")
    return result["result"]


class ImageTrash:
    def __init__(self, client, listings, legacy_trash, state, config):
        self.client = client
        self.listings = listings
        self.legacy_trash = legacy_trash
        self.state = state
        self.config = config

    def transaction(self, callback):
        with self.client.start_session() as session:
            def execute(active_session):
                # All image-reference writers and cleanup claims conflict on this document.
                self.state.update_one(
                    {"_id": "image-reference-coordinator"},
                    {"$inc": {"revision": 1}}, upsert=True, session=active_session,
                )
                return callback(active_session)
            return session.with_transaction(execute)

    def identities(self, positions):
        cloud = self.config.get("CLOUDINARY_CLOUD_NAME")
        if not isinstance(cloud, str) or not cloud or "REPLACE_WITH_" in cloud:
            raise ValueError("Cloudinary image hosting is not configured.")
        return {url: asset_id(url, cloud) for url in positions}

    def validate_references(self, images, session):
        positions = image_positions(images)
        if not positions:
            return {}
        identities = self.identities(positions)
        keys = [asset_key(public_id) for public_id in identities.values()]
        if keys and self.state.find_one(
            {"_id": {"$in": keys}, "kind": "image-deletion"}, session=session
        ):
            raise ValueError("An image is being deleted or has already been deleted. Upload it again.")
        return identities

    def update_images(self, record, document, session, now):
        old_positions = image_positions(record.get("images"))
        new_positions = image_positions(document.get("images"))
        old_ids = self.identities(old_positions) if old_positions else {}
        new_ids = self.validate_references(document.get("images"), session) if new_positions else {}
        current_ids = set(new_ids.values())
        old_trash = record.get("_image_trash", [])
        if not isinstance(old_trash, list):
            raise ValueError("The listing's image trash is invalid.")
        retained = []
        for item in old_trash:
            if item.get("cloud_name") != self.config.get("CLOUDINARY_CLOUD_NAME"):
                raise ValueError("The listing's image trash belongs to a different Cloudinary account.")
            if item["public_id"] in current_ids:
                if utc(item["expires_at"]) <= now and item["public_id"] not in old_ids.values():
                    raise ValueError("This image's recovery period has expired.")
                if utc(item["expires_at"]) > now:
                    continue
            retained.append(item)
        trashed_ids = {item["public_id"] for item in retained}
        removed = {}
        for url, public_id in old_ids.items():
            if public_id in current_ids or public_id in trashed_ids:
                continue
            if public_id in removed:
                removed[public_id]["positions"].extend(old_positions[url])
                continue
            removed[public_id] = {"url": url, "positions": list(old_positions[url])}
        for public_id, data in removed.items():
            retained.append({
                "id": uuid.uuid4().hex,
                "url": data["url"],
                "public_id": public_id,
                "cloud_name": self.config["CLOUDINARY_CLOUD_NAME"],
                "positions": data["positions"],
                "deleted_at": now,
                "expires_at": now + timedelta(days=TRASH_DAYS),
            })
        return retained

    def visible(self, record, now):
        items = []
        for item in record.get("_image_trash", []):
            expires = utc(item["expires_at"])
            if expires > now:
                items.append({
                    "id": item["id"], "url": item["url"], "positions": item["positions"],
                    "expiresAt": expires.isoformat(),
                })
        return items

    def expire_listing(self, collection, entry, legacy, session):
        record = entry["record"] if legacy else entry
        positions = image_positions(record.get("images"))
        identities = self.identities(positions) if positions else {}
        old_trash = list(record.get("_image_trash", []))
        existing = {item["public_id"] for item in old_trash}
        expiry = utc(entry["expires_at"] if legacy else record["_deleted"]["expires_at"])
        for url, public_id in identities.items():
            if public_id not in existing:
                old_trash.append({
                    "id": uuid.uuid4().hex, "url": url, "public_id": public_id,
                    "cloud_name": self.config["CLOUDINARY_CLOUD_NAME"],
                    "positions": positions[url], "deleted_at": expiry - timedelta(days=TRASH_DAYS),
                    "expires_at": expiry,
                })
                existing.add(public_id)
        prefix = "record." if legacy else ""
        collection.update_one(
            {"_id": entry["_id"]},
            {"$set": {f"{prefix}images": {}, f"{prefix}_image_trash": old_trash}},
            session=session,
        )

    def prepare_expired_listings(self, now):
        def prepare(session):
            count = 0
            for collection, query, legacy in (
                (self.listings, {"_deleted.expires_at": {"$lte": now}}, False),
                (self.legacy_trash, {"expires_at": {"$lte": now}}, True),
            ):
                for entry in collection.find(query, session=session):
                    self.expire_listing(collection, entry, legacy, session)
                    count += 1
            return count
        return self.transaction(prepare)

    def claim(self, now):
        def claim_one(session):
            records = []
            for collection, legacy in ((self.listings, False), (self.legacy_trash, True)):
                for entry in collection.find({}, session=session):
                    record = entry["record"] if legacy else entry
                    records.append((collection, entry, record, legacy))
            candidate = None
            for _collection, _entry, record, _legacy in records:
                candidate = next(
                    (item for item in record.get("_image_trash", []) if utc(item["expires_at"]) <= now),
                    None,
                )
                if candidate:
                    break
            if not candidate:
                return None
            public_id = candidate["public_id"]
            cloud = self.config.get("CLOUDINARY_CLOUD_NAME")
            if candidate.get("cloud_name") != cloud or asset_id(candidate["url"], cloud) != public_id:
                raise ValueError("Image trash references a different Cloudinary account or an invalid asset.")
            protected = False
            for _collection, _entry, record, _legacy in records:
                positions = image_positions(record.get("images"))
                if positions and public_id in self.identities(positions).values():
                    protected = True
                if any(item["public_id"] == public_id and utc(item["expires_at"]) > now
                       for item in record.get("_image_trash", [])):
                    protected = True
            for collection, entry, record, legacy in records:
                old_trash = record.get("_image_trash", [])
                remaining = [item for item in old_trash
                             if item["public_id"] != public_id or utc(item["expires_at"]) > now]
                if len(remaining) != len(old_trash):
                    prefix = "record." if legacy else ""
                    collection.update_one(
                        {"_id": entry["_id"]}, {"$set": {prefix + "_image_trash": remaining}},
                        session=session,
                    )
            if protected:
                return {"protected": True}
            key = asset_key(public_id)
            self.state.update_one(
                {"_id": key},
                {"$setOnInsert": {"kind": "image-deletion", "public_id": public_id,
                                   "cloud_name": cloud, "status": "pending"}},
                upsert=True, session=session,
            )
            return {"public_id": public_id}
        return self.transaction(claim_one)

    def finish_pending(self):
        job = self.state.find_one({"kind": "image-deletion", "status": "pending"})
        if not job:
            return False
        if job.get("cloud_name") != self.config.get("CLOUDINARY_CLOUD_NAME"):
            raise RuntimeError("A pending image deletion belongs to a different Cloudinary account.")
        destroy_image(self.config, job["public_id"])
        self.state.update_one(
            {"_id": job["_id"], "status": "pending"}, {"$set": {"status": "deleted"}}
        )
        return True

    def remove_empty_expired_listings(self, now):
        def remove(session):
            result = self.listings.delete_many(
                {"_deleted.expires_at": {"$lte": now}, "_image_trash": [], "images": {}},
                session=session,
            ).deleted_count
            result += self.legacy_trash.delete_many(
                {"expires_at": {"$lte": now}, "record._image_trash": [], "record.images": {}},
                session=session,
            ).deleted_count
            return result
        return self.transaction(remove)

    def has_pending(self, now):
        return bool(
            self.state.find_one({"kind": "image-deletion", "status": "pending"})
            or self.listings.find_one({"_image_trash.expires_at": {"$lte": now}})
            or self.legacy_trash.find_one({"record._image_trash.expires_at": {"$lte": now}})
        )
