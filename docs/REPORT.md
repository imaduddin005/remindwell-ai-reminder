# RemindWell: Short Report

- **Link:** https://remindwell-ai-reminder.vercel.app
- **Code:** https://github.com/imaduddin005/remindwell-ai-reminder (private, shared by invitation)
- **How to run it:** [README.md](../README.md)

**To try it:** create an account (no code needed), upload the sample file from the Customers page, create a campaign, read the emails and approve them. Emails go out only from 8:00 to 20:00. To test at any hour, choose 00:00 to 24:00 in Settings.

**Please note:** the online app is in practice mode. Every step works, but the last step is simulated, so no real email is sent.

## 1. What I built

- **Accounts:** each business sees only its own data.
- **Customer upload:** CSV, Excel or typing one customer. Every row is checked, and wrong rows show the reason.
- **AI emails:** a different email for each customer, in English or Urdu. The AI writes the words. The code adds the name, amount and date, so the AI cannot get them wrong.
- **Approval:** a person reads the emails first. Nothing is sent before that.
- **Sending:** on a schedule, with safe retries, pause, cancel and unsubscribe.
- **Results screen:** the state and history of every email, with an export.

**No duplicates:** the database refuses the same reminder twice. If it is unclear whether an email left, the app does not blindly send it again.

**No lost emails:** every step is saved first, so work continues after a crash.

## 2. Where each part is hosted, and why

| Part | Where | Why |
| --- | --- | --- |
| Screens and API | Vercel | Free, gives a secure link and runs Python |
| Database and job queue | Neon PostgreSQL | Free, and keeps the data permanently |
| Background work | Vercel schedule, every 15 minutes, and the open campaign page | Free hosting cannot run a worker all the time |
| AI writing | Groq | Free plan and fast |

## 3. What I left out, and why

| Left out | Why |
| --- | --- |
| Real email sending | The code is ready, but it needs a mail account. It was tested only with pretend mail servers |
| 200 businesses sending together | Free hosting is too slow. It needs a paid server and a load test |
| AI text for very large lists | The AI writes up to 300 emails a day for each business, or fewer on the free plan. The rest use a safe template |
| Email verification and password reset | They need real email first |
| Staff roles and own sending domain | Not needed to show the main idea |

## 4. What I changed from my design

| My design | Now | Why |
| --- | --- | --- |
| AWS servers | Vercel and Neon | Free and quick to set up |
| Amazon SES | Gmail or Resend | No approval wait |
| Workers always running | Short turns of work | Free hosting stops idle programs |
| AI writes the night before | AI writes at once, five emails per request | Results in seconds |
| Never try again after a timeout | Try again only with Resend | Resend recognises a repeated request, so it does not send twice |

## 5. Testing

All 38 automated tests pass. I also ran 8 sending workers at the same time: 321 emails were processed and none was repeated.

**Next steps:** send a real email to a real inbox, ask a native Urdu speaker to check the emails, and add a paid worker for large use.
