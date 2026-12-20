import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

import silencecut as sc

FFMPEG = shutil.which("ffmpeg")
ST = sc.Settings()

# Talking stretches (start, end, grey level of the picture, volume). Every stretch has its own grey and its own level,
# so a stretch that ends up in the wrong place changes both what the picture looks like and how loud it is.
TALK = [(1.0, 3.0, 255, 6.0), (5.0, 6.5, 200, 3.0), (8.5, 10.0, 160, 1.5)]
TOTAL = 12.0
SILENCES = [(0.0, 1.0), (3.0, 5.0), (6.5, 8.5), (10.0, 12.0)]


def ff(*args: str) -> None:
    p = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-300:])


def make_clip(path: str, talk=TALK, total=TOTAL, size="160x120", audio=True) -> str:
    """A clip with picture and sound that are on together and off together. Silence is digital zero."""
    grey = ",".join(f"drawbox=x=0:y=0:w=iw:h=ih:color=0x{g:02X}{g:02X}{g:02X}:t=fill:enable='between(t,{a},{b})'" for a, b, g, _ in talk)
    level = "0"
    for a, b, _, v in reversed(talk):
        level = f"if(between(t,{a},{b}),{v},{level})"
    video = f"color=c=black:s={size}:r=25:d={total},{grey}[v]"
    if not audio:
        ff("-filter_complex", video, "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", path)
        return path
    sound = f"sine=frequency=440:sample_rate=48000:duration={total},volume='{level}':eval=frame[a]"
    ff("-filter_complex", f"{video};{sound}", "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", path)
    return path


class Planning(unittest.TestCase):
    """No ffmpeg needed: the arithmetic of what is cut and what is kept."""

    def test_interior_silence_loses_its_padding_on_both_sides(self):
        self.assertEqual(sc.plan_cuts(20.0, [(5.0, 8.0)], ST), [(5.15, 7.85)])

    def test_silence_at_the_start_and_at_the_end(self):
        self.assertEqual(sc.plan_cuts(20.0, [(0.0, 2.0)], ST), [(0.0, 1.85)])
        self.assertEqual(sc.plan_cuts(20.0, [(17.0, 20.0)], ST), [(17.15, 20.0)])

    def test_a_silence_too_short_to_cut_after_padding_is_left_alone(self):
        # 0.4 s silence, 0.3 s of padding: 0.1 s would go, which is the minimum (cut), and 0.09 s is not enough.
        self.assertEqual(sc.plan_cuts(20.0, [(5.0, 5.4)], sc.Settings(min_silence=0.3, pad=0.15)), [(5.15, 5.25)])
        self.assertEqual(sc.plan_cuts(20.0, [(5.0, 5.39)], sc.Settings(min_silence=0.3, pad=0.15)), [])

    def test_keep_is_the_rest(self):
        self.assertEqual(sc.keep_segments(10.0, [(2.0, 3.0), (6.0, 8.0)]), [(0.0, 2.0), (3.0, 6.0), (8.0, 10.0)])
        self.assertEqual(sc.keep_segments(10.0, []), [(0.0, 10.0)])
        self.assertEqual(sc.keep_segments(10.0, [(0.0, 4.0)]), [(4.0, 10.0)])

    def test_snapping_moves_to_whole_frames_and_drops_empty_stretches(self):
        got = sc.snap([(0.0, 1.03), (2.0, 2.01), (3.0, 4.0)], 25.0)  # 1.03 s is frame 25.75, which rounds up to 26
        self.assertEqual(got, [(0.0, 1.04), (3.0, 4.0)])
        with self.assertRaises(sc.NothingToKeep):
            sc.snap([(2.0, 2.01)], 25.0)

    def test_a_file_that_is_all_silence_has_nothing_to_keep(self):
        with self.assertRaises(sc.NothingToKeep):
            sc.keep_segments(10.0, [(0.0, 10.0)])

    def test_every_second_is_either_kept_or_cut(self):
        rng = random.Random(5)
        for _ in range(300):
            duration, pos, silences = rng.uniform(20, 120), rng.uniform(0, 3), []
            while True:
                s = pos + rng.uniform(0.4, 6)
                e = s + rng.uniform(0.6, 4)
                if e > duration:
                    break
                silences.append((s, e))
                pos = e
            cuts = sc.plan_cuts(duration, silences, ST)
            keep = sc.keep_segments(duration, cuts)
            self.assertAlmostEqual(sum(b - a for a, b in keep) + sum(b - a for a, b in cuts), duration, places=6)
            self.assertEqual(keep, sorted(keep))
            for (a, b), (c, d) in zip(keep, keep[1:]):
                self.assertLess(b, d)
                self.assertLessEqual(b, c + 1e-9)
            for (s, e), (lo, hi) in zip(silences, cuts):
                self.assertAlmostEqual((lo, hi)[0] - s, ST.pad, places=6)
                self.assertAlmostEqual(e - hi, ST.pad, places=6)

    def test_settings_that_would_leave_a_silence_behind_are_refused(self):
        sc.Settings().validate()
        with self.assertRaises(ValueError):
            sc.Settings(min_silence=0.6, pad=0.3).validate()
        with self.assertRaises(ValueError):
            sc.Settings(pad=-0.1).validate()
        with self.assertRaises(ValueError):
            sc.Settings(min_silence=0).validate()


@unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
class WithMedia(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="silencecut-")
        cls.src = make_clip(os.path.join(cls.dir, "src.mp4"))
        cls.silences = sc.detect(cls.src, ST)
        cls.cuts = sc.plan_cuts(sc.probe(cls.src).duration, cls.silences, ST)
        cls.keep = sc.snap(sc.keep_segments(sc.probe(cls.src).duration, cls.cuts), sc.probe(cls.src).fps)
        cls.good = os.path.join(cls.dir, "good.mp4")
        sc.render(cls.src, cls.good, cls.keep)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def path(self, name: str) -> str:
        return os.path.join(self.dir, name)


class Detection(WithMedia):
    def test_finds_the_four_silences_where_they_were_put(self):
        self.assertEqual(len(self.silences), 4)
        for (s, e), (ws, we) in zip(self.silences, SILENCES):
            self.assertAlmostEqual(s, ws, delta=0.08)
            self.assertAlmostEqual(e, we, delta=0.08)

    def test_a_short_pause_is_not_a_silence(self):
        p = make_clip(self.path("pause.mp4"), talk=[(0.0, 2.0, 255, 6.0), (2.4, 5.0, 255, 6.0)], total=5.0)
        self.assertEqual(sc.detect(p, ST), [])
        self.assertEqual(len(sc.detect(p, ST, min_silence=0.3)), 1)

    def test_a_file_without_sound_is_refused(self):
        p = make_clip(self.path("mute.mp4"), audio=False)
        with self.assertRaises(RuntimeError):
            sc.detect(p, ST)

    def test_the_threshold_decides_what_counts_as_quiet(self):
        quiet = make_clip(self.path("quiet.mp4"), talk=[(1.0, 3.0, 255, 0.3)], total=5.0)  # peaks near -28 dBFS
        self.assertEqual(len(sc.detect(quiet, sc.Settings(noise_db=-35.0))), 2)
        self.assertEqual(len(sc.detect(quiet, sc.Settings(noise_db=-20.0))), 1)  # everything is "silence" at -20 dB


