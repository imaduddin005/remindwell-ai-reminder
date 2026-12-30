import hashlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.exc import IntegrityError

from .config import settings
from .db import Session, now
from .models import Attempt, Block, Business, Campaign, Customer, Job, MailEvent, Upload
from .security import unsubscribe_token
from .writer import generate, render

TERMINAL = {"simulated", "accepted", "delivered", "bounced", "complained", "failed", "unknown", "skipped", "closed"}


def reminder_key(customer, kind, send_at, zone):
    identity = ("ref:" + customer.reference.casefold()) if customer.reference else (
        "name:" + customer.name.casefold() + "|" + customer.due_date)
    day = send_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).date().isoformat()
    value = "|".join([customer.email.lower(), kind, identity, day])
    return hashlib.sha256(value.encode()).hexdigest()


def create_campaign(db, business, upload, data):
    campaign = Campaign(business_id=business.id, upload_id=upload.id, request_key=data.request_key,
                        name=data.name, kind=data.kind, instruction=data.instruction,
                        send_at=data.send_at, expires_at=data.send_at + timedelta(hours=48))
    db.add(campaign)
    db.flush()
    blocked = set(db.scalars(select(Block.email).where(Block.business_id == business.id)))
    customers = db.scalars(select(Customer).where(Customer.upload_id == upload.id, Customer.error == "").order_by(Customer.row_number))
    for customer in customers:
        key = reminder_key(customer, data.kind, data.send_at, business.timezone)
        job = Job(business_id=business.id, campaign_id=campaign.id, customer_id=customer.id,
                  reminder_key=key, state="pending")
        if customer.email in blocked:
            job.reminder_key, job.state, job.reason = None, "skipped", "Address is blocked"
            db.add(job)
            continue
        try:
            with db.begin_nested():
                db.add(job)
                db.flush()
        except IntegrityError:
            db.add(Job(business_id=business.id, campaign_id=campaign.id, customer_id=customer.id,
                       state="skipped", reason="Duplicate reminder for this date"))
    db.flush()
    refresh_campaign(db, campaign.id)
    return campaign


def refresh_campaign(db, campaign_id):
    campaign = db.get(Campaign, campaign_id)
    db.flush()
    states = set(db.scalars(select(Job.state).where(Job.campaign_id == campaign_id).distinct()))
    if campaign.status == "writing" and not states.intersection({"pending", "generating"}):
        campaign.status = "waiting_approval"
    if campaign.status == "scheduled" and states and states.issubset(TERMINAL):
        campaign.status = "done"


def recover():
    with Session.begin() as db:
        stamp = now()
        db.execute(update(Job).where(Job.state == "generating", Job.lease_until < stamp)
                   .values(state="pending", lease_until=None))
        stale = list(db.scalars(select(Job).where(Job.state == "sending", Job.lease_until < stamp)))
        for job in stale:
            job.state, job.reason, job.lease_until = "unknown", "Worker stopped during send; check provider before taking action", None
            attempt = db.scalar(select(Attempt).where(Attempt.job_id == job.id, Attempt.number == job.attempt_count))
            if attempt:
                attempt.outcome, attempt.finished_at = "unknown", stamp
            refresh_campaign(db, job.campaign_id)


def claim_write(business_id=None, campaign_id=None):
    with Session.begin() as db:
        query = select(Job).join(Campaign, Job.campaign_id == Campaign.id).where(Job.state == "pending", Campaign.status == "writing")
        if business_id:
            query = query.where(Job.business_id == business_id)
        if campaign_id:
            query = query.where(Job.campaign_id == campaign_id)
        job = db.scalar(query
                        .order_by(Job.created_at, Job.id).limit(1).with_for_update(skip_locked=True, of=Job))
        if not job:
            return None
        # Conditional update also protects SQLite, which has no row locks.
        result = db.execute(update(Job).where(Job.id == job.id, Job.state == "pending")
                            .values(state="generating", lease_until=now() + timedelta(minutes=5)))
        if result.rowcount != 1:
            return None
        campaign = db.get(Campaign, job.campaign_id)
        customer = db.get(Customer, job.customer_id)
        return job.id, campaign.kind, customer.language, campaign.instruction


