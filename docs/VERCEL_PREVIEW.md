# Free preview on Vercel and Neon

Vercel serves the FastAPI web application. Neon provides PostgreSQL. Vercel Schedules calls a protected worker endpoint every 15 minutes. This preview is intended for a personal, noncommercial project.

Vercel Schedules is in public beta. Hobby schedules have a 15-minute jitter window and a monthly run limit. Processing can be delayed, and each run has a short time budget. Use the Prepare drafts now button for immediate draft preparation. Real delivery requires an appropriately configured provider and a more reliable worker for production.

## Setup

1. Import the private GitHub repository into Vercel. Use the FastAPI preset and the Hobby plan if eligible.
2. In the project’s Storage tab, add the Neon native integration and choose its Free plan. Connect the database to this project. The app accepts `DATABASE_URL` or `POSTGRES_URL`.
3. In Vercel’s environment settings, set the variables below for Production. Generate separate random values for each secret.
4. Redeploy after changing environment variables. Open the production URL and check `/health`.
5. Check Vercel’s Schedules view for `remindwell-worker`. Use a manual run to verify it can call the protected endpoint.
6. Use the private `SIGNUP_CODE` to create a business account. Import the sample and test a simulated campaign.

## Environment variables

| Name | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `SERVERLESS` | `true` |
| `DATABASE_URL` | Injected by Neon, or use its `POSTGRES_URL` |
| `APP_SECRET` | Random secret of at least 32 characters |
| `SIGNUP_CODE` | Private random invitation code |
| `CRON_SECRET` | Different random secret of at least 32 characters |
| `PUBLIC_URL` | Exact HTTPS production origin |
| `SEND_MODE` | `simulation` |
| `OPENAI_API_KEY` | Optional server-side key |

Generate each secret locally with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Keep secrets out of source control.

## Live email

The preview sends no real email. Live delivery needs a verified Resend domain, a signed webhook at `/webhooks/resend`, and the Resend variables described in [hosting](HOSTING.md). Review consent, sender identity, costs and provider limits first.

## Operational notes

The scheduled endpoint requires the bearer secret and uses a database lease to prevent overlapping ticks. An interrupted invocation leaves uncertain sends for review. The local worker remains available for development and always-on hosting.

Monitor schedule history, database limits, errors and provider events. For high volume, use dedicated workers and a shared rate limiter.

Official references include [Vercel FastAPI](https://vercel.com/docs/frameworks/backend/fastapi), [Vercel schedule limits](https://vercel.com/docs/schedules/limits), and [Neon on Vercel](https://vercel.com/marketplace/neon).
