"""MODULE 5b - The job engine: create one job per customer, write the emails, send them, record results.

A job moves through these states:
  pending -> generating -> ready -> sending -> accepted -> delivered
Side states: retry, simulated, failed, unknown, bounced, complained, skipped, closed.
Each step is saved in the database before the next begins, so a crash never loses a job.
"""
import hashlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from . import mailer, writer
from .config import settings
from .db import Session, now
from .models import Attempt, Audit, Block, Business, Campaign, Customer, Job, MailEvent, User

TERMINAL = {"simulated", "accepted", "delivered", "bounced", "complained", "failed", "unknown", "skipped", "closed"}
RETRY_MINUTES = [1, 5, 15, 60]


# ---------- 1. Creating jobs ----------

def reminder_key(customer, kind, send_at, zone):
    """A fingerprint of one reminder. The database refuses a second job with the same one."""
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
    customers = db.scalars(select(Customer).where(Customer.upload_id == upload.id, Customer.error == "")
                           .order_by(Customer.row_number)).all()
    keys = {c.id: reminder_key(c, data.kind, data.send_at, business.timezone) for c in customers}
    used, everything = set(), list(keys.values())
    for start in range(0, len(everything), 500):
        used.update(db.scalars(select(Job.reminder_key).where(
            Job.business_id == business.id, Job.reminder_key.in_(everything[start:start + 500]))))
    for customer in customers:
        key, state, reason = keys[customer.id], "pending", ""
        if customer.email in blocked:
            key, state, reason = None, "skipped", "Address is blocked"
        elif key in used:
            key, state, reason = None, "skipped", "This reminder already exists for this date"
        else:
            used.add(key)
        # If two campaigns are created at the same instant, the unique rule in the database stops the second.
        db.add(Job(business_id=business.id, campaign_id=campaign.id, customer_id=customer.id,
                   reminder_key=key, state=state, reason=reason))
    db.flush()
    refresh_campaign(db, campaign.id)
    return campaign


def refresh_campaign(db, campaign_id):
    """Move the campaign forward when all of its jobs are written, or all are finished."""
    campaign = db.get(Campaign, campaign_id)
    db.flush()
    states = set(db.scalars(select(Job.state).where(Job.campaign_id == campaign_id).distinct()))
    if campaign.status == "writing" and not states.intersection({"pending", "generating"}):
        campaign.status = "done" if states.issubset(TERMINAL) else "waiting_approval"
    if campaign.status == "scheduled" and states and states.issubset(TERMINAL):
        campaign.status = "done"


# ---------- 2. Recovering after a crash ----------

def recover():
    """A stopped writer is safe to repeat. A stopped send is not, so it becomes 'unknown'."""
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


# ---------- 3. Writing emails ----------

def ai_allowed(db, business_id):
    """Each business has a daily AI budget, counting first drafts and rewrites."""
    since = now() - timedelta(days=1)
    written = db.scalar(select(func.count(Job.id)).where(
        Job.business_id == business_id, Job.created_at >= since, Job.writer.like("ai:%"))) or 0
    rewrites = db.scalar(select(func.count(Audit.id)).where(
        Audit.business_id == business_id, Audit.created_at >= since, Audit.action == "rewrite_draft")) or 0
    return written + rewrites < settings.ai_daily_limit


