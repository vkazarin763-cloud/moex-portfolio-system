import copy
from datetime import timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from .engine import run,signal,valid_quote,START,RULES,fee
from .fixture import demo,bars,step,START_AT,q
from .archive import audit

class ModelTests(unittest.TestCase):
    def setUp(self):
        self.p=demo()
    def test_three_books_two_directions_and_costs(self):
        out=run(self.p)
        self.assertFalse(out["trade_enabled"]);self.assertFalse(out["verified_edge"])
        self.assertEqual(set(out["models"]),set(RULES))
        for mode,book in out["models"].items():
            self.assertEqual(book["start_kop"],START)
            self.assertEqual((book["opens"],book["closes"],book["open_positions"]),(2,2,0))
            self.assertEqual({t["direction"] for t in book["trades"]},{"LONG","SHORT"})
            self.assertGreater(book["fee_kop"],0);self.assertGreater(book["short_borrow_kop"],0)
            self.assertLess(book["net_mark_after_exit_fee_kop"],START)
            self.assertEqual(book["net_mark_after_exit_fee_kop"],START+sum(t["price_net_fees_kop"] for t in book["trades"] if t["action"]=="CLOSE")-book["short_borrow_kop"])
    def test_synthetic_benchmarks_never_claim_real(self):
        a=run(self.p)["benchmarks"]
        self.assertFalse(a["real_comparison_available"]);self.assertIsNone(a["original_portfolio_same_start_bp"])
        self.assertEqual(a["cash_net_bp"],0);self.assertEqual(float(a["synthetic_stock_proxy_gross_bp"]),0)
        self.assertGreater(float(a["synthetic_bond_proxy_gross_bp"]),0)
    def test_benchmark_missing_no_substitution(self):
        del self.p["steps"][-1]["benchmark"]
        a=run(self.p)["benchmarks"]
        self.assertIsNone(a["synthetic_stock_proxy_gross_bp"]);self.assertIsNone(a["synthetic_bond_proxy_gross_bp"])
    def test_horizons_differ(self):
        d=run(self.p)["models"]
        dates={k:{t["at"] for t in b["trades"] if t["action"]=="CLOSE"} for k,b in d.items()}
        self.assertEqual(len(set.union(*dates.values())),3)
        self.assertLess(next(iter(dates["intraday"])),next(iter(dates["short_1_5"])))
        self.assertLess(next(iter(dates["short_1_5"])),next(iter(dates["medium_2_8w"])))
    def test_intent_never_fills_at_same_bar(self):
        self.p["steps"]=self.p["steps"][:1]
        for b in run(self.p)["models"].values():
            self.assertEqual(b["opens"],0);self.assertEqual(b["pending"],2)
    def test_only_later_quote(self):
        self.p["steps"]=self.p["steps"][:2]
        self.p["steps"][1]["quotes"]=self.p["steps"][0]["quotes"]
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],0)
    def test_watch_is_not_active(self):
        for v in self.p["ideas"].values():v["thesis"]="WATCH"
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],0)
    def test_future_thesis_not_admitted(self):
        for v in self.p["ideas"].values():v["known_at"]=(START_AT+timedelta(days=1)).isoformat()
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],0)
    def test_real_packet_rejected(self):
        self.p["synthetic"]=False
        with self.assertRaisesRegex(ValueError,"synthetic_only"):run(self.p)
    def test_live_switch_rejected(self):
        self.p["trade_enabled"]=True
        with self.assertRaisesRegex(ValueError,"synthetic_only"):run(self.p)
    def test_unknown_regime_blocks(self):
        self.p["steps"][0]["regime"]={}
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],0)
    def test_up_regime_blocks_short(self):
        for v in self.p["steps"][0]["regime"].values():v["value"]="UP"
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],1)
    def test_regime_changes_between_signal_fill(self):
        for v in self.p["steps"][1]["regime"].values():v["value"]="DOWN"
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],1)
    def test_short_without_borrow(self):
        for s in self.p["steps"]:s["quotes"]["TESTS"]["synthetic_borrow_shares"]=0
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],1)
    def test_quote_spread_blocks(self):
        for s in self.p["steps"][:2]:s["quotes"]["TESTL"]["ask"]=11000
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],1)
    def test_stale_quote_blocks(self):
        for s in self.p["steps"][:2]:s["quotes"]["TESTS"]["at"]=(START_AT-timedelta(minutes=2)).isoformat()
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],1)
    def test_quote_drift_blocks(self):
        for q0 in self.p["steps"][1]["quotes"].values():q0.update(ask=10401,bid=10399)
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],0)
    def test_no_late_entry(self):
        self.p["steps"][1]["at"]=(START_AT+timedelta(minutes=30)).isoformat()
        self.p["steps"][1]["minutes_to_close"]=330
        for v in self.p["steps"][1]["quotes"].values():v["at"]=self.p["steps"][1]["at"]
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],0)
    def test_order_does_not_cross_session(self):
        self.p["steps"]=self.p["steps"][:2]
        self.p["steps"][1]=step(START_AT+timedelta(days=1),101,359)
        for b in run(self.p)["models"].values():self.assertEqual(b["opens"],0)
    def test_stop_uses_executable_side(self):
        self.p["steps"]=self.p["steps"][:2]+[step(START_AT+timedelta(minutes=2),100,358,price=9800)]
        result=run(self.p)["models"]
        for b in result.values():
            ex=[t for t in b["trades"] if t["action"]=="CLOSE" and t["direction"]=="LONG"]
            self.assertEqual(ex[0]["reason"],"stop");self.assertEqual(ex[0]["price_kop"],9799)
    def test_target_short_on_ask(self):
        self.p["steps"]=self.p["steps"][:2]+[step(START_AT+timedelta(minutes=2),100,358,price=9800)]
        for b in run(self.p)["models"].values():
            ex=[t for t in b["trades"] if t["action"]=="CLOSE" and t["direction"]=="SHORT"]
            self.assertEqual(ex[0]["reason"],"target");self.assertEqual(ex[0]["price_kop"],9801)
    def test_intraday_missing_exit_not_backdated(self):
        self.p["steps"]=self.p["steps"][:4];self.p["steps"][2]["quotes"]={}
        b=run(self.p)["models"]["intraday"]
        self.assertTrue(all(t["reason"]=="missed_session_exit" for t in b["trades"] if t["action"]=="CLOSE"))
        self.assertFalse(b["drawdown_complete"])
    def test_missing_final_quote_unresolved(self):
        self.p["steps"]=self.p["steps"][:3];self.p["steps"][2]["quotes"]={}
        b=run(self.p)["models"]["intraday"]
        self.assertIsNone(b["net_mark_after_exit_fee_kop"]);self.assertEqual(b["unresolved"],2)
    def test_partial_exit_depth(self):
        self.p["steps"]=self.p["steps"][:3]
        for z in self.p["steps"][2]["quotes"].values():z["depth_lots"]=1
        b=run(self.p)["models"]["intraday"]
        self.assertEqual(b["closes"],0);self.assertEqual(b["partial_closes"],2)
        self.assertEqual(b["unresolved"],2)
    def test_invalidated_thesis_closes(self):
        self.p["steps"]=self.p["steps"][:3]
        self.p["steps"][2]["idea_updates"]={"TESTL":dict(direction="LONG",thesis="INVALID",known_at=self.p["steps"][2]["at"])}
        for b in run(self.p)["models"].values():
            self.assertEqual([x["reason"] for x in b["trades"] if x["action"]=="CLOSE" and x["ticker"]=="TESTL"],["thesis_invalid"])
    def test_duplicate_steps_rejected(self):
        self.p["steps"].insert(1,copy.deepcopy(self.p["steps"][0]))
        with self.assertRaisesRegex(ValueError,"nonmonotonic"):run(self.p)
    def test_no_reentry_same_bar_after_close(self):
        self.p["steps"]=self.p["steps"][:2]+[step(START_AT+timedelta(minutes=2),100,358,self.p["steps"][0]["frames"],price=9800)]
        for b in run(self.p)["models"].values():self.assertEqual(b["pending"],0)
    def test_future_revision_rejected(self):
        self.p["steps"][1]["idea_updates"]={"TESTL":dict(direction="LONG",thesis="INVALID",known_at=(START_AT+timedelta(days=1)).isoformat())}
        with self.assertRaisesRegex(ValueError,"revision_clock"):run(self.p)
    def test_duplicate_runs_equal(self):
        self.assertEqual(run(self.p),run(copy.deepcopy(self.p)))
    def test_archive_rejects_unknown_file(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"x.zip";f.write_bytes(b"not authorized archive")
            with self.assertRaisesRegex(ValueError,"archive_digest"):audit(f)

class SignalTests(unittest.TestCase):
    def test_confirm_long_and_short_all_modes(self):
        for m in RULES:
            for d,sign in (("LONG",1),("SHORT",-1)):
                self.assertEqual(signal(m,d,bars(m,sign),START_AT)[1],"confirmed")
    def test_future_bar_rejected(self):
        v=bars("intraday",1);v[-1]["end"]=(START_AT+timedelta(seconds=1)).isoformat()
        self.assertEqual(signal("intraday","LONG",v,START_AT)[1],"future_or_unordered_bar")
    def test_unclosed_index_rejected(self):
        v=bars("intraday",1);v[-1]["index_end"]=v[-2]["end"]
        self.assertEqual(signal("intraday","LONG",v,START_AT)[1],"reference_not_aligned")
    def test_gap(self):
        v=bars("intraday",1);v[-1]["seq"]+=1
        self.assertEqual(signal("intraday","LONG",v,START_AT)[1],"gap")
    def test_wrong_direction(self):
        self.assertEqual(signal("short_1_5","SHORT",bars("short_1_5",1),START_AT)[1],"no_confirmation")
    def test_unreleased_bar(self):
        v=bars("intraday",1);v[-1]["known_at"]=(START_AT+timedelta(seconds=1)).isoformat()
        self.assertEqual(signal("intraday","LONG",v,START_AT)[1],"unknown_at_decision")
    def test_volume_filter(self):
        v=bars("intraday",1);v[-1]["volume"]=500
        self.assertEqual(signal("intraday","LONG",v,START_AT)[1],"no_confirmation")
    def test_corporate_action_unknown(self):
        a=q(START_AT);a["events_clear"]=False
        self.assertFalse(valid_quote(a,START_AT))
    def test_crossed_quote(self):
        a=q(START_AT);a["bid"]=a["ask"]+1
        self.assertFalse(valid_quote(a,START_AT))
    def test_fee_ceil(self):
        self.assertEqual(fee(1),1)
    def test_journal_replay_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"journal.json"
            command=[sys.executable,"-B","-m","swing_bot","demo","--output",str(f)]
            a=subprocess.check_output(command);sha=f.read_bytes()
            self.assertEqual(a,subprocess.check_output(command))
            self.assertEqual(sha,f.read_bytes())
            f.write_text("{}")
            self.assertNotEqual(subprocess.run(command,capture_output=True).returncode,0)
            self.assertEqual(f.read_text(),"{}")

if __name__=="__main__":unittest.main()
