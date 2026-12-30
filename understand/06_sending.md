# Module 5: Jobs and sending

**Files:** `remindwell/work.py` (moves each job through its states), `remindwell/mailer.py` (hands one email to Gmail or Resend)

## Promise 1: never send the same reminder twice

`reminder_key()` joins email + type + invoice number + sending date and turns them into a fingerprint. The same reminder always gives the same fingerprint, and the database allows it only once.

`request_key` protects against a double click: the second click gets the first campaign back.

## Promise 2: never lose one

The order matters:

1. Save the state `sending` in the database.
2. Contact the mail company.
3. Save the result.

If the computer stops at step 2, the job still says `sending`. After five minutes `recover()` finds it and marks it `unknown`.

## The hard question: did it leave?

You put a letter in a machine and the lights go out. Was it posted? You cannot know. Look at `send_smtp()`:

| When it breaks | Did it leave? | State |
| --- | --- | --- |
| While connecting or signing in | No, certainly | `retry` |
| The server says "no such address" | No, certainly | `failed` |
| The connection dies during sending | Nobody knows | `unknown` |

An `unknown` email is **never** resent automatically, because the customer might get two. The screen offers "Send again" or "Close", and a person decides.

## Checks just before sending

Is the address blocked? Is the campaign paused, cancelled or expired? Is it inside the sending hours? Is the daily limit (100 per business) reached?

## Fair turns

If shop A has 5,000 emails and shop B has 10, B should not wait for all 5,000. The business that was served **longest ago** goes next.

## Retries

After 1, 5, 15 and 60 minutes, then `failed`. The waits get longer because a server with trouble needs time.

## Try it

Create the same campaign twice with the same list and date. Read the reason on the second one.

## Check yourself

1. Why is `sending` saved before contacting the mail company and not after?
2. Why is a wrong mail password `retry` and not `failed`? (Hint: whose mistake is it, and can it be fixed?)
