"""Cuts the silences out of a video with ffmpeg, then checks that the result is right.

Plain code plus ffmpeg, no AI. The cutting is the easy part. The checking is the point: after rendering, the program
measures the new file and fails loudly if the length is off, a long silence is still there, a stream went missing,
or the picture or sound inside a kept stretch does not match the original.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field, asdict


class NothingToKeep(Exception):
    """The whole file is silent, so there is nothing to render."""


@dataclass(frozen=True)
class Settings:
    noise_db: float = -35.0      # anything quieter than this counts as silence
    min_silence: float = 0.6     # seconds of quiet before it counts as a silence worth cutting
    pad: float = 0.15            # seconds of silence kept on each side of a cut, so speech is not clipped
    min_cut: float = 0.1         # never cut less than this

    def validate(self) -> None:
        if self.pad < 0 or self.min_silence <= 0 or self.min_cut <= 0:
            raise ValueError("pad cannot be negative, min_silence and min_cut must be above zero")
        if 2 * self.pad >= self.min_silence:
            # Two padded edges meet at every cut. If together they were as long as a silence, the result would still contain one.
            raise ValueError(f"2 x pad ({2 * self.pad:g} s) must be shorter than min_silence ({self.min_silence:g} s)")


def tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"{name} was not found on PATH")
    return path


def run(args: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


# ---- looking at a file -------------------------------------------------------------------------

@dataclass
class Probe:
    duration: float
    has_video: bool
    has_audio: bool
    fps: float = 0.0
    width: int = 0
    height: int = 0
    video_duration: float = 0.0
    audio_duration: float = 0.0
    sample_rate: int = 0
    variable_frame_rate: bool = False
    video_start: float = 0.0
    audio_start: float = 0.0


def _ratio(text: str) -> float:
    num, den = text.split("/")
    return float(num) / float(den) if float(den) else 0.0


def _seconds(value) -> float:
    return float(value) if value not in (None, "N/A") else 0.0


def probe(path: str) -> Probe:
    p = run([tool("ffprobe"), "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,duration,start_time,r_frame_rate,avg_frame_rate,width,height,sample_rate", "-of", "json", path])
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe could not read {path}: {p.stderr.strip()[-200:]}")
    data = json.loads(p.stdout)
    out = Probe(duration=float(data["format"]["duration"]), has_video=False, has_audio=False)
    for s in data.get("streams", []):
        dur = float(s["duration"]) if s.get("duration") not in (None, "N/A") else out.duration
        if s["codec_type"] == "video" and not out.has_video:
            out.has_video, out.fps, out.width, out.height, out.video_duration = True, _ratio(s["r_frame_rate"]), s["width"], s["height"], dur
            out.video_start = _seconds(s.get("start_time"))
            avg = _ratio(s.get("avg_frame_rate", "0/0"))
            out.variable_frame_rate = avg > 0 and abs(avg - out.fps) / out.fps > 0.01
        elif s["codec_type"] == "audio" and not out.has_audio:
            out.has_audio, out.audio_duration, out.sample_rate = True, dur, int(s["sample_rate"])
            out.audio_start = _seconds(s.get("start_time"))
    return out


def detect(path: str, st: Settings, min_silence: float | None = None) -> list[tuple[float, float]]:
    """Silences as (start, end) seconds. A silence still running at the end of the file ends at the file's end."""
    info = probe(path)
    if not info.has_audio:
        raise RuntimeError(f"{path} has no audio to listen to")
    d = st.min_silence if min_silence is None else min_silence
    p = run([tool("ffmpeg"), "-hide_banner", "-nostats", "-i", path, "-vn", "-af", f"silencedetect=noise={st.noise_db}dB:d={d}", "-f", "null", "-"])
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg could not analyse {path}: {p.stderr.strip()[-200:]}")
    found: list[tuple[float, float]] = []
    start: float | None = None
    for line in p.stderr.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: (-?[\d.]+)", line)
        if m and start is not None:
            found.append((start, float(m.group(1))))
            start = None
    if start is not None:
        found.append((start, info.audio_duration))
    return found


# ---- deciding what to cut ----------------------------------------------------------------------

def plan_cuts(duration: float, silences: list[tuple[float, float]], st: Settings) -> list[tuple[float, float]]:
    """Each silence is trimmed by the padding on both sides, except where it touches the start or end of the file."""
    cuts = []
    for s, e in silences:
        lo = 0.0 if s <= 0.001 else s + st.pad
        hi = duration if e >= duration - 0.001 else e - st.pad
        if hi - lo >= st.min_cut - 1e-9:  # a cut of exactly the minimum must pass, whatever the float rounding says
            cuts.append((lo, hi))
    return cuts


