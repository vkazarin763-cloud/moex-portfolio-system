"""One bounded market window. No account data in output or trading endpoints."""
import asyncio
from datetime import datetime, timezone
from collections import Counter
from decimal import Decimal
import json
import os
from pathlib import Path
import time

from arbitrage.expanded_research import auth, catalog, discover, validated, spec, request
from arbitrage.live_basis import Pair
from arbitrage.stream_probe import observe


def permission_check(symbol, payload):
    from arbitrage.trade_spec_probe import parse_params
    parse_params(symbol, payload)
    if payload.get("is_tradable", payload.get("isTradable")) is not True:
        return "blocked"
    for side in ("longable", "shortable"):
        field = payload[side]
        if field["value"] != "AVAILABLE" or field.get("halted_days", field.get("haltedDays", 0)) != 0:
            return "restricted"
    return "both_sides_reported"


def capture(folder, report, seconds, *, on_observation=None, on_ready=None,
            idle_timeout=None):
    token, account = auth()
    now = datetime.now(timezone.utc)
    groups = discover(catalog(token), now.year, now.month)
    sizes = {}
    pairs = []
    units = {}
    symbols = []
    configured = os.environ.get("ARBITRAGE_BASES", "SBER,GAZP")
    bases = tuple(dict.fromkeys(x.strip() for x in configured.split(",")))
    if not bases or any(base not in groups for base in bases):
        raise ValueError("unknown configured base")
    for base in bases:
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
    checks = Counter()
    for symbol in symbols:
        try:
            payload, _ = request("/v1/assets/" + symbol + "/params?account_id=" + account,
                                 token=token)
            checks[permission_check(symbol, payload)] += 1
        except Exception:
            checks["unknown"] += 1
    # Account capabilities are not evidence of investor classification.
    report["account_checks"] = dict(checks)
    report.update(units=units, sizes=sizes, symbols=symbols, telemetry={},
                  pairs={p.name: [p.left, p.right] for p in pairs})
    if on_ready is not None:
        on_ready(report)
    with (folder / "strict.jsonl").open("x") as stream:
        return asyncio.run(observe(symbols, seconds, token, pair_set=pairs,
                                   strict_file=stream, telemetry=report["telemetry"],
                                   on_observation=on_observation,
                                   idle_timeout=idle_timeout))


def main():
    folder = Path("forward")
    folder.mkdir()
    report = dict(run=os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"],
                  started=datetime.now(timezone.utc).isoformat(), trade_enabled=False,
                  eligibility_verified=False, depth_verified=False, executable=0, status="error")
    try:
        seconds = int(os.environ.get("WINDOW_SECONDS", "60"))
        if not 1 <= seconds <= 300:
            raise ValueError("invalid duration")
        rc = capture(folder, report, seconds)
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
