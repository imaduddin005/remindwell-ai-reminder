import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .config import ROOT, settings
from .db import Session, init_db, now
from .importer import MAX_BYTES, parse_file
from .models import Audit, Block, Business, Campaign, Customer, Job, LoginSession, MailEvent, Upload, User, audit
from .security import csrf, password_hash, token_hash, verify_password, verify_unsubscribe, verify_webhook
from .work import add_block, apply_events, create_campaign, refresh_campaign

settings.validate()


@asynccontextmanager
async def lifespan(_app):
    init_db()
    stop = threading.Event()
    thread = None
    if settings.embedded_worker:
        from .worker import run
        thread = threading.Thread(target=run, args=(stop,), daemon=True)
        thread.start()
    yield
    stop.set()
    if thread:
        thread.join(timeout=2)


app = FastAPI(title="Remindwell", lifespan=lifespan, docs_url=None if settings.production else "/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
attempts_by_ip = defaultdict(deque)


@app.middleware("http")
async def headers(request, call_next):
    length = request.headers.get("content-length")
    if length and (not length.isdigit() or int(length) > MAX_BYTES + 100_000):
        return Response("Request too large", status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if request.url.path.startswith("/api/") or request.url.path.startswith("/unsubscribe/"):
        response.headers["Cache-Control"] = "no-store"
    if settings.production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


def database():
    with Session() as db:
        yield db


def check_origin(request):
    origin = request.headers.get("origin")
    expected = settings.public_url if settings.production else str(request.base_url).rstrip("/")
    if origin and origin.rstrip("/") != expected:
        raise HTTPException(403, "Unexpected request origin")


def rate_auth(request):
    ip = request.client.host if request.client else "unknown"
    stamp = time.monotonic()
    queue = attempts_by_ip[ip]
    while queue and queue[0] < stamp - 900:
        queue.popleft()
    if len(queue) >= 15:
        raise HTTPException(429, "Too many sign-in attempts. Try again later.")
    queue.append(stamp)


def current_user(request: Request, db=Depends(database)):
    token = request.cookies.get("rw_session", "")
    session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_hash(token), LoginSession.expires_at > now())) if token else None
    if not session:
        raise HTTPException(401, "Please sign in")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_origin(request)
        if not hmac.compare_digest(request.headers.get("x-csrf-token", ""), csrf(token)):
            raise HTTPException(403, "Session verification failed. Refresh and try again.")
    user = db.get(User, session.user_id)
    return user


def session_response(db, user, response):
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(user_id=user.id, token_hash=token_hash(token), expires_at=now() + timedelta(days=7)))
    db.commit()
    response.set_cookie("rw_session", token, httponly=True, secure=settings.production, samesite="lax", max_age=604800, path="/")
    return {"csrf": csrf(token)}


class Registration(BaseModel):
    business: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    timezone: str = "UTC"
    code: str = Field(default="", max_length=200)

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Use an IANA timezone, such as Asia/Karachi")
        return value


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/health")
def health(db=Depends(database)):
    db.execute(select(1))
    return {"status": "ok"}


@app.post("/internal/tick")
def scheduled_tick(request: Request):
    if not settings.serverless:
        raise HTTPException(404, "Not found")
    supplied = request.headers.get("authorization", "")
    if not hmac.compare_digest(supplied, "Bearer " + settings.cron_secret):
        raise HTTPException(401, "Unauthorized")
    from .scheduled import run_tick
    return run_tick()


@app.post("/api/register")
def register(data: Registration, request: Request, response: Response, db=Depends(database)):
    check_origin(request)
    rate_auth(request)
    if settings.signup_code and not hmac.compare_digest(data.code, settings.signup_code):
        raise HTTPException(403, "Invalid invitation code")
    business = Business(name=data.business.strip(), timezone=data.timezone)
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
    return session_response(db, user, response)


@app.post("/api/login")
def login(data: Login, request: Request, response: Response, db=Depends(database)):
    check_origin(request)
    rate_auth(request)
    user = db.scalar(select(User).where(User.email == str(data.email).lower()))
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password")
    audit(db, user.business_id, user.id, "login")
    return session_response(db, user, response)


@app.post("/api/logout")
def logout(request: Request, response: Response, user=Depends(current_user), db=Depends(database)):
    session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_hash(request.cookies["rw_session"])))
    if session:
        db.delete(session)
    db.commit()
    response.delete_cookie("rw_session", path="/")
    return {"ok": True}


