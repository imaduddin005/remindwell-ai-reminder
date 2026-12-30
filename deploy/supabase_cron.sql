-- Run in the Supabase SQL editor after enabling pg_cron and pg_net.
-- Add these two secrets in Supabase Vault first:
-- remindwell_url     https://YOUR-PROJECT.vercel.app
-- remindwell_cron    same value as Vercel CRON_SECRET
-- Do not paste the secret itself into this file or commit it.
create extension if not exists pg_cron;
create extension if not exists pg_net;

select cron.schedule(
  'remindwell-worker',
  '* * * * *',
  $job$
  select net.http_post(
    url := (select decrypted_secret from vault.decrypted_secrets where name = 'remindwell_url' limit 1) || '/internal/tick',
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'remindwell_cron' limit 1)
    ),
    body := '{}'::jsonb,
    timeout_milliseconds := 60000
  );
  $job$
);
