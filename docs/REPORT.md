# Report: from design to working service

## What I built

A complete web application, online at https://remindwell-ai-reminder.vercel.app:

- **Accounts.** Each business sees only its own data.
- **Customers.** CSV or Excel upload, or typing one customer. Every row is checked and bad rows show a reason.
- **AI writing.** A different email per customer, in English or Urdu, based on their situation (for example "slightly late" or "long overdue"). Code checks the text and falls back to a safe template.
- **Approval.** A person reads, edits or rewrites emails. Nothing is sent before approval.
- **Sending.** On time, inside the business's hours, in fair turns between businesses, with a daily limit, safe retries, pause, cancel and unsubscribe.
- **Results.** The state and history of every email, filters, an Excel export and an activity log.

## What I kept from the design

- PostgreSQL is both the database and the queue, so a job and its status can never disagree.
- "AI writes the words, code writes the facts." Names, emails, dates and amounts are never sent to the AI.
- The same reminder cannot be created twice, because a unique key in the database refuses it.
- The state "sending" is saved before the provider is called. If the answer is unclear, the email becomes "unknown" and is never resent automatically. A person decides.

## What I changed, and why

| Design | Now | Reason |
| --- | --- | --- |
| AWS (Fargate, RDS) | Vercel and Neon | Free, quick to set up, and enough for a first version |
| Always-running workers | Short turns, started by a schedule or an open page | Free hosting stops idle programs |
| Amazon SES | Gmail or Resend, behind one function | SES starts restricted and needs a domain. Gmail needs only an app password |
| Overnight AI batches | Five emails per live request | Results in seconds, and fewer requests on a free plan |
| One AI company | Groq by default; Gemini, Claude or OpenAI by one setting | All four accept the same request format |
| Files kept in S3 | Rows saved in the database, file not kept | One less system and less private data stored |
| Row-level security | Every route checks the owner | Simpler. The database rule should be added before real customers |
| Verify each business | Practice mode, with a code to unlock real email | Anyone can try the link, but strangers cannot send email from it |

## What I left out, and why

- **Real email delivery is built but not switched on.** The online app runs in practice mode: it does every step and records the result, but the last step is simulated. The Gmail and Resend code was tested only with pretend mail servers, so no real email has been sent yet. Switching it on needs a mail account and three settings, listed in [HOSTING.md](HOSTING.md).
- **Staff roles, billing, each business's own sending domain:** not needed to prove the main idea.
- **Booking check and the 200-business scale:** needs paid servers and a load test. I have not shown that this version reaches the design's volume targets.
- **Payment links:** a wrong or fake link is dangerous before businesses are verified.
- **Automatic deletion after 90 days, backup drills, alerts:** needed before real customers, not for a first version.

## How it was checked

- 28 automated tests cover upload, AI text checks, privacy of the AI request, mail failures, retries, fair turns, sending hours, duplicates, separation of businesses and a 5,000-row list.
- The full workflow was run in a browser against a PostgreSQL engine in the same mode as the online version.

- Real emails were written by Groq on the live site and read by hand. This found an Urdu email that wrongly said a late payment had arrived, and the AI's instructions were corrected.

Still to do before real use: switch on real email and test it with a real inbox, a native Urdu speaker should review the emails, and privacy and email laws should be checked.
