"""Read-only offline diagnostic of archived strict observations; aggregate hypothetical replay only, no orders or network."""
from arbitrage.streaming_paper import StreamingModel
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import unittest


class PairDiagnostic:
    def __init__(self, units, sizes):
        if type(units) is not int or units < 1 or len(sizes) != 2 or any(
                type(x) is not int or x < 1 or units % x for x in sizes):
            raise ValueError("invalid matched exposure")
        self.models = {"raw_underlying": StreamingModel(units), "if_contracts": StreamingModel(units)}
        self.scale = [sizes[0]]*2 + [sizes[1]]*2
        self.units = units
        self.required_contracts = [units // sizes[0]] * 2 + [units // sizes[1]] * 2
        self.stats = Counter()
        self.last = self.epoch = None
        self.window = 0
        self.shadow_last = self.shadow_epoch = None
        self.shadow_window = 0

    def feed(self, row):
        t, epoch, d = row["observed_at_ms"], row["epoch"], row["depth"]
        if (row["status"] != "strict_source_filter" or type(t) is not int
                or len(epoch) != 3 or any(type(x) is not int or x < 0 for x in epoch)
                or len(d) != 4 or any(type(x) is not int or x < 0 for x in d)):
            raise ValueError("invalid strict observation")
        for key, model in self.models.items():
            depth = d if key=="raw_underlying" else [v*m for v,m in zip(d,self.scale)]
            model.feed(dict(row,depth=depth))
            model.tickets.clear()  # retain aggregate diagnostics only
        self.stats["rows"] += 1
        if self.last is not None:
            elapsed = t - self.last
            if elapsed <= 0:
                raise ValueError("time regression")
            gap = elapsed > 5000
            changed = epoch != self.epoch
            if gap or changed:
                self.stats["reset"] += 1
                self.stats["reset_gap"] += int(gap)
                self.stats["reset_pair_epoch"] += int(epoch[0] != self.epoch[0])
                self.stats["reset_book_epoch"] += int(epoch[1:] != self.epoch[1:])
                self.stats["reset_pair_only_no_gap"] += int(
                    not gap and epoch[0] != self.epoch[0] and epoch[1:] == self.epoch[1:])
                self.window = 0
                self.last = None
        if self.last is None or t - self.last >= 1000:
            self.stats["samples"] += 1
            original = all(x >= self.units for x in d)
            contracts = all(x >= required for x, required in zip(d, self.required_contracts))
            self.stats["thin_both"] += int(not contracts)
            self.stats["thin_only_underlying"] += int(contracts and not original)
            self.stats["depth_pass_original"] += int(original)
            self.stats["depth_pass_if_contracts"] += int(contracts)
            self.stats["warmup_ready_original"] += int(self.window >= 10)
            self.stats["ready_original_and_depth"] += int(self.window >= 10 and original)
            self.stats["ready_original_if_contracts"] += int(self.window >= 10 and contracts)
            for i, qty in enumerate(d):
                self.stats["thin_side_" + str(i)] += int(qty < self.units)
            self.window = min(30, self.window + 1)
            self.stats["max_window_original"] = max(self.stats["max_window_original"], self.window)
            self.last, self.epoch = t, epoch
        # Diagnostic counter only: can old strict reference points survive pair-level
        # freshness failures? No quotes are added from rejected observations,
        # no fills are simulated, and symbol-generation and >5s gaps still reset.
        if self.shadow_last is not None and (t-self.shadow_last > 5000
                                             or epoch[1:] != self.shadow_epoch):
            self.shadow_last = None
            self.shadow_window = 0
        if self.shadow_last is None or t-self.shadow_last >= 1000:
            self.stats["shadow_samples"] += 1
            self.stats["shadow_warmup_and_contract_depth"] += int(
                self.shadow_window >= 10 and all(x >= n for x, n in zip(d, self.required_contracts)))
            self.shadow_window = min(30, self.shadow_window + 1)
            self.stats["shadow_max_window"] = max(self.stats["shadow_max_window"], self.shadow_window)
            self.shadow_last, self.shadow_epoch = t, epoch[1:]

    def result(self):
        return {"required_underlying": self.units, "required_raw_if_contracts": self.required_contracts,
                "model_counts": {k:dict(m.stats, halted=m.halted) for k,m in self.models.items()},
                **self.stats}


def analyze(root, run):
    # Checkpoint is an atomically replaced file. Read only rows no later than its timestamp.
    paths = sorted(root.glob("vps-stream-*/forward/checkpoint.json"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths:
        if path.parents[1].name != run:
            continue
        try:
            checkpoint = json.loads(path.read_text())
            report = checkpoint["report"]
            if report.get("trade_enabled") is not False or report.get("run") != path.parents[1].name:
                raise ValueError("not a paper checkpoint")
            if report.get("units") and (path.parent / "strict.jsonl").is_file():
                break
        except (FileNotFoundError, KeyError):
            continue
    else:
        raise ValueError("no eligible archived checkpoint")
    cutoff = int(datetime.fromisoformat(checkpoint["saved_at"]).timestamp() * 1000)
    pairs = {name: PairDiagnostic(units, [report["sizes"][s] for s in report["pairs"][name]])
             for name, units in report["units"].items()}
    rows = 0
    with (path.parent / "strict.jsonl").open(encoding="utf-8") as src:
        for line in src:
            if not line.endswith("\n"):
                break
            row = json.loads(line)
            if row["observed_at_ms"] > cutoff:
                break
            if row["pair"] in pairs:
                pairs[row["pair"]].feed(row)
                rows += 1
    return {"research_only": True, "trade_enabled": False, "depth_units_verified": False,
            "run": report["run"], "snapshot": checkpoint["saved_at"], "rows": rows,
            "note": "The contract and shadow counters are hypotheses, not trade signals or a change to the live model.",
            "pairs": {name: pair.result() for name, pair in pairs.items()}}


class Tests(unittest.TestCase):
    def row(self, t, depth=1, epoch=(1, 1, 1)):
        from arbitrage.test_streaming_paper import row
        return dict(row(t,depth=depth),epoch=list(epoch))

    def test_contract_only_below_cost(self):
        p = PairDiagnostic(100,[100,100])
        for i in range(12):
            r = self.row(1000+i*1000)
            r["right_bid"] = str(101 + (0.02 if i==11 else (i%2)*0.001))
            r["right_ask"] = str(float(r["right_bid"])+0.01)
            p.feed(r)
        counts = p.result()["model_counts"]
        self.assertEqual(counts["raw_underlying"]["thin"],12)
        self.assertEqual(counts["if_contracts"]["below_cost"],1)
        self.assertEqual(p.stats["thin_only_underlying"],12)

    def test_depth_and_warmup(self):
        p = PairDiagnostic(100, [100, 100])
        for i in range(12):
            p.feed(self.row(1000+i*1000))
        self.assertEqual(p.stats["depth_pass_original"], 0)
        self.assertEqual(p.stats["depth_pass_if_contracts"], 12)
        self.assertEqual(p.stats["ready_original_if_contracts"], 2)

    def test_epoch_and_gap(self):
        p = PairDiagnostic(100, [100, 100])
        p.feed(self.row(1000, 100))
        p.feed(self.row(2000, 100, (2,1,1)))
        p.feed(self.row(3000, 100, (2,2,1)))
        p.feed(self.row(10000, 100, (2,2,1)))
        self.assertEqual(p.stats["reset"], 3)
        self.assertEqual(p.stats["reset_pair_only_no_gap"], 1)
        self.assertEqual(p.stats["reset_book_epoch"], 1)
        self.assertEqual(p.stats["reset_gap"], 1)
        self.assertEqual(p.stats["max_window_original"], 1)
        self.assertEqual(p.stats["shadow_max_window"], 2)

    def test_mismatched_sizes(self):
        p = PairDiagnostic(100, [25,100])
        p.feed(self.row(1000, 1))
        self.assertEqual(p.required_contracts, [4,4,1,1])
        self.assertEqual(p.stats["depth_pass_if_contracts"], 0)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        unittest.main(argv=["diagnostic"])
    elif args.root and args.run:
        print(json.dumps(analyze(args.root,args.run), ensure_ascii=False))
    else:
        parser.error("--root and --run or --self-test required")