class Rendering(WithMedia):
    def test_the_result_has_the_planned_length_and_passes_every_check(self):
        rep = sc.verify(self.src, self.good, self.keep, ST)
        self.assertEqual(rep.problems, [])
        self.assertTrue(rep.ok)
        self.assertAlmostEqual(rep.got_seconds, sum(b - a for a, b in self.keep), delta=0.2)
        self.assertEqual(rep.cuts, 2)
        self.assertGreater(rep.saved_seconds, 5.5)

    def test_picture_and_sound_still_start_and_stop_together(self):
        self.assertEqual(sc.beacon_problems(self.src), [])
        self.assertEqual(sc.beacon_problems(self.good), [])

    def test_size_and_frame_rate_are_unchanged(self):
        a, b = sc.probe(self.src), sc.probe(self.good)
        self.assertEqual((a.width, a.height, a.fps), (b.width, b.height, b.fps))

    def test_nothing_to_cut_still_renders_and_verifies(self):
        p = make_clip(self.path("busy.mp4"), talk=[(0.0, 4.0, 255, 6.0)], total=4.0)
        keep = sc.snap(sc.keep_segments(4.0, sc.plan_cuts(4.0, sc.detect(p, ST), ST)), 25.0)
        self.assertEqual(keep, [(0.0, 4.0)])
        out = self.path("busy_out.mp4")
        sc.render(p, out, keep)
        self.assertTrue(sc.verify(p, out, keep, ST).ok)

    def test_forty_cuts_in_one_run(self):
        talk = [(i * 1.8 + 0.8, i * 1.8 + 1.8, (255, 200, 160)[i % 3], (6.0, 3.0, 1.5)[i % 3]) for i in range(40)]
        total = 40 * 1.8 + 0.8
        p = make_clip(self.path("long.mp4"), talk=talk, total=total)
        silences = sc.detect(p, ST)
        self.assertEqual(len(silences), 41)
        keep = sc.snap(sc.keep_segments(total, sc.plan_cuts(total, silences, ST)), 25.0)
        self.assertEqual(len(keep), 40)
        out = self.path("long_out.mp4")
        sc.render(p, out, keep)
        rep = sc.verify(p, out, keep, ST)
        self.assertEqual(rep.problems, [])
        self.assertEqual(sc.beacon_problems(out), [])
        # Cutting by time instead of by frame once left a 60-cut file 0.64 s longer than planned: the error added up from cut to cut.
        self.assertAlmostEqual(rep.got_seconds, sum(b - a for a, b in keep), delta=0.1)

    def test_variable_frame_rate_is_refused(self):
        vfr = self.path("vfr.mp4")
        ff("-i", self.src, "-vf", "select='not(between(n,10,60))'", "-fps_mode", "vfr", "-c:a", "copy", vfr)
        self.assertTrue(sc.probe(vfr).variable_frame_rate)
        with self.assertRaises(RuntimeError) as cm:
            sc.render(vfr, self.path("vfr_out.mp4"), [(0.0, 5.0)])
        self.assertIn("variable frame rate", str(cm.exception))
        self.assertFalse(sc.probe(self.src).variable_frame_rate)

    def test_picture_and_sound_that_start_apart_are_refused(self):
        off = self.path("offset.mp4")
        ff("-i", self.src, "-itsoffset", "0.5", "-i", self.src, "-map", "0:v", "-map", "1:a", "-c", "copy", off)
        self.assertGreater(abs(sc.probe(off).video_start - sc.probe(off).audio_start), 0.05)
        with self.assertRaises(RuntimeError):
            sc.render(off, self.path("off_out.mp4"), [(0.0, 5.0)])

    def test_a_file_without_sound_cannot_be_rendered(self):
        p = make_clip(self.path("mute2.mp4"), audio=False)
        with self.assertRaises(RuntimeError):
            sc.render(p, self.path("never.mp4"), [(0.0, 5.0)])


