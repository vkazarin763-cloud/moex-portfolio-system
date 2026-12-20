"""One bounded market window. No account data in output or trading endpoints."""
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import time

from arbitrage.expanded_research import auth, catalog, discover, validated, spec, request
from arbitrage.live_basis import Pair
from arbitrage.stream_probe import observe


def capture(folder, report, seconds):
    token, account = auth()
    now = datetime.now(timezone.utc)
    groups = discover(catalog(token), now.year, now.month)
    sizes = {}
    pairs = []
    units = {}
    symbols = []
    for base in ("SBER", "GAZP"):
        group = groups[base]

        def fetch(symbol):
            data = request("/v1/assets/" + symbol + "?account_id=" + account, token=token)[0]
            sizes[symbol] = spec(symbol, data, symbol == group["perpetual"],
                                 time.time_ns() // 1000000)[0]
            return data

        selected, spreads, hedge, rejected = validated(group, fetch, time.time_ns() // 1000000)
        report.setdefault("rejected", []).extend(rejected)
        if not spreads:
            continue
        symbols.extend(selected)
        pairs.extend(spreads)
        units.update(hedge)
        if group["perpetual"] in selected:
            stock = base + "@MISX"
            symbols.append(stock)
            pairs.append(Pair(base + "/spot-perp", stock, group["perpetual"],
                              Decimal(1), Decimal(1)))
    if not units:
        raise ValueError("no futures pairs")
    report.update(units=units, sizes=sizes, symbols=symbols, telemetry={},
                  pairs={p.name: [p.left, p.right] for p in pairs})
    with (folder / "strict.jsonl").open("x") as stream:
        return asyncio.run(observe(symbols, seconds, token, pair_set=pairs,
                                   strict_file=stream, telemetry=report["telemetry"]))


def main():
    folder = Path("forward")
    folder.mkdir()
    report = dict(run=os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"],
                  started=datetime.now(timezone.utc).isoformat(), trade_enabled=False,
                  eligibility_verified=False, depth_verified=False, executable=0, status="error")
    try:
        rc = capture(folder, report, int(os.environ.get("WINDOW_SECONDS", "60")))
        report["status"] = "degraded" if rc else "ok"
        metrics = report["telemetry"]
        books = metrics["books"]
        if (rc and not metrics["messages"]["errors"]
                and metrics["messages"]["snapshots"] >= len(books)
                and all(b["stats"].get("applied") and not b["stats"].get("rejected")
                        for b in books.values())
                and any(b["stats"].get("two_sided") for b in books.values())):
            report["status"] = "empty_books"
    except Exception as exc:
        report["error"] = type(exc).__name__
    (folder / "capture.json").write_text(json.dumps(report, default=str))
    print(json.dumps({k: report.get(k) for k in ("run", "status", "error", "started")}))
    return int(report["status"] not in ("ok", "empty_books"))


if __name__ == "__main__":
    raise SystemExit(main())
