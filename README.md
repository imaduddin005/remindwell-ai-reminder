# Remindwell: AI reminder service

A business uploads its customers and writes a short instruction. AI writes a different English or Urdu reminder for each customer. A person approves the emails, the service sends them on time, and a screen shows what happened to each one.

- **Live app:** https://remindwell-ai-reminder.vercel.app
- **Understand everything, step by step:** the [understand](understand/README.md) folder
- **Report (what was built, left out and changed):** [docs/REPORT.md](docs/REPORT.md)
- **Hosting:** [docs/HOSTING.md](docs/HOSTING.md)

## Use the live app

1. Open the link and choose **Create account**. The invitation code is optional. The online app currently runs in practice mode for everyone: every step works, but the last step is simulated and no real email is sent.
2. Open **Customers**. Upload the sample CSV from that page, or type one customer.
3. Choose **Create campaign**, write an instruction such as "Warm and brief", and pick a send time.
4. Read the emails. Edit or rewrite any of them, then choose **Approve and schedule**.
5. Watch the results on the same screen, or export them to Excel.

Emails are sent only during the hours in **Settings** (08:00 to 20:00 at first). Testing at night? Set them to 00:00 and 24:00.

## Run it on your computer

You need Python 3.12. In PowerShell, inside the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn remindwell.web:app --port 8000
```

Open http://localhost:8000. The database (SQLite) and the background worker start by themselves.

On macOS or Linux, use `python3` and `.venv/bin/python` instead.

### Turn on AI writing

Create a free Groq key at https://console.groq.com/keys, put it in `.env` as `AI_API_KEY=...`, and restart. A Groq key is recognised by itself. For another company, also set `AI_PROVIDER` to `gemini`, `claude` or `openai`.

### Turn on real sending

In `.env`, set `SEND_MODE=live`, `SMTP_USER` (your Gmail address) and `SMTP_PASSWORD` (a Gmail **app password**, not your normal password). Restart. Addresses at example.com are always simulated.

## Run the tests

```powershell
.\.venv\Scripts\python.exe scripts\run_tests.py
```

The tests use a temporary database. They never contact an AI company or send an email.

## Customer file columns

| Column | Needed | Example |
| --- | --- | --- |
| `email` | yes | amina@example.com |
| `name` | yes | Amina Khan |
| `reference` | this or `due_date` | INV-1001 |
| `due_date` | this or `reference` | 2027-01-31 |
| `amount`, `currency` | no, but together | 12500, PKR |
| `language` | no, English if empty | en or ur |

CSV or Excel (.xlsx), up to 5 MB and 5,000 rows.
