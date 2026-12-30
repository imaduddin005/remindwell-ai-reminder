# Module 4: AI writing

**Files:** `remindwell/ai.py` (talks to the AI company), `remindwell/writer.py` (decides what to ask and what to trust)

**The one rule to remember:** *AI writes the words. Code writes the facts.*

AI can invent things. If it never writes a number, it can never write a wrong amount.

## Follow one customer

Row in the file: `Sara Ahmed, INV-1003, due 2026-11-10, 40000 PKR, English`. Today is 30 December.

**Step 1, `situation()`.** The date is 50 days ago, so the code says: "payment is long overdue and still not received; be firm but kind".

**Step 2, `write_batch()`.** Up to five customers go in one request. This is what the AI receives. Look at what is missing: no name, no amount, no date.

```json
{"id": 3, "language": "en", "situation": "payment is long overdue and still not received; be firm but kind", "style": "calm and appreciative"}
```

**Step 3, the AI answers** with a subject and a body that contains a blank: `Hello {{name}}, ...`

**Step 4, `valid_draft()` checks it.** It refuses digits, links, threats, a missing `{{name}}`, or the wrong language. A refused email is asked for once more.

**Step 5, `render()`** puts "Sara Ahmed" in the blank and adds:

```text
Reference: INV-1003
Date: 2026-11-10
Amount: 40000.00 PKR
```

## When the AI has a problem

| Problem | What the app does |
| --- | --- |
| "Slow down" for a short time | Waits, then continues with AI. After one hour it uses a template |
| Daily limit used up | Uses a template |
| No answer or broken answer | Tries once more, then uses a template |
| Unsafe text twice | Uses a template |

A template is a fixed, safe text. The screen says "Written by template", so you always know.

## A real mistake we found

In the first test with the real AI, one Urdu email said the payment "arrived late". It had not arrived at all. The code checks could not catch this, because the text had no numbers or links. Reading it did. The rules in `RULES` were made clearer and the test was repeated.

**Lesson:** code can check the form of a text, but a person must check its meaning. That is why nothing is sent before approval.

## Why emails are different

Three things change: the situation, the style (there are five), and the language. An exact copy inside the same request is refused.

## Try it

Write this instruction: "Threaten them with a penalty of 500". Read what comes out and explain which step protected the customer.

## Check yourself

1. Why does the AI write `{{name}}` and not the real name? Give two reasons.
2. Why write five emails in one request?
