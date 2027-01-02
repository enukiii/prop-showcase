"""Serverless API: authentication, listings and site data stored in MongoDB."""

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import smtplib
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps
from urllib.parse import urlsplit

from bson import BSON
from bson.errors import BSONError
from flask import Flask, abort, g, jsonify, request
from itsdangerous import BadData, URLSafeTimedSerializer
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from image_trash import IMAGE_KEYS, TRASH_DAYS, ImageTrash

SESSION_SECONDS = 8 * 3600
DEFAULT_PASSWORD = "Password1234"
CODE_MINUTES = 10
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SITE_DATA_NAMES = ("schools", "mrt_lines", "psf_benchmarks")
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,119}$")
NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SUMMARY_FIELDS = ("id", "houseNumber", "address", "districtCode", "propertyType", "lister", "listed", "isSold",
                  "images", "tenure", "priceSgd", "priceText", "tag", "listingType")
REQUIRED_KEYS = (
    "MONGODB_URI",
    "MONGODB_DATABASE",
    "MONGODB_USERS_COLLECTION",
    "MONGODB_LISTINGS_COLLECTION",
    "MONGODB_SITE_DATA_COLLECTION",
)
WEB_KEYS = ("MANAGER_SECRET_KEY", "BUILD_API_TOKEN")
OPTIONAL_KEYS = (
    "MONGODB_RATE_LIMIT_COLLECTION",
    "GITHUB_DISPATCH_TOKEN",
    "GITHUB_REPOSITORY",
    "GITHUB_WORKFLOW_FILE",
    "GITHUB_WORKFLOW_REF",
    "MANAGER_ALLOW_INSECURE_HTTP",
    "CLOUDINARY_CLOUD_NAME",
    "CLOUDINARY_API_KEY",
    "CLOUDINARY_API_SECRET",
    "MONGODB_TRASH_COLLECTION",
    "MONGODB_IMAGE_STATE_COLLECTION",
    "CRON_SECRET",
    "MANAGER_ALLOWED_ORIGIN",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "SMTP_FROM",
)
IMAGE_FORMATS = "jpg,jpeg,png,webp,gif"
HOSTED_IMAGE_PATTERN = re.compile(r"^https://res\.cloudinary\.com/[A-Za-z0-9_-]+/image/upload/[A-Za-z0-9_,./%-]+$")


def cloudinary_signature(params, api_secret):
    payload = "&".join(f"{key}={params[key]}" for key in sorted(params))
    return hashlib.sha1((payload + api_secret).encode()).hexdigest()


def load_config(overrides=None, web=True):
    config = {key: os.environ.get(key) for key in REQUIRED_KEYS + WEB_KEYS + OPTIONAL_KEYS}
    config.update(overrides or {})
    config["MONGODB_RATE_LIMIT_COLLECTION"] = config.get("MONGODB_RATE_LIMIT_COLLECTION") or "manager_login_limits"
    config["MONGODB_TRASH_COLLECTION"] = config.get("MONGODB_TRASH_COLLECTION") or "listings_trash"
    config["MONGODB_IMAGE_STATE_COLLECTION"] = config.get("MONGODB_IMAGE_STATE_COLLECTION") or "manager_image_state"
    missing = [
        key for key in REQUIRED_KEYS + (WEB_KEYS if web else ())
        if not isinstance(config.get(key), str) or not config[key].strip() or "REPLACE_WITH_" in config[key]
    ]
    if missing:
        raise RuntimeError(f"These settings must be configured with real values: {', '.join(missing)}")
    if web:
        for key in WEB_KEYS:
            if len(config[key]) < 32:
                raise RuntimeError(f"{key} must contain at least 32 characters")
        if config["MANAGER_SECRET_KEY"] == config["BUILD_API_TOKEN"]:
            raise RuntimeError("MANAGER_SECRET_KEY and BUILD_API_TOKEN must be different")
        origin = config.get("MANAGER_ALLOWED_ORIGIN")
        if origin:
            parts = urlsplit(origin)
            if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                    or parts.path or parts.query or parts.fragment):
                raise RuntimeError("MANAGER_ALLOWED_ORIGIN must be an HTTPS origin without a path or trailing slash")
    for key in ("MONGODB_DATABASE",) + tuple(k for k in REQUIRED_KEYS if k.endswith("_COLLECTION")) + ("MONGODB_RATE_LIMIT_COLLECTION", "MONGODB_TRASH_COLLECTION", "MONGODB_IMAGE_STATE_COLLECTION"):
        if not NAME_PATTERN.fullmatch(config[key]):
            raise RuntimeError(f"{key} may only contain letters, digits, underscores, hyphens and dots")
    names = [config[key] for key in (
        "MONGODB_USERS_COLLECTION",
        "MONGODB_LISTINGS_COLLECTION",
        "MONGODB_SITE_DATA_COLLECTION",
        "MONGODB_RATE_LIMIT_COLLECTION",
        "MONGODB_TRASH_COLLECTION",
        "MONGODB_IMAGE_STATE_COLLECTION",
    )]
    if len(set(names)) != len(names):
        raise RuntimeError("The user, listing, site data, rate-limit, trash and image-state collections must all be different")
    return config


