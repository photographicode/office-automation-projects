"""Checks how run_bakeoff.run treats a transport fault, an unreadable reply and a half-written results line."""
import importlib.util
import json
import pathlib
import tempfile
import types
import unittest
import urllib.error

spec = importlib.util.spec_from_file_location("rb", pathlib.Path(__file__).with_name("run_bakeoff.py"))
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)
rb.time.sleep = lambda s: None


def args(n=3):
    return types.SimpleNamespace(task="eob", model="m", provider="ollama", offset=0, n=n)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        rb.RES = self.tmp

    def rows(self):
        f = next(self.tmp.glob("*.jsonl"))
        return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip().endswith("}")]

    def test_transport_fault_records_nothing(self):
        def boom(*a, **k):
            raise urllib.error.URLError("refused")
        rb.ask = boom
        rb.run(args())
        self.assertEqual(list(self.tmp.glob("*.jsonl")), [])

    def test_unreadable_reply_is_a_miss_for_the_model(self):
        rb.ask = lambda *a, **k: "not json"
        rb.run(args())
        self.assertEqual([r["parse_ok"] for r in self.rows()], [False, False, False])

    def test_half_written_line_is_run_again_not_a_crash(self):
        rb.ask = lambda *a, **k: "not json"
        rb.run(args(1))
        f = next(self.tmp.glob("*.jsonl"))
        f.write_text(f.read_text(encoding="utf-8") + '{"id": "EOB-0002', encoding="utf-8")
        rb.run(args(2))
        self.assertEqual([r["id"] for r in self.rows()], ["EOB-0001", "EOB-0002"])


if __name__ == "__main__":
    unittest.main()
