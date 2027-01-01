"""Sign up, sign in, settings and the activity log."""
import hmac
import secrets
from datetime import timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .. import ai
from ..config import settings
from ..db import now
from ..models import Audit, Business, Job, LoginSession, User, audit
from ..security import csrf, password_hash, token_hash, verify_password
from .common import check_origin, current_user, database, iso, rate_auth

router = APIRouter(prefix="/api")


def valid_zone(value):
    try:
        ZoneInfo(value)
    except (KeyError, ValueError, OSError):
        raise ValueError("Use a time zone name such as Asia/Karachi")
    return value


def code_matches(code):
    return bool(settings.signup_code) and hmac.compare_digest(code.strip().encode(), settings.signup_code.encode())


class Registration(BaseModel):
    business: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    timezone: str = "UTC"
    code: str = Field(default="", max_length=200)
    _zone = field_validator("timezone")(valid_zone)


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class Preferences(BaseModel):
    timezone: str
    send_from_hour: int = Field(ge=0, le=23)
    send_to_hour: int = Field(ge=1, le=24)
    code: str = Field(default="", max_length=200)
    _zone = field_validator("timezone")(valid_zone)

    @model_validator(mode="after")
    def hours_in_order(self):
        if self.send_from_hour >= self.send_to_hour:
            raise ValueError("The first sending hour must be before the last")
        return self


def start_session(db, user, response):
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(user_id=user.id, token_hash=token_hash(token), expires_at=now() + timedelta(days=7)))
    db.commit()
    response.set_cookie("rw_session", token, httponly=True, secure=settings.production, samesite="lax", max_age=604800, path="/")
    return {"csrf": csrf(token)}


@router.post("/register")
def register(data: Registration, request: Request, response: Response, db=Depends(database)):
    check_origin(request)
    rate_auth(request, db)
    # Anyone may try the app. The invitation code decides whether real email can leave.
    if settings.signup_code and data.code.strip() and not code_matches(data.code):
        raise HTTPException(403, "Invalid invitation code. Leave it empty to use practice mode.")
    live = code_matches(data.code) or (not settings.signup_code and not settings.production)
    business = Business(name=data.business.strip(), timezone=data.timezone, live=live)
    db.add(business)
    db.flush()
    user = User(business_id=business.id, email=str(data.email).lower(), password_hash=password_hash(data.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists")
    audit(db, business.id, user.id, "register")
    return start_session(db, user, response)


@router.post("/login")
def login(data: Login, request: Request, response: Response, db=Depends(database)):
    check_origin(request)
    rate_auth(request, db)
    user = db.scalar(select(User).where(User.email == str(data.email).lower()))
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password")
    audit(db, user.business_id, user.id, "login")
    return start_session(db, user, response)


@router.post("/logout")
def logout(request: Request, response: Response, user=Depends(current_user), db=Depends(database)):
    session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_hash(request.cookies["rw_session"])))
    if session:
        db.delete(session)
    db.commit()
    response.delete_cookie("rw_session", path="/")
    return {"ok": True}


@router.get("/me")
def me(request: Request, user=Depends(current_user), db=Depends(database)):
    business = db.get(Business, user.business_id)
    return {"email": user.email, "business": business.name, "timezone": business.timezone, "paused": business.paused,
            "daily_limit": business.daily_limit, "send_from_hour": business.send_from_hour,
            "send_to_hour": business.send_to_hour, "unlocked": business.live,
            "live": business.live and settings.send_mode == "live",
            "ai": ai.label() if ai.enabled() else "", "csrf": csrf(request.cookies["rw_session"])}


@router.post("/settings")
def save_settings(data: Preferences, request: Request, user=Depends(current_user), db=Depends(database)):
    business = db.get(Business, user.business_id)
    if data.code.strip():
        rate_auth(request, db)
        if not code_matches(data.code):
            raise HTTPException(403, "Invalid invitation code")
        business.live = True
    business.timezone = data.timezone
    business.send_from_hour, business.send_to_hour = data.send_from_hour, data.send_to_hour
    # Waiting emails are checked again against the new hours.
    db.execute(update(Job).where(Job.business_id == business.id, Job.state.in_(["ready", "retry"]), Job.repeat_until.is_(None)).values(next_at=now(), reason=""))
    audit(db, business.id, user.id, "change_settings")
    db.commit()
    return {"ok": True}


@router.post("/business/{action}")
def pause_business(action: str, user=Depends(current_user), db=Depends(database)):
    if action not in {"pause", "resume"}:
        raise HTTPException(404, "Unknown action")
    business = db.get(Business, user.business_id)
    business.paused = action == "pause"
    audit(db, business.id, user.id, action + "_all_sending")
    db.commit()
    return {"paused": business.paused}


@router.get("/audit")
def audit_log(user=Depends(current_user), db=Depends(database)):
    return [{"action": x.action, "target": x.target, "created_at": iso(x.created_at)} for x in
            db.scalars(select(Audit).where(Audit.business_id == user.business_id).order_by(Audit.created_at.desc()).limit(200))]
