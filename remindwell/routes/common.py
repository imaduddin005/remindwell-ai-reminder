"""Checks shared by all routes: who is signed in, and does this record belong to them?"""
import hmac
from datetime import timedelta

from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete, func, select

from ..config import settings
from ..db import Session, now
from ..models import AuthTry, LoginSession, User
from ..security import csrf, sign, token_hash


def database():
    with Session() as db:
        yield db


def check_origin(request):
    """Refuse changes requested from another website."""
    origin = request.headers.get("origin")
    expected = settings.public_url if settings.production else str(request.base_url).rstrip("/")
    if origin and origin.rstrip("/") != expected:
        raise HTTPException(403, "Unexpected request origin")


def rate_auth(request, db):
    """At most 15 sign-in or sign-up tries per visitor in 15 minutes."""
    ip = request.client.host if request.client else "unknown"
    if settings.serverless:  # the host sets this header itself, so visitors cannot fake it
        ip = request.headers.get("x-forwarded-for", ip).split(",")[0].strip()
    visitor = sign("visitor:" + ip)  # the address itself is not stored
    db.execute(delete(AuthTry).where(AuthTry.created_at < now() - timedelta(minutes=15)))
    tries = db.scalar(select(func.count(AuthTry.id)).where(AuthTry.visitor == visitor)) or 0
    if tries < 15:
        db.add(AuthTry(visitor=visitor))
    db.commit()
    if tries >= 15:
        raise HTTPException(429, "Too many attempts. Try again later.")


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