class TheCheckerCatchesBadOutput(WithMedia):
    """Each result below is wrong in one way. The check has to say so."""

    def verdict(self, bad: str):
        return sc.verify(self.src, bad, self.keep, ST)

    def test_missing_the_last_stretch(self):
        bad = self.path("short.mp4")
        sc.render(self.src, bad, self.keep[:-1])
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertTrue(any("length is" in p for p in rep.problems), rep.problems)

    def test_a_silence_that_should_have_been_cut(self):
        bad = self.path("uncut.mp4")
        first_cut_only = sc.keep_segments(sc.probe(self.src).duration, self.cuts[:1])
        sc.render(self.src, bad, first_cut_only)
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertTrue(any("still in the result" in p for p in rep.problems), rep.problems)

    def test_stretches_in_the_wrong_order(self):
        bad = self.path("swapped.mp4")
        sc.render(self.src, bad, [self.keep[1], self.keep[0], self.keep[2]])
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertTrue(any("picture" in p and "segment" in p for p in rep.problems), rep.problems)
        self.assertTrue(any("sound level" in p for p in rep.problems), rep.problems)

    def test_a_different_picture_size(self):
        bad = self.path("big.mp4")
        ff("-i", self.good, "-vf", "scale=320:240", "-c:a", "copy", bad)
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertTrue(any("picture changed" in p for p in rep.problems), rep.problems)

    def test_a_different_frame_rate(self):
        bad = self.path("fps.mp4")
        ff("-i", self.good, "-r", "30", "-c:a", "copy", bad)
        rep = self.verdict(bad)
        self.assertTrue(any("picture changed" in p for p in rep.problems), rep.problems)

    def test_no_sound_at_all(self):
        bad = self.path("mute3.mp4")
        ff("-i", self.good, "-an", "-c:v", "copy", bad)
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertTrue(any("missing" in p for p in rep.problems), rep.problems)

    def test_sound_that_runs_late_by_most_of_a_second(self):
        bad = self.path("late.mp4")
        length = sc.probe(self.good).duration
        ff("-i", self.good, "-af", f"adelay=700|700,atrim=0:{length:.3f}", "-c:v", "copy", bad)
        self.assertFalse(self.verdict(bad).ok)
        self.assertNotEqual(sc.beacon_problems(bad), [])

    def test_sound_that_stops_before_the_picture_does(self):
        bad = self.path("early.mp4")
        ff("-i", self.good, "-af", "atrim=0:4,asetpts=PTS-STARTPTS", "-c:v", "copy", bad)
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertTrue(any("but sound is" in p for p in rep.problems), rep.problems)

    def test_sound_that_is_too_quiet(self):
        bad = self.path("quiet.mp4")
        ff("-i", self.good, "-af", "volume=0.25", "-c:v", "copy", bad)
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertTrue(any("sound level" in p for p in rep.problems), rep.problems)

    def test_a_file_that_is_not_a_video(self):
        bad = self.path("text.mp4")
        with open(bad, "w") as f:
            f.write("not a video")
        rep = self.verdict(bad)
        self.assertFalse(rep.ok)
        self.assertEqual(len(rep.problems), 1)

    def test_a_missing_file(self):
        self.assertFalse(self.verdict(self.path("nope.mp4")).ok)


class CommandLine(WithMedia):
    def run_cli(self, *args: str):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = sc.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_dry_run_prints_the_plan_and_writes_nothing(self):
        dst = self.path("dry.mp4")
        code, out, _ = self.run_cli(self.src, dst, "--dry-run", "--json")
        plan = json.loads(out)
        self.assertEqual((code, len(plan["cuts"]), len(plan["keep"]), os.path.exists(dst)), (0, 4, 3, False))

    def test_full_run_reports_verified(self):
        dst = self.path("cli.mp4")
        code, out, _ = self.run_cli(self.src, dst)
        self.assertEqual(code, 0)
        self.assertIn("verified: ok", out)
        self.assertTrue(os.path.exists(dst))

    def test_json_report(self):
        code, out, _ = self.run_cli(self.src, self.path("cli2.mp4"), "--json")
        data = json.loads(out)
        self.assertEqual((code, data["report"]["ok"], data["report"]["cuts"]), (0, True, 2))

    def test_exit_code_is_one_when_the_check_fails(self):
        failing = sc.Report(ok=False, problems=["pretend problem"])
        with mock.patch.object(sc, "verify", return_value=failing):
            code, out, _ = self.run_cli(self.src, self.path("cli3.mp4"))
        self.assertEqual(code, 1)
        self.assertIn("VERIFICATION FAILED", out)
        self.assertIn("pretend problem", out)

    def test_missing_input(self):
        code, _, err = self.run_cli(self.path("nope.mp4"), self.path("x.mp4"))
        self.assertEqual(code, 2)
        self.assertIn("error:", err)

    def test_a_file_that_is_all_silence(self):
        p = make_clip(self.path("allquiet.mp4"), talk=[(0.0, 0.0, 255, 0.0)], total=3.0)
        code, _, err = self.run_cli(p, self.path("y.mp4"))
        self.assertEqual(code, 2)
        self.assertIn("silent", err)

    def test_settings_that_cannot_work(self):
        code, _, err = self.run_cli(self.src, self.path("z.mp4"), "--pad", "0.4")
        self.assertEqual(code, 2)
        self.assertIn("pad", err)


if __name__ == "__main__":
    unittest.main()
