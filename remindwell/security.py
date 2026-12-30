"""MODULE 2c - Passwords, signed links and signature checks."""
import base64
import hashlib
import hmac
import secrets
import time

from .config import settings


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return base64.b64encode(salt + digest).decode()


def verify_password(password, stored):
    try:
        raw = base64.b64decode(stored, validate=True)
        digest = hashlib.scrypt(password.encode(), salt=raw[:16], n=16384, r=8, p=1)
        return hmac.compare_digest(raw[16:], digest)
    except (ValueError, TypeError):
        return False


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def sign(value):
    return hmac.new(settings.signing_key.encode(), value.encode(), hashlib.sha256).hexdigest()


def csrf(token):
    return sign("csrf:" + token)


def unsubscribe_token(job_id):
    return job_id + "." + sign("unsubscribe:" + job_id)


def verify_unsubscribe(token):
    try:
        job_id, signature = token.split(".", 1)
        return job_id if hmac.compare_digest(signature, sign("unsubscribe:" + job_id)) else None
    except ValueError:
        return None


def verify_webhook(body, headers, secret, timestamp=None):
    try:
        msg_id = headers["svix-id"]
        stamp = headers["svix-timestamp"]
        if abs((timestamp or time.time()) - int(stamp)) > 300:
            return False
        key = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
        digest = hmac.new(key, msg_id.encode() + b"." + stamp.encode() + b"." + body, hashlib.sha256).digest()
        expected = base64.b64encode(digest).decode()
        return any(hmac.compare_digest(part[3:], expected) for part in headers["svix-signature"].split() if part.startswith("v1,"))
    except (KeyError, ValueError, TypeError):
        return False