def validate_json_value(value, depth=0):
    if depth > 32:
        raise ValueError("The document is nested too deeply.")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str) or not key or key.startswith("$") or "\x00" in key:
                raise ValueError(f"Invalid field name: {key!r}")
            validate_json_value(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            validate_json_value(child, depth + 1)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Numbers must be finite.")
    elif isinstance(value, int) and not isinstance(value, bool):
        if abs(value) >= 2**63:
            raise ValueError("Integer is too large.")
    elif value is not None and not isinstance(value, (str, bool)):
        raise ValueError("Unsupported value type.")


def validate_listing(document, require_hosted_images=False):
    if not isinstance(document, dict):
        raise ValueError("The listing must be a JSON object.")
    if any(field in document for field in ("_id", "_order", "_deleted", "_image_trash")):
        raise ValueError("Do not include internal fields; they are managed automatically.")
    listing_id = document.get("id")
    if not isinstance(listing_id, str) or not ID_PATTERN.fullmatch(listing_id):
        raise ValueError('"id" must be lowercase letters, digits and hyphens, e.g. "d10-79-hillcrest-road".')
    if "listingType" in document and document["listingType"] not in ("brand-new", "resale", "rent"):
        raise ValueError('"listingType" must be brand-new, resale or rent.')
    validate_json_value(document)
    images = document.get("images")
    if images is not None:
        if not isinstance(images, dict):
            raise ValueError('"images" must be an object.')
        entries = [images.get("landing", "")]
        for key in IMAGE_KEYS[1:]:
            value = images.get(key, [])
            if not isinstance(value, list):
                raise ValueError(f'"images.{key}" must be a list.')
            entries.extend(value)
        for entry in entries:
            if isinstance(entry, str) and "://" in entry and not HOSTED_IMAGE_PATTERN.fullmatch(entry):
                raise ValueError("Image URLs must be Cloudinary https://res.cloudinary.com/... image links.")
            if require_hosted_images and entry not in ("", None):
                if not isinstance(entry, str) or not HOSTED_IMAGE_PATTERN.fullmatch(entry):
                    raise ValueError("Listing images must be hosted on Cloudinary.")
    try:
        BSON.encode(document)
    except (BSONError, OverflowError) as exc:
        raise ValueError(str(exc)) from None
    return document


def strip_internal(record):
    return {key: value for key, value in record.items() if key not in ("_id", "_order", "_deleted", "_image_trash")}


def revision(record):
    return hashlib.sha256(BSON.encode(record)).hexdigest()


def create_app(test_config=None):
    config = load_config(test_config)
    app = Flask(__name__)
    app.json.sort_keys = False
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

    secure_cookie = config.get("MANAGER_ALLOW_INSECURE_HTTP") != "1"
    cookie_name = "__Host-manager_session" if secure_cookie else "manager_session"
    serializer = URLSafeTimedSerializer(config["MANAGER_SECRET_KEY"], salt="manager-session")
    build_token = config["BUILD_API_TOKEN"]

    client = MongoClient(config["MONGODB_URI"], serverSelectionTimeoutMS=5000, maxPoolSize=5)
    db = client[config["MONGODB_DATABASE"]]
    users = db[config["MONGODB_USERS_COLLECTION"]]
    listings = db[config["MONGODB_LISTINGS_COLLECTION"]]
    site_data = db[config["MONGODB_SITE_DATA_COLLECTION"]]
    limits = db[config["MONGODB_RATE_LIMIT_COLLECTION"]]
    trash = db[config["MONGODB_TRASH_COLLECTION"]]
    images = ImageTrash(client, listings, trash, db[config["MONGODB_IMAGE_STATE_COLLECTION"]], config)
    dummy_hash = generate_password_hash(secrets.token_urlsafe(32))

    def fingerprint(password_hash):
        return hashlib.sha256(password_hash.encode()).hexdigest()[:24]

    def require_ajax():
        if request.headers.get("X-Requested-With") != "manager-ui":
            abort(400, "Missing X-Requested-With header.")

    def json_body():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            abort(400, "A JSON object body is required.")
        return body

    def session_data():
        token = request.cookies.get(cookie_name)
        allowed_origin = config.get("MANAGER_ALLOWED_ORIGIN")
        authorization = request.headers.get("Authorization", "")
        if allowed_origin and request.headers.get("Origin") == allowed_origin and authorization.startswith("Bearer "):
            token = authorization[7:]
        if not token:
            return None
        try:
            data = serializer.loads(token, max_age=SESSION_SECONDS)
        except BadData:
            return None
        if not isinstance(data, dict):
            return None
        session_id = data.get("j")
        if not isinstance(session_id, str) or limits.find_one({"_id": f"session:{session_id}"}):
            return None
        return data

    def current_account():
        data = session_data()
        if data is None:
            return None
        username = data.get("u") if isinstance(data, dict) else None
        if not isinstance(username, str):
            return None
        user = users.find_one({"username": username, "enabled": True})
        password_hash = user.get("password_hash") if user else None
        if not isinstance(password_hash, str) or not hmac.compare_digest(fingerprint(password_hash), str(data.get("p", ""))):
            return None
        if user.get("email_verified") is True:
            email = user.get("email")
            if not isinstance(email, str) or not email or not hmac.compare_digest(fingerprint(email), str(data.get("m", ""))):
                return None
        return user

    def current_user():
        user = current_account()
        return user["username"] if user else None

    def guard(allow_setup):
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if request.method not in ("GET", "HEAD"):
                    require_ajax()
                user = current_account()
                if user is None:
                    return jsonify(error="Authentication required."), 401
                stage = setup_stage(user)
                if stage and not allow_setup:
                    return jsonify(error="Finish your account setup first.", setup=stage), 403
                g.account = user
                return view(*args, **kwargs)
            return wrapped
        return decorator

    protected = guard(False)
    setup_ok = guard(True)

    def limited(kind, value, maximum):
        bucket = int(time.time()) // 300
        key = hashlib.sha256(f"{kind}:{value}:{bucket}".encode()).hexdigest()
        counter = limits.find_one_and_update(
            {"_id": key},
            {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": datetime.now(timezone.utc) + timedelta(minutes=10)}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return counter["count"] > maximum

    def client_ip():
        return request.headers.get("x-vercel-forwarded-for") or request.remote_addr or "unknown"

    @app.after_request
    def security_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        origin = request.headers.get("Origin")
        if origin and origin == config.get("MANAGER_ALLOWED_ORIGIN"):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers.add("Vary", "Origin")
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-Requested-With"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.errorhandler(PyMongoError)
    def database_error(error):
        app.logger.error("MongoDB operation failed: %s", type(error).__name__)
        return jsonify(error="The database is unavailable."), 503

    @app.post("/api/login")
    def login():
        require_ajax()
        body = json_body()
        username, password = body.get("username"), body.get("password")
        failure = jsonify(error="Invalid username or password."), 401
        if not isinstance(username, str) or not isinstance(password, str):
            return failure
        username = username.strip()
        if not username or len(username) > 200 or not password or len(password) > 1024:
            return failure
        if limited("ip", client_ip(), 60) or limited("user", username, 10):
            abort(429, "Too many login attempts. Please try again later.")
        user = users.find_one({"username": username, "enabled": True})
        password_hash = user.get("password_hash") if user else dummy_hash
        try:
            valid = isinstance(password_hash, str) and check_password_hash(password_hash, password)
        except ValueError:
            app.logger.error("An account has an unsupported password hash")
            valid = False
        if not (user and valid):
            return failure
        if hmac.compare_digest(password.encode(), DEFAULT_PASSWORD.encode()):
            users.update_one({"username": username}, {"$set": {"must_change_password": True, "setup_required": True}})
            user = {**user, "must_change_password": True, "setup_required": True}
        if user.get("email_verified") is True:
            email = user.get("email")
            if not isinstance(email, str) or not EMAIL_PATTERN.fullmatch(email):
                abort(503, "The account's verified email address is invalid. Contact an administrator.")
            if limited("login-code", username, 5):
                abort(429, "Too many verification requests. Please try again later.")
            challenge = secrets.token_urlsafe(32)
            code = f"{secrets.randbelow(10 ** 6):06d}"
            challenge_id = f"login-code:{challenge}"
            limits.insert_one({
                "_id": challenge_id, "username": username, "password_fingerprint": fingerprint(password_hash),
                "email": email, "code_hash": hash_code(challenge_id, code), "attempts": 0,
                "expires_at": datetime.now(timezone.utc) + timedelta(minutes=CODE_MINUTES),
            })
            try:
                send_code(email, code)
            except (OSError, smtplib.SMTPException, ValueError, RuntimeError) as error:
                limits.delete_one({"_id": challenge_id})
                app.logger.error("Login verification email failed: %s", type(error).__name__)
                abort(503, "The verification email could not be sent. Please try again later.")
            return jsonify(two_factor_required=True, challenge=challenge)
        return session_response(username, password_hash, setup_stage(user))

    def setup_stage(user):
        if user.get("must_change_password"):
            return "password"
        if user.get("setup_required") and not user.get("email_verified"):
            return "email"
        return None

    def session_response(username, password_hash, stage, verified_email=None):
        data = {"u": username, "p": fingerprint(password_hash), "j": secrets.token_urlsafe(24)}
        if verified_email:
            data["m"] = fingerprint(verified_email)
        token = serializer.dumps(data)
        if config.get("MANAGER_ALLOWED_ORIGIN") and request.headers.get("Origin") == config["MANAGER_ALLOWED_ORIGIN"]:
            return jsonify(username=username, token=token, setup=stage)
        response = jsonify(username=username, setup=stage)
        response.set_cookie(
            cookie_name, token, max_age=SESSION_SECONDS, httponly=True, secure=secure_cookie, samesite="Strict", path="/"
        )
        return response

    def hash_code(username, code):
        return hmac.new(config["MANAGER_SECRET_KEY"].encode(), f"{username}:{code}".encode(), hashlib.sha256).hexdigest()

    def send_code(address, code):
        host = config.get("SMTP_HOST")
        sender = config.get("SMTP_FROM")
        if not host or not sender:
            raise RuntimeError("SMTP is not configured")
        message = EmailMessage()
        message["Subject"] = "Your SS Property verification code"
        message["From"] = sender
        message["To"] = address
        message.set_content(f"Your verification code is {code}. It expires in {CODE_MINUTES} minutes.")
        port = int(config.get("SMTP_PORT") or 587)
        context = ssl.create_default_context()
        smtp = smtplib.SMTP_SSL(host, port, timeout=10, context=context) if port == 465 else smtplib.SMTP(host, port, timeout=10)
        with smtp:
            if port != 465:
                smtp.starttls(context=context)
            if config.get("SMTP_USERNAME"):
                smtp.login(config["SMTP_USERNAME"], config.get("SMTP_PASSWORD") or "")
            smtp.send_message(message)

    @app.post("/api/password-reset/request")
    def request_password_reset():
        require_ajax()
        username = json_body().get("username")
        if not isinstance(username, str) or not username.strip() or len(username.strip()) > 200:
            abort(400, "Enter a valid username.")
        username = username.strip()
        if limited("password-reset-ip", client_ip(), 30) or limited("password-reset-user", username, 5):
            abort(429, "Too many password reset requests. Please try again later.")

        challenge = secrets.token_urlsafe(32)
        challenge_id = f"password-reset-code:{challenge}"
        user = users.find_one({"username": username, "enabled": True})
        if user and user.get("email_verified") is True:
            email = user.get("email")
            password_hash = user.get("password_hash")
            if isinstance(email, str) and EMAIL_PATTERN.fullmatch(email) and isinstance(password_hash, str):
                code = f"{secrets.randbelow(10 ** 6):06d}"
                limits.insert_one({
                    "_id": challenge_id,
                    "username": username,
                    "email": email,
                    "password_fingerprint": fingerprint(password_hash),
                    "code_hash": hash_code(challenge_id, code),
                    "attempts": 0,
                    "expires_at": datetime.now(timezone.utc) + timedelta(minutes=CODE_MINUTES),
                })
                try:
                    send_code(email, code)
                except (OSError, smtplib.SMTPException, ValueError, RuntimeError) as error:
                    limits.delete_one({"_id": challenge_id})
                    app.logger.error("Password reset email failed: %s", type(error).__name__)
            else:
                app.logger.error("A manager account has an invalid verified email or password hash")

        return jsonify(challenge=challenge)

    @app.post("/api/password-reset/confirm")
    def confirm_password_reset():
        require_ajax()
        body = json_body()
        challenge, code, new_password = body.get("challenge"), body.get("code"), body.get("new_password")
        if (not isinstance(challenge, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge)
                or not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code.strip())):
            abort(400, "Invalid or expired reset code.")
        if not isinstance(new_password, str) or not 12 <= len(new_password) <= 1024:
            abort(400, "The new password must be between 12 and 1024 characters.")
        if new_password == DEFAULT_PASSWORD:
            abort(400, "Choose a password different from the default password.")
        if limited("password-reset-code-ip", client_ip(), 60):
            abort(429, "Too many verification attempts. Please try again later.")

        challenge_id = f"password-reset-code:{challenge}"
        now = datetime.now(timezone.utc)
        pending = limits.find_one_and_update(
            {"_id": challenge_id, "expires_at": {"$gt": now}, "attempts": {"$lt": 5}},
            {"$inc": {"attempts": 1}},
            return_document=ReturnDocument.AFTER,
        )
        if not pending or not hmac.compare_digest(hash_code(challenge_id, code.strip()), pending["code_hash"]):
            abort(400, "Invalid or expired reset code.")

        user = users.find_one({"username": pending["username"], "enabled": True, "email_verified": True})
        if (not user or user.get("email") != pending["email"]
                or not isinstance(user.get("password_hash"), str)
                or not hmac.compare_digest(fingerprint(user["password_hash"]), pending["password_fingerprint"])):
            limits.delete_one({"_id": challenge_id})
            abort(400, "Invalid or expired reset code.")
        try:
            same_password = check_password_hash(user["password_hash"], new_password)
        except ValueError:
            same_password = False
        if same_password:
            abort(400, "Choose a password different from your current password.")

        consumed = limits.find_one_and_delete({
            "_id": challenge_id,
            "code_hash": pending["code_hash"],
            "expires_at": {"$gt": datetime.now(timezone.utc)},
        })
        if not consumed:
            abort(400, "Invalid or expired reset code.")
        result = users.update_one(
            {
                "username": user["username"],
                "enabled": True,
                "email_verified": True,
                "email": pending["email"],
                "password_hash": user["password_hash"],
            },
            {
                "$set": {
                    "password_hash": generate_password_hash(new_password),
                    "password_changed_at": datetime.now(timezone.utc),
                },
                "$unset": {"must_change_password": "", "setup_required": ""},
            },
        )
        if result.matched_count != 1:
            abort(400, "Invalid or expired reset code.")
        return jsonify(ok=True)

    @app.post("/api/login/verify")
    def verify_login():
        require_ajax()
        body = json_body()
        challenge, code = body.get("challenge"), body.get("code")
        if (not isinstance(challenge, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge)
                or not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code)):
            abort(400, "Invalid verification code or challenge.")
        if limited("login-code-ip", client_ip(), 60):
            abort(429, "Too many attempts. Please try again later.")
        challenge_id = f"login-code:{challenge}"
        now = datetime.now(timezone.utc)
        pending = limits.find_one_and_update(
            {"_id": challenge_id, "expires_at": {"$gt": now}, "attempts": {"$lt": 5}},
            {"$inc": {"attempts": 1}}, return_document=ReturnDocument.AFTER,
        )
        if not pending or not hmac.compare_digest(hash_code(challenge_id, code), pending["code_hash"]):
            abort(400, "Invalid or expired code. Sign in again if you have used all attempts.")
        consumed = limits.find_one_and_delete({
            "_id": challenge_id, "code_hash": pending["code_hash"], "expires_at": {"$gt": datetime.now(timezone.utc)},
        })
        if not consumed:
            abort(400, "This code has already been used or expired. Sign in again.")
        user = users.find_one({"username": pending["username"], "enabled": True})
        if (not user or user.get("email_verified") is not True or user.get("email") != pending["email"]
                or not isinstance(user.get("password_hash"), str)
                or not hmac.compare_digest(fingerprint(user["password_hash"]), pending["password_fingerprint"])):
            abort(400, "The account changed. Please sign in again.")
        return session_response(user["username"], user["password_hash"], setup_stage(user), user["email"])

    @app.post("/api/account/password")
    @setup_ok
    def change_password():
        body = json_body()
        username = g.account["username"]
        current, new = body.get("current_password"), body.get("new_password")
        if limited("password", username, 10):
            abort(429, "Too many attempts. Please try again later.")
        if not isinstance(current, str) or not isinstance(new, str):
            abort(400, "Enter your current and new passwords.")
        try:
            current_ok = check_password_hash(g.account["password_hash"], current)
        except ValueError:
            current_ok = False
        if not current_ok:
            abort(403, "Your current password is incorrect.")
        if not 12 <= len(new) <= 1024:
            abort(400, "The new password must be between 12 and 1024 characters.")
        if new == DEFAULT_PASSWORD or new == current:
            abort(400, "Choose a password different from your current and default passwords.")
        password_hash = generate_password_hash(new)
        users.update_one(
            {"username": username},
            {"$set": {"password_hash": password_hash, "password_changed_at": datetime.now(timezone.utc)},
             "$unset": {"must_change_password": ""}},
        )
        stage = setup_stage({**g.account, "must_change_password": False})
        return session_response(username, password_hash, stage, g.account.get("email") if g.account.get("email_verified") is True else None)

    @app.post("/api/account/email")
    @setup_ok
    def start_email_verification():
        body = json_body()
        username = g.account["username"]
        if setup_stage(g.account) != "email":
            abort(403, "Change your password before verifying an email address.")
        address = body.get("email")
        if not isinstance(address, str) or len(address.strip()) > 254 or not EMAIL_PATTERN.fullmatch(address.strip()):
            abort(400, "Enter a valid email address.")
        if limited("email", username, 5):
            abort(429, "Too many attempts. Please try again later.")
        address = address.strip().lower()
        code = f"{secrets.randbelow(10 ** 6):06d}"
        users.update_one({"username": username}, {"$set": {"email_pending": {
            "email": address, "code_hash": hash_code(username, code), "attempts": 0,
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=CODE_MINUTES),
        }}})
        try:
            send_code(address, code)
        except Exception as error:
            app.logger.error("Verification email failed: %s", type(error).__name__)
            users.update_one({"username": username}, {"$unset": {"email_pending": ""}})
            abort(503, "The verification email could not be sent. Check the SMTP settings.")
        return jsonify(ok=True, email=address)

    @app.post("/api/account/email/verify")
    @setup_ok
    def verify_email():
        body = json_body()
        username = g.account["username"]
        code = body.get("code")
        pending = g.account.get("email_pending")
        if setup_stage(g.account) != "email" or not isinstance(pending, dict):
            abort(400, "Request a verification code first.")
        expires = pending.get("expires_at")
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if not expires or expires < datetime.now(timezone.utc) or pending.get("attempts", 0) >= 5:
            users.update_one({"username": username}, {"$unset": {"email_pending": ""}})
            abort(400, "That code has expired. Request a new one.")
        if not isinstance(code, str) or not hmac.compare_digest(hash_code(username, code.strip()), str(pending.get("code_hash"))):
            users.update_one({"username": username}, {"$inc": {"email_pending.attempts": 1}})
            abort(400, "That code is incorrect.")
        users.update_one(
            {"username": username},
            {"$set": {"email": pending["email"], "email_verified": True, "email_verified_at": datetime.now(timezone.utc)},
             "$unset": {"email_pending": "", "setup_required": ""}},
        )
        return session_response(username, g.account["password_hash"], None, pending["email"])

    @app.post("/api/logout")
    def logout():
        require_ajax()
        data = session_data()
        if data:
            limits.update_one(
                {"_id": f"session:{data['j']}"},
                {"$set": {"expires_at": datetime.now(timezone.utc) + timedelta(seconds=SESSION_SECONDS)}},
                upsert=True,
            )
        response = jsonify(ok=True)
        response.delete_cookie(cookie_name, path="/", secure=secure_cookie, httponly=True, samesite="Strict")
        return response

    @app.get("/api/session")
    @setup_ok
    def session_info():
        return jsonify(username=g.account["username"], setup=setup_stage(g.account))

    @app.get("/api/listings")
    @protected
    def list_listings():
        page = request.args.get("page", 1, type=int)
        if page < 1:
            abort(400, "Invalid page.")
        projection = {field: 1 for field in SUMMARY_FIELDS}
        records = list(listings.find({"_deleted": {"$exists": False}}, projection).sort("_order", 1).skip((page - 1) * 50).limit(51))
        return jsonify(listings=[strip_internal(r) for r in records[:50]], page=page, hasNext=len(records) > 50)

    def get_listing(listing_id, session=None):
        record = listings.find_one({"_id": listing_id, "_deleted": {"$exists": False}}, session=session) if ID_PATTERN.fullmatch(listing_id) else None
        if record is None:
            abort(404, "Listing not found.")
        return record

    def unchanged(record):
        return {"_id": record["_id"], "$expr": {"$eq": ["$$ROOT", {"$literal": record}]}}

    def checked_revision(record, supplied):
        if not isinstance(supplied, str) or not hmac.compare_digest(revision(record), supplied):
            abort(409, "This item changed since you opened it. Reload it before saving.")

    @app.get("/api/listings/<listing_id>")
    @protected
    def read_listing(listing_id):
        record = get_listing(listing_id)
        return jsonify(document=strip_internal(record), revision=revision(record),
                       imageTrash=images.visible(record, datetime.now(timezone.utc)))

    @app.post("/api/listings")
    @protected
    def create_listing():
        try:
            document = validate_listing(json_body().get("document"), require_hosted_images=True)
        except ValueError as exc:
            abort(400, str(exc))
        def create(session):
            if document.get("images"):
                images.validate_references(document["images"], session)
            last = listings.find_one({}, {"_order": 1}, sort=[("_order", -1)], session=session)
            order = (last.get("_order", 0) if last else 0) + 1
            listings.insert_one({"_id": document["id"], **document, "_order": order}, session=session)
        try:
            images.transaction(create)
        except DuplicateKeyError:
            abort(409, "A listing with this id already exists.")
        except ValueError as exc:
            abort(400, str(exc))
        return jsonify(ok=True), 201

    @app.put("/api/listings/<listing_id>")
    @protected
    def update_listing(listing_id):
        body = json_body()
        try:
            document = validate_listing(body.get("document"), require_hosted_images=True)
        except ValueError as exc:
            abort(400, str(exc))
        def update(session):
            record = get_listing(listing_id, session)
            if document["id"] != listing_id:
                abort(400, "The listing id cannot be changed.")
            checked_revision(record, body.get("revision"))
            image_trash = images.update_images(record, document, session, datetime.now(timezone.utc))
            replacement = {"_id": listing_id, **document, "_order": record.get("_order", 0)}
            if image_trash:
                replacement["_image_trash"] = image_trash
            if listings.replace_one(unchanged(record), replacement, session=session).matched_count != 1:
                abort(409, "This item changed since you opened it. Reload it before saving.")
            return revision(replacement)
        try:
            updated_revision = images.transaction(update)
        except ValueError as exc:
            abort(400, str(exc))
        return jsonify(revision=updated_revision)

    @app.delete("/api/listings/<listing_id>")
    @protected
    def delete_listing(listing_id):
        record = get_listing(listing_id)
        body = json_body()
        # Check 1: the exact listing id must be typed. Check 2: the user's password must be re-entered.
        if body.get("confirmId") != listing_id:
            abort(400, "Type the listing id exactly to confirm deletion.")
        username = current_user()
        if limited("reauth", username, 10):
            abort(429, "Too many confirmation attempts. Wait a few minutes.")
        user = users.find_one({"username": username, "enabled": True})
        password = body.get("password")
        if not user or not isinstance(password, str) or not check_password_hash(user["password_hash"], password):
            abort(403, "Your password is incorrect.")
        checked_revision(record, body.get("revision"))
        now = datetime.now(timezone.utc)
        deleted = {"deleted_at": now, "deleted_by": username, "expires_at": now + timedelta(days=TRASH_DAYS)}
        if listings.update_one(unchanged(record), {"$set": {"_deleted": deleted}}).matched_count != 1:
            abort(409, "This item changed since you opened it. Reload it before deleting.")
        return jsonify(ok=True, recoverableDays=TRASH_DAYS)

    def purge_expired():
        now = datetime.now(timezone.utc)
        images.prepare_expired_listings(now)
        deadline = time.monotonic() + 15
        deleted_images = 0
        while time.monotonic() < deadline:
            if images.finish_pending():
                deleted_images += 1
                continue
            if images.claim(now) is None:
                break
        purged = images.remove_empty_expired_listings(now)
        pending = images.has_pending(now)
        if pending:
            app.logger.warning("Image cleanup has pending work; it will retry on the next scheduled run.")
        return {"purged": purged, "imagesDeleted": deleted_images, "imageCleanupPending": pending}

    @app.get("/api/trash")
    @protected
    def list_trash():
        now = datetime.now(timezone.utc)
        items = []
        current = listings.find({"_deleted.expires_at": {"$gt": now}}).sort("_deleted.deleted_at", -1)
        legacy = trash.find({"expires_at": {"$gt": now}}).sort("deleted_at", -1)
        for record, entry in [(record, record["_deleted"]) for record in current] + [(entry["record"], entry) for entry in legacy]:
            expires = entry["expires_at"].replace(tzinfo=timezone.utc) if entry["expires_at"].tzinfo is None else entry["expires_at"]
            items.append({
                "id": record["_id"],
                "houseNumber": record.get("houseNumber", ""),
                "address": record.get("address", ""),
                "images": record.get("images") or {},
                "deletedAt": entry["deleted_at"].isoformat(),
                "deletedBy": entry.get("deleted_by", ""),
                "daysLeft": max(0, math.ceil((expires - now).total_seconds() / 86400)),
            })
        items.sort(key=lambda item: item["deletedAt"], reverse=True)
        return jsonify(items=items, retentionDays=TRASH_DAYS)

    @app.post("/api/trash/<listing_id>/restore")
    @protected
    def restore_listing(listing_id):
        if not ID_PATTERN.fullmatch(listing_id):
            abort(404, "This listing is no longer recoverable.")
        try:
            def restore(session):
                now = datetime.now(timezone.utc)
                record = listings.find_one({"_id": listing_id, "_deleted.expires_at": {"$gt": now}}, session=session)
                if record:
                    if record.get("images"):
                        images.validate_references(record["images"], session)
                    listings.update_one(
                        {"_id": listing_id, "_deleted.expires_at": {"$gt": now}},
                        {"$unset": {"_deleted": ""}}, session=session,
                    )
                    return
                entry = trash.find_one({"_id": listing_id, "expires_at": {"$gt": now}}, session=session)
                if entry is None:
                    abort(404, "This listing is no longer recoverable.")
                if entry["record"].get("images"):
                    images.validate_references(entry["record"]["images"], session)
                listings.insert_one(entry["record"], session=session)
                trash.delete_one({"_id": listing_id}, session=session)
            images.transaction(restore)
        except DuplicateKeyError:
            abort(409, "A listing with this id already exists. Rename or delete it before restoring.")
        except ValueError as exc:
            abort(400, str(exc))
        return jsonify(ok=True)

    @app.get("/api/purge")
    def purge_endpoint():
        secret = config.get("CRON_SECRET")
        if not secret or len(secret) < 32:
            abort(501, "CRON_SECRET is not configured.")
        if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), f"Bearer {secret}".encode()):
            return jsonify(error="Invalid cron secret."), 401
        try:
            return jsonify(purge_expired())
        except (ValueError, RuntimeError) as exc:
            app.logger.error("Image cleanup failed: %s", str(exc))
            return jsonify(error="Image cleanup failed; check the server logs and retry."), 503

    def site_data_name(name):
        if name not in SITE_DATA_NAMES:
            abort(404, "Unknown data set.")
        return name

    @app.get("/api/public/page")
    def public_page():
        from public_site import app as public_app, live_data

        target = request.args.get("path", "/")
        try:
            parts = urlsplit(target)
        except ValueError:
            abort(400, "Invalid page path.")
        if (parts.scheme or parts.netloc or not parts.path.startswith("/")
                or parts.path.startswith("//") or parts.fragment):
            abort(400, "Invalid page path.")
        path = parts.path.rstrip("/") or "/"
        adapter = public_app.url_map.bind("ssproperty.sg")
        try:
            endpoint, _values = adapter.match(path, method="GET")
        except HTTPException as error:
            abort(error.code or 404, "Page not found.")
        if endpoint in ("static", "listing_manager_preview"):
            abort(404, "Page not found.")

        records = [
            strip_internal(record)
            for record in listings.find(
                {"_deleted": {"$exists": False}, "listed": {"$ne": False}}
            ).sort("_order", 1)
        ]
        reference = {}
        for name in SITE_DATA_NAMES:
            record = site_data.find_one({"_id": name})
            if record is None:
                abort(503, f"Site data {name!r} has not been seeded.")
            reference[name] = record["payload"]
        data = {"listings": {"schemaVersion": 1, "listings": records}, "siteData": reference}
        with live_data(data), public_app.test_client() as client:
            rendered = client.get(path, query_string=parts.query)
        return app.response_class(
            rendered.get_data(), status=rendered.status_code,
            content_type=rendered.content_type,
        )

    @app.get("/api/site-data/<name>")
    @protected
    def read_site_data(name):
        record = site_data.find_one({"_id": site_data_name(name)})
        if record is None:
            return jsonify(payload=None, revision="")
        return jsonify(payload=record["payload"], revision=revision(record))

    @app.put("/api/site-data/<name>")
    @protected
    def write_site_data(name):
        name = site_data_name(name)
        body = json_body()
        payload = body.get("payload")
        if not isinstance(payload, (dict, list)):
            abort(400, "The payload must be a JSON object or array.")
        try:
            validate_json_value({"payload": payload})
            BSON.encode({"payload": payload})
        except (ValueError, BSONError, OverflowError) as exc:
            abort(400, str(exc))
        record = site_data.find_one({"_id": name})
        replacement = {"_id": name, "payload": payload}
        if record is None:
            if body.get("revision") != "":
                abort(409, "This item changed since you opened it. Reload it before saving.")
            try:
                site_data.insert_one(replacement)
            except DuplicateKeyError:
                abort(409, "This item changed since you opened it. Reload it before saving.")
        else:
            checked_revision(record, body.get("revision"))
            if site_data.replace_one(unchanged(record), replacement).matched_count != 1:
                abort(409, "This item changed since you opened it. Reload it before saving.")
        return jsonify(revision=revision(site_data.find_one({"_id": name})))

    @app.post("/api/images/sign")
    @protected
    def sign_image_upload():
        cloud, key, secret = (config.get(name) for name in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"))
        if not (cloud and key and secret) or "REPLACE_WITH_" in cloud + key + secret:
            abort(501, "Image hosting is not configured on the server.")
        listing_id = json_body().get("listingId")
        if not isinstance(listing_id, str) or not ID_PATTERN.fullmatch(listing_id):
            abort(400, 'Enter a valid listing "id" in the JSON before uploading images.')
        params = {"allowed_formats": IMAGE_FORMATS, "folder": f"listings/{listing_id}", "timestamp": str(int(time.time()))}
        return jsonify(
            cloudName=cloud,
            apiKey=key,
            signature=cloudinary_signature(params, secret),
            **params,
        )

    @app.get("/api/export")
    def export_site_data():
        supplied = request.headers.get("Authorization", "")
        if not hmac.compare_digest(supplied.encode(), f"Bearer {build_token}".encode()):
            return jsonify(error="Invalid build token."), 401
        records = [strip_internal(r) for r in listings.find({"_deleted": {"$exists": False}}).sort("_order", 1)]
        data = {}
        for name in SITE_DATA_NAMES:
            record = site_data.find_one({"_id": name})
            if record is None:
                abort(503, f"Site data {name!r} has not been seeded.")
            data[name] = record["payload"]
        return jsonify(listings={"schemaVersion": 1, "listings": records}, siteData=data)

    @app.post("/api/publish")
    @protected
    def publish():
        token, repository = config.get("GITHUB_DISPATCH_TOKEN"), config.get("GITHUB_REPOSITORY")
        if not token or not repository or "REPLACE_WITH_" in token + repository:
            abort(501, "Publishing is not configured on the server.")
        if not REPOSITORY_PATTERN.fullmatch(repository):
            abort(501, "GITHUB_REPOSITORY must look like owner/repository.")
        workflow = config.get("GITHUB_WORKFLOW_FILE") or "pages.yml"
        url = f"https://api.github.com/repos/{repository}/actions/workflows/{workflow}/dispatches"
        dispatch = urllib.request.Request(
            url,
            data=json.dumps({"ref": config.get("GITHUB_WORKFLOW_REF") or "main"}).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "prop-showcase-manager",
            },
        )
        try:
            with urllib.request.urlopen(dispatch, timeout=15):
                pass
        except (urllib.error.URLError, TimeoutError) as exc:
            app.logger.error("Publish trigger failed: %s", type(exc).__name__)
            abort(502, "Could not start the publishing workflow.")
        return jsonify(ok=True), 202

    return app
