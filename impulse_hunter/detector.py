
"""Research-only rolling price excursion detector; no trade instructions."""
from collections import defaultdict, deque
from math import isfinite

WINDOWS = ((60, 0.7), (300, 1.5), (900, 3.0))


class ImpulseDetector:
    def __init__(self):
        self.history = defaultdict(deque)
        self.active = set()
        self.windows = WINDOWS

    def reset(self):
        self.history.clear()
        self.active.clear()

    def _reset_symbol(self, symbol):
        self.history.pop(symbol, None)
        self.active = {key for key in self.active if key[0] != symbol}

    def update(self, symbol, source_ts, observed_ts, price, snapshot=False):
        """UTC epoch seconds; event time, not receipt time, determines window."""
        if snapshot or price is None or not isfinite(price) or price <= 0:
            return []
        if not all(isfinite(x) for x in (source_ts, observed_ts)):
            return []
        if not -0.25 <= observed_ts - source_ts <= 30:
            return []
        points = self.history[symbol]
        if points and source_ts <= points[-1][0]:
            return []
        if points and source_ts - points[-1][0] > 30:
            self._reset_symbol(symbol)
            points = self.history[symbol]
        points.append((source_ts, price))
        while len(points) > 1 and points[1][0] <= source_ts - 915:
            points.popleft()
        if source_ts > observed_ts:
            return []
        events = []
        for seconds, threshold in self.windows:
            cutoff = source_ts - seconds
            base = next((p for p in reversed(points) if p[0] <= cutoff), None)
            if base is None or cutoff - base[0] > 15:
                continue
            change = 100 * (price / base[1] - 1)
            direction = "UP" if change >= threshold - 1e-9 else "DOWN" if change <= -threshold + 1e-9 else None
            for side in ("UP", "DOWN"):
                key = (symbol, seconds, side)
                if side != direction:
                    self.active.discard(key)
            if direction:
                key = (symbol, seconds, direction)
                if key not in self.active:
                    self.active.add(key)
                    events.append(dict(symbol=symbol, direction=direction, window_seconds=seconds,
                        change_pct=round(change, 5), threshold_pct=threshold, reference_price=base[1],
                        observed_price=price, reference_timestamp=base[0], source_timestamp=source_ts,
                        received_timestamp=observed_ts, volume_confirmed=False,
                        classification="quote_price_candidate"))
        return events


def self_test():
    d = ImpulseDetector()
    assert not d.update("V", 0, 40, 100)
    assert not d.update("V", 0, 0, 100, snapshot=True)
    for t in (0, 15, 30, 45):
        assert not d.update("V", t, t, 100)
    assert not d.update("V", 59, 59, 101)
    e = d.update("V", 60, 60, 101)
    assert len(e) == 1 and e[0]["direction"] == "UP"
    assert not d.update("V", 61, 61, 101)
    assert not d.update("V", 60, 62, 102)
    assert not d.update("V", 62, 100, 103)
    assert not d.update("V", 100, 100, 110)  # gap resets window
    d.reset()
    for t in range(0, 900, 15):
        d.update("V", t, t, 100)
    e = d.update("V", 900, 900, 96)
    assert {x["window_seconds"] for x in e} == {60, 300, 900}
    assert all(x["direction"] == "DOWN" for x in e)
    assert not d.update("S", 900, 900, 96)  # independent symbol
    print("detector self-test OK")


if __name__ == "__main__":
    self_test()
