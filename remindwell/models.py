"""The database tables, one class per table."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, now, uid


class Record:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)


class Business(Record, Base):
    __tablename__ = "businesses"
    name: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(80), default="UTC")
    daily_limit: Mapped[int] = mapped_column(Integer, default=100)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    # Real email only leaves for businesses that entered the invitation code.
    live: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Emails are sent only between these local hours (0 to 24 means any time).
    send_from_hour: Mapped[int] = mapped_column(Integer, default=8, server_default="8")
    send_to_hour: Mapped[int] = mapped_column(Integer, default=20, server_default="20")
    # Used for fair turns: whoever was served longest ago goes next.
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class User(Record, Base):
    __tablename__ = "users"
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)


class LoginSession(Record, Base):
    __tablename__ = "login_sessions"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Upload(Record, Base):
    __tablename__ = "uploads"
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    filename: Mapped[str] = mapped_column(String(180))
    total: Mapped[int] = mapped_column(Integer)
    valid: Mapped[int] = mapped_column(Integer)


class Customer(Record, Base):
    __tablename__ = "customers"
    upload_id: Mapped[str] = mapped_column(ForeignKey("uploads.id"), index=True)
    row_number: Mapped[int] = mapped_column(Integer)
    email: Mapped[str] = mapped_column(String(254), default="")
    name: Mapped[str] = mapped_column(String(120), default="")
    reference: Mapped[str] = mapped_column(String(100), default="")
    due_date: Mapped[str] = mapped_column(String(10), default="")
    amount: Mapped[str] = mapped_column(String(30), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    language: Mapped[str] = mapped_column(String(2), default="en")
    error: Mapped[str] = mapped_column(Text, default="")


class Campaign(Record, Base):
    __tablename__ = "campaigns"
    __table_args__ = (UniqueConstraint("business_id", "request_key"),)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    upload_id: Mapped[str] = mapped_column(ForeignKey("uploads.id"))
    request_key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))
    instruction: Mapped[str] = mapped_column(Text)
    send_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(30), default="writing")


class Job(Record, Base):
    """One email to one customer. This table is also the work queue."""
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("business_id", "reminder_key"),
                      Index("ix_jobs_work", "state", "next_at"),
                      Index("ix_jobs_campaign_state", "campaign_id", "state"))
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"))
    reminder_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(30), default="pending")
    subject: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    writer: Mapped[str] = mapped_column(String(100), default="")
    next_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    provider_id: Mapped[str | None] = mapped_column(String(150), unique=True, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    # Set after an unclear answer from a provider that can recognise a repeated request.
    # Until this time, asking again cannot create a second email.
    repeat_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Attempt(Record, Base):
    __tablename__ = "attempts"
    __table_args__ = (UniqueConstraint("job_id", "number"),)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(30), default="started")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MailEvent(Record, Base):
    __tablename__ = "mail_events"
    event_id: Mapped[str] = mapped_column(String(150), unique=True)
    provider_id: Mapped[str] = mapped_column(String(150), index=True)
    kind: Mapped[str] = mapped_column(String(50))
    applied: Mapped[bool] = mapped_column(Boolean, default=False)


class Block(Record, Base):
    __tablename__ = "blocks"
    __table_args__ = (UniqueConstraint("business_id", "email"),)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    reason: Mapped[str] = mapped_column(String(40))


class Audit(Record, Base):
    __tablename__ = "audit"
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    actor_id: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(80), default="")


class AuthTry(Record, Base):
    """Recent sign-in tries. Kept in the database because online every copy of the app has its own memory."""
    __tablename__ = "auth_tries"
    visitor: Mapped[str] = mapped_column(String(64), index=True)


class WorkerLease(Base):
    __tablename__ = "worker_leases"
    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    owner: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = mapped_column(DateTime)


def audit(db, business_id, actor_id, action, target=""):
    db.add(Audit(business_id=business_id, actor_id=actor_id, action=action, target=target))
