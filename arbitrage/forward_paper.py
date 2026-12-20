"""Chronological paper evaluation on a completed, bounded capture."""
from collections import Counter, deque
from decimal import Decimal
import json
from pathlib import Path

from arbitrage.intraday_research import quotes, pnl


def orphan_cost(q, units):
    """Illustrative worse single-leg immediate unwind plus fees and reserve."""
    lb, la, rb, ra = q
    return units * max(ask-bid + bid*Decimal(".0008") + ask*Decimal(".001")
                       for bid, ask in ((lb, la), (rb, ra)))


def simulate(rows, units):
    """One independent model per spread. Never impute an unobserved exit."""
    history = deque(maxlen=30)
    stats = Counter()
    tickets = []
    last = epoch = position = pending = None
    for row in rows:
        t, q = quotes(row, "strict_source_filter")
        if last is not None and t <= last:
            raise ValueError("time regression")
        if last is not None and (t-last > 5000 or epoch != row["epoch"]):
            if position:
                position["reason"] = "gap"
            pending = position = None
            history.clear()
            last = None
            stats["reset"] += 1
        if last is not None and t-last < 1000:
            continue
        last, epoch = t, row["epoch"]
        stats["samples"] += 1
        lb, la, rb, ra = q
        mid = (rb + ra - lb - la) / 2
        # Require a full matched block even under the raw-underlying interpretation.
        depth = row["depth"]
        liquid = len(depth) == 4 and all(type(x) is int and x >= units for x in depth)
        if not liquid:
            stats["thin"] += 1
        if pending:
            signal, entering, narrow, target, original = pending
            pending = None
            if t-signal > 2000 or not liquid:
                stats["missed"] += 1
                if position:
                    position["reason"] = "exit_liquidity_or_delay"
                    break
            elif entering:
                if (narrow and (la > original[1] or rb < original[2])) or (
                        not narrow and (lb < original[0] or ra > original[3])):
                    stats["moved"] += 1
                else:
                    position = dict(state="unresolved", reason="window_end", signal_ms=signal,
                                    opened_ms=t, entry=q, units=units, narrow=narrow, target=target,
                                    orphan_unwind_scenario=orphan_cost(q, units),
                                    entry_depth=depth, entry_source=row["source_book_ms"])
                    tickets.append(position)
            else:
                position.update(state="closed", reason="delayed_exit", closed_ms=t, exit=q,
                                exit_depth=depth, exit_source=row["source_book_ms"],
                                net_before_carry=pnl(position["entry"], q, narrow, units))
                position["net_after_orphan_stress"] = (position["net_before_carry"]
                                                       - position["orphan_unwind_scenario"])
                position = None
        elif position:
            narrow, target = position["narrow"], position["target"]
            if t-position["opened_ms"] >= 30000 or (ra-lb <= target if narrow else rb-la >= target):
                pending = t, False, narrow, target, q
        elif liquid and len(history) >= 10:
            mean = sum(history) / len(history)
            std = (sum((x-mean)**2 for x in history)/(len(history)-1)).sqrt()
            if std > 0 and abs(mid-mean) >= 2*std:
                narrow = mid > mean
                center, half = (lb+la)/2 + mean, (ra-rb)/2
                if (center > half and pnl(q, (lb, la, center-half, center+half),
                                          narrow, units) > 1 + orphan_cost(q, units)):
                    pending = t, True, narrow, mean, q
                    stats["signals"] += 1
                else:
                    stats["below_cost"] += 1
        history.append(mid)
    return dict(counts=dict(stats), tickets=tickets)


def evaluate(report, rows):
    models = {}
    if report["status"] in ("ok", "empty_books"):
        for name, units in report["units"].items():
            models[name] = simulate((r for r in rows if r["pair"] == name), units)
    report.update(models=models, strict_rows=len(rows), mode="indicative_only",
                  carry_included=False, partial_execution_verified=False)
    return report


def summary(report):
    tickets = [t for model in report["models"].values() for t in model["tickets"]]
    closed = sum(t["state"] == "closed" for t in tickets)
    return (f'MOEX paper {report["run"]} | {report["status"]} | строгих строк '
            f'{report["strict_rows"]} | закрыто {closed} | без выхода {len(tickets)-closed}'
            ' | подтверждённых возможностей 0 | реальные заявки отключены')


if __name__ == "__main__":
    folder = Path("forward")
    report = json.loads((folder/"capture.json").read_text())
    path = folder/"strict.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    evaluate(report, rows)
    (folder/"report.json").write_text(json.dumps(report, default=str))
    (folder/"telegram.txt").write_text(summary(report) + "\n")
    print(summary(report))
