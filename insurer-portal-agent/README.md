# Browser agent for a fictional insurer portal

![Two screens of a fictional insurer portal side by side, normal layout and changed layout. The agent read 40 of 40 members on the normal layout and handed 10 of 10 to a person on the changed layout, with no wrong values.](figure.webp)

A practice project, not client work. The portal is a fake I wrote, the members are made up, and the login (`office` / `demo-password`) works only on that fake.

Front-desk staff spend a lot of time logging in to insurer sites to check what a patient's plan covers. This project is a small version of that job: a program opens a browser, signs in, looks up each member, reads the benefits, and writes them down. What matters is how it behaves when the site misbehaves.

## What the fake portal does wrong on purpose
- Sessions expire after 25 page views.
- Every 7th lookup fails with a 503 "try again" page.
- In `--drift` mode the page layout changes: new label wording, no field names in the HTML, and one label ("Recall visits") that no sensible rule would match.

## What the agent does about it
- Sign in again when the session expires, and carry on with the same member.
- Retry a failed lookup, up to 4 tries with a short wait.
- Read values by field name. If the layout has changed, fall back to matching labels with a few written rules.
- If a value still cannot be found, or the portal says no such member, hand that member to a person instead of guessing.
- Every value it did read is compared to the true benefits afterwards, so a wrong guess would show up as a number.

## Run it
Needs Node 24+ and Google Chrome (the agent drives your installed Chrome; nothing is downloaded).
```powershell
npm install
npm test                      # 3 tests, about 30 seconds
node agent.mjs --n=40         # normal layout
node agent.mjs --drift --n=10 # changed layout
```

## Results (one run each, on this machine)
| Run | Members | Read completely | Wrong values | Retries (503) | Re-logins | Sent to a person | Time |
|---|---|---|---|---|---|---|---|
| Normal layout | 40 | 40 | 0 | 6 | 3 | 0 | 15 s |
| Changed layout | 10 | 0 | 0 | 1 | 0 | 10 (missing: cleanings per year) | 3.8 s |
| Portal permanently down (test) | 3 | 0 | 0 | 12 | 0 | 3 | n/a |

The 3 tests in `npm test` check these three situations.

## Limits, said plainly
- The portal is my own fake. Real insurer sites have CAPTCHAs, one-time codes and terms of use that often forbid automation. I have not touched a real one and this project does not show that I can.
- Reading is done by plain code, not by an AI model. A model-based fallback for unknown layouts is not built.
- I wrote the label rules after designing the changed layout, so that test shows the "hand it to a person" behaviour more than it shows general toughness.

