"""Stdlib unittest suite: python3 -m unittest discover -s tests -v"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent.audit_agent import PATTERNS, run_audit
from agent.sentry_adapter import init_sentry, send_trace, sentry_available
import make_sample_logs


class AuditAgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        make_sample_logs.make(cls.tmp.name, lines_per_file=120)
        cls.naive_result, cls.naive = run_audit(cls.tmp.name, "naive")
        cls.opt_result, cls.opt = run_audit(cls.tmp.name, "optimized")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_findings_both_modes(self):
        self.assertEqual(self.naive_result["hit_counts"],
                         self.opt_result["hit_counts"])
        self.assertTrue(all(c > 0 for c in
                            self.opt_result["hit_counts"].values()))

    def test_trace_shape(self):
        for tracer in (self.naive, self.opt):
            kinds = [s.kind for s in tracer.spans]
            self.assertEqual(kinds.count("agent"), 1)
            self.assertEqual(kinds.count("model"), 2)  # plan + summarize
            root = next(s for s in tracer.spans if s.kind == "agent")
            for s in tracer.spans:
                self.assertIsNotNone(s.end_ms)
                if s is not root:
                    self.assertIsNotNone(s.parent_id)
            model = next(s for s in tracer.spans if s.kind == "model")
            self.assertIn("gen_ai.usage.input_tokens", model.attributes)
            self.assertTrue(model.attributes["token_estimate"])

    def test_naive_has_duplicate_tool_calls(self):
        summary = self.naive.summary()
        self.assertGreater(summary["duplicate_tool_call_count"], 0)
        # read_file: len(PATTERNS) x 6 files; list_files: len(PATTERNS)
        self.assertEqual(summary["tool_calls_by_name"]["read_file"],
                         len(PATTERNS) * 6)
        self.assertEqual(summary["tool_calls_by_name"]["list_files"],
                         len(PATTERNS))

    def test_optimized_eliminates_duplicates_and_tokens(self):
        n, o = self.naive.summary(), self.opt.summary()
        self.assertEqual(o["duplicate_tool_call_count"], 0)
        self.assertEqual(o["tool_calls_by_name"]["read_file"], 6)
        self.assertEqual(o["tool_calls_by_name"]["list_files"], 1)
        self.assertLess(o["bytes_read"], n["bytes_read"])
        self.assertLess(o["est_input_tokens"], n["est_input_tokens"] // 4)

    def test_export_json_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "trace.json")
            data = self.opt.export_json(path)
            with open(path) as fh:
                loaded = json.load(fh)
            self.assertEqual(loaded["trace_id"], data["trace_id"])
            self.assertEqual(len(loaded["spans"]), len(self.opt.spans))


class SentryAdapterTest(unittest.TestCase):
    def test_noop_without_dsn(self):
        old = os.environ.pop("SENTRY_DSN", None)
        try:
            ok, reason = sentry_available()
            self.assertFalse(ok)
            self.assertIn("SENTRY_DSN", reason)
            self.assertFalse(init_sentry())
            self.assertFalse(send_trace({"trace_name": "x", "spans": []}))
        finally:
            if old is not None:
                os.environ["SENTRY_DSN"] = old


if __name__ == "__main__":
    unittest.main()
