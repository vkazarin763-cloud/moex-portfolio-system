"""Forward-only hypothetical quote-based event study. No broker operations."""
from collections import Counter
from math import isfinite

HORIZONS = (60, 300, 900)
SALE_FEE = 0.0028
ENTRY_WAIT = 15
QUOTE_AGE = 5
EXIT_WAIT = 15
MAX_GAP = 30
MAX_SPREAD_PCT = 1.0


def valid_book(source, observed, bid, ask, snapshot):
    if snapshot or any(v is None or not isfinite(v) for v in (source, observed, bid, ask)):
        return False
    return (0 <= observed - source <= QUOTE_AGE and 0 < bid <= ask
            and 100 * (ask - bid) / ((ask + bid) / 2) <= MAX_SPREAD_PCT)


def net_pct(direction, entry, bid, ask):
    # One share notional, sale-side broker fee; no exchange fees, tax, borrow or slippage.
    if direction == "UP":
        return 100 * (bid * (1 - SALE_FEE) - entry) / entry
    return 100 * (entry * (1 - SALE_FEE) - ask) / entry


class PaperStudy:
    def __init__(self, emit):
        self.emit = emit
        self.active = {}
        self.counts = Counter()
        self.by_horizon = {h: Counter() for h in HORIZONS}
        self.last = {}
        self.serial = 0

    def signal(self, c):
        self.counts["candidates"] += 1
        symbol = c["symbol"]
        if symbol in self.active:
            self.counts["overlap_ignored"] += 1
            self.emit("paper_overlap", symbol=symbol, direction=c["direction"],
                      window_seconds=c["window_seconds"], episode=self.active[symbol]["id"])
            return
        self.serial += 1
        p = dict(id=self.serial, symbol=symbol, direction=c["direction"],
                 signal_source=c["source_timestamp"], signal_received=c["received_timestamp"],
                 signal_price=c["observed_price"], entry=None, pending=set(HORIZONS),
                 last_source=None, mfe=None, mae=None)
        self.active[symbol] = p
        self.counts["episodes"] += 1
        self.emit("paper_signal", episode=p["id"], symbol=symbol, direction=p["direction"],
                  source_timestamp=p["signal_source"], received_timestamp=p["signal_received"],
                  signal_price=p["signal_price"], window_seconds=c["window_seconds"])

    def _missing(self, p, h, reason):
        self.by_horizon[h]["unmeasured"] += 1
        self.by_horizon[h]["unmeasured_" + reason] += 1
        self.emit("paper_horizon", episode=p["id"], symbol=p["symbol"], horizon_seconds=h,
                  status="unmeasured", reason=reason)
        p["pending"].discard(h)

    def _finish(self, p, reason):
        if p["entry"] is None:
            self.counts["no_entry"] += 1
        for h in sorted(p["pending"]):
            self._missing(p, h, reason)
        self.emit("paper_episode_end", episode=p["id"], symbol=p["symbol"],
                  reason=reason, entered=p["entry"] is not None,
                  observed_mfe_net_pct=p["mfe"], observed_mae_net_pct=p["mae"])
        self.active.pop(p["symbol"], None)

    def reset_symbol(self, symbol, reason="book_stream_reset"):
        p = self.active.get(symbol)
        if p is not None:
            self._finish(p, reason)
        self.last.pop(symbol, None)

    def reset(self):
        for p in list(self.active.values()):
            self._finish(p, "stream_reset")
        self.last.clear()

    def quote(self, symbol, source, observed, bid, ask, snapshot):
        if not valid_book(source, observed, bid, ask, snapshot):
            return
        previous = self.last.get(symbol)
        if previous is not None and source <= previous:
            return
        self.last[symbol] = source
        p = self.active.get(symbol)
        if p is None:
            return
        if p["entry"] is None:
            if observed > p["signal_received"] + ENTRY_WAIT:
                self._finish(p, "entry_timeout")
                return
            if observed <= p["signal_received"] or source <= p["signal_source"] or source < p["signal_received"]:
                return
            entry = ask if p["direction"] == "UP" else bid
            p.update(entry=entry, entry_source=source, entry_received=observed, last_source=source)
            mark = net_pct(p["direction"], entry, bid, ask)
            p.update(mfe=mark, mae=mark)
            self.counts["entered"] += 1
            self.emit("paper_entry", episode=p["id"], symbol=symbol, direction=p["direction"],
                      entry_price=entry, source_timestamp=source, received_timestamp=observed,
                      wait_seconds=round(observed - p["signal_received"], 3),
                      initial_net_pct=round(mark, 6), execution="hypothetical_one_share_top_of_book")
            return
        if source - p["last_source"] > MAX_GAP:
            self._finish(p, "quote_gap")
            return
        p["last_source"] = source
        mark = net_pct(p["direction"], p["entry"], bid, ask)
        p["mfe"] = max(p["mfe"], mark)
        p["mae"] = min(p["mae"], mark)
        elapsed = source - p["entry_source"]
        for h in sorted(p["pending"]):
            if elapsed < h:
                continue
            if elapsed > h + EXIT_WAIT:
                self._missing(p, h, "late_exit_quote")
                continue
            self.by_horizon[h]["measured"] += 1
            self.by_horizon[h]["positive" if mark > 0 else "negative" if mark < 0 else "flat"] += 1
            self.by_horizon[h]["sum_net_pct"] += mark
            exit_price = bid if p["direction"] == "UP" else ask
            gross = 100 * (exit_price - p["entry"]) / p["entry"] * (1 if p["direction"] == "UP" else -1)
            self.emit("paper_horizon", episode=p["id"], symbol=symbol, direction=p["direction"],
                      horizon_seconds=h, status="measured", entry_price=p["entry"],
                      exit_price=exit_price, source_timestamp=source, received_timestamp=observed,
                      actual_elapsed_seconds=round(elapsed, 3), gross_pct=round(gross, 6),
                      net_pct=round(mark, 6), observed_mfe_net_pct=round(p["mfe"], 6),
                      observed_mae_net_pct=round(p["mae"], 6))
            p["pending"].discard(h)
        if not p["pending"]:
            self._finish(p, "all_horizons_measured_or_expired")

    def close(self):
        for p in list(self.active.values()):
            self._finish(p, "observation_ended")
        out = {}
        for h, stats in self.by_horizon.items():
            n = stats["measured"]
            out[str(h)] = {**stats, "measured": n,
                "mean_net_pct": round(stats["sum_net_pct"] / n, 6) if n else None,
                "positive_rate_pct": round(100 * stats["positive"] / n, 3) if n else None}
        return {"counts": dict(self.counts), "horizons": out,
                "sale_fee_rate": SALE_FEE,
                "limitations": "hypothetical top of book; size, short availability, exchange fees, tax, borrow and slippage unverified; no portfolio PnL"}


