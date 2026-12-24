"""Research-only replay of live archived strict rows, in two explicitly unverified hypotheses.

No market calls, orders, DB writes, service changes, or filling across a rejected
pair epoch. Contract-depth conversion is an assumption, not verified evidence.
"""
import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest

from arbitrage.streaming_paper import StreamingModel
from arbitrage.intraday_research import quotes


class ContractHypothesis(StreamingModel):
    def __init__(self, units, sizes, *, retain_reference=False):
        super().__init__(units)
        if type(units) is not int or units < 1 or len(sizes) != 2 or any(
                type(x) is not int or x < 1 or units % x for x in sizes):
            raise ValueError("invalid matched exposure")
        self.sizes = tuple(sizes)
        self.retain_reference = retain_reference
        self.last_raw_epoch = None
        self.last_raw_t = None

    def feed(self, row):
        if self.halted:
            return
        t, _ = quotes(row, "strict_source_filter")
        epoch, depth = row["epoch"], row["depth"]
        if (len(epoch) != 3 or any(type(x) is not int or x < 0 for x in epoch)
                or len(depth) != 4 or any(type(x) is not int or x < 0 for x in depth)):
            raise ValueError("invalid depth or epoch")
        if self.last_raw_t is not None and t <= self.last_raw_t:
            raise ValueError("nonmonotonic raw observation")
        # A modeled open position or pending fill cannot survive ANY raw epoch
        # discontinuity. Only the prior reference history is allowed to survive
        # a pair-only epoch change under the second research hypothesis.
        if (self.retain_reference and self.last_raw_epoch is not None
                and epoch[0] != self.last_raw_epoch[0]
                and epoch[1:] == self.last_raw_epoch[1:]
                and self.last is not None and 0 < t-self.last <= 5000):
            self.stats["pair_epoch_break"] += 1
            if self.pending is not None:
                self.stats["pending_cancelled_at_epoch"] += 1
            if self.position is not None:
                self.position["reason"] = "pair_epoch_break"
                self.stats["position_unresolved_at_epoch"] += 1
            self.position = self.pending = None
        self.last_raw_epoch = list(epoch)
        self.last_raw_t = t
        transformed = dict(row)
        transformed["depth"] = [q * s for q, s in zip(
            depth, [self.sizes[0]]*2 + [self.sizes[1]]*2)]
        if self.retain_reference:
            transformed["epoch"] = [0, epoch[1], epoch[2]]
        super().feed(transformed)

    def summarized(self):
        closed = [x for x in self.tickets if x["state"] == "closed"]
        unresolved = [x for x in self.tickets if x["state"] != "closed"]
        stress = [x["net_after_orphan_stress"] for x in closed]
        return dict(counts=dict(self.stats), closed=len(closed),
                    unresolved=len(unresolved), unresolved_reasons=dict(Counter(
                        x["reason"] for x in unresolved)), halted=self.halted,
                    positive_closed=sum(v > 0 for v in stress),
                    model_net_after_orphan_stress_rub=str(sum(stress, Decimal(0))) if stress else None)


