# Lead intake in n8n

![Diagram of the nine node n8n workflow: webhook, validate, branch, local model and answer check with a draft reply, plus a reply 400 branch, a reply 200 step and a separate daily report lane.](figure.webp)

A practice project, not client work. Every lead in it is made up.

A small business gets enquiries from a web form. Someone has to read each one, decide if it deserves a call, and write back. This workflow does the sorting and the first draft, and leaves the sending to a person.

## What it does
1. A form posts a lead to a webhook.
2. A check step rejects bad input (no name, a broken email, an empty message) with a 400 and a list of what is wrong.
3. A model running on my own computer reads the message and answers hot, warm or cold, with a reason and a next step.
4. A second check step looks at that answer. If the model was down, or said something that is not hot, warm or cold, the lead is marked `needs_human` instead of being guessed at.
5. The lead is saved to `leads.jsonl` with a draft reply. The draft says a person reviews it. Nothing is ever sent.
6. Every morning at 8 a report (`daily-report.md`) lists the last 24 hours: counts, plus the hot leads and the ones that need a person.

## Run it
n8n does not run on Node 26, so this folder carries its own Node 22 (installed with npm). You need Ollama running with the model named in the "Qualify with local model" node (`qwen3.5:2b`; change the name there to use another).
```powershell
npm install --legacy-peer-deps
powershell -File start-n8n.ps1 -Setup     # first time only: imports the workflow and switches it on
npm run n8n                                # starts n8n on http://127.0.0.1:5678
npm test                                   # 6 unit tests, no model needed
npm run test:live                          # sends 8 made-up leads to the running workflow
```
After `npm run n8n`, wait about 30 seconds before sending leads. n8n answers its health check first and switches the webhook on a little later, so a lead sent straight away gets a 404. I hit this myself when I repeated the whole setup in a fresh copy of the repository (Setup, start, then a broken lead came back 400, which is the right answer, once the webhook was up).

## What I checked, and what I did not
- Six unit tests pass. They cover a good answer saved as one line, a score outside hot/warm/cold not being trusted, a non-JSON answer and a dead model both going to a person, the morning report counting only the last 24 hours, and every draft saying a person reviews it.
- One live run with 8 leads and the local model `qwen3.5:2b`: all 8 were handled correctly. The 3 broken leads came back as 400, and the 5 good ones came back as 200 and were saved. The model's score matched what I expected on 4 of the 5, because it called an obvious spam message "warm". That is why a person reads the hot list and why `needs_human` exists.
- Not checked: the 8 AM schedule firing on its own (only the report step was tested, with made-up rows). No email, CRM or sheet is connected, on purpose.
- The model is small and there were only a few leads, so treat the 4 of 5 as a sanity check and not a measurement. The larger model comparison is in `../bakeoff`.

