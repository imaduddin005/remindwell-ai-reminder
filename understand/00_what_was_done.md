# What was done, step by step

**1. Read the report.** It described a big system on Amazon for 200 businesses. The most important ideas were: one database that is also the queue, AI writes the words while code writes the facts, and never send the same reminder twice.

**2. Looked at the existing code.** The project folder already held a first version, made earlier with Codex. Its tests passed and it followed the report, so it was improved instead of thrown away. But it had real gaps:

| Problem found | What was done |
| --- | --- |
| No AI was connected, so every email was one of a few fixed texts | Added the AI module and gave it each customer's situation |
| Real sending needed your own domain | Added Gmail |
| Online, work ran only every 15 minutes | An open campaign page now asks for work every few seconds |
| Nobody could try the link without a secret code | Added practice mode |
| One big file held all web addresses | Split by topic |
| With three businesses, the third could wait forever | The one served longest ago now goes next |

**3. Built the modules** in this order: settings, database, upload, AI, sending, background work, web, screens.

**4. Tested.** Automated tests, then the whole flow in a browser. This found a real bug: the page asked for work, and the request blocked itself because it kept its own database transaction open. It was fixed.

**5. Put it online** on Vercel with a Neon database, then ran the whole flow again on the live link.

**6. Added Groq.** Its free plan allows only a few requests per minute. So when Groq says "slow down", the app waits and continues with AI. It does not give up and use a template.

## What is different from the report

The report is the plan for a large company. This is a first version that is free to run. The full list of changes and what was left out, with reasons, is in [docs/REPORT.md](../docs/REPORT.md).
