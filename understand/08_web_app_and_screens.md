# Modules 7 and 8: Web app and screens

## Module 7: the web app

**Files:** `remindwell/web.py`, `remindwell/routes/`

**Job:** answer the browser. Each address is one Python function.

| File | Examples |
| --- | --- |
| `accounts.py` | Sign up, sign in, settings |
| `customers.py` | Upload a file, block an address |
| `campaigns.py` | Create, approve, results, export |
| `public.py` | Unsubscribe link, reports from the mail company, the schedule |
| `common.py` | Checks that all of them share |

**What happens when you press "Approve":**

1. The browser sends `POST /api/campaigns/<id>/approve`.
2. `current_user()` checks your sign-in cookie.
3. `owned()` checks that this campaign belongs to **your** business. If not, the answer is "not found".
4. The status becomes `scheduled` and the action is written in the activity log.
5. The worker sees the new status and starts sending.

**Practice mode:** `businesses.live` is off until the invitation code is entered. So anyone can try the link, but nobody can use it for spam.

## Module 8: the screens

**Files:** `static/index.html` (empty page), `static/app.js` (draws everything), `static/app.css` (colours and layout)

`app.js` asks the API for data and builds the page from it. There is no React, because the screens are simple and one file is easier to understand.

**`esc()` is important.** If a customer's "name" contained program code, a careless page would run it. `esc()` turns it into plain text, so it is only shown.

## Try it

Run the app on your computer and open http://localhost:8000/docs to see every address.

## Check yourself

1. You guess the ID of another shop's campaign. What do you see, and which function protects it?
2. After you press Approve, does the web app send the emails itself?
