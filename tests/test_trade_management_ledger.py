import tempfile
import unittest
from pathlib import Path

from signal_hub.ledger import Ledger


class TradeManagementLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.temp.name) / "signals.sqlite3")
        self.ledger.db.execute(
            """INSERT INTO signals
               (signal_id,source,source_url,collected_at,target_prices,raw_text,
                completeness,parse_notes)
               VALUES('sig-1','test','https://example.test','2026-12-08T10:00:00Z',
                      '[]','test signal','complete','[]')"""
        )
        self.ledger.db.execute(
            """INSERT INTO virtual_trades
               (signal_id,instrument,direction,opened_at,entry_price,latest_at,
                latest_price,gross_return_pct,status)
               VALUES('sig-1','SBER@MISX','LONG','2026-12-08T10:00:00Z',
                      100,'2026-12-08T10:00:00Z',100,0,'open')"""
        )
        self.ledger.db.commit()

    def tearDown(self):
        self.ledger.close()
        self.temp.cleanup()

    def test_management_state_is_initialized_once(self):
        self.assertTrue(self.ledger.initialize_trade_management(
            "sig-1", "LONG", 100, 97, [104.5, 106],
            "2026-12-08T11:00:00Z",
        ))
        self.assertTrue(self.ledger.initialize_trade_management(
            "sig-1", "LONG", 100, 96, [105, 108],
            "2026-12-08T12:00:00Z",
        ))
        state = self.ledger.get_trade_management_state("sig-1")
        self.assertEqual(state["initial_stop"], 97)
        self.assertEqual(state["current_target"], 106)

    def test_history_is_idempotent_and_stop_only_tightens(self):
        self.ledger.initialize_trade_management(
            "sig-1", "LONG", 100, 97, [104.5, 106],
            "2026-12-08T11:00:00Z",
        )
        decision = {
            "available": True, "action": "TIGHTEN_STOP",
            "last_closed_h1_at": "2026-12-08T12:00:00+00:00",
            "close": 102, "r_multiple": 0.67,
            "proposed_stop": 99, "target": 106,
        }
        self.assertTrue(self.ledger.record_trade_management_decision(
            "sig-1", "2026-12-08T12:05:00Z", decision,
        ))
        self.assertFalse(self.ledger.record_trade_management_decision(
            "sig-1", "2026-12-08T12:10:00Z", decision,
        ))
        state = self.ledger.get_trade_management_state("sig-1")
        self.assertEqual(state["current_stop"], 99)
        self.assertEqual(self.ledger.trade_management_report()["management_snapshots"], 1)

    def test_short_stop_only_tightens_downward(self):
        self.ledger.initialize_trade_management(
            "sig-1", "SHORT", 100, 103, [95, 94],
            "2026-12-08T11:00:00Z",
        )
        decision = {
            "available": True, "action": "TIGHTEN_STOP",
            "last_closed_h1_at": "2026-12-08T12:00:00+00:00",
            "close": 98, "r_multiple": 0.67,
            "proposed_stop": 101, "target": 94,
        }
        self.ledger.record_trade_management_decision(
            "sig-1", "2026-12-08T12:05:00Z", decision,
        )
        state = self.ledger.get_trade_management_state("sig-1")
        self.assertEqual(state["current_stop"], 101)

    def test_comparison_report_uses_completed_pairs_only(self):
        comparison = {
            "available": True,
            "last_closed_h1_at": "2026-12-08T12:00:00+00:00",
            "baseline": {"status": "closed", "realized_or_mark_r": 1.5},
            "adaptive": {"status": "closed", "realized_or_mark_r": 2.0},
            "difference_r": 0.5,
        }
        self.assertTrue(self.ledger.save_trade_management_comparison(
            "sig-1", "2026-12-08T12:05:00Z", comparison,
        ))
        report = self.ledger.trade_management_report()
        self.assertEqual(report["comparison_trades"], 1)
        self.assertEqual(report["both_methods_completed"], 1)
        self.assertEqual(report["completed_baseline_avg_r"], 1.5)
        self.assertEqual(report["completed_adaptive_avg_r"], 2.0)
        self.assertEqual(report["completed_adaptive_minus_baseline_avg_r"], 0.5)

    def test_closed_virtual_trade_remains_in_shadow_replay_until_both_methods_exit(self):
        self.ledger.db.execute(
            """UPDATE virtual_trades SET status='closed',exit_at='2026-12-08T12:00:00Z',
               exit_price=104,exit_reason='take_profit' WHERE signal_id='sig-1'"""
        )
        self.ledger.db.execute(
            """INSERT INTO agent_trade_plans(signal_id,plan_json,created_at)
               VALUES('sig-1','{"available":true,"stop":97,"targets":[104.5,106]}',
                      '2026-12-08T11:00:00Z')"""
        )
        self.ledger.db.execute(
            """INSERT INTO trade_management_comparisons
               (signal_id,evaluated_at,last_bar_at,baseline_status,baseline_r,
                adaptive_status,adaptive_r,difference_r,comparison_json)
               VALUES('sig-1','2026-12-08T12:00:00Z','2026-12-08T11:00:00+00:00',
                      'closed',1.5,'open',1.3,-0.2,'{}')"""
        )
        self.ledger.db.commit()
        self.assertEqual(
            self.ledger.closed_trade_comparison_instruments(), ["SBER@MISX"]
        )
        candidates = self.ledger.closed_trade_comparison_candidates("SBER@MISX")
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["signal_id"], "sig-1")
        self.assertEqual(candidates[0]["plan"]["stop"], 97)


if __name__ == "__main__":
    unittest.main()
