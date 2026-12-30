# Free preview on Vercel and Supabase

This option keeps the existing FastAPI app and PostgreSQL database. Vercel serves the web app. Supabase provides PostgreSQL and a scheduled job that calls a protected worker endpoint. It is intended for a personal, noncommercial preview.

Vercel Hobby and Supabase Free have usage limits. Supabase free projects may pause after inactivity. The worker runs in short batches about once a minute, so large campaigns take longer. Hosting availability and plan rules can change. Review the signup screens before accepting terms or adding any payment method.

## Set up

1. Create a free Supabase project. Save the transaction-pooler PostgreSQL connection string privately, with SSL enabled. Use the database password chosen for that project.
2. Import the private GitHub repository into Vercel. Select the FastAPI framework preset and the Hobby plan if eligible.
3. Add the environment variables below in Vercel. Generate independent random values for the three secrets. Keep them private.
4. Deploy and open the production URL. Check the health endpoint.
5. In Supabase Vault, add secrets named `remindwell_url` and `remindwell_cron`. The first is the exact HTTPS production origin, without a trailing slash. The second matches Vercel’s `CRON_SECRET`.
6. Run `deploy/supabase_cron.sql` in the Supabase SQL editor. Confirm the job is active in Cron. The SQL stores only secret names in the scheduled command.
7. Set `SIGNUP_CODE` privately when creating a business account. Import the sample and test a simulated campaign. The next scheduled tick writes drafts and processes approved jobs.

## Environment variables

| Name | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `SERVERLESS` | `true` |
| `EMBEDDED_WORKER` | `false` |
| `DATABASE_URL` | Supabase PostgreSQL transaction-pooler URL with `sslmode=require` |
| `APP_SECRET` | Random secret of at least 32 characters |
| `SIGNUP_CODE` | Private random invitation code |
| `CRON_SECRET` | Different random secret of at least 32 characters |
| `PUBLIC_URL` | Exact HTTPS production origin |
| `SEND_MODE` | `simulation` |
| `OPENAI_API_KEY` | Optional server-side key |

To generate secrets locally, run `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Never commit secrets or paste database passwords into a public issue.

## Live email

The preview sends no real email. For live delivery, configure a verified Resend domain, a signed webhook at `/webhooks/resend`, and the Resend environment variables described in [hosting](HOSTING.md). Review consent, sender identity, costs and provider limits first.

## Operational notes

The scheduled endpoint requires the bearer secret and uses a database lease to prevent overlapping ticks. Each invocation processes at most five writing and sending steps within a short time budget. An interrupted invocation leaves uncertain sends for review. The local worker remains available for development and always-on hosting.

The free preview is unsuitable for production delivery guarantees. Monitor cron history, database limits, errors and provider events. For high volume, use dedicated workers and a shared rate limiter.

Official references include [Vercel FastAPI](https://vercel.com/docs/frameworks/backend/fastapi), [Supabase Cron](https://supabase.com/docs/guides/cron/quickstart), and [Supabase pg_net](https://supabase.com/docs/guides/database/extensions/pg_net).
