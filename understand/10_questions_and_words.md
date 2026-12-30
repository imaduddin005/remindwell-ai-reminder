# Questions your teacher may ask

**Is every email really written by AI?**
Yes, when a key is set and the AI answers with safe text. Otherwise a template is used, and the screen says so.

**Does the online app send real emails?**
Not yet. It runs in practice mode: every step happens and is saved, but the last step is simulated. The code for Gmail and Resend is ready and was tested with pretend mail servers. It needs a mail account to be switched on.

**What does the AI know about the customer?**
Only the language, a style and a sentence such as "payment is slightly late". Never the name, email, amount or date.

**Why is the queue a database table and not Redis or Kafka?**
One system instead of two. The job and its status are saved together, so they cannot disagree.

**What if two workers take the same job?**
`SKIP LOCKED` makes the second worker pass over a locked row. Also, the update only works if the state has not changed.

**What if the AI is down?**
The campaign continues with templates. If the AI only says "slow down", the app waits and continues.

**What is the difference between accepted and delivered?**
Accepted: the mail company took it. Delivered: it reached the customer's mail server. Gmail tells us only the first.

**Can someone use the public link to send spam?**
Not without the invitation code. With it, there is a limit of 100 emails a day.

**Why did you change your design?**
The report was for 200 businesses on paid Amazon servers. A first version should prove the idea at no cost. The main rules stayed the same.

**What is the weakest part?**
Free hosting: work can start late, and only one turn runs at a time. The first improvement would be a worker that always runs.

**Did AI tools help you build this?**
Answer honestly: yes, and be ready to explain how each module works. That is what this folder is for.

# Words

| Word | Simple meaning |
| --- | --- |
| API | The addresses a program offers so other programs can ask it things |
| Backend / frontend | The part on the server / the part in the browser |
| Queue | A waiting line of work |
| Worker | A program that takes work from the queue |
| Transaction | Several changes saved together, or not at all |
| Hash | A scrambled form that cannot be turned back |
| Environment variable | A setting given to a program from outside |
| Prompt | The text we send to the AI |
| Template | A fixed text used when the AI cannot help |
| Rate limit | How often a company lets us ask |
| Webhook | A message another company sends to our app when something happens |
| SMTP | The standard way to hand over email |
| Serverless | Hosting that runs your code only when it is needed |
| CSRF token | A secret in each request that proves it came from our own page |
| Deploy | Put a version of the app online |
