from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from signal_hub.finam_marketdata import FinamMarketData
from signal_hub.technical_confirmation import _clean_closed_bars

LEDGER = Path("data/independent_virtual_trades.json")
OUT = Path("post_stop_h1_review.json")


def parse_time(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def main() -> None:
    now = datetime.now(timezone.utc)
    state = json.loads(LEDGER.read_text(encoding="utf-8"))
    trades = [t for t in state.get("trades", [])
              if t.get("status") == "closed" and t.get("exit_reason") == "STOP"]
    client = FinamMarketData()
    results = []
    for trade in trades:
        exited = parse_time(trade["exit_at"])
        start = exited.replace(minute=0, second=0, microsecond=0)
        if start >= now:
            results.append({"instrument": trade["instrument"], "status": "awaiting_bars"})
            continue
        try:
            raw = client.historical_bars(trade["instrument"], "TIME_FRAME_H1", start, now)
            bars, quality = _clean_closed_bars(raw, timeframe="H1", now=now)
            # Exclude the candle containing the stop event: it began before the exit.
            after = [b for b in bars if b["timestamp"] >= exited]
            targets = [float(x) for x in trade["targets"]]
            exit_price = float(trade["exit_price"])
            if trade["direction"] == "SHORT":
                best = min((b["low"] for b in after), default=None)
                worst = max((b["high"] for b in after), default=None)
                reached = [f"TP{i}" for i, target in enumerate(targets, 1)
                           if any(b["low"] <= target for b in after)]
                favorable = (exit_price - best) if best is not None else None
            else:
                best = max((b["high"] for b in after), default=None)
                worst = min((b["low"] for b in after), default=None)
                reached = [f"TP{i}" for i, target in enumerate(targets, 1)
                           if any(b["high"] >= target for b in after)]
                favorable = (best - exit_price) if best is not None else None
            results.append({
                "instrument": trade["instrument"], "direction": trade["direction"],
                "opened_at": trade["opened_at"], "exit_at": trade["exit_at"],
                "entry": trade["entry"], "stop": trade["stop"],
                "exit_price": exit_price, "targets": targets,
                "post_exit_closed_h1_bars": len(after),
                "first_post_exit_bar": after[0]["timestamp"].isoformat() if after else None,
                "last_post_exit_bar": after[-1]["timestamp"].isoformat() if after else None,
                "best_favorable_price": best, "worst_adverse_price": worst,
                "max_favorable_move_from_exit": favorable,
                "targets_reached_after_exit": reached,
                "status": "checked" if after else "no_completed_h1_after_exit",
                "data_quality": quality,
            })
        except Exception as exc:
            results.append({"instrument": trade["instrument"], "exit_at": trade["exit_at"],
                            "status": "data_error", "error": str(exc)[:400]})
    OUT.write_text(json.dumps({
        "generated_at": now.isoformat(), "source": "Finam official historical H1 bars",
        "scope": "closed H1 candles whose start timestamp is at or after the stop exit",
        "trades_checked": len(results), "results": results,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"trades": len(results), "checked": sum(x.get("status") == "checked" for x in results),
                      "no_bars": sum(x.get("status") == "no_completed_h1_after_exit" for x in results),
                      "errors": sum(x.get("status") == "data_error" for x in results)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
