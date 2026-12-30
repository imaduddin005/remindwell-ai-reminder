# Learn Remindwell, one module at a time

Remindwell is a reminder workspace. A business imports a customer list, chooses a reminder type and time, reviews the generated messages, and schedules them. A worker processes the approved messages and records the result for each one.

## Start with the big picture

```text
Browser screens
     |
     | HTTPS requests
     v
FastAPI web app ---- PostgreSQL database
                         |       ^
                         v       |
                    Worker ------+
                     |    |
                     |    +---- Resend (optional live email)
                     +--------- OpenAI (optional writing)

Resend signed webhooks ------> Web app ------> Database
```

The browser never receives provider keys. The database holds the campaign and individual job states. The worker reads those states and records changes. Local development uses SQLite for convenience. Hosting uses PostgreSQL.

## Module 1 — Configuration and startup

Read `remindwell/config.py`, `remindwell/db.py`, and `.env.example`.

Configuration comes from environment variables. `APP_ENV=production` requires a strong secret, an invitation code, a public HTTPS URL, and PostgreSQL. `SEND_MODE=simulation` is the default. The database module creates tables on first startup and uses a PostgreSQL lock to avoid two services creating them at once.

Try starting the web app and opening `/health`. This endpoint checks the database connection. The web app serves the screens and the API from the same address.

## Module 2 — Accounts and data isolation

Read `remindwell/security.py`, `remindwell/models.py`, and the account routes in `remindwell/web.py`.

Registration creates a business and its owner. Passwords are hashed using scrypt. The browser receives a random, HTTP-only session cookie. Only a hash of the session token is stored in the database. Changes also require a CSRF token, which helps prevent another site from making changes using your session.

Each business-owned record has a business ID. API routes check ownership before reading or changing it. This first version uses application-level checks. PostgreSQL row-level security and staff roles remain future work.

## Module 3 — Customer intake

Read `remindwell/importer.py` and the upload routes.

The importer accepts CSV and XLSX files up to 5 MB and 5,000 data rows. It checks required columns, email syntax, ISO dates, amounts, currency, language, duplicate rows and unsafe spreadsheet formulas. Each row is stored with its validation result. Invalid rows stay visible for review and cannot become jobs.

Download the sample from Customers. Try changing an email to an invalid value, then upload it again. The review screen shows the reason. Correct your file and import a new list when needed.

Columns are `email`, `name`, `reference`, `due_date`, `amount`, `currency`, and `language`. Email and name are required. Each row also needs a reference or due date. Amount requires a three-letter currency. Use `en` or `ur` for language. Dates use `YYYY-MM-DD`. The active Excel worksheet is read.

## Module 4 — Campaigns and duplicate protection

Read `remindwell/work.py`, especially `reminder_key`, `create_campaign`, and `refresh_campaign`.

A campaign creates one job for every valid customer. The reminder key combines the normalized email, reminder type, reference or name and due date, and the scheduled day in the business timezone. A database unique constraint prevents the same key from being created again for that business. A repeated request key also returns the original campaign.

Duplicate and blocked rows receive a visible skipped state. A cancelled campaign retains its keys to prevent accidental repeats. Choose a different scheduled day only when a new reminder is genuinely appropriate.

## Module 5 — Writing and review

Read `remindwell/writer.py` and `write_one` in `remindwell/work.py`.

With an OpenAI key, the writer requests a structured subject and body. The model receives the campaign instruction, type, language and a variation hint. The application inserts the customer name and factual fields afterward. The writer checks the response and retries once before using a labelled English or Urdu template. With no key, it uses templates immediately.

The checks catch some unsafe content and formatting problems. They cannot prove that every sentence is accurate or appropriate. Review the messages, especially Urdu, before approval. The edit screen lets you change an individual draft. Do not put customer information in the writing instruction.

## Module 6 — Scheduling and sending

Read `claim_send`, `send_one`, `provider_send`, and `remindwell/worker.py`.

The worker has a writing loop and a sending loop. It claims work in the database, checks the campaign, block list, expiry and local quiet hours, then records a send attempt before calling the provider. Business sending is limited to 100 attempts per local day. The worker sends only between 08:00 and 20:00 in the business timezone. Campaigns expire 48 hours after their scheduled time.

Simulation creates a `simulated` result and sends nothing. Live mode calls Resend with a stable idempotency key. A definite rate-limit response can be retried with a delay. A timeout, server error or crash during sending becomes `unknown` and is never automatically sent again. Check the provider before deciding what to do with an unknown result.

Pause a scheduled campaign or pause all sending from Activity. Mark an unsent reminder paid or resolved to skip it. A message already in flight may still be accepted by the provider.

## Module 7 — Results and unsubscribe

Read the webhook and unsubscribe routes in `remindwell/web.py`, plus `apply_events` and `add_block` in `remindwell/work.py`.

Accepted means the provider accepted the request. Delivered means a signed provider event reported delivery. Bounce and complaint events block the address for that business. Repeated events are ignored and late events cannot move a delivered job back to accepted.

Live emails include a signed unsubscribe link. The recipient confirms on the page, which blocks future reminders from the business. The Customers screen also supports manual blocking. Campaign results can be downloaded as CSV. Activity records user actions.

## Module 8 — Screens

Read `static/index.html`, `static/app.css`, and `static/app.js`.

HTML provides the page shell, CSS controls the responsive layout, and JavaScript requests data from the API and renders the screens. The app uses the same origin as the API, so a separate frontend deployment is unnecessary.

## Module 9 — Tests and hosting

Read `tests/test_service.py`, `render.yaml`, and `docs/HOSTING.md`.

Run `python -m unittest discover -s tests -v`. The tests use a temporary SQLite database and simulated providers. They cover the main workflow and important failure cases. Test live integrations with a dedicated test account and approved test recipients before using real customer data.

## Suggested learning exercise

1. Run the web app and worker locally.
2. Create a business, then import the sample CSV.
3. Create a campaign and watch its status change from writing to waiting approval.
4. Edit one draft, approve the campaign and inspect the results.
5. Export the results and inspect Activity.
6. Create the same reminder again for the same date and observe the skipped records.

If the scheduled time falls outside business hours, sending waits for the next allowed period. Set the business timezone carefully when registering.
