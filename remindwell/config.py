import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    env: str = os.getenv("APP_ENV", "development")
    database_url: str = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "sqlite:///./remindwell.db"
    secret: str = os.getenv("APP_SECRET", "")
    public_url: str = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or
                       ("https://" + os.environ["VERCEL_PROJECT_PRODUCTION_URL"] if os.getenv("VERCEL_PROJECT_PRODUCTION_URL") else "") or
                       "http://localhost:8000").rstrip("/")
    openai_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    send_mode: str = os.getenv("SEND_MODE", "simulation")
    resend_key: str = os.getenv("RESEND_API_KEY", "")
    mail_from: str = os.getenv("MAIL_FROM", "")
    webhook_secret: str = os.getenv("RESEND_WEBHOOK_SECRET", "")
    signup_code: str = os.getenv("SIGNUP_CODE", "")
    poll_seconds: float = float(os.getenv("WORKER_POLL_SECONDS", "2"))
    send_interval: float = float(os.getenv("SEND_INTERVAL_SECONDS", "1"))
    embedded_worker: bool = os.getenv("EMBEDDED_WORKER", "").lower() == "true"
    serverless: bool = os.getenv("SERVERLESS", os.getenv("VERCEL", "")).lower() in {"true", "1"}
    cron_secret: str = os.getenv("CRON_SECRET", "")

    @property
    def production(self):
        return self.env == "production"

    @property
    def signing_key(self):
        return self.secret or "local-development-only-change-before-hosting"

    def validate(self):
        if self.send_mode not in {"simulation", "live"}:
            raise RuntimeError("SEND_MODE must be simulation or live")
        if self.production and (len(self.secret) < 32 or not self.signup_code or not self.public_url.startswith("https://")):
            raise RuntimeError("Production requires a 32+ character APP_SECRET, SIGNUP_CODE and HTTPS PUBLIC_URL")
        if self.production and self.database_url.startswith("sqlite"):
            raise RuntimeError("Production requires a persistent PostgreSQL database")
        if self.serverless and (len(self.cron_secret) < 32 or self.embedded_worker):
            raise RuntimeError("Serverless mode requires a 32+ character CRON_SECRET and no embedded worker")
        if self.send_mode == "live" and not (self.resend_key and self.mail_from and self.webhook_secret):
            raise RuntimeError("Live sending requires RESEND_API_KEY, MAIL_FROM and RESEND_WEBHOOK_SECRET")
        if self.send_mode == "live" and not self.public_url.startswith("https://"):
            raise RuntimeError("Live sending requires a public HTTPS URL for unsubscribe links")


settings = Settings()
ROOT = Path(__file__).resolve().parent.parent
