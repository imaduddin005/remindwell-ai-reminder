# Short implementation report

## What was built

Remindwell is a working first-version web application with business accounts, CSV and Excel intake, validation, personalized English and Urdu drafts, human approval, scheduling, a database-backed worker, delivery results, CSV export, unsubscribe links, blocked addresses and an activity log.

The application supports a safe simulation mode and optional OpenAI and Resend integrations. It runs locally with SQLite and is configured for PostgreSQL. A Render configuration and a Vercel/Supabase free-tier preview configuration are included.

## Design changes

The original report proposed AWS Fargate, RDS, S3, SES and SNS/SQS. This version uses a single FastAPI application with a small browser interface and a database-backed worker. Render is simpler for a first deployment and keeps the web app and database together. Resend provides an email API and signed events. The database retains validated rows, and raw uploads are not retained.

For a preview without Render's card verification, the application also supports Vercel with Supabase PostgreSQL and a scheduled worker endpoint. This introduces short, periodic worker runs and limits throughput.

The worker preserves the report’s conservative rule for uncertain sends. It records an attempt before calling the provider and does not automatically resend ambiguous requests. It also uses a stable provider idempotency key. The report’s proposed 200-business throughput and availability targets have not been demonstrated.

## Deliberately deferred

Staff roles, self-service domain verification, per-business sender identities, billing, automated capacity booking, large-scale AI batches, advanced fairness and rate coordination, formal retention/deletion workflows, high availability, production monitoring and backup restoration exercises are outside this first version. They require additional infrastructure, operational controls and testing.

The operator controls one sending identity and invitation code. Production use needs verified domain configuration, privacy and email-law review, native Urdu review, provider account setup, monitoring, backups and a load test. The free Render preview can sleep and its free database expires after 30 days. It is intended for evaluation.

## Verification

Automated tests exercise imports, campaign creation and deduplication, editing, approval, simulated sending, tenant isolation, CSRF, unsubscribe, uncertain sends and event ordering. Real provider delivery and hosted deployment require external credentials and have not been verified in this workspace.