def keep_segments(duration: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    keep, pos = [], 0.0
    for a, b in sorted(cuts):
        if a - pos > 0.001:
            keep.append((pos, a))
        pos = max(pos, b)
    if duration - pos > 0.001:
        keep.append((pos, duration))
    if not keep:
        raise NothingToKeep("the whole file is silent")
    return keep


def _frame(seconds: float, fps: float) -> int:
    return int(seconds * fps + 0.5)


def snap(keep: list[tuple[float, float]], fps: float) -> list[tuple[float, float]]:
    """Moves every start and end to the nearest video frame, so each kept stretch is a whole number of frames."""
    out = []
    for a, b in keep:
        fa, fb = _frame(a, fps), _frame(b, fps)
        if fb > fa:
            out.append((fa / fps, fb / fps))
    if not out:
        raise NothingToKeep("nothing is left once the cuts are moved onto video frames")
    return out


# ---- rendering ---------------------------------------------------------------------------------

def render(src: str, dst: str, keep: list[tuple[float, float]]) -> None:
    """Cuts by frame number and sample number, not by time, so rounding cannot add up from one cut to the next."""
    info = probe(src)
    if not (info.has_video and info.has_audio):
        raise RuntimeError("this tool needs a file with both a picture and sound")
    if info.variable_frame_rate:
        raise RuntimeError("the picture has a variable frame rate (common with phone video), so frames cannot be counted; convert it to a fixed rate first")
    if abs(info.video_start - info.audio_start) > 0.05:
        raise RuntimeError(f"the picture starts at {info.video_start:.3f} s and the sound at {info.audio_start:.3f} s; cutting would put them out of step")
    parts, labels = [], ""
    for i, (a, b) in enumerate(keep):
        fa, fb = _frame(a, info.fps), _frame(b, info.fps)
        sa, sb = round(fa / info.fps * info.sample_rate), round(fb / info.fps * info.sample_rate)
        parts.append(f"[0:v]trim=start_frame={fa}:end_frame={fb},setpts=PTS-STARTPTS[v{i}]")
        parts.append(f"[0:a]atrim=start_sample={sa}:end_sample={sb},asetpts=PTS-STARTPTS[a{i}]")
        labels += f"[v{i}][a{i}]"
    parts.append(f"{labels}concat=n={len(keep)}:v=1:a=1[v][a]")
    with tempfile.TemporaryDirectory() as d:
        script = os.path.join(d, "graph.txt")
        with open(script, "w", encoding="utf-8") as f:
            f.write(";\n".join(parts))
        # A script file keeps a long list of cuts under the Windows command-line length limit.
        p = run([tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-/filter_complex", script, "-map", "[v]", "-map", "[a]",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", dst])
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg could not render: {p.stderr.strip()[-300:]}")


# ---- checking the result -----------------------------------------------------------------------

@dataclass
class Report:
    ok: bool
    problems: list[str] = field(default_factory=list)
    expected_seconds: float = 0.0
    got_seconds: float = 0.0
    saved_seconds: float = 0.0
    cuts: int = 0


def _mean_volume(path: str, start: float, length: float) -> float | None:
    p = run([tool("ffmpeg"), "-hide_banner", "-nostats", "-ss", f"{start:.4f}", "-t", f"{length:.4f}", "-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-"])
    m = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", p.stderr)
    return None if not m else (-99.0 if m.group(1) == "-inf" else float(m.group(1)))


def _thumb(path: str, at: float) -> bytes:
    p = subprocess.run([tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-ss", f"{at:.4f}", "-i", path, "-frames:v", "1", "-vf", "scale=16:16",
                        "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, timeout=120)
    return p.stdout


def verify(src: str, dst: str, keep: list[tuple[float, float]], st: Settings) -> Report:
    """Measures the rendered file against the plan. Every problem found is listed; none is skipped."""
    rep = Report(ok=True, expected_seconds=sum(b - a for a, b in keep))
    try:
        a_in, a_out = probe(src), probe(dst)
    except RuntimeError as e:
        return Report(ok=False, problems=[str(e)])
    rep.got_seconds, rep.saved_seconds, rep.cuts = a_out.duration, a_in.duration - a_out.duration, len(keep) - 1
    bad = rep.problems
    if not (a_out.has_video and a_out.has_audio):
        bad.append("the result is missing its picture or its sound")
    else:
        if (a_out.width, a_out.height) != (a_in.width, a_in.height) or abs(a_out.fps - a_in.fps) > 0.01:
            bad.append(f"picture changed: {a_in.width}x{a_in.height} at {a_in.fps:g} fps became {a_out.width}x{a_out.height} at {a_out.fps:g} fps")
        tol = 0.15  # cuts are on exact frames, so only the audio encoder's own padding is left
        if abs(a_out.duration - rep.expected_seconds) > tol:
            bad.append(f"length is {a_out.duration:.2f} s, the plan says {rep.expected_seconds:.2f} s (allowed difference {tol:.2f} s)")
        if abs(a_out.video_duration - a_out.audio_duration) > 0.1:
            bad.append(f"picture is {a_out.video_duration:.2f} s long but sound is {a_out.audio_duration:.2f} s")
        left = [(s, e) for s, e in detect(dst, st) if e - s >= st.min_silence]
        if left:
            bad.append(f"{len(left)} silence(s) of {st.min_silence:g} s or more are still in the result, the first at {left[0][0]:.2f} s")
        pos = 0.0
        for i, (a, b) in enumerate(keep):
            n = b - a
            for frac in (0.2, 0.5, 0.8):
                x, y = _thumb(src, a + n * frac), _thumb(dst, pos + n * frac)
                if len(x) != 256 or len(y) != 256:
                    bad.append(f"segment {i + 1}: could not read a frame to compare")
                    break
                diff = sum(abs(p - q) for p, q in zip(x, y)) / 256
                if diff > 20:
                    bad.append(f"segment {i + 1}: the picture {frac:.0%} of the way in does not match the original (difference {diff:.0f} of 255)")
                    break
            vi, vo = _mean_volume(src, a, n), _mean_volume(dst, pos, n)
            if vi is None or vo is None or abs(vi - vo) > 1.5:
                bad.append(f"segment {i + 1}: sound level {vo} dB does not match the original {vi} dB")
            pos += n
    rep.ok = not bad
    return rep


def beacon_problems(path: str, tol: float = 0.12) -> list[str]:
    """For test clips whose picture is white exactly while a tone plays: checks the picture and the sound start and stop together."""
    info = probe(path)
    p = run([tool("ffmpeg"), "-hide_banner", "-nostats", "-i", path, "-an", "-vf", "signalstats,metadata=mode=print:key=lavfi.signalstats.YAVG:file=-", "-f", "null", "-"])
    t, bright = None, []
    for line in p.stdout.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
        m = re.search(r"YAVG=([\d.]+)", line)
        if m and t is not None:
            bright.append((t, float(m.group(1)) > 128))
    frame = 1 / info.fps
    pic: list[tuple[float, float]] = []
    for t, on in bright:
        if on and pic and abs(pic[-1][1] - t) < frame * 0.5:
            pic[-1] = (pic[-1][0], t + frame)
        elif on:
            pic.append((t, t + frame))
    quiet = detect(path, Settings(), min_silence=0.1)
    snd, pos = [], 0.0
    for s, e in quiet:
        if s - pos > 0.1:
            snd.append((pos, s))
        pos = e
    if info.audio_duration - pos > 0.1:
        snd.append((pos, info.audio_duration))
    if len(pic) != len(snd):
        return [f"{len(pic)} bright stretches of picture but {len(snd)} stretches of sound"]
    return [f"stretch {i + 1}: picture {p[0]:.2f}-{p[1]:.2f} s, sound {q[0]:.2f}-{q[1]:.2f} s" for i, (p, q) in enumerate(zip(pic, snd)) if abs(p[0] - q[0]) > tol or abs(p[1] - q[1]) > tol]


# ---- command line ------------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Cut the silences out of a video and check the result.")
    ap.add_argument("src")
    ap.add_argument("dst", nargs="?")
    ap.add_argument("--noise", type=float, default=Settings.noise_db, help="dB below which sound counts as silence (default -35)")
    ap.add_argument("--min-silence", type=float, default=Settings.min_silence)
    ap.add_argument("--pad", type=float, default=Settings.pad)
    ap.add_argument("--dry-run", action="store_true", help="show the plan, render nothing")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    st = Settings(a.noise, a.min_silence, a.pad)
    try:
        st.validate()
        info = probe(a.src)
        silences = detect(a.src, st)
        cuts = plan_cuts(info.duration, silences, st)
        keep = snap(keep_segments(info.duration, cuts), info.fps)
    except (RuntimeError, ValueError, NothingToKeep) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    plan = {"input_seconds": round(info.duration, 3), "silences_found": len(silences), "cuts": [[round(x, 3), round(y, 3)] for x, y in cuts],
            "keep": [[round(x, 3), round(y, 3)] for x, y in keep], "seconds_removed": round(info.duration - sum(y - x for x, y in keep), 3)}
    if a.dry_run or not a.dst:
        print(json.dumps(plan, indent=2) if a.json else f"{len(silences)} silences found, {len(cuts)} cuts, {plan['seconds_removed']:.1f} s would be removed from {info.duration:.1f} s")
        return 0
    try:
        render(a.src, a.dst, keep)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    rep = verify(a.src, a.dst, keep, st)
    if a.json:
        print(json.dumps({"plan": plan, "report": asdict(rep)}, indent=2))
    else:
        print(f"{len(silences)} silences found, {len(cuts)} cuts, {info.duration:.1f} s became {rep.got_seconds:.1f} s ({rep.saved_seconds:.1f} s saved)")
        print("verified: ok" if rep.ok else "VERIFICATION FAILED:\n  " + "\n  ".join(rep.problems))
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
