"""The job engine: create one job per customer, write the emails, send them, record results.

A job moves through these states:
  pending -> generating -> ready -> sending -> accepted -> delivered
Side states: retry, simulated, failed, unknown, bounced, complained, skipped, closed.
Each step is saved in the database before the next begins, so a crash never loses a job.
"""
import hashlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError

from . import mailer, writer
from .config import settings
from .db import Session, now
from .models import Attempt, Audit, Block, Business, Campaign, Customer, Job, MailEvent, User

TERMINAL = {"simulated", "accepted", "delivered", "bounced", "complained", "failed", "unknown", "skipped", "closed"}
UNFINISHED = ["pending", "generating", "ready", "sending", "retry"]
RETRY_MINUTES = [1, 5, 15, 60]
REPEAT_HOURS = 23  # Resend remembers a request for 24 hours; stop a little earlier
RECENT_DAYS = 7
TEMPLATE_BATCH = 500


# ---------- 0. Changing a job safely ----------

def lock_job(db, job_id):
    """Lock the campaign and then the job, always in this order, so two actions cannot block each other forever."""
    campaign_id = db.scalar(select(Job.campaign_id).where(Job.id == job_id))
    campaign = db.scalar(select(Campaign).where(Campaign.id == campaign_id).with_for_update()
                         .execution_options(populate_existing=True))
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update().execution_options(populate_existing=True))
    return campaign, job


def move(db, job, **values):
    """Change a job only if nobody changed it since we read it. Returns False when someone was faster."""
    changed = db.execute(update(Job).where(Job.id == job.id, Job.state == job.state, Job.attempt_count == job.attempt_count)
                         .values(**values).execution_options(synchronize_session=False)).rowcount == 1
    db.refresh(job)
    return changed


# ---------- 1. Creating jobs ----------

def identity(reference, name, due_date):
    return ("ref:" + reference.casefold()) if reference else ("name:" + name.casefold() + "|" + due_date)


def reminder_key(customer, kind, send_at, zone):
    """A fingerprint of one reminder. The database refuses a second job with the same one."""
    day = send_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).date().isoformat()
    value = "|".join([customer.email.lower(), kind, identity(customer.reference, customer.name, customer.due_date), day])
    return hashlib.sha256(value.encode()).hexdigest()


def recently_reminded(db, business_id, kind, send_at):
    """Everyone reminded about the same thing within a week of this send time, or about to be."""
    rows = db.execute(select(Customer.email, Customer.reference, Customer.name, Customer.due_date)
                      .join(Job, Job.customer_id == Customer.id).join(Campaign, Job.campaign_id == Campaign.id)
                      .where(Job.business_id == business_id, Campaign.kind == kind,
                             Campaign.send_at > send_at - timedelta(days=RECENT_DAYS),
                             Campaign.send_at < send_at + timedelta(days=RECENT_DAYS),
                             Job.state.not_in(["skipped", "failed"])))
    return {(email, identity(reference, name, due)) for email, reference, name, due in rows}


def create_campaign(db, business, upload, data):
    campaign = Campaign(business_id=business.id, upload_id=upload.id, request_key=data.request_key,
                        name=data.name, kind=data.kind, instruction=data.instruction,
                        send_at=data.send_at, expires_at=data.send_at + timedelta(hours=48))
    db.add(campaign)
    db.flush()
    blocked = set(db.scalars(select(Block.email).where(Block.business_id == business.id)))
    customers = db.execute(select(Customer.id, Customer.email, Customer.name, Customer.reference, Customer.due_date)
                           .where(Customer.upload_id == upload.id, Customer.error == "")
                           .order_by(Customer.row_number)).all()
    keys = {c.id: reminder_key(c, data.kind, data.send_at, business.timezone) for c in customers}
    used, everything = set(), list(keys.values())
    for start in range(0, len(everything), 5000):
        used.update(db.scalars(select(Job.reminder_key).where(
            Job.business_id == business.id, Job.reminder_key.in_(everything[start:start + 5000]))))
    recent = recently_reminded(db, business.id, data.kind, data.send_at) if data.skip_recent else set()
    jobs = []
    for customer in customers:
        key, state, reason = keys[customer.id], "pending", ""
        if customer.email in blocked:
            key, state, reason = None, "skipped", "Address is blocked"
        elif key in used:
            key, state, reason = None, "skipped", "This reminder already exists for this date"
        elif (customer.email, identity(customer.reference, customer.name, customer.due_date)) in recent:
            key, state, reason = None, "skipped", f"Already reminded about this within {RECENT_DAYS} days"
        else:
            used.add(key)
        jobs.append({"business_id": business.id, "campaign_id": campaign.id, "customer_id": customer.id,
                     "reminder_key": key, "state": state, "reason": reason})
    # If two campaigns are created at the same instant, the unique rule in the database stops the second.
    db.execute(insert(Job), jobs)
    refresh_campaign(db, campaign.id)
    return campaign