def self_test():
    logs = []
    p = PaperStudy(lambda event, **fields: logs.append((event, fields)))
    c = dict(symbol="V", direction="UP", source_timestamp=100, received_timestamp=100,
             observed_price=100, window_seconds=60)
    p.signal(c)
    p.signal(c)
    p.quote("V", 100, 100, 99, 100, False)
    p.quote("V", 101, 101, 99, 100, True)
    p.quote("V", 101, 110, 99, 100, False)
    assert p.counts["entered"] == 0
    p.quote("V", 102, 102, 99.9, 100, False)
    for t in (117, 132, 147, 162):
        p.quote("V", t, t, 102, 102.1, False)
    out = p.close()
    assert out["counts"]["entered"] == 1 and out["counts"]["overlap_ignored"] == 1
    assert out["horizons"]["60"]["measured"] == 1
    assert abs(out["horizons"]["60"]["mean_net_pct"] - 1.7144) < 1e-6
    assert out["horizons"]["300"]["mean_net_pct"] is None
    assert out["horizons"]["900"]["unmeasured_observation_ended"] == 1
    assert abs(net_pct("DOWN", 100, 97.9, 98) - 1.72) < 1e-8
    q = PaperStudy(lambda *a, **k: None)
    q.signal(c)
    q.quote("V", 116, 116, 100, 100.1, False)
    assert q.close()["counts"]["no_entry"] == 1
    r = PaperStudy(lambda *a, **k: None)
    r.signal(c)
    r.quote("V", 102, 102, 99.9, 100, False)
    r.quote("V", 163, 163, 104, 104.1, False)
    assert r.close()["horizons"]["60"]["unmeasured_quote_gap"] == 1
    print("paper study self-test OK (no network)")


if __name__ == "__main__":
    self_test()
