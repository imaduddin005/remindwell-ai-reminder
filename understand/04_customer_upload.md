# Module 3: Customer upload

**Files:** `remindwell/importer.py`, `remindwell/routes/customers.py`

**Job:** turn a messy file into checked customers.

## What happens

1. **Check the file.** Only `.csv` or `.xlsx`, at most 5 MB and 5,000 rows.
2. **Read the column names.** `ALIASES` accepts other common names, so "Full Name" becomes `name` and "Invoice Number" becomes `reference`.
3. **Check each row.** Email format, date, amount, currency, language, and repeated rows.
4. **Keep every row.** Good rows can be used. Bad rows are saved with a reason and shown first.

**Why not reject the whole file?** If 1 row out of 1,000 is wrong, the other 999 customers should still get their reminder.

## A small security lesson

A cell that starts with `=` is refused. In Excel, `=` starts a formula, and a harmful formula in a "name" could run when someone opens an export.

## Typing one customer

The form becomes a CSV with one row and goes through the same function. So there is only one set of rules, not two that could disagree.

## Try it

Change an email in the sample CSV to `hello` and the date to `15/01/2027`. Upload it and read the reasons.

## Check yourself

1. Why must a row have a reference or a due date? (Hint: how else would we recognise a duplicate?)
2. Why are bad rows saved and not just ignored?