def select_checkpoint(root):
    paths = sorted(root.glob("vps-stream-*/forward/checkpoint.json"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths:
        checkpoint = json.loads(path.read_text())
        report = checkpoint["report"]
        if report.get("trade_enabled") is not False or report.get("run") != path.parents[1].name:
            raise ValueError("not a paper checkpoint")
        if report.get("units") and (path.parent / "strict.jsonl").is_file():
            return path, checkpoint
    raise ValueError("no eligible archived checkpoint")


def replay(root):
    path, checkpoint = select_checkpoint(root)
    report = checkpoint["report"]
    cutoff = int(datetime.fromisoformat(checkpoint["saved_at"]).timestamp() * 1000)
    pairs = {}
    for pair, units in report["units"].items():
        sizes = [report["sizes"][symbol] for symbol in report["pairs"][pair]]
        pairs[pair] = {
            "strict_reference_contract_depth": ContractHypothesis(units, sizes),
            "retained_reference_contract_depth": ContractHypothesis(units, sizes, retain_reference=True),
        }
    rows = 0
    with (path.parent / "strict.jsonl").open(encoding="utf-8") as src:
        for line in src:
            if not line.endswith("\n"):
                break
            row = json.loads(line)
            if row["observed_at_ms"] > cutoff:
                break
            if row["pair"] in pairs:
                for model in pairs[row["pair"]].values():
                    model.feed(row)
                rows += 1
    return dict(research_only=True, trade_enabled=False, depth_units_verified=False,
                exchange_freshness_verified=False, cost_model_verified=False,
                carry_included=False, rows=rows, snapshot=checkpoint["saved_at"], run=report["run"],
                note="Separate hypothetical paper replays. No confirmed opportunities or executable fills.",
                pairs={pair:{name:model.summarized() for name,model in group.items()}
                       for pair,group in pairs.items()})


class Tests(unittest.TestCase):
    def row(self, t, spread=1, depth=1, epoch=(1,1,1)):
        return dict(status="strict_source_filter", pair="A/B", observed_at_ms=t,
                    source_book_ms=[t,t], quantity_verified=False,
                    exchange_freshness_verified=False, left_bid="100", left_ask="100.01",
                    right_bid=str(100+spread), right_ask=str(100.01+spread),
                    depth=[depth]*4, epoch=list(epoch))

    def warm(self, model):
        for i in range(12):
            model.feed(self.row(10000+i*1000, 1+(i%2)*.1))

    def test_contract_conversion(self):
        original = StreamingModel(100)
        hypo = ContractHypothesis(100,[100,100])
        rows = [self.row(10000+i*1000, 1+(i%2)*.1) for i in range(12)]
        rows += [self.row(22000,5), self.row(23000,5), self.row(24000,.5), self.row(25000,.5)]
        for row in rows:
            original.feed(row)
            hypo.feed(row)
        self.assertEqual(len(original.tickets), 0)
        self.assertEqual(hypo.summarized()["closed"], 1)
        self.assertEqual(hypo.summarized()["unresolved"], 0)

    def test_reference_only_crosses_pair_epoch(self):
        original = ContractHypothesis(100,[100,100])
        shadow = ContractHypothesis(100,[100,100],retain_reference=True)
        for i in range(20):
            row = self.row(10000+i*1000,1+(i%2)*.1,epoch=(i+1,1,1))
            original.feed(row)
            shadow.feed(row)
        self.assertEqual(len(original.history),1)
        self.assertEqual(len(shadow.history),20)
        shadow.feed(self.row(30000,epoch=(21,2,1)))
        self.assertEqual(len(shadow.history),1)
        shadow.feed(self.row(37000,epoch=(21,2,1)))
        self.assertEqual(len(shadow.history),1)

    def test_no_fill_across_pair_epoch(self):
        shadow = ContractHypothesis(100,[100,100],retain_reference=True)
        self.warm(shadow)
        shadow.feed(self.row(22000,5))
        self.assertIsNotNone(shadow.pending)
        shadow.feed(self.row(23000,5,epoch=(2,1,1)))
        self.assertEqual(len(shadow.tickets),0)
        self.assertEqual(shadow.stats["pending_cancelled_at_epoch"],1)

    def test_open_ticket_is_unresolved_at_pair_epoch(self):
        shadow = ContractHypothesis(100,[100,100],retain_reference=True)
        self.warm(shadow)
        shadow.feed(self.row(22000,5))
        shadow.feed(self.row(23000,5))
        self.assertIsNotNone(shadow.position)
        shadow.feed(self.row(24000,.5,epoch=(2,1,1)))
        self.assertEqual(shadow.summarized()["closed"],0)
        self.assertEqual(shadow.tickets[0]["reason"],"pair_epoch_break")

    def test_replay_cutoff_and_distinct_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/"vps-stream-test"/"forward"
            folder.mkdir(parents=True)
            cp={"saved_at":"1970-01-01T00:00:12+00:00",
                "report":{"run":"vps-stream-test","trade_enabled":False,"units":{"A/B":100},
                "sizes":{"A":100,"B":100},"pairs":{"A/B":["A","B"]}}}
            (folder/"checkpoint.json").write_text(json.dumps(cp))
            (folder/"strict.jsonl").write_text("".join(json.dumps(self.row(t))+"\n" for t in (10000,11000,13000)))
            result=replay(root)
            self.assertEqual(result["rows"],2)
            self.assertFalse(result["trade_enabled"])
            self.assertEqual(len(result["pairs"]["A/B"]),2)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path)
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        unittest.main(argv=["shadow_replay"])
    elif args.root:
        print(json.dumps(replay(args.root),ensure_ascii=False))
    else:
        parser.error("--root or --self-test required")