def claim_write(business_id=None):
    """Reserve up to five unwritten jobs from one campaign, so no other worker takes them."""
    with Session.begin() as db:
        query = (select(Job).join(Campaign, Job.campaign_id == Campaign.id)
                 .where(Job.state == "pending", Job.next_at <= now(), Campaign.status == "writing"))
        if business_id:
            query = query.where(Job.business_id == business_id)
        first = db.scalar(query.order_by(Job.created_at, Job.id).limit(1))
        if not first:
            return None
        ids = db.scalars(query.with_only_columns(Job.id).where(Job.campaign_id == first.campaign_id)
                         .order_by(Job.created_at, Job.id).limit(writer.BATCH_SIZE)
                         .with_for_update(skip_locked=True, of=Job)).all()
        # The state check in this UPDATE protects SQLite too, which has no row locks.
        claimed = [i for i in ids if db.execute(
            update(Job).where(Job.id == i, Job.state == "pending")
            .values(state="generating", lease_until=now() + timedelta(minutes=5))).rowcount == 1]
        if not claimed:
            return None
        campaign = db.get(Campaign, first.campaign_id)
        business = db.get(Business, campaign.business_id)
        rows = db.execute(select(Job.id, Customer).join(Customer, Job.customer_id == Customer.id)
                          .where(Job.id.in_(claimed)).order_by(Customer.row_number)).all()
        items = [{"language": customer.language, "variant": customer.row_number,
                  "situation": writer.situation(campaign.kind, customer.due_date, campaign.send_at, business.timezone)}
                 for _, customer in rows]
        return [job_id for job_id, _ in rows], campaign.kind, campaign.instruction, items, ai_allowed(db, business.id)


def write_some(business_id=None):
    """Write one small batch. Returns how many emails were written."""
    claim = claim_write(business_id)
    if not claim:
        return 0
    job_ids, kind, instruction, items, use_ai = claim
    drafts, wait = writer.write_batch(kind, instruction, items, use_ai)
    with Session.begin() as db:
        campaign = None
        for job_id, item, draft in zip(job_ids, items, drafts):
            job = db.get(Job, job_id)
            campaign = db.get(Campaign, job.campaign_id)
            if job.state != "generating":  # cancelled or marked paid while the AI was writing
                continue
            if draft is None and job.created_at > now() - timedelta(hours=1):
                job.state, job.lease_until = "pending", None  # written after the pause
                continue
            subject, body, written_by = draft or (
                *writer.template(kind, item["language"], item["variant"]), "template (AI too busy)")
            job.subject, job.body = writer.render(subject, body, db.get(Customer, job.customer_id))
            job.writer, job.state, job.reason, job.lease_until = written_by, "ready", "", None
        refresh_campaign(db, campaign.id)
        if wait:
            db.execute(update(Job).where(Job.campaign_id == campaign.id, Job.state == "pending")
                       .values(next_at=now() + timedelta(seconds=wait), reason="Waiting for the AI's speed limit")
                       .execution_options(synchronize_session=False))
    return sum(draft is not None for draft in drafts)


# ---------- 4. Sending ----------

def day_start(stamp, zone, days=0, hour=0):
    """Midnight (plus an hour) in the business's time zone, returned as UTC."""
    local_day = stamp.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).date() + timedelta(days=days)
    local = datetime(local_day.year, local_day.month, local_day.day, hour, tzinfo=ZoneInfo(zone))
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def allowed_time(stamp, business):
    """Return the same time if sending is allowed now, otherwise the next allowed time."""
    hour = stamp.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(business.timezone)).hour
    if business.send_from_hour <= hour < business.send_to_hour:
        return stamp
    return day_start(stamp, business.timezone, 1 if hour >= business.send_to_hour else 0, business.send_from_hour)


def postpone(db, business_id, until, reason):
    """Move all due jobs of a business to a later time in one step."""
    db.execute(update(Job).where(Job.business_id == business_id, Job.state.in_(["ready", "retry"]), Job.next_at <= now(),
                                 Job.campaign_id.in_(select(Campaign.id).where(Campaign.status == "scheduled")))
               .values(next_at=until, reason=reason).execution_options(synchronize_session=False))


