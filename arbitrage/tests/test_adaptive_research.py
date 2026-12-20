import json
import tempfile
import unittest
from pathlib import Path
from arbitrage.adaptive_research import evaluate,select
from arbitrage.tests.test_intraday_research import sequence,row


class AdaptiveTests(unittest.TestCase):
    def test_no_evidence(self):
        r=evaluate([], "strict_source_filter",30,100)
        self.assertEqual(r["status"],"observe_only")
        self.assertIn("insufficient_closed_trades",r["reasons"])

    def test_one_win_not_enough(self):
        r=evaluate([sequence()+[row(21000,"104.90")]],"strict_source_filter",30,100)
        self.assertEqual(r["closed"],1)
        self.assertEqual(r["wins"],1)
        self.assertEqual(r["status"],"observe_only")

    def test_unresolved_blocks_selection(self):
        r=evaluate([sequence()],"strict_source_filter",30,100)
        self.assertEqual(r["unresolved"],1)
        self.assertIn("unresolved_positions",r["reasons"])

    def test_consistent_only_never_qualifies(self):
        r=evaluate([],"consistent_only",30,100)
        self.assertIn("consistency_only",r["reasons"])

    def test_duplicate_capture_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a","b"):
                p=Path(tmp)/name
                p.mkdir()
                (p/"report.json").write_text(json.dumps(dict(status="ok",
                    permission_verified=False,hedge_units={"X/Y":100})))
                rows=[dict(r,pair="X/Y") for r in sequence()]
                (p/"strict.jsonl").write_text("\n".join(map(json.dumps,rows)))
                (p/"confirmed.jsonl").write_text("")
            r=select([tmp])
            self.assertEqual(r["rejected_blocks"]["duplicate_block"],1)
            self.assertEqual(len(r["models"]),6)
            self.assertEqual(r["research_selection"],{})
            self.assertFalse(r["trade_enabled"])
