import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

import captionqa as q
import gen_fixtures as g

HERE = os.path.dirname(os.path.abspath(__file__))
FFMPEG = shutil.which("ffmpeg")


def issues_for(srt: str, rules: q.Rules = q.Rules()):
    caps, bad = q.parse_srt(srt)
    return bad + q.check(caps, rules)


def one(start: str, end: str, *lines: str, number: int = 1) -> str:
    return f"{number}\n{start} --> {end}\n" + "\n".join(lines) + "\n"


def kinds(srt: str, rules: q.Rules = q.Rules()) -> list[str]:
    return sorted(i.kind for i in issues_for(srt, rules))


class AnswerKey(unittest.TestCase):
    def test_checker_reports_exactly_the_planted_defects(self):
        srt, key = g.build()
        got = sorted((i.number, i.kind) for i in issues_for(srt))
        want = sorted((k["number"], k["kind"]) for k in key)
        self.assertEqual(len(key), 22)
        self.assertEqual(got, want)

    def test_every_rule_is_planted_twice(self):
        _, key = g.build()
        for kind in g.KINDS:
            self.assertEqual(sum(k["kind"] == kind for k in key), 2, kind)

    def test_a_file_with_nothing_planted_has_no_issues(self):
        srt, key = g.build(plant=False)
        self.assertEqual(key, [])
        self.assertEqual(issues_for(srt), [])

    def test_other_seeds_give_the_same_result(self):
        for seed in (1, 2, 3, 5, 8, 13, 21):
            srt, key = g.build(seed=seed)
            self.assertEqual(sorted((i.number, i.kind) for i in issues_for(srt)), sorted((k["number"], k["kind"]) for k in key), seed)

    def test_committed_fixture_files_match_the_generator(self):
        srt, key = g.build()
        # Default newline handling on purpose: Git on Windows may check the file out with CRLF line endings.
        with open(os.path.join(HERE, "fixtures", "planted.srt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), srt)
        with open(os.path.join(HERE, "fixtures", "planted.key.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), key)


class Boundaries(unittest.TestCase):
    """Each rule is checked one step inside and one step outside its limit."""

    def test_line_length(self):
        self.assertEqual(kinds(one("00:00:01,000", "00:00:06,000", "x" * 42)), [])
        self.assertEqual(kinds(one("00:00:01,000", "00:00:06,000", "x" * 43)), ["line_too_long"])

    def test_number_of_lines(self):
        self.assertEqual(kinds(one("00:00:01,000", "00:00:06,000", "abc", "def")), [])
        self.assertEqual(kinds(one("00:00:01,000", "00:00:06,000", "abc", "def", "ghi")), ["too_many_lines"])

    def test_reading_speed(self):
        # 40 characters over 2 seconds is exactly 20 a second: allowed. One more character is not.
        self.assertEqual(kinds(one("00:00:01,000", "00:00:03,000", "a" * 40)), [])
        self.assertEqual(kinds(one("00:00:01,000", "00:00:03,000", "a" * 41)), ["too_fast"])

    def test_line_break_counts_as_one_character(self):
        # 20 + 1 + 19 = 40 characters in 2 s is allowed, 20 + 1 + 20 = 41 is not
        self.assertEqual(kinds(one("00:00:01,000", "00:00:03,000", "a" * 20, "b" * 19)), [])
        self.assertEqual(kinds(one("00:00:01,000", "00:00:03,000", "a" * 20, "b" * 20)), ["too_fast"])

    def test_shortest_and_longest_time_on_screen(self):
        self.assertEqual(kinds(one("00:00:01,000", "00:00:01,833", "Hi")), [])
        self.assertEqual(kinds(one("00:00:01,000", "00:00:01,832", "Hi")), ["too_short"])
        self.assertEqual(kinds(one("00:00:01,000", "00:00:08,000", "Hello")), [])
        self.assertEqual(kinds(one("00:00:01,000", "00:00:08,001", "Hello")), ["too_long"])

    def test_gap_and_overlap(self):
        def two(second_start: str) -> str:
            return one("00:00:01,000", "00:00:03,000", "First", number=1) + "\n" + one(second_start, "00:00:06,000", "Second", number=2)
        self.assertEqual(kinds(two("00:00:03,083")), [])
        self.assertEqual(kinds(two("00:00:03,082")), ["tiny_gap"])
        self.assertEqual(kinds(two("00:00:03,000")), ["tiny_gap"])
        self.assertEqual(kinds(two("00:00:02,999")), ["overlap"])

    def test_end_not_after_start_reports_one_issue_only(self):
        self.assertEqual(kinds(one("00:00:05,000", "00:00:04,000", "Hello")), ["end_before_start"])
        self.assertEqual(kinds(one("00:00:05,000", "00:00:05,000", "Hello")), ["end_before_start"])

    def test_numbering_gap_is_a_warning_and_counts_once(self):
        three = (one("00:00:01,000", "00:00:03,000", "A", number=1) + "\n" + one("00:00:04,000", "00:00:06,000", "B", number=3)
                 + "\n" + one("00:00:07,000", "00:00:09,000", "C", number=4))
        self.assertEqual([(i.number, i.kind, i.severity) for i in issues_for(three)], [(3, "bad_number", "warning")])

    def test_settings_can_be_changed(self):
        strict = q.Rules(max_chars=30)
        self.assertEqual(kinds(one("00:00:01,000", "00:00:06,000", "x" * 31), strict), ["line_too_long"])


class Reading(unittest.TestCase):
    def test_bom_windows_line_endings_and_dot_separators(self):
        srt = "﻿1\r\n00:00:01.000 --> 00:00:03.500\r\nHello there\r\n\r\n2\r\n00:00:04.000 --> 00:00:06.000\r\nSecond one\r\n"
        caps, bad = q.parse_srt(srt)
        self.assertEqual(bad, [])
        self.assertEqual([(c.number, c.start_ms, c.end_ms, c.lines) for c in caps], [(1, 1000, 3500, ["Hello there"]), (2, 4000, 6000, ["Second one"])])

    def test_short_millisecond_fields(self):
        caps, _ = q.parse_srt("1\n00:00:01,5 --> 00:00:02,25\nHi\n")
        self.assertEqual((caps[0].start_ms, caps[0].end_ms), (1500, 2250))

    def test_a_missing_number_is_still_read(self):
        caps, bad = q.parse_srt("00:00:01,000 --> 00:00:03,000\nNo number here\n")
        self.assertEqual((len(caps), bad), (1, []))
        self.assertIsNone(caps[0].number)

    def test_garbage_becomes_an_issue_not_a_crash(self):
        srt = (one("00:00:01,000", "00:00:03,000", "Fine") + "\n2\nthis is not a time line\nsome text\n\n"
               + one("00:00:05,000", "00:00:07,000", "Also fine", number=3))
        caps, bad = q.parse_srt(srt)
        self.assertEqual(len(caps), 2)
        self.assertEqual([(b.number, b.kind) for b in bad], [(2, "unreadable_block")])

    def test_empty_and_blank_files(self):
        for text in ("", "\n\n\n", "   \n"):
            self.assertEqual(q.parse_srt(text), ([], []))

    def test_old_windows_encoding_is_read(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "old.srt")
            with open(p, "wb") as f:
                f.write("1\n00:00:01,000 --> 00:00:03,000\nCaf\xe9 au lait\n".encode("cp1252"))
            caps, issues = q.check_file(p)
            self.assertEqual(caps[0].lines, ["Café au lait"])
            self.assertEqual(issues, [])


class CommandLine(unittest.TestCase):
    def run_cli(self, *args: str) -> tuple[int, str]:
        buf = StringIO()
        with redirect_stdout(buf):
            code = q.main(list(args))
        return code, buf.getvalue()

    def test_exit_code_and_summary_on_the_planted_file(self):
        code, out = self.run_cli(os.path.join(HERE, "fixtures", "planted.srt"))
        self.assertEqual(code, 1)
        self.assertIn("120 captions read", out)

    def test_exit_code_is_zero_for_a_clean_file(self):
        srt, _ = g.build(plant=False)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "clean.srt")
            with open(p, "w", encoding="utf-8") as f:
                f.write(srt)
            code, out = self.run_cli(p)
        self.assertEqual((code, "none" in out), (0, True))

    def test_json_output_can_be_read_back(self):
        code, out = self.run_cli(os.path.join(HERE, "fixtures", "planted.srt"), "--json")
        data = json.loads(out)
        self.assertEqual((code, data["captions"], len(data["issues"])), (1, 120, 22))


@unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
class Loudness(unittest.TestCase):
    """Tones of a known level. A 997 Hz sine that peaks at P dBFS measures about P - 3.01 LUFS (the standard's own calibration point)."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="loud-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def tone(self, name: str, volume: float) -> str:
        path = os.path.join(self.dir, name + ".wav")
        subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000:duration=6",
                        "-af", f"volume={volume}", path], check=True)
        return path

    @staticmethod
    def expected_lufs(volume: float) -> float:
        return 20 * math.log10(0.125 * volume) - 3.01  # the lavfi sine starts at an amplitude of 0.125

    def test_measured_level_matches_the_known_level(self):
        for name, volume in (("quiet", 0.8), ("loud", 2.5), ("mid", 1.8)):
            got = q.measure_loudness(self.tone(name, volume)).integrated_lufs
            self.assertAlmostEqual(got, self.expected_lufs(volume), delta=0.3, msg=name)

    def test_too_quiet_too_loud_and_just_right(self):
        self.assertTrue(any("below" in p for p in q.measure_loudness(self.tone("quiet", 0.8)).problems))
        self.assertTrue(any("above" in p for p in q.measure_loudness(self.tone("loud", 2.5)).problems))
        self.assertEqual(q.measure_loudness(self.tone("mid", 1.8)).problems, [])

    def test_true_peak_is_checked_on_its_own(self):
        r = q.measure_loudness(self.tone("peaky", 7.6), target=-3.5, tolerance=1.0)  # loudness on target, peak at -0.45 dBFS
        self.assertEqual(len(r.problems), 1)
        self.assertIn("true peak", r.problems[0])

    def test_silence_is_reported(self):
        self.assertTrue(any("silent" in p for p in q.measure_loudness(self.tone("silent", 0)).problems))

    def test_a_file_that_is_not_media_gives_a_clear_error(self):
        bad = os.path.join(self.dir, "not-audio.wav")
        with open(bad, "w") as f:
            f.write("this is text")
        with self.assertRaises(RuntimeError):
            q.measure_loudness(bad)


if __name__ == "__main__":
    unittest.main()