def claim_send(business_id=None):
    """Pick the next email and save 'sending' BEFORE contacting the provider."""
    with Session.begin() as db:
        stamp = now()
        query = (select(Job).join(Campaign, Job.campaign_id == Campaign.id).join(Business, Job.business_id == Business.id)
                 .where(Job.state.in_(["ready", "retry"]), Job.next_at <= stamp, Campaign.status == "scheduled",
                        Campaign.send_at <= stamp, Business.paused.is_(False)))
        if business_id:
            query = query.where(Job.business_id == business_id)
        # Fair turns: the business that was served longest ago goes first.
        job = db.scalar(query.order_by(func.coalesce(Business.last_sent_at, datetime(2000, 1, 1)), Campaign.send_at, Job.id)
                        .limit(1).with_for_update(skip_locked=True, of=Job))
        if not job:
            return None
        business = db.scalar(select(Business).where(Business.id == job.business_id).with_for_update())
        campaign = db.get(Campaign, job.campaign_id)
        customer = db.get(Customer, job.customer_id)
        blocked = db.scalar(select(Block.id).where(Block.business_id == business.id, Block.email == customer.email))
        if blocked or campaign.expires_at <= stamp:
            job.state, job.reason = "skipped", "Address is blocked" if blocked else "Expired before it could be sent"
            refresh_campaign(db, campaign.id)
            return "nothing sent"
        permitted = allowed_time(stamp, business)
        if permitted > stamp:
            postpone(db, business.id, permitted, "Waiting for the sending hours set in Settings")
            return "nothing sent"
        used = db.scalar(select(func.count(Attempt.id)).join(Job, Attempt.job_id == Job.id).where(
            Job.business_id == business.id, Attempt.created_at >= day_start(stamp, business.timezone))) or 0
        if used >= business.daily_limit:
            postpone(db, business.id, day_start(stamp, business.timezone, 1, business.send_from_hour),
                     "Daily limit reached; continues tomorrow")
            return "nothing sent"
        changed = db.execute(update(Job).where(Job.id == job.id, Job.state.in_(["ready", "retry"]))
                             .values(state="sending", lease_until=stamp + timedelta(minutes=5),
                                     attempt_count=Job.attempt_count + 1))
        if changed.rowcount != 1:
            return None
        db.refresh(job)
        business.last_sent_at = stamp
        db.add(Attempt(job_id=job.id, number=job.attempt_count))
        owner = db.scalar(select(User.email).where(User.business_id == business.id).order_by(User.created_at).limit(1))
        return {"job_id": job.id, "attempt": job.attempt_count, "live": business.live, "business": business.name,
                "reply_to": owner, "email": customer.email, "language": customer.language,
                "subject": job.subject, "body": job.body}


def stopped_since_claim(job_id, email):
    """Someone may have pressed pause or unsubscribed a moment ago, so look once more before sending."""
    with Session.begin() as db:
        job = db.get(Job, job_id)
        campaign = db.get(Campaign, job.campaign_id)
        blocked = db.scalar(select(Block.id).where(Block.business_id == job.business_id, Block.email == email))
        if campaign.status == "scheduled" and not db.get(Business, job.business_id).paused and not blocked:
            return False
        job.state = "skipped" if blocked or campaign.status == "cancelled" else "ready"
        job.reason, job.lease_until = "Stopped before sending", None
        attempt = db.scalar(select(Attempt).where(Attempt.job_id == job_id, Attempt.number == job.attempt_count))
        attempt.outcome, attempt.finished_at = "not_sent", now()
        refresh_campaign(db, campaign.id)
        return True


def send_one(business_id=None):
    """Send one email. Returns None when there is nothing to do."""
    claim = claim_send(business_id)
    if not isinstance(claim, dict):
        return claim
    if stopped_since_claim(claim["job_id"], claim["email"]):
        return "nothing sent"
    state, provider_id, reason = mailer.send(**claim)
    with Session.begin() as db:
        job = db.get(Job, claim["job_id"])
        attempt = db.scalar(select(Attempt).where(Attempt.job_id == job.id, Attempt.number == claim["attempt"]))
        attempt.outcome, attempt.finished_at = state, now()
        if state == "retry":
            if claim["attempt"] > len(RETRY_MINUTES):
                state, reason = "failed", f"Gave up after {claim['attempt']} attempts. {reason}"
            else:
                job.next_at = now() + timedelta(minutes=RETRY_MINUTES[claim["attempt"] - 1])
        job.state, job.provider_id, job.reason, job.lease_until = state, provider_id, reason, None
        if provider_id:
            db.flush()
            apply_events(db, job)
        refresh_campaign(db, job.campaign_id)
    return "sent"


# ---------- 5. Results that arrive later ----------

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
