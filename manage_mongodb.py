"""One-off administration of the MongoDB data: indexes, users and initial import."""

import argparse
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pymongo import MongoClient
from werkzeug.security import generate_password_hash

import manager_core

ROOT = Path(__file__).resolve().parent


def load_dotenv(path=ROOT / ".env"):
    """Load KEY=VALUE lines from .env without overriding real environment variables."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def connect():
    load_dotenv()
    config = manager_core.load_config(web=False)
    db = MongoClient(config["MONGODB_URI"], serverSelectionTimeoutMS=5000)[config["MONGODB_DATABASE"]]
    return (
        db[config["MONGODB_USERS_COLLECTION"]],
        db[config["MONGODB_LISTINGS_COLLECTION"]],
        db[config["MONGODB_SITE_DATA_COLLECTION"]],
        db[config["MONGODB_RATE_LIMIT_COLLECTION"]],
        db[config["MONGODB_TRASH_COLLECTION"]],
    )


def init_indexes(_args):
    users, listings, _site_data, limits, trash = connect()
    users.create_index("username", unique=True)
    listings.create_index("_order")
    listings.create_index("_deleted.expires_at")
    limits.create_index("expires_at", expireAfterSeconds=0)
    # Legacy trash entries are also purged by the API.
    trash.create_index("expires_at")
    print("Indexes are ready.")


def create_user(args):
    username = args.username.strip()
    if not username or len(username) > 200:
        sys.exit("Username must contain 1 to 200 characters.")
    password = getpass.getpass("Password: ")
    if not 12 <= len(password) <= 1024:
        sys.exit("Password must contain 12 to 1024 characters.")
    if password != getpass.getpass("Confirm password: "):
        sys.exit("Passwords do not match.")
    users = connect()[0]
    users.create_index("username", unique=True)
    users.insert_one({"username": username, "password_hash": generate_password_hash(password), "enabled": True})
    print("User created.")


def seed(_args):
    _users, listings, site_data, _limits, _trash = connect()
    if listings.count_documents({}) or site_data.count_documents({}):
        sys.exit("The listings or site data collection already contains documents; refusing to overwrite them.")
    payload = json.loads((ROOT / "data" / "listings.json").read_text(encoding="utf-8"))
    if payload.get("schemaVersion") != 1 or not isinstance(payload.get("listings"), list):
        sys.exit("data/listings.json has an unsupported format.")
    documents = []
    for order, record in enumerate(payload["listings"], start=1):
        manager_core.validate_listing(record)
        documents.append({"_id": record["id"], **record, "_order": order})
    if len({document["_id"] for document in documents}) != len(documents):
        sys.exit("data/listings.json contains duplicate ids.")
    reference = []
    for name in manager_core.SITE_DATA_NAMES:
        data = json.loads((ROOT / "static" / f"{name}.json").read_text(encoding="utf-8-sig"))
        manager_core.validate_json_value({"payload": data})
        reference.append({"_id": name, "payload": data})
    listings.insert_many(documents)
    site_data.insert_many(reference)
    print(f"Imported {len(documents)} listings and {len(reference)} reference data sets.")


def _multipart(fields, filename, content):
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
    parts.extend([content, f"\r\n--{boundary}--\r\n".encode()])
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _cloudinary_upload(config, path, public_id):
    params = {"overwrite": "true", "public_id": public_id, "timestamp": str(int(time.time()))}
    fields = {**params, "api_key": config["CLOUDINARY_API_KEY"],
              "signature": manager_core.cloudinary_signature(params, config["CLOUDINARY_API_SECRET"])}
    body, content_type = _multipart(fields, path.name.replace('"', ""), path.read_bytes())
    url = f"https://api.cloudinary.com/v1_1/{config['CLOUDINARY_CLOUD_NAME']}/image/upload"
    last_error = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, data=body, headers={"Content-Type": content_type})
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)["secure_url"].replace("/upload/", "/upload/f_auto,q_auto/")
        except urllib.error.HTTPError as exc:
            last_error = f"{exc.code} {exc.read()[:200]!r}"
            if exc.code < 500 and exc.code != 429:
                break
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = str(exc)
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{path.name}: {last_error}")


def upload_images(args):
    load_dotenv()
    config = manager_core.load_config(web=False)
    if not args.dry_run and not all(config.get(k) and "REPLACE_WITH_" not in config[k] for k in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")):
        sys.exit("Set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET in .env first.")
    listings = connect()[1]
    image_root = ROOT / "static" / "img" / "HousesIMG"
    failures, uploaded, skipped = [], 0, 0
    for record in listings.find({"images": {"$type": "object"}, "_deleted": {"$exists": False}}).sort("_order", 1):
        images = record["images"]
        folder = image_root / str(images.get("folder", ""))
        names = [images.get("landing", "")] + [n for key in ("interiors", "floorPlans", "gallery") for n in images.get(key, [])]
        local = list(dict.fromkeys(n for n in names if isinstance(n, str) and n and "://" not in n))
        if not local:
            continue
        files = {}
        for name in local:
            path = (folder / name).resolve()
            if path.is_file() and path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                files[name] = path
            else:
                failures.append(f"{record['_id']}: missing or unsupported {name}")
        if len(files) != len(local):
            continue
        if args.dry_run:
            print(f"{record['_id']}: {len(files)} files, {sum(p.stat().st_size for p in files.values()) / 1e6:.1f} MB")
            continue
        urls = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {pool.submit(_cloudinary_upload, config, path, f"listings/{record['_id']}/{Path(name).stem.replace(' ', '-')}"): name
                       for name, path in files.items()}
            for future, name in futures.items():
                try:
                    urls[name] = future.result()
                except Exception as exc:
                    failures.append(f"{record['_id']}: {exc}")
        if len(urls) != len(files):
            continue
        def swap(value):
            return urls.get(value, value)
        updated = dict(images)
        updated["landing"] = swap(images.get("landing", ""))
        for key in ("interiors", "floorPlans", "gallery"):
            if key in images:
                updated[key] = [swap(n) for n in images[key]]
        listings.update_one({"_id": record["_id"]}, {"$set": {"images": updated}})
        uploaded += len(urls)
        print(f"{record['_id']}: {len(urls)} images uploaded")
    skipped = len(failures)
    print(f"Done. Uploaded {uploaded} images; {skipped} problem(s).")
    for failure in failures:
        print("  FAILED", failure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create required indexes").set_defaults(run=init_indexes)
    upload = commands.add_parser("upload-images", help="upload local listing images to Cloudinary and store their URLs in MongoDB")
    upload.add_argument("--dry-run", action="store_true", help="only list what would be uploaded")
    upload.set_defaults(run=upload_images)
    user = commands.add_parser("create-user", help="create a manager user")
    user.add_argument("username")
    user.set_defaults(run=create_user)
    commands.add_parser("seed", help="import data/listings.json and static reference JSON").set_defaults(run=seed)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
