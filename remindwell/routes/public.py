"""Addresses used by others: the mail provider, the host's schedule, and customers unsubscribing."""
import hmac
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..db import Session
from ..models import Customer, Job, MailEvent
from ..scheduled import run_turn
from ..security import verify_unsubscribe, verify_webhook
from ..work import add_block, apply_events, lock_job, refresh_campaign
from .common import database

router = APIRouter()


@router.get("/health")
def health(db=Depends(database)):
    db.execute(select(1))
    return {"status": "ok"}


@router.post("/internal/tick")
def scheduled_turn(request: Request):
    """Called by the host's schedule. The secret stops anyone else from starting it."""
    if not settings.serverless:
        raise HTTPException(404, "Not found")
    if not hmac.compare_digest(request.headers.get("authorization", "").encode(), ("Bearer " + settings.cron_secret).encode()):
        raise HTTPException(401, "Unauthorized")
    return run_turn()


def save_event(event_id, provider_id, kind, job_id=None):
    with Session() as db:
        if db.scalar(select(MailEvent.id).where(MailEvent.event_id == event_id)):
            return  # the same event may arrive twice
        try:
            db.add(MailEvent(event_id=event_id, provider_id=provider_id, kind=kind))
            db.flush()
            found = db.scalar(select(Job.id).where(Job.provider_id == provider_id))
            if not found and job_id:
                # No clear answer came back when sending, but the event carries our own job number.
                found = db.scalar(select(Job.id).where(Job.id == job_id, Job.provider_id.is_(None)))
            if found:
                campaign, job = lock_job(db, found)
                job.provider_id = job.provider_id or provider_id
                db.flush()
                apply_events(db, job)
                refresh_campaign(db, campaign.id)
            db.commit()
        except IntegrityError:
            db.rollback()


@router.post("/webhooks/resend")
async def resend_webhook(request: Request):
    body = await request.body()
    if len(body) > 100_000 or not settings.webhook_secret or not verify_webhook(body, request.headers, settings.webhook_secret):
        raise HTTPException(400, "Invalid webhook")
    try:
        payload = json.loads(body)
        kind, provider_id = payload["type"], payload["data"]["email_id"]
        if not isinstance(kind, str) or not isinstance(provider_id, str) or len(kind) > 50 or len(provider_id) > 150:
            raise ValueError
        tags = payload["data"].get("tags") or {}
        if isinstance(tags, list):
            tags = {tag.get("name"): tag.get("value") for tag in tags}
        job_id = str(tags.get("job_id") or "")[:32]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid event")
    await run_in_threadpool(save_event, request.headers["svix-id"], provider_id, kind, job_id)
    return {"ok": True}


def page(title, text, extra=""):
    return HTMLResponse('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                        f'<title>{title}</title><link rel="stylesheet" href="/static/app.css">'
                        f'<main class="public-card"><h1>{title}</h1><p>{text}</p>{extra}</main></html>')


def job_from_link(db, token):
    job_id = verify_unsubscribe(token)
    job = db.get(Job, job_id) if job_id else None
    if not job:
        raise HTTPException(404, "Invalid link")
    return job


@router.get("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_page(token: str, db=Depends(database)):
    # Opening the link changes nothing, because mail scanners open links automatically.
    job_from_link(db, token)
    return page("Stop reminders", "Confirm to stop future reminders from this business.",
                '<form method="post"><button class="btn">Confirm unsubscribe</button></form>')


@router.post("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_confirm(token: str, db=Depends(database)):
    job = job_from_link(db, token)
    add_block(db, job.business_id, db.get(Customer, job.customer_id).email, "unsubscribed")
    db.commit()
    return page("Unsubscribed", "You will not receive more reminders from this business.")
