"""MODULE 1 - Settings. Every setting comes from an environment variable, never from the code."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# All four companies accept the same "chat completions" request, so only the address,
# the model name and a few optional extras differ.
AI_PRESETS = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", {"reasoning_effort": "low", "include_reasoning": False}),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-helium", {"reasoning_effort": "minimal"}),
    "claude": ("https://api.anthropic.com/v1", "claude-haiku-5-5", {}),
    "openai": ("https://api.openai.com/v1", "gpt-6-luna", {"reasoning_effort": "none"}),
}


def read(name, default=""):
    return os.getenv(name, "").strip() or default


def flag(name, default=False):
    value = read(name).lower()
    return value in {"true", "1", "yes"} if value else default


def find_ai_provider():
    """Use AI_PROVIDER if it is set. Otherwise recognise a Groq key by its first letters."""
    return read("AI_PROVIDER", "groq" if read("AI_API_KEY").startswith("gsk_") else "gemini").lower()


def find_public_url():
    host = read("VERCEL_PROJECT_PRODUCTION_URL")
    return (read("PUBLIC_URL") or ("https://" + host if host else "http://localhost:8000")).rstrip("/")


@dataclass(frozen=True)
class Settings:
    # Application
    env: str = read("APP_ENV", "development")
    database_url: str = read("DATABASE_URL") or read("POSTGRES_URL") or "sqlite:///" + (ROOT / "remindwell.db").as_posix()
    secret: str = read("APP_SECRET")
    public_url: str = find_public_url()
    signup_code: str = read("SIGNUP_CODE")
    # AI writing
    ai_provider: str = find_ai_provider()
    ai_key: str = read("AI_API_KEY")
    ai_model_override: str = read("AI_MODEL")
    ai_url_override: str = read("AI_BASE_URL")
    ai_daily_limit: int = int(read("AI_DAILY_LIMIT", "300"))
    # Email sending
    send_mode: str = read("SEND_MODE", "simulation").lower()
    mail_from: str = read("MAIL_FROM") or read("SMTP_USER")
    smtp_host: str = read("SMTP_HOST", "smtp.gmail.com")
    smtp_port: int = int(read("SMTP_PORT", "465"))
    smtp_user: str = read("SMTP_USER")
    smtp_password: str = read("SMTP_PASSWORD")
    resend_key: str = read("RESEND_API_KEY")
    webhook_secret: str = read("RESEND_WEBHOOK_SECRET")
    # Background work
    poll_seconds: float = float(read("WORKER_POLL_SECONDS", "2"))
    send_interval: float = float(read("SEND_INTERVAL_SECONDS", "1"))
    serverless: bool = flag("SERVERLESS", flag("VERCEL"))
    embedded_worker: bool = flag("EMBEDDED_WORKER", read("APP_ENV", "development") == "development" and not flag("VERCEL"))
    cron_secret: str = read("CRON_SECRET")

    @property
    def production(self):
        return self.env == "production"

    @property
    def signing_key(self):
        return self.secret or "local-development-only-change-before-hosting"

    @property
    def ai(self):
        """Return (address, model, extra request fields) for the chosen AI provider."""
        url, model, extras = AI_PRESETS[self.ai_provider]
        if self.ai_model_override and self.ai_model_override != model:
            model, extras = self.ai_model_override, {}
        return (self.ai_url_override or url).rstrip("/"), model, extras

    @property
    def mail_provider(self):
        return "resend" if self.resend_key else "smtp"

    def validate(self):
        """Stop at startup if something is unsafe or missing, instead of failing later."""
        if self.ai_provider not in AI_PRESETS:
            raise RuntimeError("AI_PROVIDER must be groq, gemini, claude or openai")
        if self.send_mode not in {"simulation", "live"}:
            raise RuntimeError("SEND_MODE must be simulation or live")
        if self.production:
            if len(self.secret) < 32 or not self.signup_code or not self.public_url.startswith("https://"):
                raise RuntimeError("Production requires a 32+ character APP_SECRET, SIGNUP_CODE and HTTPS PUBLIC_URL")
            if self.database_url.startswith("sqlite"):
                raise RuntimeError("Production requires a persistent PostgreSQL database")
        if self.serverless and (len(self.cron_secret) < 32 or self.embedded_worker):
            raise RuntimeError("Serverless mode requires a 32+ character CRON_SECRET and no embedded worker")
        if self.send_mode == "live":
            if self.mail_provider == "resend" and not (self.mail_from and self.webhook_secret):
                raise RuntimeError("Sending with Resend requires MAIL_FROM and RESEND_WEBHOOK_SECRET")
            if self.mail_provider == "smtp" and not (self.smtp_user and self.smtp_password):
                raise RuntimeError("Sending with SMTP requires SMTP_USER and SMTP_PASSWORD")


settings = Settings()
