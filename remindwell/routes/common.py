"""MODULE 7a - Checks shared by all routes: who is signed in, and does this record belong to them?"""
import hmac
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from ..config import settings
from ..db import Session, now
from ..models import LoginSession, User
from ..security import csrf, token_hash

attempts_by_ip = defaultdict(deque)


def database():
    with Session() as db:
        yield db


def check_origin(request):
    """Refuse changes requested from another website."""
    origin = request.headers.get("origin")
    expected = settings.public_url if settings.production else str(request.base_url).rstrip("/")
    if origin and origin.rstrip("/") != expected:
        raise HTTPException(403, "Unexpected request origin")


def rate_auth(request):
    """At most 15 sign-in or sign-up tries per visitor in 15 minutes."""
    ip = request.client.host if request.client else "unknown"
    if settings.serverless:  # the host sets this header itself, so visitors cannot fake it
        ip = request.headers.get("x-forwarded-for", ip).split(",")[0].strip()
    stamp = time.monotonic()
    queue = attempts_by_ip[ip]
    while queue and queue[0] < stamp - 900:
        queue.popleft()
    if len(queue) >= 15:
        raise HTTPException(429, "Too many attempts. Try again later.")
    queue.append(stamp)


def current_user(request: Request, db=Depends(database)):
    token = request.cookies.get("rw_session", "")
    session = db.scalar(select(LoginSession).where(
        LoginSession.token_hash == token_hash(token), LoginSession.expires_at > now())) if token else None
    if not session:
        raise HTTPException(401, "Please sign in")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_origin(request)
        if not hmac.compare_digest(request.headers.get("x-csrf-token", "").encode(), csrf(token).encode()):
            raise HTTPException(403, "Session verification failed. Refresh and try again.")
    return db.get(User, session.user_id)


def owned(db, model, ident, business_id):
    """Load a record only if it belongs to this business. This keeps businesses apart."""
    record = db.scalar(select(model).where(model.id == ident, model.business_id == business_id))
    if not record:
        raise HTTPException(404, "Record not found")
    return record


def iso(value):
    return value.isoformat() + "Z" if value else None
