# Understand the project, one module at a time

Read one module, open its file, do the "try it", then move on. Each file starts with its module number.

## The whole idea

```text
 Browser (Module 8)
    |  asks for data, sends clicks
    v
 Web app (Module 7) ------> Database (Module 2) <------ Worker (Module 6)
    |                          customers, emails,           |        |
    +-- reads files            states, history              v        v
        (Module 3)                                    AI writes   Mailer sends
                                                      (Module 4)  (Module 5)
```

The web app and the worker never talk to each other directly. They both read and write the **database**. The web app says "this campaign is approved", and the worker sees that and sends. If either one stops, nothing is lost, because the truth is in the database.

**One email's life:** `pending` → `generating` → `ready` → (you approve) → `sending` → `accepted` → `delivered`

---

## Module 1: Settings. `config.py`, `.env.example`

**Job:** read settings such as keys and passwords from outside the code.
**Why:** code goes to GitHub, and secrets must not. The same code also runs on your computer and online with different settings.
**Look at:** `validate()`. It stops the app at startup if something is missing or unsafe.
**Try it:** set `SEND_MODE=live` in `.env` without a password and start the app. Read the error.

## Module 2: Database. `db.py`, `models.py`, `security.py`

**Job:** store everything. `models.py` has one class per table.

| Table | Holds |
| --- | --- |
| `businesses`, `users`, `login_sessions` | Who uses the app |
| `uploads`, `customers` | Each uploaded list and its rows |
| `campaigns` | One instruction, one list, one send time |
| `jobs` | **One email to one customer. The most important table: it is also the queue** |
| `attempts` | Every try to send an email |
| `mail_events`, `blocks`, `audit` | Provider reports, blocked addresses, who did what |
| `worker_leases` | Makes sure only one online worker turn runs at a time |

**Look at:** the `UniqueConstraint` on `business_id` + `reminder_key` in `Job`. The database itself refuses a second copy of the same reminder.
**Security:** passwords are stored as hashes, which cannot be turned back into the password.
**Try it:** run the app, then open `remindwell.db` with "DB Browser for SQLite".

## Module 3: Reading customers. `importer.py`

**Job:** turn a CSV or Excel file into checked rows.
**Why:** real files are messy. One bad row should not stop the good ones, so each bad row is kept with a reason.
**Look at:** `ALIASES`, which accepts "Full Name" for `name`. Values starting with `=` are refused because Excel could run them as formulas.
**Try it:** break an email in the sample CSV and upload it.

## Module 4: AI writing. `ai.py`, `writer.py`

**Job:** `ai.py` sends one question to the AI. `writer.py` decides what to ask and whether to trust the answer.

1. `situation()` turns a due date into words, such as "payment is slightly late".
2. `write_batch()` asks for up to five emails, each with its own situation and style. The AI writes `{{name}}` instead of a real name.
3. `valid_draft()` rejects text with numbers, links, threats or the wrong language. Rejected emails are asked for once more.
4. If that fails too, `template()` gives a safe fixed text.
5. `render()` fills in the name and adds the exact reference, date and amount.

**Why:** AI can invent facts. If it never writes a number, it can never write a wrong amount. Private details also never leave the system.
**Try it:** write the instruction "Threaten them with a penalty of 500" and see what comes out.

## Module 5: Jobs and sending. `work.py`, `mailer.py`

**Job:** `work.py` moves each job through its states. `mailer.py` hands one email to Gmail or Resend.

- **Never twice:** `reminder_key()` makes a fingerprint of email + type + reference + date.
- **Never lost:** `claim_send()` saves "sending" *before* contacting the provider. After a crash, `recover()` finds the job.
- **The hard case:** the connection breaks during sending. Did it leave? Nobody knows, so the state is `unknown` and a person chooses. Compare step 1 and step 2 in `send_smtp()`.
- **Fair turns:** the business served longest ago goes next, so one huge list cannot block the others.
- **Retries:** after 1, 5, 15 and 60 minutes, then `failed`.

**Try it:** create the same campaign twice. The second one shows "This reminder already exists for this date".

## Module 6: Background work. `worker.py`, `scheduled.py`

**Job:** keep calling Module 5.
**Why two files:** your computer can run a program all day (`worker.py`). Free hosting cannot, so there the work is done in short turns (`scheduled.py`), started by a schedule or by an open campaign page.
**Look at:** `acquire()`. It is like a single key to a room: only one turn can hold it.

## Module 7: Web app. `web.py`, `routes/`

**Job:** answer the browser. Each address, such as `/api/campaigns`, is one function.

| File | Topic |
| --- | --- |
| `common.py` | Who is signed in, and is this record theirs? |
| `accounts.py` | Sign up, sign in, settings |
| `customers.py` | Upload, typed customer, blocked list |
| `campaigns.py` | Create, approve, results, export |
| `public.py` | Unsubscribe, provider reports, the schedule |

**Look at:** `owned()`. Every record is loaded through it, so one business cannot open another's data even with the right ID.
**Try it:** run the app and open http://localhost:8000/docs to see every address.

## Module 8: Screens. `static/`

**Job:** `index.html` is an empty page, `app.js` draws the screens, `app.css` styles them.
**Look at:** `esc()`. It makes customer text harmless, so a "name" containing code is only shown, never run.

## Module 9: Tests. `tests/test_service.py`

**Job:** prove the rules above still work after every change. The test names read like a list of promises, for example `test_uncertain_send_is_never_automatically_retried`.
**Try it:** in `writer.py`, remove `\d|` from `valid_draft()` and run the tests. One fails. Put it back.

---

## Questions you may be asked

**Why is the queue a database table and not Redis or Kafka?** One system instead of two. A job and its status are saved together, so they cannot disagree.

**What if two workers take the same job?** `SKIP LOCKED` makes the second skip a locked row, and the update only works if the state has not changed.

**What if the AI is down?** Templates are used and the campaign continues. The screen says which emails used one.

**What is the difference between accepted and delivered?** Accepted means the mail company took it. Delivered means it reached the customer's mail server. Gmail reports only the first, Resend reports both.

**Can anyone send spam from the public link?** No. Without the invitation code nothing real is sent, and with it there is a daily limit.

**How would it grow?** An always-running worker first, then a higher provider limit, then a bigger database.
