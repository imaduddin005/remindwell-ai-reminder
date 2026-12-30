# Module 2: Database

**Files:** `remindwell/db.py` (connection), `remindwell/models.py` (tables), `remindwell/security.py` (passwords and signatures)

**Job:** remember everything, even if the app restarts.

## The tables

```text
 businesses --< users --< login_sessions
     |
     +--< uploads --< customers
     |
     +--< campaigns --< jobs --< attempts
     |
     +--< blocks, audit                      (--< means "has many")
```

| Table | One row is |
| --- | --- |
| `businesses` | One company, with its time zone and sending hours |
| `users` | One person who can sign in |
| `uploads`, `customers` | One file, and one row of that file |
| `campaigns` | One instruction + one list + one send time |
| **`jobs`** | **One email to one customer. This table is also the queue** |
| `attempts` | One try to send an email |
| `mail_events` | One report from the mail company, such as "delivered" |
| `blocks` | One address that must not get email |
| `audit` | One thing a person did |
| `worker_leases` | A lock, so only one online work turn runs at a time |

## Three ideas to understand

**1. The database stops duplicates.** `jobs` has a unique rule on `business_id` + `reminder_key`. Even if the code had a mistake, the database would refuse the second copy.

**2. A transaction is all or nothing.** `with Session.begin()` means: save all of this together, or save none of it. There is never half a campaign.

**3. Passwords are not stored.** Only a hash is saved: a scrambled form that cannot be turned back. At sign-in the typed password is scrambled the same way and the two are compared.

## Old databases

`create_all()` makes new tables but does not change old ones. `add_missing_columns()` adds the new columns, so the live database kept its data when the app was improved.

## Try it

Run the app, create an account, then open `remindwell.db` with the free program "DB Browser for SQLite". Look at `password_hash` in `users`.

## Check yourself

1. Why does the uniqueness rule belong in the database and not only in Python?
2. What is the difference between a campaign and a job?