@app.get("/api/me")
def me(request: Request, user=Depends(current_user), db=Depends(database)):
    business = db.get(Business, user.business_id)
    return {"email": user.email, "business": business.name, "timezone": business.timezone, "paused": business.paused,
            "daily_limit": business.daily_limit, "send_mode": settings.send_mode,
            "ai_enabled": bool(settings.openai_key), "serverless": settings.serverless,
            "csrf": csrf(request.cookies["rw_session"])}


def owned(db, model, ident, business_id):
    obj = db.scalar(select(model).where(model.id == ident, model.business_id == business_id))
    if not obj:
        raise HTTPException(404, "Record not found")
    return obj


def iso(value):
    return value.isoformat() + "Z" if value else None


def upload_info(item):
    return {"id": item.id, "filename": item.filename, "total": item.total, "valid": item.valid, "created_at": iso(item.created_at)}


@app.get("/api/summary")
def summary(user=Depends(current_user), db=Depends(database)):
    counts = dict(db.execute(select(Job.state, func.count(Job.id)).where(Job.business_id == user.business_id).group_by(Job.state)).all())
    campaigns = db.scalar(select(func.count(Campaign.id)).where(Campaign.business_id == user.business_id)) or 0
    uploads = db.scalar(select(func.count(Upload.id)).where(Upload.business_id == user.business_id)) or 0
    return {"campaigns": campaigns, "uploads": uploads, "counts": counts}


@app.get("/api/uploads")
def uploads(offset: int = 0, limit: int = 50, user=Depends(current_user), db=Depends(database)):
    return [upload_info(x) for x in db.scalars(select(Upload).where(Upload.business_id == user.business_id)
            .order_by(Upload.created_at.desc(), Upload.id).offset(max(0, offset)).limit(min(max(1, limit), 100)))]


@app.get("/api/uploads/{ident}")
def upload_detail(ident: str, user=Depends(current_user), db=Depends(database)):
    return upload_info(owned(db, Upload, ident, user.business_id))


@app.post("/api/uploads")
async def upload(file: UploadFile = File(...), user=Depends(current_user), db=Depends(database)):
    content = await file.read(MAX_BYTES + 1)
    filename = (file.filename or "").replace("\\", "/").split("/")[-1][:180]
    try:
        rows = parse_file(filename, content)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    entry = Upload(business_id=user.business_id, filename=filename, total=len(rows), valid=sum(not x["error"] for x in rows))
    db.add(entry)
    db.flush()
    db.add_all(Customer(upload_id=entry.id, **row) for row in rows)
    audit(db, user.business_id, user.id, "upload", entry.id)
    db.commit()
    return upload_info(entry)


@app.get("/api/uploads/{ident}/rows")
def upload_rows(ident: str, offset: int = 0, limit: int = 100, user=Depends(current_user), db=Depends(database)):
    owned(db, Upload, ident, user.business_id)
    items = db.scalars(select(Customer).where(Customer.upload_id == ident).order_by(Customer.row_number)
                       .offset(max(0, offset)).limit(min(max(1, limit), 200)))
    return [{k: getattr(x, k) for k in ("row_number", "email", "name", "reference", "due_date", "language", "error")} for x in items]


class CampaignInput(BaseModel):
    upload_id: str
    request_key: str = Field(min_length=8, max_length=80)
    name: str = Field(min_length=2, max_length=120)
    kind: str = Field(pattern="^(invoice|appointment|general)$")
    instruction: str = Field(min_length=3, max_length=1000)
    send_at: datetime
    permission: bool

    @field_validator("send_at")
    @classmethod
    def utc_time(cls, value):
        if value.tzinfo is None:
            raise ValueError("Include a timezone offset")
        return value.astimezone(timezone.utc).replace(tzinfo=None)


def campaign_info(db, campaign):
    counts = dict(db.execute(select(Job.state, func.count(Job.id)).where(Job.campaign_id == campaign.id).group_by(Job.state)).all())
    return {"id": campaign.id, "name": campaign.name, "kind": campaign.kind, "status": campaign.status,
            "send_at": iso(campaign.send_at), "expires_at": iso(campaign.expires_at), "counts": counts,
            "total": sum(counts.values()), "created_at": iso(campaign.created_at)}


@app.get("/api/campaigns")
def campaigns(offset: int = 0, limit: int = 50, user=Depends(current_user), db=Depends(database)):
    entries = db.scalars(select(Campaign).where(Campaign.business_id == user.business_id)
                         .order_by(Campaign.created_at.desc(), Campaign.id).offset(max(0, offset)).limit(min(max(1, limit), 100)))
    return [campaign_info(db, x) for x in entries]


