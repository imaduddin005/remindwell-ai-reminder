# Module 6: Background work

**Files:** `remindwell/worker.py` (your computer), `remindwell/scheduled.py` (online)

**Job:** do the writing and sending when nobody is clicking. Imagine a campaign for 9:00 tomorrow: something must wake up and send it.

## Two ways to do the same work

| | `worker.py` | `scheduled.py` |
| --- | --- | --- |
| Where | Your computer | Vercel |
| How | Runs all the time | Short turns, then stops |
| Why | A computer can run a program all day | Free hosting stops a program that has no visitor |

Both call the same functions, `write_some()` and `send_one()`. Only the "when" is different.

## Who starts a turn online?

1. **The schedule.** Vercel calls `/internal/tick` every 15 minutes (see `vercel.json`). A secret stops strangers from calling it.
2. **You.** While a campaign page is open, the browser calls `/api/work` every few seconds. So you see results quickly.

If nobody has a campaign open, sending can start up to about 30 minutes late.

## One key to the room

Two turns at the same time would send too fast. `acquire()` is like a room with one key: the first turn takes it and the second leaves. The key expires after 90 seconds, so a crash cannot lock the room forever.

## Check yourself

1. Why does the key need an expiry time?
2. What would you change first if a real business needed emails at exactly 9:00?
