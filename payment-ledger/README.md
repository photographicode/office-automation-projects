# Payment ledger

![Terminal output of the payment ledger demo: 145 statements posted, a trial balance where debits and credits both total $140,299.80, and 55 mistaken approvals refused.](figure.webp)

A practice project, not client work. All data is made up (the same 200 statements as the checker app).
This is the step after the [payment-posting checker](../checker-app). The checker decides which statements are safe to trust. This project takes the ones that were approved and posts them as double-entry bookkeeping in a Postgres-style database, in a way that is safe to run twice and cannot quietly go out of balance.

## What it does
- Each approved statement becomes one entry with four kinds of line. The bank is debited for what the insurer paid, the patient's account for what the patient owes, and write-offs for what the office agrees not to collect. Insurance receivable is credited for the billed amount. Money is whole cents.
- Sending the same statement twice changes nothing. Sending the same id with different content is refused as a conflict, not posted a second time.
- The database refuses an entry that does not balance, an entry with fewer than two lines, and any edit or delete of a posted row. A mistake is corrected with a reversing entry, and the original stays.
- Before posting, the ledger runs the checker's arithmetic check again. If a person approves a flagged statement by mistake, the ledger still refuses it.
- A reconciliation query compares the ledger with what was approved: what is missing, what has a different amount, and what was posted without approval.

## Run it
Needs Node 24 or newer. It reads `../checker-app` and `../data` in this repository, so run it from a full clone.
```powershell
npm install
npm test        # 28 tests, about 70 seconds, no model needed; starts its own temporary PostgreSQL
npm run demo    # the 200 statements through the checker, then the ledger
```

## What the demo shows
```
Checker: 200 statements read, 145 passed, 55 waiting for a person.
Ledger: 145 statements posted.
Then someone approves the 55 flagged ones by mistake and everything is sent again: { refused: 55, duplicate: 145 }
Trial balance:
  1010 Bank deposits            debits   $59,648.72  credits        $0.00
  1200 Insurance receivable     debits        $0.00  credits  $140,299.80
  1210 Patient receivable       debits   $44,374.01  credits        $0.00
  4900 Contractual write-offs   debits   $36,277.07  credits        $0.00
Reconciliation against what was approved: 55 approved but not in the ledger, 0 with a different amount, 0 in the ledger but never approved.
```
The answer key stands in for the AI model in the demo, so the run needs no model and gives the same output every time. The totals are also checked in the tests against sums worked out separately from the key.

## What is tested
- The 28 tests run the same scenarios on PGlite and on a real PostgreSQL 18.7 server that the tests start themselves, plus tests that only make sense on a server. The scenarios include one entry worked out by hand, redelivery, a conflict, two deliveries at once, the database rules (written as raw SQL so they do not go through my code), a crash half-way through an entry, reversals, bad input, a ledger saved to disk and reopened, and the whole pipeline from the 200 statements.
- To check that the tests can actually fail, I broke five rules one at a time and ran the suite each time: balance check off, append-only rule off, arithmetic check skipped, conflict treated as a duplicate, and the patient's share posted to the wrong account. Each break made at least one test fail, then I restored the files.

## Limits
- The shared scenarios run on PGlite, which is Postgres compiled to WebAssembly and run inside Node, and on an embedded PostgreSQL 18.7 server that the tests start on one machine. The server tests include 20 deliveries of one statement at the same moment and a full server restart. I have not run this against a hosted database or under load.
- The database rules stop mistakes in code. A database login that does not own the tables cannot switch them off, and a test checks that. Someone with administrator rights on a database could still switch the triggers off.
- The bookkeeping is simplified: four accounts, one entry per statement, and nothing is posted when a claim is billed. Correcting a posted statement means reversing it and posting the fix under a new id.
- The checker does not store a date, so the caller gives the date each statement is posted on.
- The ledger imports the checker's `reconcile` function, so the second check is the same arithmetic and not an independent rewrite. The database rules are independent of it.
- Made-up data only. Nothing here has seen a real payer's file format.
