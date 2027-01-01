"""Creating campaigns, reviewing emails, approving, and reading the results."""
import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..db import now
from ..models import Attempt, Business, Campaign, Customer, Job, Upload, audit
from ..scheduled import run_turn
from ..work import create_campaign, days_needed, lock_job, move, refresh_campaign
from .common import current_user, database, iso, owned

router = APIRouter(prefix="/api")
UNSENT = {"pending", "generating", "ready", "retry"}


class CampaignInput(BaseModel):
    upload_id: str
    request_key: str = Field(min_length=8, max_length=80)
    name: str = Field(min_length=2, max_length=120)
    kind: str = Field(pattern="^(invoice|appointment|general)$")
    instruction: str = Field(min_length=3, max_length=1000)
    send_at: datetime
    permission: bool
    skip_recent: bool = True

    @field_validator("send_at")
    @classmethod
    def utc_time(cls, value):
        if value.tzinfo is None:
            raise ValueError("Include a time zone offset")
        return value.astimezone(timezone.utc).replace(tzinfo=None)


class EditDraft(BaseModel):
    subject: str = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]+$")
    body: str = Field(min_length=1, max_length=5000)


def count_states(db, *where):
    return dict(db.execute(select(Job.state, func.count(Job.id)).where(*where).group_by(Job.state)).all())


def campaign_info(db, campaign):
    counts = count_states(db, Job.campaign_id == campaign.id)
    return {"id": campaign.id, "name": campaign.name, "kind": campaign.kind, "status": campaign.status,
            "send_at": iso(campaign.send_at), "expires_at": iso(campaign.expires_at), "counts": counts,
            "due": campaign.send_at <= now(), "total": sum(counts.values()),
            "days": days_needed(db, db.get(Business, campaign.business_id), campaign)
            if campaign.status in {"waiting_approval", "scheduled"} else 0}


def by_request_key(db, user, key):
    return db.scalar(select(Campaign).where(Campaign.business_id == user.business_id, Campaign.request_key == key))


@router.post("/work")
def do_some_work(user=Depends(current_user), db=Depends(database)):
    """Online, the open campaign screen calls this so nobody waits for the 15-minute schedule."""
    if not settings.serverless:
        return {"worker": "running separately"}
    business_id = user.business_id
    db.close()  # do not hold this request's database transaction open during the whole turn
    return run_turn(business_id, seconds=12)


@router.get("/summary")
def summary(user=Depends(current_user), db=Depends(database)):
    def total(model):
        return db.scalar(select(func.count(model.id)).where(model.business_id == user.business_id)) or 0
    return {"campaigns": total(Campaign), "uploads": total(Upload), "counts": count_states(db, Job.business_id == user.business_id)}


@router.get("/campaigns")
def campaigns(offset: int = 0, limit: int = 50, user=Depends(current_user), db=Depends(database)):
    return [campaign_info(db, x) for x in db.scalars(
        select(Campaign).where(Campaign.business_id == user.business_id).order_by(Campaign.created_at.desc(), Campaign.id)
        .offset(max(0, offset)).limit(min(max(1, limit), 100)))]


@router.post("/campaigns")
def new_campaign(data: CampaignInput, user=Depends(current_user), db=Depends(database)):
    # A double click sends the same request_key twice; the second gets the first campaign back.
    previous = by_request_key(db, user, data.request_key)
    if previous:
        return campaign_info(db, previous)
    if not data.permission:
        raise HTTPException(422, "Confirm you have permission to contact these customers")
    if data.send_at < now() - timedelta(minutes=15) or data.send_at > now() + timedelta(days=365):
        raise HTTPException(422, "Choose a send time from now up to one year ahead")
    entry = owned(db, Upload, data.upload_id, user.business_id)
    if not entry.valid:
        raise HTTPException(422, "This list has no valid customers")
    try:
        result = create_campaign(db, db.get(Business, user.business_id), entry, data)
        audit(db, user.business_id, user.id, "create_campaign", result.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        result = by_request_key(db, user, data.request_key)
        if not result:
            raise HTTPException(409, "Another request got in the way. Please try again.")
    return campaign_info(db, result)


@router.get("/campaigns/{ident}")
def campaign_detail(ident: str, user=Depends(current_user), db=Depends(database)):
    return campaign_info(db, owned(db, Campaign, ident, user.business_id))


@router.get("/campaigns/{ident}/jobs")
def jobs(ident: str, state: str = "", offset: int = 0, limit: int = 50, user=Depends(current_user), db=Depends(database)):
    owned(db, Campaign, ident, user.business_id)
    query = select(Job, Customer).join(Customer, Job.customer_id == Customer.id).where(Job.campaign_id == ident)
    if state:
        query = query.where(Job.state == state)
    rows = db.execute(query.order_by(Customer.row_number, Job.id).offset(max(0, offset)).limit(min(max(limit, 1), 200))).all()
    history = {}
    for item in db.scalars(select(Attempt).where(Attempt.job_id.in_([j.id for j, _ in rows])).order_by(Attempt.number)):
        history.setdefault(item.job_id, []).append({"number": item.number, "outcome": item.outcome, "at": iso(item.created_at)})
    return [{"id": j.id, "name": c.name, "email": c.email, "language": c.language, "state": j.state,
             "subject": j.subject, "body": j.body, "writer": j.writer, "reason": j.reason,
             "next_at": iso(j.next_at), "history": history.get(j.id, [])} for j, c in rows]


@router.get("/campaigns/{ident}/export")
def export(ident: str, user=Depends(current_user), db=Depends(database)):
    owned(db, Campaign, ident, user.business_id)

    def safe(value):
        # A leading = + - @ would run as a formula in Excel, so put a quote in front.
        text = str(value or "")
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else text
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["email", "name", "language", "state", "reason", "attempts", "written_by", "subject"])
    for j, c in db.execute(select(Job, Customer).join(Customer, Job.customer_id == Customer.id)
                           .where(Job.campaign_id == ident).order_by(Customer.row_number)):
        writer.writerow([safe(x) for x in (c.email, c.name, c.language, j.state, j.reason, j.attempt_count, j.writer, j.subject)])
    # The BOM at the start makes Excel show Urdu correctly.
    return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="reminder-results.csv"'})


