"""MODULE 4a - The AI connection. The only file that talks to an AI company."""
import json
import logging

import httpx

from .config import settings

log = logging.getLogger("remindwell.ai")


class SlowDown(Exception):
    """The AI company says we have asked too often. 'seconds' is how long it wants us to wait."""
    def __init__(self, seconds):
        super().__init__("AI rate limit")
        self.seconds = seconds


def enabled():
    return bool(settings.ai_key)


def label():
    return settings.ai[1]


def ask_json(system, user):
    """Send one question to the AI and return its JSON answer as a dict, or None if anything fails.

    Raises SlowDown when the limit is reached, because waiting is better than giving up.
    """
    url, model, extras = settings.ai
    try:
        response = httpx.post(
            url + "/chat/completions",
            headers={"Authorization": "Bearer " + settings.ai_key},
            json={"model": model, **extras, "messages": [{"role": "system", "content": system},
                                                         {"role": "user", "content": user}]},
            timeout=14 if settings.serverless else 45)
        if response.status_code == 429:
            try:
                seconds = float(response.headers.get("retry-after", 20))
            except ValueError:
                seconds = 20
            log.warning("AI limit reached; asked to wait %.0f seconds", seconds)
            raise SlowDown(max(5, seconds))
        if response.status_code >= 400:
            # The status is enough to diagnose, for example 401 means a wrong key.
            log.warning("AI request refused with HTTP %s", response.status_code)
            return None
        text = response.json()["choices"][0]["message"]["content"]
        # Models sometimes wrap JSON in extra words or ``` marks, so keep only the {...} part.
        answer = json.loads(text[text.index("{"):text.rindex("}") + 1])
        return answer if isinstance(answer, dict) else None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        log.warning("AI request failed: %s", type(exc).__name__)
        return None
