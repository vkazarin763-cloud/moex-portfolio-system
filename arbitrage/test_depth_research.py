import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from arbitrage.depth_research import ParallelDepthStudy, inspect_top
from arbitrage.streaming_paper import StreamingModel
from arbitrage.test_streaming_paper import row, baseline
from arbitrage.continuous import run_locked

def metadata():
    return dict(trade_enabled=False,units={"A/B":100},sizes={"A@RTSX":25,"B@RTSX":100},
                pairs={"A/B":["A@RTSX","B@RTSX"]})

def strict(t,depth=(4,4,1,1),spread=1):
    r=row(t,spread)
    r.update(pair="A/B",depth=list(depth))
    return r

class DepthResearchTests(unittest.TestCase):
    def test_matched_contract_counts(self):
        study=ParallelDepthStudy(metadata())
        for i in range(12):
            study.feed(strict(10000+i*1000,spread=1+(i%2)*.1))
        r=study.result()["pairs"]["A/B"]
        self.assertEqual(r["required_raw_if_contracts"],[4,4,1,1])
        self.assertEqual(r["raw_observation_counts"]["contract_hypothesis_pass"],12)
        self.assertEqual(r["raw_observation_counts"]["original_depth_pass"],0)
        self.assertFalse(study.result()["depth_units_verified"])

    def test_insufficient_one_side(self):
        study=ParallelDepthStudy(metadata())
        study.feed(strict(10000,(3,4,1,1)))
        self.assertEqual(study.result()["pairs"]["A/B"]["raw_observation_counts"]["contract_hypothesis_pass"],0)

    def test_false_verification_not_promoted(self):
        study=ParallelDepthStudy(metadata())
        r=strict(10000); r["quantity_verified"]=True
        with self.assertRaises(ValueError):
            study.feed(r)

    def test_exact_book_depth(self):
        symbol="A@RTSX"
        raw={"symbol":symbol,"orderbook":{"rows":[
            {"price":{"value":"100"},"buy_size":{"value":"1"},
             "timestamp":"2026-12-25T04:05:00Z"},
            {"price":{"value":"101"},"sell_size":{"value":"3"},
             "timestamp":"2026-12-25T04:05:00Z"}]}}
        evidence=inspect_top(symbol,raw,100)
        self.assertEqual(evidence["inconsistent_with_whole_contracts_in_underlying"],2)
        self.assertFalse(evidence["units_verified"])
        raw["orderbook"]["rows"][0]["buy_size"]["value"]="1.5"
        self.assertIsNone(inspect_top(symbol,raw,100)["inconsistent_with_whole_contracts_in_underlying"])

    def test_continuous_keeps_primary_journal_unchanged(self):
        def fake(folder, report, seconds, on_ready, on_observation, idle_timeout):
            report.update(metadata())
            on_ready(report)
            for i in range(12):
                on_observation(strict(10000+i*1000,spread=1+(i%2)*.1))
            for t,spread in [(22000,5),(23000,5),(24000,.5),(25000,.5)]:
                on_observation(strict(t,spread=spread))
            return 0
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch("arbitrage.continuous.capture",side_effect=fake):
                run_locked(root,1,depth_research=True)
            data=json.loads(next(root.glob("vps-stream-*/forward/report.json")).read_text())
            self.assertEqual(data["models"]["A/B"]["tickets"],[])
            self.assertEqual(data["depth_research"]["pairs"]["A/B"]["hypotheses"]["contract_depth_strict_reference"]["closed"],1)
            live=json.loads((root/"live-status.json").read_text())
            self.assertEqual(live["closed"],0)
            self.assertFalse(live["trade_enabled"])
            self.assertFalse(live["depth_research"]["depth_units_verified"])

    def test_reject_spot_pair(self):
        m=metadata(); m["pairs"]["A/B"][0]="A@MISX"; m["sizes"]["A@MISX"]=25
        with self.assertRaises(ValueError):
            ParallelDepthStudy(m)

if __name__=="__main__":
    unittest.main()
