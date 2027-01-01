"""The database connection. SQLite on your computer, PostgreSQL online."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool

from .config import settings


def now():
    """Naive UTC for consistent SQLite and PostgreSQL storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def uid():
    return uuid4().hex


class Base(DeclarativeBase):
    pass


def make_engine(url):
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    elif settings.serverless:
        # Transaction poolers cannot retain prepared statements across connections.
        kwargs.update(poolclass=NullPool, connect_args={"prepare_threshold": None})
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")
    return engine


engine = make_engine(settings.database_url)
Session = sessionmaker(bind=engine, expire_on_commit=False)


def add_missing_columns(connection):
    """create_all() makes new tables but never changes old ones, so add newer columns and indexes here."""
    false = "FALSE" if connection.dialect.name == "postgresql" else "0"
    newer = {"businesses": {"live": "BOOLEAN NOT NULL DEFAULT " + false,
                            "send_from_hour": "INTEGER NOT NULL DEFAULT 8",
                            "send_to_hour": "INTEGER NOT NULL DEFAULT 20",
                            "last_sent_at": "TIMESTAMP"},
             "jobs": {"repeat_until": "TIMESTAMP"}}
    for table, columns in newer.items():
        if not inspect(connection).has_table(table):
            continue
        existing = {column["name"] for column in inspect(connection).get_columns(table)}
        for name, definition in columns.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))
        if table == "jobs":
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_jobs_campaign_state ON jobs (campaign_id, state)"))


def init_db():
    from . import models  # noqa: F401
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            # Two copies of the app may start together; this lock lets one go first.
            connection.execute(text("SELECT pg_advisory_xact_lock(72491836)"))
        Base.metadata.create_all(connection)
        add_missing_columns(connection)
