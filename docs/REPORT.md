# Report: from design to working service

| What was asked for | Where to find it |
| --- | --- |
| Link | https://remindwell-ai-reminder.vercel.app |
| Code | https://github.com/imaduddin005/remindwell-ai-reminder (private, shared by invitation) or the zip file |
| Instructions to run it | [README.md](../README.md) |
| Report | This page |

To try it: open the link, create an account (no code needed), upload the sample file from the Customers page, create a campaign, read the emails and approve them.

## What I built

A complete web application with a database, customer upload, AI-written emails, sending and a results screen:

- **Accounts.** Each business sees only its own data.
- **Customers.** CSV or Excel upload, or typing one customer. Every row is checked and bad rows show a reason.
- **AI writing.** A different email per customer, in English or Urdu, based on their situation (for example "slightly late" or "long overdue"). Code checks the text and falls back to a safe template.
- **Approval.** A person reads, edits or rewrites emails. Nothing is sent before approval.
- **Sending.** At the chosen time (on free hosting it can start up to about 30 minutes late), inside the business's hours, in fair turns between businesses, with a daily limit, safe retries, pause, cancel and unsubscribe.
- **Results.** The state and history of every email, filters, an Excel export and an activity log.

## Where each part is hosted, and why

| Part | Hosted on | Why |
| --- | --- | --- |
| Screens and API | Vercel | Free, runs Python, gives a secure link |
| Database | Neon PostgreSQL | Free and permanent. Vercel cannot keep files, and Render's free database expires after 30 days |
| Background work | Vercel Schedules and the open campaign page | Free hosting cannot run a worker all the time |
| AI writing | Groq | Free plan and fast answers |
| Code | GitHub | Keeps every version |

I also considered Render for everything, but its free service sleeps after 15 minutes without visitors, which would stop the worker too.

## The design's requirements in this version

| Area in the design | In this version | Not in this version |
| --- | --- | --- |
| Accounts | Register, sign in, separate data for each business | Business verification, staff roles, own sending domain |
| Customer intake | CSV and Excel, every row checked, errors explained, blocked list | |
| Campaign | Instruction, type, language, send time, preview, approve, pause, cancel | |
| AI writing | Different emails in English and Urdu, safe template if the AI fails | |
| Sending | Schedule, safe retries, stop if paid or cancelled, unsubscribe | Real delivery is built but not switched on |
| Results | State and history of every email, export, a person can resolve problems | |
| Platform | Daily limit per business, activity log, pause all sending | Automatic pause of risky businesses |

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
| Amazon SES | Gmail or Resend, behind one function | New SES accounts are restricted until Amazon approves them. Gmail needs only an app password |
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

Still to do before real use: switch on real email and test it with a real inbox, ask a native Urdu speaker to review the emails, and check privacy and email laws.
