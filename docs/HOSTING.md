# Hosting Remindwell

## Recommended first preview

Render hosts the web screen and API, with Render PostgreSQL holding persistent data. The included `render.yaml` describes a free preview with an embedded worker. It avoids maintaining a separate frontend deployment. Render’s free web services can spin down after inactivity and free PostgreSQL expires after 30 days. Scheduled work may be delayed while the service sleeps. Use synthetic data for this preview.

The Blueprint requires a Git repository connected to your Render account. No repository or Render account is configured by this project. Review the proposed resources and plans in Render before applying them.

1. Put the project files in a private Git repository. Exclude `.env`, `.venv`, databases and any customer files. The included `.gitignore` covers common local files.
2. Sign in to Render and connect the repository. Create a Blueprint from `render.yaml`.
3. Review the free plans and create the resources. Leave `SEND_MODE=simulation`. An OpenAI API key is optional. With no key the app uses templates.
4. Open the web service’s HTTPS URL after deployment. In Render’s environment settings, find the generated `SIGNUP_CODE`. Use it to create your business account. Keep the code private.
5. Check `/health`, import the sample CSV and run the workflow. The Render URL is the link to share with authorized users.

Render automatically provides the web service’s public URL. If using a custom domain, set `PUBLIC_URL` to its HTTPS origin and ensure all services use the same value.

## Reliable hosting for real use

For continuous scheduling, select paid always-on web and background worker services and a paid PostgreSQL instance. This creates recurring costs. Review current prices in Render before committing. Use a separate staging environment and restrict database public access.

Use the same source repository for both services. The web start command is

```text
uvicorn remindwell.web:app --host 0.0.0.0 --port $PORT --no-access-log
```

The worker start command is

```text
python -m remindwell.worker
```

Set these values identically in both services where applicable.

| Variable | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `DATABASE_URL` | Private PostgreSQL connection URL |
| `APP_SECRET` | Same random secret of at least 32 characters |
| `SIGNUP_CODE` | Same private invitation code |
| `PUBLIC_URL` | Full public HTTPS web origin |
| `EMBEDDED_WORKER` | `false` |
| `SEND_MODE` | `simulation` until live setup is complete |
| `OPENAI_API_KEY` | Optional server-side API key |
| `OPENAI_MODEL` | Model available to your account |
| `SEND_INTERVAL_SECONDS` | Start at `1` and respect provider limits |

Run exactly one sending worker for this version. The database claims protect jobs, while the sending interval is per worker. A separate shared rate limiter is needed before running multiple senders.

## Enable real delivery

1. Create a Resend account and verify a sending domain. Configure the DNS records requested by the provider.
2. In Resend, configure a webhook pointing to `https://YOUR-APP/webhooks/resend`. Select sent, delivered, bounced and complained events.
3. Store `RESEND_API_KEY`, `MAIL_FROM` and `RESEND_WEBHOOK_SECRET` in the hosting environment. `MAIL_FROM` must use the verified identity. Keep these secrets out of source control.
4. Set `PUBLIC_URL` to the actual HTTPS origin. Set `SEND_MODE=live` on both services and restart them. Test with an address you control and verify the unsubscribe link and webhook result.
5. Review the sending domain, consent, provider limits, monitoring and backup settings before inviting real businesses.

See the official [Render deployment guide](https://render.com/docs/deploy-fastapi), [Render free limits](https://render.com/docs/free), [Resend webhook verification](https://resend.com/docs/webhooks/verify-webhooks-requests), and [OpenAI structured outputs](https://platform.openai.com/docs/guides/structured-outputs).

## Operational limits

The initial schema is created automatically. Future schema changes require a reviewed migration process before deployment. Do not point a new version at a live database without a backup and migration plan.

If an email is `unknown`, check the provider dashboard. This version allows closing the record without resending. An event received before the provider ID is saved is retained and applied after the ID is saved. A crash before the provider ID is saved may require manual investigation.
