# The big picture

## A simple comparison: a restaurant

| Restaurant | This app |
| --- | --- |
| Waiter who talks to guests | Web app (`web.py`, `routes/`) |
| Order board on the wall | Database, especially the `jobs` table |
| Kitchen that cooks the orders | Worker (`worker.py`, `scheduled.py`) |
| Chef who writes the dish | AI (`ai.py`, `writer.py`) |
| Delivery rider | Mailer (`mailer.py`) |

The waiter does not cook. He puts the order on the board and is free for the next guest. If the kitchen stops for a minute, the orders are still on the board. **That is why the web app and the worker talk only through the database.**

```text
 Browser  <---->  Web app  ---->  DATABASE  <----  Worker
                                                   |      |
                                                   v      v
                                                  AI    Mail company --> Customer
```

## The life of one email

```text
 pending -> generating -> ready -> [you approve] -> sending -> accepted -> delivered
```

| State | Meaning |
| --- | --- |
| `pending` | Waiting to be written |
| `generating` | The AI is writing it now |
| `ready` | Written, waiting for approval or for its send time |
| `sending` | Being handed to the mail company |
| `accepted` | The mail company took it |
| `delivered` | It reached the customer's mail server (only Resend reports this) |

Sometimes it takes another road:

| State | Meaning |
| --- | --- |
| `simulated` | Practice mode: everything happened except the real sending |
| `retry` | Not sent for a temporary reason. It will try again |
| `failed` | Not sent, and trying again will not help |
| `unknown` | The connection broke. It may or may not have been sent. A person decides |
| `skipped` | Not sent on purpose: paid, cancelled, blocked, expired or a duplicate |
| `bounced`, `complained` | The address refused it, or the person marked it as spam |
| `closed` | A person closed an unknown one |

## Check yourself

1. The worker crashes for ten minutes. Are any emails lost? Why not?
2. What is the difference between `failed` and `unknown`?