@app.post("/api/campaigns")
def new_campaign(data: CampaignInput, user=Depends(current_user), db=Depends(database)):
    previous = db.scalar(select(Campaign).where(Campaign.business_id == user.business_id, Campaign.request_key == data.request_key))
    if previous:
        return campaign_info(db, previous)
    if not data.permission:
        raise HTTPException(422, "Confirm you have permission to contact these customers")
    if data.send_at < now() - timedelta(minutes=5) or data.send_at > now() + timedelta(days=365):
        raise HTTPException(422, "Choose a send time within the next year")
    entry = owned(db, Upload, data.upload_id, user.business_id)
    if not entry.valid:
        raise HTTPException(422, "This upload has no valid rows")
    try:
        result = create_campaign(db, db.get(Business, user.business_id), entry, data)
        audit(db, user.business_id, user.id, "create_campaign", result.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = db.scalar(select(Campaign).where(Campaign.business_id == user.business_id, Campaign.request_key == data.request_key))
        if previous:
            return campaign_info(db, previous)
        raise HTTPException(409, "A concurrent request conflicted. Please retry.")
    return campaign_info(db, result)


@app.get("/api/campaigns/{ident}")
def campaign_detail(ident: str, user=Depends(current_user), db=Depends(database)):
    return campaign_info(db, owned(db, Campaign, ident, user.business_id))


@app.get("/api/campaigns/{ident}/jobs")
def jobs(ident: str, offset: int = 0, limit: int = 100, user=Depends(current_user), db=Depends(database)):
    owned(db, Campaign, ident, user.business_id)
    rows = db.execute(select(Job, Customer).join(Customer, Job.customer_id == Customer.id).where(Job.campaign_id == ident)
                      .order_by(Customer.row_number).offset(max(0, offset)).limit(min(max(limit, 1), 200)))
    return [{"id": j.id, "name": c.name, "email": c.email, "language": c.language, "state": j.state,
             "subject": j.subject, "body": j.body, "writer": j.writer, "reason": j.reason,
             "attempts": j.attempt_count} for j, c in rows]


class EditDraft(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class BlockInput(BaseModel):
    email: EmailStr


@app.get("/api/blocks")
def blocks(user=Depends(current_user), db=Depends(database)):
    return [{"email": x.email, "reason": x.reason, "created_at": iso(x.created_at)} for x in
            db.scalars(select(Block).where(Block.business_id == user.business_id).order_by(Block.created_at.desc()).limit(200))]


@app.post("/api/blocks")
def block_address(data: BlockInput, user=Depends(current_user), db=Depends(database)):
    add_block(db, user.business_id, str(data.email).lower(), "manual")
    audit(db, user.business_id, user.id, "block_address")
    db.commit()
    return {"ok": True}


@app.patch("/api/jobs/{ident}")
def edit_job(ident: str, data: EditDraft, user=Depends(current_user), db=Depends(database)):
    job = owned(db, Job, ident, user.business_id)
    campaign = db.get(Campaign, job.campaign_id)
    if campaign.status != "waiting_approval" or job.state != "ready" or "\n" in data.subject or "\r" in data.subject:
        raise HTTPException(409, "Only unscheduled, ready drafts can be edited")
    job.subject, job.body, job.writer = data.subject, data.body, "edited"
    audit(db, user.business_id, user.id, "edit_draft", job.id)
    db.commit()
    return {"ok": True}


@app.post("/api/campaigns/{ident}/{action}")
def campaign_action(ident: str, action: str, user=Depends(current_user), db=Depends(database)):
    campaign = owned(db, Campaign, ident, user.business_id)
    if action == "prepare" and campaign.status == "writing":
        from .work import write_one
        deadline = time.monotonic() + 20
        for _ in range(50):
            if time.monotonic() >= deadline or not write_one(user.business_id, ident):
                break
        db.expire_all()
        return campaign_info(db, campaign)
    allowed = {"approve": ({"waiting_approval"}, "scheduled"), "pause": ({"scheduled"}, "paused"),
               "resume": ({"paused"}, "scheduled"), "cancel": ({"writing", "waiting_approval", "scheduled", "paused"}, "cancelled")}
    if action not in allowed or campaign.status not in allowed[action][0]:
        raise HTTPException(409, "Action is not available in the current state")
    campaign.status = allowed[action][1]
    if action == "cancel":
        for job in db.scalars(select(Job).where(Job.campaign_id == ident, Job.state.in_(["pending", "generating", "ready", "retry"]))):
            job.state, job.reason, job.lease_until = "skipped", "Campaign cancelled", None
    audit(db, user.business_id, user.id, action, ident)
    refresh_campaign(db, ident)
    db.commit()
    return campaign_info(db, campaign)




@app.post("/api/jobs/{ident}/{action}")
def job_action(ident: str, action: str, user=Depends(current_user), db=Depends(database)):
    job = owned(db, Job, ident, user.business_id)
    if action == "paid" and job.state in {"pending", "generating", "ready", "retry"}:
        job.state, job.reason, job.lease_until = "skipped", "Marked paid or resolved", None
    elif action == "close" and job.state == "unknown":
        job.state, job.reason = "closed", "Uncertain send closed by user without resending"
    else:
        raise HTTPException(409, "Action is not available for this email")
    audit(db, user.business_id, user.id, action, job.id)
    refresh_campaign(db, job.campaign_id)
    db.commit()
    return {"ok": True}


@app.post("/api/business/{action}")
def business_action(action: str, user=Depends(current_user), db=Depends(database)):
    if action not in {"pause", "resume"}:
        raise HTTPException(404, "Unknown action")
    business = db.get(Business, user.business_id)
    business.paused = action == "pause"
    audit(db, business.id, user.id, "business_" + action)
    db.commit()
    return {"paused": business.paused}


@app.get("/api/audit")
def audit_log(user=Depends(current_user), db=Depends(database)):
    return [{"action": x.action, "target": x.target, "actor": x.actor_id, "created_at": iso(x.created_at)} for x in
            db.scalars(select(Audit).where(Audit.business_id == user.business_id).order_by(Audit.created_at.desc()).limit(200))]


@app.get("/api/campaigns/{ident}/export")
def export(ident: str, user=Depends(current_user), db=Depends(database)):
    owned(db, Campaign, ident, user.business_id)
    import csv
    import io
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["email", "name", "state", "reason", "attempts", "provider_id"])
    def safe(value):
        s = str(value or "")
        return "'" + s if s.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else s
    for j, c in db.execute(select(Job, Customer).join(Customer, Job.customer_id == Customer.id).where(Job.campaign_id == ident)):
        writer.writerow([safe(x) for x in (c.email, c.name, j.state, j.reason, j.attempt_count, j.provider_id)])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="remindwell-results.csv"'})


@app.post("/webhooks/resend")
async def resend_webhook(request: Request, db=Depends(database)):
    body = await request.body()
    if len(body) > 100_000 or not settings.webhook_secret or not verify_webhook(body, request.headers, settings.webhook_secret):
        raise HTTPException(400, "Invalid webhook")
    try:
        payload = json.loads(body)
        kind, provider_id = payload["type"], payload["data"]["email_id"]
        if not isinstance(kind, str) or not isinstance(provider_id, str) or len(kind) > 50 or len(provider_id) > 150:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Invalid event")
    event_id = request.headers["svix-id"]
    if db.scalar(select(MailEvent.id).where(MailEvent.event_id == event_id)):
        return {"ok": True}
    try:
        db.add(MailEvent(event_id=event_id, provider_id=provider_id, kind=kind))
        db.flush()
        job = db.scalar(select(Job).where(Job.provider_id == provider_id).with_for_update())
        if job:
            apply_events(db, job)
        db.commit()
    except IntegrityError:
        db.rollback()
    return {"ok": True}


@app.get("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_page(token: str, db=Depends(database)):
    job_id = verify_unsubscribe(token)
    if not job_id or not db.get(Job, job_id):
        raise HTTPException(404, "Invalid link")
    return HTMLResponse('<!doctype html><html lang="en"><meta charset="utf-8"><title>Unsubscribe</title><link rel="stylesheet" href="/static/app.css"><main class="public-card"><h1>Stop reminders</h1><p>Confirm to stop future reminders from this business.</p><form method="post"><button>Confirm unsubscribe</button></form></main></html>')


@app.post("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_confirm(token: str, db=Depends(database)):
    job_id = verify_unsubscribe(token)
    job = db.get(Job, job_id) if job_id else None
    if not job:
        raise HTTPException(404, "Invalid link")
    customer = db.get(Customer, job.customer_id)
    add_block(db, job.business_id, customer.email, "unsubscribed")
    db.commit()
    return HTMLResponse('<!doctype html><html lang="en"><meta charset="utf-8"><title>Unsubscribed</title><link rel="stylesheet" href="/static/app.css"><main class="public-card"><h1>Unsubscribed</h1><p>Future reminders from this business are blocked.</p></main></html>')