def refresh_campaign(db, campaign_id):
    """Move the campaign forward when all of its jobs are written, or all are finished."""
    db.flush()
    # The lock makes two workers finishing together take turns, so the last one always sees that all is done.
    campaign = db.scalar(select(Campaign).where(Campaign.id == campaign_id).with_for_update()
                         .execution_options(populate_existing=True))

    def any_in(states):
        return db.scalar(select(Job.id).where(Job.campaign_id == campaign_id, Job.state.in_(states)).limit(1)) is not None
    if campaign.status == "writing" and not any_in(["pending", "generating"]):
        campaign.status = "waiting_approval" if any_in(UNFINISHED) else "done"
    if campaign.status == "scheduled" and not any_in(UNFINISHED):
        campaign.status = "done"
    db.flush()


def daily_limit(business):
    """Practice mode sends nothing, so it needs no limit."""
    return business.daily_limit if settings.send_mode == "live" and business.live else None


def days_needed(db, business, campaign):
    """How many days the daily limit needs for this campaign and everything already waiting."""
    limit = daily_limit(business)
    if not limit:
        return 1
    waiting = db.scalar(select(func.count(Job.id)).join(Campaign, Job.campaign_id == Campaign.id).where(
        Job.business_id == business.id, Job.state.in_(["ready", "retry"]),
        (Campaign.id == campaign.id) | Campaign.status.in_(["scheduled", "paused"]))) or 0
    return max(1, -(-waiting // limit))


# ---------- 2. Recovering after a crash ----------

def after_unclear_answer(db, job, live, reason):
    """The email may have left. Ask again only if the provider can recognise the repeat; otherwise a person decides."""
    first = job.repeat_until or now() + timedelta(hours=REPEAT_HOURS)
    db.flush()
    tries = count_tries(db, job)
    if mailer.can_repeat(live) and now() < first and tries <= len(RETRY_MINUTES):
        job.state, job.repeat_until = "retry", first
        job.next_at = now() + timedelta(minutes=RETRY_MINUTES[tries - 1])
        job.reason = reason + ". Asking again with the same key, which cannot send it twice"
    else:
        job.state, job.repeat_until, job.reason = "unknown", None, reason


def count_tries(db, job):
    return max(1, db.scalar(select(func.count(Attempt.id)).where(
        Attempt.job_id == job.id, Attempt.outcome.in_(["retry", "unknown"]))) or 0)


def recover():
    """A stopped writer is safe to repeat. A stopped send may have left, so it is handled as an unclear answer."""
    with Session.begin() as db:
        stamp = now()
        db.execute(update(Job).where(Job.state == "generating", Job.lease_until < stamp)
                   .values(state="pending", lease_until=None))
        stale = list(db.scalars(select(Job.id).where(Job.state == "sending", Job.lease_until < stamp)))
    for job_id in stale:
        with Session.begin() as db:
            campaign, job = lock_job(db, job_id)
            if job.state != "sending" or job.lease_until >= stamp:
                continue
            attempt = db.scalar(select(Attempt).where(Attempt.job_id == job.id, Attempt.number == job.attempt_count))
            if attempt:
                attempt.outcome, attempt.finished_at = "unknown", stamp
            job.lease_until = None
            after_unclear_answer(db, job, db.get(Business, job.business_id).live, "The worker stopped during sending")
            refresh_campaign(db, campaign.id)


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
        # Templates need no AI request, so they are prepared in much larger groups.
        use_ai = writer.ai.enabled() and ai_allowed(db, first.business_id)
        ids = db.scalars(query.with_only_columns(Job.id).where(Job.campaign_id == first.campaign_id)
                         .order_by(Job.created_at, Job.id).limit(writer.BATCH_SIZE if use_ai else TEMPLATE_BATCH)
                         .with_for_update(skip_locked=True, of=Job)).all()
        # The state check in this UPDATE protects SQLite too, which has no row locks.
        claimed = list(db.scalars(update(Job).where(Job.id.in_(ids), Job.state == "pending")
                                  .values(state="generating", lease_until=now() + timedelta(minutes=5))
                                  .returning(Job.id).execution_options(synchronize_session=False)))
        if not claimed:
            return None
        campaign = db.get(Campaign, first.campaign_id)
        business = db.get(Business, campaign.business_id)
        rows = db.execute(select(Job.id, Customer).join(Customer, Job.customer_id == Customer.id)
                          .where(Job.id.in_(claimed)).order_by(Customer.row_number)).all()
        items = [{"language": customer.language, "variant": customer.row_number,
                  "situation": writer.situation(campaign.kind, customer.due_date, campaign.send_at, business.timezone)}
                 for _, customer in rows]
        return [job_id for job_id, _ in rows], campaign.kind, campaign.instruction, items, use_ai


def write_some(business_id=None):
    """Write one small batch. Returns how many emails were written."""
    claim = claim_write(business_id)
    if not claim:
        return 0
    job_ids, kind, instruction, items, use_ai = claim
    drafts, wait = writer.write_batch(kind, instruction, items, use_ai)
    with Session.begin() as db:
        campaign, _ = lock_job(db, job_ids[0])
        rows = {job.id: (job, customer) for job, customer in db.execute(
            select(Job, Customer).join(Customer, Job.customer_id == Customer.id).where(Job.id.in_(job_ids))
            .with_for_update(of=Job).execution_options(populate_existing=True))}
        for job_id, item, draft in zip(job_ids, items, drafts):
            job, customer = rows[job_id]
            if job.state != "generating":  # cancelled or marked paid while the AI was writing
                continue
            if draft is None and job.created_at > now() - timedelta(hours=1):
                job.state, job.lease_until = "pending", None  # written after the pause
                continue
            subject, body, written_by = draft or (
                *writer.template(kind, item["language"], item["variant"]), "template (AI too busy)")
            job.subject, job.body = writer.render(subject, body, customer)
            job.writer, job.state, job.reason, job.lease_until = written_by, "ready", "", None
        refresh_campaign(db, campaign.id)
        if wait:
            db.execute(update(Job).where(Job.campaign_id == campaign.id, Job.state == "pending")
                       .values(next_at=now() + timedelta(seconds=wait), reason="Waiting for the AI's speed limit")
                       .execution_options(synchronize_session=False))
    return sum(draft is not None for draft in drafts)


# ---------- 4. Sending ----------

def day_of(stamp, zone):
    return stamp.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).date().isoformat()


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
                        .limit(1).with_for_update(skip_locked=True, of=(Job, Campaign)))
        if not job:
            return None
        business = db.scalar(select(Business).where(Business.id == job.business_id).with_for_update())
        campaign = db.get(Campaign, job.campaign_id)
        customer = db.get(Customer, job.customer_id)
        blocked = db.scalar(select(Block.id).where(Block.business_id == business.id, Block.email == customer.email))
        today = day_of(stamp, business.timezone)
        stop = ("Address is blocked" if blocked else
                "Expired before it could be sent" if campaign.expires_at <= stamp else
                "The appointment date passed before it could be sent" if campaign.kind == "appointment"
                and day_of(campaign.send_at, business.timezone) <= customer.due_date < today else "")
        if job.repeat_until and (stop or job.repeat_until <= stamp):
            job.state, job.repeat_until = "unknown", None  # an earlier try may have left, so do not call it skipped
            job.reason = "An earlier try may have left. " + (stop or "It is too late to ask again safely")
        elif stop:
            job.state, job.reason = "skipped", stop
        if stop or job.state == "unknown":
            refresh_campaign(db, campaign.id)
            return "nothing sent"
        permitted = allowed_time(stamp, business)
        if permitted > stamp:
            postpone(db, business.id, permitted, "Waiting for the sending hours set in Settings")
            return "nothing sent"
        limit = daily_limit(business)
        used = limit and db.scalar(select(func.count(Attempt.id)).join(Job, Attempt.job_id == Job.id).where(
            Job.business_id == business.id, Attempt.outcome != "not_sent",
            Attempt.created_at >= day_start(stamp, business.timezone))) or 0
        if limit and used >= limit:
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
        campaign, job = lock_job(db, job_id)
        blocked = db.scalar(select(Block.id).where(Block.business_id == job.business_id, Block.email == email))
        if campaign.status == "scheduled" and not db.get(Business, job.business_id).paused and not blocked:
            return False
        ended = blocked or campaign.status == "cancelled"
        job.state = ("unknown" if job.repeat_until else "skipped") if ended else ("retry" if job.repeat_until else "ready")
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
        campaign, job = lock_job(db, claim["job_id"])
        attempt = db.scalar(select(Attempt).where(Attempt.job_id == job.id, Attempt.number == claim["attempt"]))
        attempt.outcome, attempt.finished_at = "not_sent" if state == "setup" else state, now()
        if job.attempt_count != claim["attempt"] or job.state not in {"sending", "unknown", "retry"}:
            # An event about this email arrived first, and it knows more than this answer.
            if provider_id and not job.provider_id:
                job.provider_id = provider_id
            return "sent"
        job.lease_until = None
        db.flush()
        if state == "unknown":
            after_unclear_answer(db, job, claim["live"], reason)
        elif state == "setup":
            job.state, job.reason = "retry" if job.repeat_until else "ready", reason
            db.flush()
            postpone(db, job.business_id, now() + timedelta(minutes=15), reason)
        elif state == "retry" and count_tries(db, job) <= len(RETRY_MINUTES):
            job.state, job.reason = "retry", reason
            job.next_at = now() + timedelta(minutes=RETRY_MINUTES[count_tries(db, job) - 1])
        elif state in {"retry", "failed"}:
            if state == "retry":
                reason = f"Gave up after {claim['attempt']} attempts. {reason}"
            # After an earlier unclear try we cannot promise that nothing left.
            job.state, job.reason, job.repeat_until = "unknown" if job.repeat_until else "failed", reason, None
        else:
            job.state, job.provider_id, job.reason, job.repeat_until = state, provider_id, reason, None
            db.flush()
            apply_events(db, job)
        refresh_campaign(db, campaign.id)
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


