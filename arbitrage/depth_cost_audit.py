"""Read-only decomposition of the existing retained-reference paper model's cost gate.

No live requests, database, orders, or modification of model decisions. Candidate
target prices are hypothetical; broker-only bounds exclude exchange charges,
slippage, carry and orphan risk and are NOT actionable opportunities.
"""
import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal as D
import json
from pathlib import Path
from statistics import median
from unittest.mock import patch
import unittest

from arbitrage import streaming_paper
from arbitrage.depth_reset_shadow_replay import ContractHypothesis, select_checkpoint
from arbitrage.forward_paper import orphan_cost


def components(q, x, narrow, units):
    lb, la, rb, ra = q
    xb, xa, yb, ya = x
    if narrow:
        gross = units * (xb-la+rb-ya)
        broker = units * (xb+rb)*D("0.0008")
        reserve = units * (la+rb)*D("0.001")
    else:
        gross = units * (lb-xa+yb-ra)
        broker = units * (lb+yb)*D("0.0008")
        reserve = units * (lb+ra)*D("0.001")
    orphan = orphan_cost(q, units)
    net = gross-broker-reserve
    return dict(gross=gross, broker=broker, reserve=reserve, orphan=orphan,
                broker_only=gross-broker, current_model=net,
                current_gate_margin=net-orphan-D(1))


def summarize(rows, model):
    counts = Counter()
    for r in rows:
        counts["evaluated"] += 1
        if r["gross"] <= 0: counts["gross_nonpositive"] += 1
        elif r["broker_only"] <= 0: counts["blocked_by_broker"] += 1
        elif r["current_model"] <= 0: counts["blocked_by_reserve"] += 1
        elif r["current_gate_margin"] <= 0: counts["blocked_by_orphan_and_buffer"] += 1
        else: counts["passes_existing_gate"] += 1
        if r["broker_only"] > 0: counts["positive_before_exchange_slippage_orphan"] += 1
    stats = {}
    if rows:
        for k in rows[0]:
            values = [r[k] for r in rows]
            stats[k] = {"min": str(min(values)), "median": str(median(values)), "max": str(max(values))}
    return dict(counts=dict(counts), components_rub=stats,
                model_counts=dict(model.stats), closed=model.summarized()["closed"],
                unresolved=model.summarized()["unresolved"])


def audit(root):
    path, cp = select_checkpoint(root)
    report = cp["report"]
    cutoff = int(datetime.fromisoformat(cp["saved_at"]).timestamp()*1000)
    models = {n: ContractHypothesis(u,[report["sizes"][s] for s in report["pairs"][n]],
                                     retain_reference=True) for n,u in report["units"].items()}
    captures = {n: [] for n in models}
    orig = streaming_paper.pnl
    rows = 0
    pair = None
    def observe(q, x, narrow, units):
        # The model invokes pnl both when evaluating an entry and closing an
        # actual hypothetical ticket; record only the entry evaluation.
        net = orig(q,x,narrow,units)
        if models[pair].position is None:
            c = components(q,x,narrow,units)
            if c["current_model"] != net:
                raise ValueError("cost decomposition disagrees with original")
            captures[pair].append(c)
        return net
    with patch.object(streaming_paper,"pnl",side_effect=observe):
        with (path.parent/"strict.jsonl").open(encoding="utf-8") as src:
            for line in src:
                if not line.endswith("\n"): break
                row=json.loads(line)
                if row["observed_at_ms"] > cutoff: break
                pair=row["pair"]
                if pair in models:
                    models[pair].feed(row)
                    rows+=1
    return dict(research_only=True, trade_enabled=False, depth_units_verified=False,
                cost_model_verified=False, exchange_cost_in_broker_only_bound=False,
                run=report["run"], snapshot=cp["saved_at"], rows=rows,
                pairs={p:summarize(captures[p],m) for p,m in models.items()})


class Tests(unittest.TestCase):
    def test_components_match_original_both_directions(self):
        q=tuple(map(D,("100","100.01","105","105.01")))
        x=tuple(map(D,("100","100.01","101","101.01")))
        for narrow in (True,False):
            c=components(q,x,narrow,100)
            self.assertEqual(c["current_model"],streaming_paper.pnl(q,x,narrow,100))
            self.assertEqual(c["current_gate_margin"],c["current_model"]-orphan_cost(q,100)-1)

    def test_classification(self):
        q=tuple(map(D,("100","100.01","105","105.01")))
        x=tuple(map(D,("100","100.01","101","101.01")))
        model=ContractHypothesis(100,[100,100],retain_reference=True)
        a=summarize([components(q,x,True,100)],model)
        self.assertEqual(a["counts"]["passes_existing_gate"],1)
        self.assertEqual(a["closed"],0)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path)
    p.add_argument("--self-test",action="store_true")
    args=p.parse_args()
    if args.self_test: unittest.main(argv=["depth_cost_audit"])
    elif args.root: print(json.dumps(audit(args.root),ensure_ascii=False))
    else: p.error("--root or --self-test required")
