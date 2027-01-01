"""Handing one email to a mail provider.

send() returns (state, provider_id, reason). The important question after a problem is
"could the email have left?":
  retry   - no, it definitely did not leave, so trying again later is safe
  failed  - no, and trying again will not help
  unknown - maybe. Repeated automatically only when the provider can recognise the repeat (see can_repeat).
  setup   - no, because our own mail account is refused. Every email would fail, so sending is paused.
"""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from html import escape

import httpx

from .config import settings
from .security import unsubscribe_token

# Domains reserved for examples. Nobody can receive mail there, so sending would only cause bounces.
RESERVED = ("example.com", "example.org", "example.net", ".example", ".test", ".invalid", ".localhost")


def reserved(email):
    domain = email.rsplit("@", 1)[-1].lower()
    return any(domain == r.lstrip(".") or domain.endswith("." + r.lstrip(".")) for r in RESERVED)


def can_repeat(live):
    """Resend remembers our Idempotency-Key for 24 hours and will not send twice. Gmail has no such key."""
    return settings.send_mode == "live" and live and settings.mail_provider == "resend"


def send(job_id, attempt, live, business, reply_to, email, language, subject, body):
    if settings.send_mode != "live" or not live or reserved(email):
        return "simulated", f"sim-{job_id}", "Simulated: no real email was sent"
    link = settings.public_url + "/unsubscribe/" + unsubscribe_token(job_id)
    stop_text = "یاد دہانیاں بند کریں" if language == "ur" else "Unsubscribe"
    sender = formataddr((" ".join(business.split()), settings.mail_from))
    text = f"{body}\n\n{stop_text}: {link}"
    direction = ' dir="rtl" lang="ur"' if language == "ur" else ""
    html = (f'<div{direction} style="font-family:Arial,sans-serif;font-size:15px;line-height:1.7;max-width:560px">'
            f'{escape(body).replace(chr(10), "<br>")}'
            f'<p style="font-size:12px;color:#667"><a href="{escape(link)}">{stop_text}</a></p></div>')
    headers = {"List-Unsubscribe": f"<{link}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    deliver = send_resend if settings.mail_provider == "resend" else send_smtp
    return deliver(job_id, attempt, sender, reply_to, email, subject, text, html, headers)


def send_smtp(job_id, attempt, sender, reply_to, email, subject, text, html, headers):
    message = EmailMessage()
    message_id = f"<{job_id}.{attempt}@remindwell>"
    message["From"], message["To"], message["Subject"] = sender, email, subject
    message["Reply-To"], message["Message-ID"] = reply_to, message_id
    for name, value in headers.items():
        message[name] = value
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    # Step 1: connect and log in. Nothing has been sent yet, so every failure here is safe.
    client = None
    try:
        if settings.smtp_port == 465:
            client = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=ssl.create_default_context())
        else:
            client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
            client.starttls(context=ssl.create_default_context())
        client.login(settings.smtp_user, settings.smtp_password)
    except smtplib.SMTPAuthenticationError:
        client.close()
        return "setup", None, "The mail account refused the login. Check SMTP_USER and SMTP_PASSWORD"
    except (smtplib.SMTPException, OSError):
        if client:
            client.close()
        return "retry", None, "Could not connect to the mail server"
    # Step 2: send. A clear answer is trusted; silence is "unknown".
    try:
        client.send_message(message)
        return "accepted", message_id, "Accepted by the mail server; delivery is not confirmed"
    except smtplib.SMTPRecipientsRefused as exc:
        code = next(iter(exc.recipients.values()))[0]
        return ("retry" if 400 <= code < 500 else "failed"), None, f"The mail server refused this address (code {code})"
    except smtplib.SMTPResponseException as exc:
        temporary = 400 <= exc.smtp_code < 500
        return ("retry" if temporary else "failed"), None, f"The mail server refused the email (code {exc.smtp_code})"
    except (smtplib.SMTPException, OSError, ValueError):
        return "unknown", None, "The connection broke during sending, so the email may or may not have left"
    finally:
        client.close()


def send_resend(job_id, attempt, sender, reply_to, email, subject, text, html, headers):
    try:
        response = httpx.post(
            "https://api.resend.com/emails", timeout=10,
            headers={"Authorization": "Bearer " + settings.resend_key, "Idempotency-Key": "remindwell/" + job_id},
            json={"from": sender, "to": [email], "reply_to": reply_to, "subject": subject,
                  "text": text, "html": html, "headers": headers,
                  "tags": [{"name": "job_id", "value": job_id}]})  # returned in every event
        if response.status_code in (401, 403):
            return "setup", None, "The mail provider refused our account. Check RESEND_API_KEY and the sending domain"
        if response.status_code == 429:
            if "quota" in response.text:
                return "setup", None, "The mail provider's sending quota is used up"
            return "retry", None, "The provider asked us to slow down"
        if response.status_code == 409:  # this key was already used, so an earlier request did arrive
            return "unknown", None, "The provider is already handling this email"
        if 400 <= response.status_code < 500:
            return "failed", None, f"The provider refused the email (HTTP {response.status_code})"
        provider_id = response.json().get("id") if response.status_code < 300 else None
        if provider_id:
            return "accepted", provider_id, "Accepted by the provider; delivery is not confirmed yet"
    except httpx.ConnectError:
        return "retry", None, "Could not connect to the mail provider"
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    return "unknown", None, "No clear answer from the provider, so the email may or may not have left"
