"""One hypothetical share per symbol, independent of fixed-horizon research."""
from collections import Counter, defaultdict, deque
from paper import ENTRY_WAIT, MAX_GAP, SALE_FEE, net_pct, valid_book

SLIP = 0.0005
HOLD = 300


class Strategy:
    def __init__(self, emit, end=float("inf")):
        self.emit, self.end = emit, end
        self.active = {}
        self.frames = defaultdict(lambda: deque(maxlen=3))
        self.counts = Counter()
        self.returns = []

    def signal(self, c):
        s = c["symbol"]
        t = c["received_timestamp"]
        if s in self.active:
            self.counts["busy"] += 1
        elif not c.get("volume_confirmed"):
            self.counts["no_volume"] += 1
        elif not 0 <= t - c["source_timestamp"] <= 5:
            self.counts["stale"] += 1
        elif self.end - t < HOLD + ENTRY_WAIT + MAX_GAP:
            self.counts["too_late"] += 1
        else:
            self.active[s] = dict(symbol=s, direction=c["direction"], signal=t,
                                  move_pct=c["change_pct"], volume=c["volume_feature"])
            self.counts["pending_created"] += 1

    def reset(self, reason, symbol=None):
        for s in [symbol] if symbol else list(self.frames.keys() | self.active.keys()):
            self.frames.pop(s, None)
            p = self.active.pop(s, None)
            if p:
                status = "censored" if "entry" in p else "unfilled"
                self.counts[status] += 1
                self.emit("trade_end", **p, status=status, reason=reason, net_pct=None)

    def quote(self, s, source, observed, bid, ask):
        if not valid_book(source, observed, bid, ask, False) or bid >= ask:
            return
        times = self.frames[s]
        if times and source <= times[-1]:
            return
        if times and source - times[-1] > MAX_GAP:
            self.reset("book_gap", s)
            times = self.frames[s]
        times.append(source)
        p = self.active.get(s)
        if not p:
            return
        sign = 1 if p["direction"] == "UP" else -1
        if "entry" not in p:
            if observed - p["signal"] > ENTRY_WAIT:
                self.reset("entry_timeout", s)
                return
            spread = (ask - bid) / bid
            if (source <= p["signal"] or spread > .002 or
                    len(times) < 3 or source - times[0] > 15):
                return
            entry = (ask if sign > 0 else bid) * (1 + sign * SLIP)
            risk = min(.02, max(.005, abs(p["move_pct"]) / 200 + spread))
            p.update(entry=entry, opened=source, stop=entry*(1-sign*risk),
                     target=entry*(1+sign*2*risk), sale_fee=SALE_FEE, slippage=SLIP)
            self.counts["entered"] += 1
            self.emit("trade_open", **p)
            return
        price = bid if sign > 0 else ask
        elapsed = source - p["opened"]
        reason = ("stop" if sign*(price-p["stop"]) <= 0 else
                  "target" if sign*(price-p["target"]) >= 0 else
                  "timeout" if elapsed >= HOLD else None)
        if reason:
            fill = price * (1 - sign * SLIP)
            result = net_pct(p["direction"], p["entry"], fill, fill)
            self.returns.append(result)
            self.counts[reason] += 1
            del self.active[s]
            self.emit("trade_end", **p, status="closed", reason=reason, closed=source,
                      exit_price=fill, net_pct=result)

    def close(self):
        self.reset("window_end")
        n = len(self.returns)
        return dict(counts=dict(self.counts), closed=n,
                    positive=sum(x > 0 for x in self.returns),
                    mean_net_pct=sum(self.returns)/n if n else None)
