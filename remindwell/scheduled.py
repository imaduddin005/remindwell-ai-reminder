"""MODULE 6b - The short worker, used online.

Free serverless hosting cannot keep a program running, so work is done in short turns. A turn starts
when the host's schedule calls it (every 15 minutes) or when someone has a campaign open on screen.
"""
import time
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .config import settings
from .db import Session, now, uid
from .models import WorkerLease
from .work import recover, send_one, write_some


def acquire():
    """Only one turn may run at a time, which also keeps the sending speed under control."""
    owner = uid()
    try:
        with Session.begin() as db:
            lease = db.scalar(select(WorkerLease).where(WorkerLease.name == "scheduled").with_for_update())
            if lease and lease.expires_at > now():
                return None
            if lease:
                lease.owner, lease.expires_at = owner, now() + timedelta(seconds=90)
            else:
                db.add(WorkerLease(name="scheduled", owner=owner, expires_at=now() + timedelta(seconds=90)))
        return owner
    except IntegrityError:
        return None


def run_turn(business_id=None, seconds=25):
    owner = acquire()
    if not owner:
        return {"busy": True}
    written, sent = 0, 0
    try:
        recover()
        # Stop starting new work early enough to finish inside the host's 60-second limit.
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            result = send_one(business_id)
            sent += result == "sent"
            batch = write_some(business_id) if time.monotonic() < deadline else 0
            written += batch
            if not result and not batch:
                break
            if result == "sent":
                time.sleep(max(settings.send_interval, 0.1))
        return {"written": written, "sent": sent}
    finally:
        with Session.begin() as db:
            db.execute(update(WorkerLease).where(WorkerLease.name == "scheduled", WorkerLease.owner == owner)
                       .values(expires_at=now()))
