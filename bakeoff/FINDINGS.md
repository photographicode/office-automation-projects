# What the model contest found

![Bar chart of five language models by the share of statements read with every field right: 98%, 80%, 69%, 40% and 0%.](figure.webp)

Updated 20 Dec 2026, about 12:30. Every lane has finished except Nemotron 3 Ultra, which never ran. The machine-made table is in [RESULTS.md](RESULTS.md). Every document's result, including which fields were wrong, is in `results/`.

## The test
200 made-up dental payment statements (EOBs) and 150 made-up plan summaries from `../data/gen_synthetic.py`, with a fixed seed and an answer key. 55 of the 200 statements (a bit over a quarter) carry one planted mistake: a line that does not add up, a wrong total, a duplicated line, or a bank deposit that differs from the amount paid.

Every model gets the same prompt at temperature 0 and is told to copy numbers and never to fix them. The local models (through Ollama) are held to one JSON shape by the runtime. The NVIDIA models are given the shape as text in the prompt, which is the only way I found to make them follow it. Scoring is plain code, and a field counts as right only if it matches the key exactly. Each statement then goes through the same plain-code arithmetic check the checker app uses, to see whether a planted mistake would still be caught.

## Results so far
| Model | Task | Documents | Fields right | Documents fully right | Planted mistakes caught | Average time |
|---|---|---|---|---|---|---|
| Nemotron 3.5 Super VL 120B (free NVIDIA API) | statements | 100 | 99.9% | 98 of 100 | 30 of 30, 0 false alarms | 3.6 s |
| Nemotron 3.5 Lightning 30B (free NVIDIA API) | statements | 100 (1 reply unreadable) | 97.4% | 69 of 100 | 28 of 29, 3 false alarms | 4.4 s |
| Nemotron 3.5 Super VL 120B | plan summaries | 40 | 100% | 40 of 40 | not applicable | 1.7 s |
| Nemotron 3.5 Lightning 30B | plan summaries | 50 | 100% | 50 of 50 | not applicable | 2.5 s |
| qwen3.5 2B (on this PC, CPU only) | plan summaries | 150 | 88.2% | 65 of 150 | not applicable | 11.8 s |
| qwen3.5 2B (on this PC, CPU only) | statements | 60 (2 replies unreadable) | 79.9% | 0 of 60 | 18 of 18, 40 false alarms | 62.2 s |
| qwen3 8B (on this PC) | statements | 100 | 95.4% | 40 of 100 | 30 of 30, 30 false alarms | 83.5 s |
| qwen3 8B (on this PC) | plan summaries | 150 | 97.4% | 111 of 150 | not applicable | 21.6 s |
| qwen3.5 35B-A3B (on this PC) | statements | 30 | 98.6% | 24 of 30 | 10 of 10, 0 false alarms | 33.9 s |
| qwen3.5 35B-A3B (on this PC) | plan summaries | 30 | 100% | 30 of 30 | not applicable | 14.2 s |
| Nemotron 3 Ultra 550B | both tasks | no data | | | | |

Both cloud models ran statements EOB-0001 to EOB-0100. "Caught" counts only replies that could be read: Lightning's reply for EOB-0089 was not valid JSON, so the check never saw it. The checker app sends an unreadable reply to a person, so it would not be approved. I did not look into why that reply failed.

`ollama ps` showed qwen3.5 2B running on 100% CPU, not on the graphics card, which is why a statement takes more than a minute (66.9 seconds on average over the first 38). Its times are not comparable with the cloud times, and other jobs of mine shared the CPU while it ran. I checked `ollama ps` only for the 2B model. For the 8B and 35B runs I did not record how the work was split between the graphics card and the CPU, so their times are not comparable with each other either.

Nemotron 3 Ultra returned HTTP 400 ("degraded") on NVIDIA's side every time it was tried on 19 and 20 Dec, the last time at 08:20 on 20 Dec. The harness records nothing in that case, so there is no Ultra row. The runner stopped that lane at the wall and I did not look for a way around it.

## What the numbers say
1. On plan summaries the two Nemotron models made no mistakes in 90 documents. The 2B model got 88.2% of fields right, and most of its trouble is one field. All 51 Indemnity plans say "indemnity" in plain words, and it never answered "Indemnity" (0 of 51). It said "HMO" every time. It also said "HMO" for 22 of the 50 PPO plans, and it got all 49 HMO plans right. This is the model's habit, not a scoring problem: the scorer logs each wrong field next to the expected value, and the Indemnity rows show "HMO" against "Indemnity".
2. On statements the larger model was clearly better: 98 of 100 fully right against 69 of 100 for the 30B model. The 120B model's only two wrong fields were tooth numbers.
3. The 30B model's mistakes are concentrated in one statement layout, the compact one (`... PD $0.00 PT $38.69 T0`, tooth number at the end of the line). It dropped the tooth number 47 times, 45 of them in compact statements (31 of the 99 it returned) and one each in the other two layouts. It also mixed up the paid and patient columns 15 times, all in compact statements, in 5 different statements. It was never wrong on a total except once (see next point).
4. Of the 5 statements with a paid/patient mix-up, 3 became false alarms (EOB-0017, EOB-0048, EOB-0069: clean statements that the check then flagged). The other 2 (EOB-0056, EOB-0087) had a planted mistake and were flagged. A false alarm is the cheap kind of error: a person looks and a minute is lost.
5. The costly kind is the one miss. In EOB-0029 the printed total paid is $96.95, which is the planted mistake: the lines add up to $116.95, the same as the bank deposit. The 30B model wrote $116.95 as the total, so the statement looked consistent and the check passed it. This is why the check is plain code and the prompt says "copy, don't fix": a model that quietly repairs a total blinds a check that depends on the printed total. It happened once in 29 planted statements, and 0 times in the 120B model's 30.
6. The small local models flag too much. The 2B model flagged every one of the 58 statements it returned, so its "18 of 18" caught means nothing. The 8B model flagged 60 of 100: the 30 planted statements and 30 clean ones. Its most frequent wrong fields were the line count (42), the tooth number (39) and the procedure code (24). I did not check, statement by statement, which wrong field caused each false alarm. The 35B model flagged only its 10 planted statements, with no false alarm, and its wrong fields were the tooth number (7) and the procedure code (3).
7. Within the Qwen family, field accuracy on statements rose with size: 79.9% (2B), 95.4% (8B), 98.6% (35B). The 35B model saw only the first 30 statements, the 8B model the first 100 and the 2B model the first 60, so the three rows are not the same test.

## What this does not show
- The data is made up and clean text. Real statements arrive as scans and PDFs in many layouts.
- About 30 statements with a planted mistake per model is still a small sample. "28 of 29" against "30 of 30" is a difference of one document. The tooth and paid/patient findings rest on more rows (47 and 15 wrong fields), but they are concentrated in 31 compact statements.
- "Caught" means the statement was flagged, not that it was flagged for the planted reason. For EOB-0056 and EOB-0087 the 30B model misread the columns, and I did not check whether the check would also have flagged them with a correct read.
- One run each with one prompt. A better prompt could change a small model's score, and part of the "HMO" habit may come from my prompt. The cloud and local models are also not constrained the same way (see above).
- The cloud models ran on a free hosted API, so their times include the network. The local models share one 8 GB graphics card and the CPU with other jobs, only one model can be loaded at a time, and qwen3.5 2B was not on the graphics card at all.
- Nothing here says which model to use in a real office. The result I would stand behind is narrower: plain-code checking catches what a model copies wrongly, except when the model also changes the printed total to match.
