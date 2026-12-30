# Module 1: Settings

**Files:** `remindwell/config.py`, `.env.example`

**Job:** read keys, passwords and options from outside the code.

**Why:** code goes to GitHub, and a password there can be stolen. The same code also runs in two places with different values.

| | Your computer | Online |
| --- | --- | --- |
| Values live in | the `.env` file | Vercel, Environment Variables |
| Database | SQLite, one file | Neon PostgreSQL |

## The important parts

- **`read(name, default)`** gets one value. The default is always the safe choice: `SEND_MODE` is `simulation` if you forget it.
- **`AI_PRESETS`** lists four AI companies. All accept the same kind of request, so only the address and model name differ.
- **`find_ai_provider()`** sees that a key starting with `gsk_` belongs to Groq, so you only set one value.
- **`validate()`** runs at startup. If something is missing, the app stops with a clear message. That is better than failing later with 500 emails waiting.

## Keep keys safe

Never paste a key in a chat, an email, a screenshot or the code. If it happens, delete the key on the company's website and make a new one. A deleted key is useless to a thief.

## Try it

```powershell
$env:SEND_MODE='live'; .\.venv\Scripts\python.exe -c "from remindwell.config import settings; settings.validate()"; Remove-Item Env:SEND_MODE
```

If you have no mail password set, the last line says what is missing.

## Check yourself

1. Why is `simulation` the default and not `live`?
2. Why are there two files, `.env` and `.env.example`?