def write_one(business_id=None, campaign_id=None):
    claim = claim_write(business_id, campaign_id)
    if not claim:
        return False
    job_id, kind, language, instruction = claim
    subject, body, writer = generate(kind, language, instruction, int(job_id[:4], 16))
    with Session.begin() as db:
        job = db.get(Job, job_id)
        if job.state == "generating":
            campaign = db.get(Campaign, job.campaign_id)
            customer = db.get(Customer, job.customer_id)
            job.subject, job.body = render(subject, body, customer)
            job.writer, job.state, job.lease_until = writer, "ready", None
            if campaign.status == "cancelled":
                job.state, job.reason = "skipped", "Campaign cancelled"
            refresh_campaign(db, campaign.id)
    return True


def allowed_time(stamp, zone):
    local = stamp.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))
    if 8 <= local.hour < 20:
        return stamp
    day = local.date() + timedelta(days=1 if local.hour >= 20 else 0)
    next_local = datetime.combine(day, datetime.min.time(), ZoneInfo(zone)).replace(hour=8)
    return next_local.astimezone(timezone.utc).replace(tzinfo=None)


def next_day(stamp, zone):
    local = stamp.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))
    next_local = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), ZoneInfo(zone)).replace(hour=8)
    return next_local.astimezone(timezone.utc).replace(tzinfo=None)


def claim_send(last_business=None):
    with Session.begin() as db:
        stamp = now()
        query = (select(Job).join(Campaign, Job.campaign_id == Campaign.id).join(Business, Job.business_id == Business.id)
                 .where(Job.state.in_(["ready", "retry"]), Job.next_at <= stamp, Campaign.status == "scheduled",
                        Campaign.send_at <= stamp, Business.paused == False)
                 .order_by(case((Job.business_id == last_business, 1), else_=0), Campaign.send_at, Job.id)
                 .limit(1).with_for_update(skip_locked=True, of=Job))
        job = db.scalar(query)
        if not job:
            return None
        business = db.scalar(select(Business).where(Business.id == job.business_id).with_for_update())
        campaign = db.get(Campaign, job.campaign_id)
        customer = db.get(Customer, job.customer_id)
        block = db.scalar(select(Block.id).where(Block.business_id == business.id, Block.email == customer.email))
        if campaign.expires_at <= stamp or block:
            job.state, job.reason = "skipped", "Expired" if campaign.expires_at <= stamp else "Address is blocked"
            refresh_campaign(db, campaign.id)
            return ("deferred", business.id)
        permitted = allowed_time(stamp, business.timezone)
        if permitted > stamp:
            job.next_at = permitted
            return ("deferred", business.id)
        local = stamp.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(business.timezone))
        start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
        count = db.scalar(select(func.count(Attempt.id)).join(Job, Attempt.job_id == Job.id)
                          .where(Job.business_id == business.id, Attempt.created_at >= start)) or 0
        if count >= business.daily_limit:
            job.next_at = next_day(stamp, business.timezone)
            return ("deferred", business.id)
        changed = db.execute(update(Job).where(Job.id == job.id, Job.state.in_(["ready", "retry"]))
                             .values(state="sending", lease_until=stamp + timedelta(minutes=5),
                                     attempt_count=Job.attempt_count + 1))
        if changed.rowcount != 1:
            return None
        db.refresh(job)
        db.add(Attempt(job_id=job.id, number=job.attempt_count))
        return ("send", business.id, job.id, customer.email, job.subject, job.body, job.attempt_count)


