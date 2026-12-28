
"""Serialize independent quote and book callbacks for hypothetical episodes."""
from threading import RLock
from copy import deepcopy
from strategy import Strategy
from paper import PaperStudy


class PaperCoordinator:
    def __init__(self, emit, end=float("inf")):
        self.strategy = Strategy(emit, end)
        self.lock = RLock()
        self.study = PaperStudy(emit)

    def signal(self, candidate):
        with self.lock:
            self.strategy.signal(candidate)
            self.study.signal(candidate)

    def frame(self, symbol, observed, result, snapshot, valid, cause="unspecified"):
        with self.lock:
            if not valid:
                episode = self.study.active.get(symbol)
                if episode:
                    stage = "entered" if episode["entry"] is not None else "pending"
                    self.study.counts["invalidated_" + stage + "_" + cause] += 1
                    for horizon in episode["pending"]:
                        self.study.by_horizon[horizon]["book_cause_" + cause] += 1
                self.strategy.reset("book_invalidated", symbol)
                self.study.reset_symbol(symbol, "book_invalidated")
                return
            if result is None or snapshot:
                return
            source, bid, ask = result
            self.strategy.quote(symbol, source, observed, bid, ask)
            self.study.quote(symbol, source, observed, bid, ask, False)

    def reset_symbol(self, symbol):
        with self.lock:
            self.strategy.reset("book_stream_reset", symbol)
            self.study.reset_symbol(symbol)

    def reset(self):
        with self.lock:
            self.strategy.reset("stream_reset")
            self.study.reset()

    def snapshot(self):
        with self.lock:
            strategy = self.strategy
            returns = strategy.returns
            positions = deepcopy(list(strategy.active.values()))
            return {
                "trade_enabled": False,
                "strategy": {
                    "counts": dict(strategy.counts),
                    "positions": positions,
                    "pending": sum("entry" not in p for p in positions),
                    "open": sum("entry" in p for p in positions),
                    "closed": len(returns),
                    "positive": sum(x > 0 for x in returns),
                    "sum_net_pct": sum(returns),
                    "mean_net_pct": (
                        sum(returns) / len(returns) if returns else None
                    )
                },
                "study": {
                    "counts": dict(self.study.counts),
                    "active": len(self.study.active),
                    "horizons": {
                        str(h): dict(c)
                        for h, c in self.study.by_horizon.items()
                    }
                }
            }

    def close(self):
        with self.lock:
            return dict(self.study.close(), strategy=self.strategy.close())


def self_test():
    from book_probe import BookProbe, dec
    from detector import ImpulseDetector

    logs = []
    p = PaperCoordinator(lambda event, **fields: logs.append((event, fields)))
    d = ImpulseDetector()
    b = BookProbe()
    def book(t, bid, ask, snapshot=False, observed=None):
        observed = t if observed is None else observed
        rows = [(side, dec(price), dec("10"), 0 if snapshot else 3, "", t)
                for side, price in (("buy_size",bid),("sell_size",ask))]
        result = b.frame(rows, snapshot, observed)
        p.frame("S", observed, result, snapshot, b.levels is not None)

    book(100, "99.9", "100", True)
    for t in (100,115,130,145):
        assert not d.update("S",t,t,100)
    # Keep one coherent stream, and seed a current book before the signal.
    book(145, "99.9","100", True)
    for candidate in d.update("S",160,160,101):
        p.signal(candidate)
    assert p.study.counts["candidates"] == 1
    book(159, "99.9","100", True, 160)
    assert p.study.counts["entered"] == 0
    book(161, "99.9","100")
    assert p.study.counts["entered"] == 1
    # Change prices using explicit remove/add actions.
    for t in (176,191,206,221):
        rows = [("buy_size",dec("99.9"),None,1,"",t),
                ("sell_size",dec("100"),None,1,"",t),
                ("buy_size",dec("102"),dec("10"),2,"",t),
                ("sell_size",dec("102.1"),dec("10"),2,"",t)] if t==176 else [
                ("buy_size",dec("102"),dec("10"),3,"",t),
                ("sell_size",dec("102.1"),dec("10"),3,"",t)]
        result=b.frame(rows,False,t)
        p.frame("S",t,result,False,b.levels is not None)
    assert p.study.by_horizon[60]["measured"] == 1
    p.reset_symbol("S")
    assert p.study.by_horizon[300]["unmeasured_book_stream_reset"] == 1
    assert not p.study.active
    # A reset in another instrument must not erase a valid episode.
    c=dict(symbol="V", direction="DOWN", source_timestamp=300,
           received_timestamp=300, observed_price=100, window_seconds=60)
    p.signal(c)
    p.reset_symbol("S")
    assert "V" in p.study.active
    p.frame("V",301,(301,99.9,100),False,True)
    p.frame("V",302,None,False,False)
    assert p.study.counts["entered"] == 2 and "V" not in p.study.active
    assert p.close()["horizons"]["60"]["measured"] == 1
    print("detector-book-paper integration self-test OK (synthetic only)")


if __name__ == "__main__":
    self_test()
