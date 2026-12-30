# Module 9: Tests and hosting

## Tests

**File:** `tests/test_service.py`. Run them all:

```powershell
.\.venv\Scripts\python.exe scripts\run_tests.py
```

A test is a small program that uses the app and checks the answer. The names are promises:

- `test_uncertain_send_is_never_automatically_retried`
- `test_no_customer_data_reaches_the_ai`
- `test_businesses_take_turns`
- `test_ai_limit_waits_and_then_continues_with_ai`

The tests use a temporary database and pretend versions of the AI and the mail company. They cost nothing and send nothing. This also means they cannot judge how *good* the AI's writing is. A person must read that, especially the Urdu.

**Try it:** in `writer.py`, inside `valid_draft()`, delete `\d|`. Run the tests and see one fail. Put it back.

## Hosting

| Part | Where | Why |
| --- | --- | --- |
| App | Vercel | Free, gives an HTTPS link |
| Database | Neon | Free, and does not expire |
| AI | Groq | Free plan, fast |
| Email | Gmail (built, not switched on yet) | No domain needed |
| Code | GitHub | Keeps every version |

**Why is the database not on Vercel?** Vercel starts and stops copies of the app all the time, and files saved there disappear. A database needs one permanent home.

Settings, limits and problem solving are in [docs/HOSTING.md](../docs/HOSTING.md).

## Check yourself

1. Why do the tests use a pretend AI?
2. What would happen online if we used SQLite?