def provider_send(job_id, email, subject, body):
    if settings.send_mode == "simulation":
        return "simulated", "sim-" + job_id, "Simulation only; no email was sent"
    link = settings.public_url + "/unsubscribe/" + unsubscribe_token(job_id)
    try:
        response = httpx.post("https://api.resend.com/emails", timeout=10 if settings.serverless else 30,
            headers={"Authorization": "Bearer " + settings.resend_key, "Idempotency-Key": "remindwell/" + job_id},
            json={"from": settings.mail_from, "to": [email], "subject": subject,
                  "headers": {"List-Unsubscribe": "<" + link + ">", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"},
                  "text": body + "\n\nUnsubscribe / مزید یاد دہانیاں بند کریں: " + link})
        if response.status_code == 429:
            return "retry", None, "Provider rate limit"
        if 400 <= response.status_code < 500:
            return "failed", None, "Provider rejected the request (HTTP " + str(response.status_code) + ")"
        if response.status_code >= 500:
            return "unknown", None, "Provider error; acceptance is uncertain"
        provider_id = response.json().get("id")
        if not provider_id:
            return "unknown", None, "Provider response did not contain an ID"
        return "accepted", provider_id, "Accepted by provider; delivery not yet confirmed"
    except (httpx.HTTPError, ValueError):
        return "unknown", None, "Network or response error; acceptance is uncertain"


def send_one(last_business=None):
    claim = claim_send(last_business)
    if not claim:
        return None
    if claim[0] == "deferred":
        return claim[1]
    _, business_id, job_id, email, subject, body, attempt_no = claim
    # A pause or unsubscribe may have occurred after the claim committed.
    with Session.begin() as db:
        job = db.get(Job, job_id)
        campaign = db.get(Campaign, job.campaign_id)
        business = db.get(Business, business_id)
        blocked = db.scalar(select(Block.id).where(Block.business_id == business_id, Block.email == email))
        if campaign.status != "scheduled" or business.paused or blocked or campaign.expires_at <= now():
            job.state = "skipped" if blocked or campaign.status == "cancelled" or campaign.expires_at <= now() else "ready"
            job.reason, job.lease_until = "Stopped before sending", None
            attempt = db.scalar(select(Attempt).where(Attempt.job_id == job_id, Attempt.number == attempt_no))
            attempt.outcome, attempt.finished_at = "not_sent", now()
            refresh_campaign(db, campaign.id)
            return business_id
    state, provider_id, reason = provider_send(job_id, email, subject, body)
    with Session.begin() as db:
        job = db.get(Job, job_id)
        attempt = db.scalar(select(Attempt).where(Attempt.job_id == job_id, Attempt.number == attempt_no))
        if state == "retry":
            if attempt_no >= 5:
                state, reason = "failed", "Provider rate limit persisted for five attempts"
            else:
                job.next_at = now() + timedelta(minutes=[1, 5, 15, 60][attempt_no - 1])
        job.state, job.provider_id, job.reason, job.lease_until = state, provider_id, reason, None
        attempt.outcome, attempt.finished_at = state, now()
        if provider_id:
            apply_events(db, job)
        refresh_campaign(db, job.campaign_id)
    return business_id


def add_block(db, business_id, email, reason):
    existing = db.scalar(select(Block).where(Block.business_id == business_id, Block.email == email))
    if not existing:
        try:
            with db.begin_nested():
                db.add(Block(business_id=business_id, email=email, reason=reason))
                db.flush()
        except IntegrityError:
            pass


def apply_events(db, job):
    events = db.scalars(select(MailEvent).where(MailEvent.provider_id == job.provider_id, MailEvent.applied == False)
                        .order_by(MailEvent.created_at, MailEvent.id))
    rank = {"sending": 0, "unknown": 0, "accepted": 1, "delivered": 2, "bounced": 3, "complained": 4}
    for event in events:
        target = {"email.sent": "accepted", "email.delivered": "delivered", "email.bounced": "bounced",
                  "email.complained": "complained"}.get(event.kind)
        if target and rank.get(target, 0) > rank.get(job.state, 0):
            job.state, job.reason = target, "Provider event: " + event.kind
        if target in {"bounced", "complained"}:
            customer = db.get(Customer, job.customer_id)
            add_block(db, job.business_id, customer.email, target)
        event.applied = True
