from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import create_engine, event, text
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


def init_db():
    from . import models  # noqa: F401
    if engine.dialect.name == "postgresql":
        # Web and worker may start together during the first deployment.
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(72491836)"))
            Base.metadata.create_all(connection)
    else:
        Base.metadata.create_all(engine)