RANK = {"ready": 0, "sending": 0, "retry": 0, "unknown": 0, "accepted": 1, "delivered": 2, "failed": 3, "bounced": 3, "complained": 4}
EVENTS = {"email.sent": "accepted", "email.delivered": "delivered", "email.bounced": "bounced",
          "email.complained": "complained", "email.failed": "failed", "email.suppressed": "failed"}


def apply_events(db, job):
    events = db.scalars(select(MailEvent).where(MailEvent.provider_id == job.provider_id, MailEvent.applied == False)
                        .order_by(MailEvent.created_at, MailEvent.id)).all()
    for event in events:
        target = EVENTS.get(event.kind)
        if target and job.state in RANK and RANK[target] > RANK[job.state]:
            job.state, job.reason, job.repeat_until = target, "Provider event: " + event.kind, None
        elif event.kind == "email.delivery_delayed" and job.state == "accepted":
            job.reason = "The customer's mail server is slow; the provider keeps trying"
        if target in {"bounced", "complained"} or event.kind == "email.suppressed":
            customer = db.get(Customer, job.customer_id)
            add_block(db, job.business_id, customer.email, "suppressed" if event.kind == "email.suppressed" else target)
            db.flush()
            protect_reputation(db, job.business_id)
        event.applied = True


def protect_reputation(db, business_id):
    """Pause a business whose recent emails bounce or are reported as spam too often; it would hurt everyone's delivery."""
    counts = dict(db.execute(select(Job.state, func.count(Job.id)).where(
        Job.business_id == business_id, Job.created_at >= now() - timedelta(days=7),
        Job.state.in_(["accepted", "delivered", "bounced", "complained"])).group_by(Job.state)).all())
    sent, bounced, complained = sum(counts.values()), counts.get("bounced", 0), counts.get("complained", 0)
    business = db.get(Business, business_id)
    # Small numbers prove little, so wait for at least 50 emails and, for complaints, at least 3.
    if not business.paused and sent >= 50 and (bounced > sent * 0.05 or (complained >= 3 and complained > sent * 0.003)):
        business.paused = True
        db.add(Audit(business_id=business_id, actor_id="system", action="auto_pause_too_many_bounces_or_complaints"))
