# Remindwell

A modular reminder service for importing customers, preparing English or Urdu emails, approving campaigns, scheduling sends and viewing results.

## Start locally on Windows

Install Python 3.12, then open PowerShell in this folder.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn remindwell.web:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open [http://localhost:8000](http://localhost:8000). Keep that terminal running. In a second PowerShell window, open the same folder and start the worker.

```powershell
.\.venv\Scripts\python.exe -m remindwell.worker
```

For macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/python` in place of the Windows interpreter path. Run the same module commands from the project folder.

## Try the workflow

1. Create a business account. Choose the business timezone.
2. Open Customers and download the sample CSV. Upload it and inspect the validation results.
3. Create a campaign, choose the list and send time, and enter writing instructions.
4. Wait for the worker to prepare drafts. Review or edit the messages, then approve.
5. Open the campaign to see each result and export the CSV. Activity contains the action history.

The default mode simulates sending. It creates records without sending email. Without an OpenAI key, the writer uses labelled templates. The business timezone controls the 08:00–20:00 sending window, so a campaign may wait until morning.

## Configure integrations

Copy `.env.example` to `.env` and edit it locally. Never commit the file.

- Set `OPENAI_API_KEY` to enable AI writing. Customer names and email addresses are filled in locally. Keep personal data out of campaign instructions.
- Real sending requires `SEND_MODE=live`, a verified Resend sending identity, `RESEND_API_KEY`, `MAIL_FROM`, `RESEND_WEBHOOK_SECRET` and a public HTTPS `PUBLIC_URL`. See [hosting and live setup](docs/HOSTING.md).
- Local development defaults to SQLite. Set `DATABASE_URL` to use PostgreSQL. Production mode requires PostgreSQL, a strong `APP_SECRET` and a `SIGNUP_CODE`.

## Test

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests use a temporary database and simulated sending. Live provider delivery and hosted deployment need separate verification.

## Learn the project

Read [the module-by-module learning guide](docs/LEARNING_GUIDE.md) for the architecture, file walkthrough and exercises. The [short report](docs/REPORT.md) explains decisions and deferred work.

| Folder | Purpose |
| --- | --- |
| `remindwell/` | API, database models, security, importer, writer and worker |
| `static/` | Browser screens, styling and sample customer file |
| `tests/` | Automated workflow and safety tests |
| `docs/` | Learning, hosting and implementation notes |
| `render.yaml` | Free Render preview configuration |

## Hosting status

The Render configuration is ready to use. A public URL has not been created because this workspace has no connected hosting account or Git repository. Follow [the hosting guide](docs/HOSTING.md) to publish the preview. A free preview can sleep and its database expires after 30 days. Use paid always-on services and a persistent database for continuous scheduling.
