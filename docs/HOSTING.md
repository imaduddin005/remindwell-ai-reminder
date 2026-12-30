# Hosting

## What runs where, and why

| Part | Where | Why |
| --- | --- | --- |
| Screens and API | Vercel | Free, gives an HTTPS link, and runs Python without a server to look after |
| Database | Neon PostgreSQL | Free with no expiry date. Render's free database is deleted after about a month |
| Background work | Vercel Schedules, plus the open campaign page | A free host cannot keep a worker running. The schedule runs every 15 minutes, and an open campaign page asks for work every few seconds |
| AI writing | Google Gemini | Has a free tier, and can be swapped for Claude or OpenAI with one setting |
| Email | Gmail (SMTP) or Resend | Gmail needs no domain. Resend needs a domain but reports delivery and bounces |

Render was the other candidate. Its free web service sleeps after 15 minutes without visitors, which would also stop its worker.

## Publish a new version

GitHub holds the code, but pushing does not publish it. From the project folder:

```powershell
npx vercel deploy --prod
```

The first time, sign in and link the folder to the `remindwell-ai-reminder` project. To publish on every push instead, connect the repository in Vercel under Settings → Git.

## Settings in Vercel

Project → Settings → Environment Variables → Production. **Redeploy after changing any of them.**

| Name | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `SERVERLESS` | `true` |
| `DATABASE_URL` | Added by the Neon integration |
| `APP_SECRET` | 32+ random characters. Changing it signs everyone out and breaks old unsubscribe links |
| `CRON_SECRET` | A different 32+ random characters |
| `SIGNUP_CODE` | The invitation code that unlocks real sending |
| `PUBLIC_URL` | `https://remindwell-ai-reminder.vercel.app` |
| `AI_PROVIDER` | `gemini`, `claude` or `openai` |
| `AI_API_KEY` | The key from that company |
| `SEND_MODE` | `simulation`, or `live` for real email |
| `SMTP_USER`, `SMTP_PASSWORD` | Gmail address and app password, when `SEND_MODE=live` |

Create random values with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

For Resend instead of Gmail, set `RESEND_API_KEY`, `MAIL_FROM` and `RESEND_WEBHOOK_SECRET`, and add a webhook to `/webhooks/resend` for the sent, delivered, bounced and complained events.

## Limits to know

- With no campaign page open, work can start up to about 30 minutes late: the schedule runs every 15 minutes and Vercel may delay a run by up to 15 more.
- Work is done in short turns, one at a time for all businesses. This suits a demo and small businesses, not the million emails a day in the design.
- Gmail limits how many emails an account may send in a day (about 500). The app allows each business 100.
- On the free tier, Google may use the text sent to it to improve its products. The app sends no customer details, but the business's own instruction is sent, so keep private information out of it.
- To grow: run `python -m remindwell.worker` on an always-on server against the same database, and turn the schedule off.

## If something is wrong

| What you see | What to check |
| --- | --- |
| "template (AI text unavailable)" | The AI key or its limit. The Vercel log shows the code: 401 or 403 is a wrong key, 429 is a reached limit, 404 is a wrong model name |
| "The mail account refused the login" | `SMTP_PASSWORD` must be an app password, and 2-Step Verification must be on |
| Emails stay "ready" after approval | Sending hours in Settings, "Pause all sending" in Activity, or the send time |
| The site shows an error after a deploy | A missing setting. The Vercel log names it |
