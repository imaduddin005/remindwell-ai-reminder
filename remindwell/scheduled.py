"""Bounded worker invocation for serverless hosting."""
import time
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .config import settings
from .db import Session, now, uid
from .models import WorkerLease
from .work import recover, send_one, write_one


def acquire():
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


def run_tick():
    owner = acquire()
    if not owner:
        return {"busy": True}
    written, sent = 0, 0
    try:
        recover()
        deadline = time.monotonic() + 32
        last_business = None
        for _ in range(50):
            if time.monotonic() >= deadline:
                break
            business = send_one(last_business)
            if business:
                sent += 1
                last_business = business
            if time.monotonic() >= deadline:
                break
            if write_one():
                written += 1
            elif not business:
                break
            if business:
                time.sleep(max(settings.send_interval, 0.1))
        return {"written": written, "processed": sent}
    finally:
        with Session.begin() as db:
            db.execute(update(WorkerLease).where(WorkerLease.name == "scheduled", WorkerLease.owner == owner)
                       .values(expires_at=now()))