@router.post("/campaigns/{ident}/{action}")
def campaign_action(ident: str, action: str, user=Depends(current_user), db=Depends(database)):
    owned(db, Campaign, ident, user.business_id)
    campaign = db.scalar(select(Campaign).where(Campaign.id == ident).with_for_update().execution_options(populate_existing=True))
    allowed = {"approve": ({"waiting_approval"}, "scheduled"), "pause": ({"scheduled"}, "paused"),
               "resume": ({"paused"}, "scheduled"),
               "cancel": ({"writing", "waiting_approval", "scheduled", "paused"}, "cancelled")}
    if action not in allowed or campaign.status not in allowed[action][0]:
        raise HTTPException(409, "Action is not available in the current state")
    campaign.status = allowed[action][1]
    if action == "cancel":
        # Never tried, so the same reminder may be created again.
        db.execute(update(Job).where(Job.campaign_id == ident, Job.state.in_(UNSENT), Job.attempt_count == 0)
                   .values(reminder_key=None))
        db.execute(update(Job).where(Job.campaign_id == ident, Job.state == "retry", Job.repeat_until.is_not(None))
                   .values(state="unknown", repeat_until=None, reason="Campaign cancelled, but an earlier try may have left"))
        db.execute(update(Job).where(Job.campaign_id == ident, Job.state.in_(UNSENT))
                   .values(state="skipped", reason="Campaign cancelled", lease_until=None))
    if action == "approve":
        # The daily limit can spread a large list over many days, so it must not expire before its turn.
        days = days_needed(db, db.get(Business, user.business_id), campaign)
        campaign.expires_at = max(campaign.send_at, now()) + timedelta(days=days + 1)
    audit(db, user.business_id, user.id, action + "_campaign", ident)
    refresh_campaign(db, ident)
    db.commit()
    return campaign_info(db, campaign)


@router.patch("/jobs/{ident}")
def edit_job(ident: str, data: EditDraft, user=Depends(current_user), db=Depends(database)):
    job = owned(db, Job, ident, user.business_id)
    if db.get(Campaign, job.campaign_id).status != "waiting_approval" or job.state != "ready":
        raise HTTPException(409, "Only emails waiting for approval can be edited")
    edited = job.writer if job.writer.endswith("+ edited") else job.writer + " + edited"
    if not move(db, job, subject=data.subject, body=data.body, writer=edited):
        raise HTTPException(409, "This email has just changed. Please look again.")
    audit(db, user.business_id, user.id, "edit_draft", job.id)
    db.commit()
    return {"ok": True}


@router.post("/jobs/{ident}/{action}")
def job_action(ident: str, action: str, user=Depends(current_user), db=Depends(database)):
    owned(db, Job, ident, user.business_id)
    campaign, job = lock_job(db, ident)
    log_as = {"paid": "mark_paid", "close": "close_unknown", "resend": "send_again", "rewrite": "rewrite_draft"}
    if action == "paid" and job.state in UNSENT:
        maybe = job.repeat_until is not None
        done = move(db, job, state="closed" if maybe else "skipped", repeat_until=None, lease_until=None,
                    reason="Marked paid or resolved" + (", but an earlier try may have left" if maybe else ""))
    elif action == "close" and job.state == "unknown":
        done = move(db, job, state="closed", reason="Closed by a person without sending again")
    elif action == "resend" and job.state in {"unknown", "failed"} and campaign.status in {"scheduled", "paused", "done"}:
        done = move(db, job, state="retry", reason="Sending again, chosen by a person", next_at=now(), repeat_until=None)
        if done:  # a person made this choice, so give the campaign time to finish it
            campaign.expires_at = max(campaign.expires_at, now() + timedelta(hours=24))
            if campaign.status == "done":
                campaign.status = "scheduled"
    elif action == "rewrite" and job.state == "ready" and campaign.status == "waiting_approval":
        done = move(db, job, state="pending", subject="", body="", next_at=now())
        if done:
            campaign.status = "writing"
    else:
        raise HTTPException(409, "Action is not available for this email")
    if not done:
        raise HTTPException(409, "This email has just changed. Please look again.")
    audit(db, user.business_id, user.id, log_as[action], job.id)
    refresh_campaign(db, campaign.id)
    db.commit()
    return {"ok": True}
