"""Checks a subtitle file (.srt) against common caption style rules, and optionally checks how loud a video's audio is.

Plain code, no AI. All times are whole milliseconds so nothing depends on floating point rounding.
Defaults follow commonly published streaming style guides (42 characters a line, 2 lines, 20 characters a second).
They are settings, not truths: change them for the client or platform you work for.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict, field


@dataclass(frozen=True)
class Rules:
    max_chars: int = 42          # characters on one line
    max_lines: int = 2           # lines in one caption
    max_cps: float = 20.0        # characters per second, spaces and punctuation included
    min_dur_ms: int = 833        # five sixths of a second
    max_dur_ms: int = 7000
    min_gap_ms: int = 83         # about two frames at 24 fps


@dataclass
class Caption:
    number: int | None
    start_ms: int
    end_ms: int
    lines: list[str]


@dataclass
class Issue:
    number: int | None           # the number printed in the file
    kind: str
    severity: str                # "error" or "warning"
    detail: str
    start_ms: int | None = None


TIME = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")


def _ms(h: str, m: str, s: str, frac: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(frac.ljust(3, "0"))


def fmt_time(ms: int) -> str:
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, f = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{f:03d}"


def parse_srt(text: str) -> tuple[list[Caption], list[Issue]]:
    """Reads the file. A block that cannot be read becomes an issue, never a crash."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    captions: list[Caption] = []
    issues: list[Issue] = []
    for block in re.split(r"\n[ \t]*\n+", text.strip("\n")):
        rows = block.split("\n")
        if not "".join(rows).strip():
            continue
        number: int | None = None
        if rows and rows[0].strip().isdigit():
            number = int(rows[0].strip())
            rows = rows[1:]
        m = TIME.search(rows[0]) if rows else None
        if not m:
            issues.append(Issue(number, "unreadable_block", "error", f"no time line found near: {block[:40]!r}"))
            continue
        captions.append(Caption(number, _ms(*m.groups()[:4]), _ms(*m.groups()[4:]), rows[1:]))
    return captions, issues


def check(captions: list[Caption], rules: Rules = Rules()) -> list[Issue]:
    out: list[Issue] = []
    prev: Caption | None = None
    for c in captions:
        def add(kind: str, severity: str, detail: str) -> None:
            out.append(Issue(c.number, kind, severity, detail, c.start_ms))

        if prev is not None and prev.number is not None and c.number is not None and c.number != prev.number + 1:
            add("bad_number", "warning", f"number {c.number} follows {prev.number}")
        text = "\n".join(c.lines)
        chars = len(" ".join(c.lines))  # a line break counts as the one space it is read as
        if not text.strip():
            add("empty_text", "error", "caption has no text")
        if c.end_ms <= c.start_ms:
            add("end_before_start", "error", f"ends at {fmt_time(c.end_ms)}, starts at {fmt_time(c.start_ms)}")
        else:
            dur = c.end_ms - c.start_ms
            if dur < rules.min_dur_ms:
                add("too_short", "error", f"{dur} ms on screen (minimum {rules.min_dur_ms})")
            if dur > rules.max_dur_ms:
                add("too_long", "warning", f"{dur} ms on screen (maximum {rules.max_dur_ms})")
            if text.strip() and chars * 1000 > rules.max_cps * dur:
                add("too_fast", "error", f"{chars * 1000 / dur:.1f} characters a second (maximum {rules.max_cps:g})")
        if len([ln for ln in c.lines if ln.strip()]) > rules.max_lines:
            add("too_many_lines", "error", f"{len(c.lines)} lines (maximum {rules.max_lines})")
        for i, ln in enumerate(c.lines, 1):
            if len(ln) > rules.max_chars:
                add("line_too_long", "error", f"line {i} has {len(ln)} characters (maximum {rules.max_chars})")
        if any(ln != ln.strip() or "  " in ln for ln in c.lines):
            add("stray_spaces", "warning", "extra or trailing spaces")
        if prev is not None:
            gap = c.start_ms - prev.end_ms
            if gap < 0:
                add("overlap", "error", f"starts {-gap} ms before the previous caption ends")
            elif gap < rules.min_gap_ms:
                add("tiny_gap", "warning", f"only {gap} ms after the previous caption (minimum {rules.min_gap_ms})")
        prev = c
    return out


def check_file(path: str, rules: Rules = Rules()) -> tuple[list[Caption], list[Issue]]:
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")  # old files from Windows tools
    captions, issues = parse_srt(text)
    return captions, issues + check(captions, rules)


# ---- loudness (needs ffmpeg) -------------------------------------------------------------------

@dataclass
class Loudness:
    integrated_lufs: float
    true_peak_dbtp: float
    problems: list[str] = field(default_factory=list)


def measure_loudness(path: str, target: float = -16.0, tolerance: float = 1.0, max_peak: float = -1.0) -> Loudness:
    """Runs ffmpeg's loudnorm filter in measuring mode. Default target is a common streaming level; broadcast (EBU R128) is -23."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg was not found on PATH")
    p = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", path, "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p.stderr, re.S)
    if p.returncode != 0 or not m:
        raise RuntimeError(f"ffmpeg could not measure {path}: {p.stderr.strip().splitlines()[-1] if p.stderr.strip() else 'no output'}")
    data = json.loads(m.group(0))
    lufs, peak = float(data["input_i"]), float(data["input_tp"])
    problems = []
    if lufs == float("-inf") or lufs < -70:
        problems.append("audio is silent or nearly silent")
    elif abs(lufs - target) > tolerance:
        problems.append(f"loudness {lufs:.1f} LUFS is {'above' if lufs > target else 'below'} the target {target:g} ± {tolerance:g}")
    if peak > max_peak:
        problems.append(f"true peak {peak:.1f} dBTP is above {max_peak:g}")
    return Loudness(lufs, peak, problems)


# ---- command line ------------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Check an .srt file (and optionally a media file's loudness).")
    ap.add_argument("srt")
    ap.add_argument("--media", help="video or audio file to measure loudness on")
    ap.add_argument("--target", type=float, default=-16.0, help="target LUFS (default -16; broadcast is -23)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-cps", type=float, default=Rules.max_cps)
    ap.add_argument("--max-chars", type=int, default=Rules.max_chars)
    a = ap.parse_args(argv)
    caps, issues = check_file(a.srt, Rules(max_chars=a.max_chars, max_cps=a.max_cps))
    loud = measure_loudness(a.media, a.target) if a.media else None
    errors = sum(i.severity == "error" for i in issues) + (len(loud.problems) if loud else 0)
    if a.json:
        print(json.dumps({"captions": len(caps), "issues": [asdict(i) for i in issues], "loudness": asdict(loud) if loud else None}, indent=2))
    else:
        for i in issues:
            when = fmt_time(i.start_ms) if i.start_ms is not None else "?"
            print(f"#{i.number if i.number is not None else '?':<5} {when}  {i.severity:<7} {i.kind:<16} {i.detail}")
        by_kind: dict[str, int] = {}
        for i in issues:
            by_kind[i.kind] = by_kind.get(i.kind, 0) + 1
        print(f"\n{len(caps)} captions read, {len(issues)} issues: " + (", ".join(f"{k} {v}" for k, v in sorted(by_kind.items())) or "none"))
        if loud:
            print(f"loudness {loud.integrated_lufs:.1f} LUFS, true peak {loud.true_peak_dbtp:.1f} dBTP" + ("; " + "; ".join(loud.problems) if loud.problems else ": ok"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
