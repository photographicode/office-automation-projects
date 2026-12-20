"""Makes a made-up subtitle file with planted defects and an answer key, the same way the dental statements were made.

`python gen_fixtures.py` writes fixtures/planted.srt and fixtures/planted.key.json. Same seed, same files.
Each planted defect is built to break exactly one rule, so the key says exactly what the checker should report.
"""
from __future__ import annotations

import json
import math
import os
import random

from captionqa import fmt_time

SUBJECTS = ["The editor", "Our host", "The camera operator", "She", "The producer", "A guest", "The intern", "Mia", "The director"]
VERBS = ["trimmed", "checked", "exported", "colour graded", "synced", "rechecked", "uploaded", "marked", "cut"]
OBJECTS = ["the opening shot", "every clip before lunch", "the interview audio", "a short teaser", "the last scene again",
           "both camera angles", "the title card", "the live stream recording", "all the b-roll"]
SHORT = ["Roll the tape", "Check the levels", "We go live now", "Keep it simple", "Mute the mic", "One more take", "Cut to wide", "Save the project"]
KINDS = ["line_too_long", "too_many_lines", "too_fast", "too_short", "too_long", "overlap", "tiny_gap", "empty_text", "end_before_start", "bad_number", "stray_spaces"]


TAILS = ["", "", "before the deadline", "while the stream was still running", "after the client sent notes", "the night before the premiere"]


def sentence(rng: random.Random, lo: int, hi: int) -> str:
    for _ in range(5000):
        tail = rng.choice(TAILS)
        s = f"{rng.choice(SUBJECTS)} {rng.choice(VERBS)} {rng.choice(OBJECTS)}{' ' + tail if tail else ''}."
        if lo <= len(s) <= hi:
            return s
    raise RuntimeError(f"no sentence of {lo}-{hi} characters found")


def wrapped(rng: random.Random, lo: int, hi: int) -> list[str]:
    """A sentence of lo to hi characters laid out in one or two lines of at most 42 characters."""
    for _ in range(500):
        try:
            return wrap(sentence(rng, lo, hi))
        except ValueError:
            continue
    raise RuntimeError(f"no sentence of {lo}-{hi} characters fits in two lines")


def wrap(s: str, limit: int = 42) -> list[str]:
    """One line if it fits, otherwise two lines split at the space nearest the middle."""
    if len(s) <= limit:
        return [s]
    words = s.split(" ")
    best = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
    lines = [" ".join(words[:best]), " ".join(words[best:])]
    if not all(len(x) <= limit for x in lines):
        raise ValueError(f"cannot fit in two lines of {limit}: {s!r}")
    return lines


def dur_for(chars: int, cps: float) -> int:
    return max(1200, math.ceil(chars * 1000 / cps))


def build(seed: int = 11, n: int = 120, plant: bool = True) -> tuple[str, list[dict]]:
    rng = random.Random(seed)
    plan: dict[int, str] = {}
    if plant:
        kinds = KINDS * 2
        rng.shuffle(kinds)
        plan = {4 + 5 * k: kind for k, kind in enumerate(kinds)}  # at least four clean captions between planted ones
    out: list[str] = []
    key: list[dict] = []
    t = 0           # end of the previous caption, in milliseconds
    skipped = 0     # numbers skipped so far
    for i in range(1, n + 1):
        kind = plan.get(i)
        lines: list[str]
        gap = 150 + rng.randrange(350)
        if kind == "line_too_long":
            lines = [sentence(rng, 44, 52)]
            dur = dur_for(len(lines[0]), 12)
        elif kind == "too_many_lines":
            lines = [rng.choice(SHORT) for _ in range(3)]
            dur = dur_for(len(" ".join(lines)), 12)
        elif kind == "too_fast":
            lines = wrapped(rng, 70, 80)
            dur = math.floor(len(" ".join(lines)) * 1000 / 30)
        elif kind == "too_short":
            lines = [rng.choice(["Yes.", "No.", "OK."])]
            dur = 500 + rng.randrange(300)
        elif kind == "too_long":
            lines = wrapped(rng, 70, 80)
            dur = 7200 + rng.randrange(800)
        elif kind == "empty_text":
            lines, dur = [], 1500
        elif kind == "stray_spaces":
            s = sentence(rng, 30, 40)
            lines = [s.replace(" ", "  ", 1)]
            dur = dur_for(len(lines[0]), 14)
        else:
            lines = wrapped(rng, 28, 80)
            dur = dur_for(len(" ".join(lines)), 14)
        start = t + gap
        if kind == "overlap":
            start = t - (100 + rng.randrange(300))
        elif kind == "tiny_gap":
            start = t + rng.randrange(0, 70)
        end = start + dur
        if kind == "end_before_start":
            end = start - (100 + rng.randrange(400))
        if kind == "bad_number":
            skipped += 1
        number = i + skipped
        if kind:
            key.append({"number": number, "kind": kind})
        out.append(f"{number}\n{fmt_time(start)} --> {fmt_time(end)}\n" + "\n".join(lines) + "\n")
        t = end if kind != "end_before_start" else start
    return "\n".join(out), key


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(os.path.join(here, "fixtures"), exist_ok=True)
    srt, key = build()
    with open(os.path.join(here, "fixtures", "planted.srt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(srt)
    with open(os.path.join(here, "fixtures", "planted.key.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(key, f, indent=1)
        f.write("\n")
    print(f"wrote fixtures/planted.srt with {len(key)} planted defects")


if __name__ == "__main__":
    main()
