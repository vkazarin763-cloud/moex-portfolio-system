
"""Research-only rolling price excursion detector; no trade instructions."""
from collections import Counter, defaultdict, deque
from threading import RLock
from math import isfinite

WINDOWS = ((60, 0.7), (300, 1.5), (900, 3.0))


class ImpulseDetector:
    def __init__(self):
        self.history = defaultdict(deque)
        self.active = set()
        self.windows = WINDOWS
        self._lock = RLock()
        self._diagnostics = defaultdict(Counter)
        self._last_source = {}
        self._last_age = {}

    def reset(self):
        with self._lock:
            self.history.clear()
            self.active.clear()
            for c in self._diagnostics.values():
                c['transport_resets'] += 1

    def diagnostics(self, now):
        with self._lock:
            return {s: {'counts': dict(c),
                        'latest_accepted_source': self._last_source.get(s),
                        'latest_accepted_age_seconds': max(0, now-self._last_source[s]) if s in self._last_source else None,
                        'latest_receive_lag_seconds': self._last_age.get(s)}
                    for s,c in self._diagnostics.items()}

    def _reset_symbol(self, symbol):
        self.history.pop(symbol, None)
        self.active = {key for key in self.active if key[0] != symbol}

    def update(self, symbol, source_ts, observed_ts, price, snapshot=False):
        """UTC epoch seconds; event time, not receipt time, determines window."""
        with self._lock:
            return self._update(symbol, source_ts, observed_ts, price, snapshot)

    def _update(self, symbol, source_ts, observed_ts, price, snapshot):
        c = self._diagnostics[symbol]
        c['received'] += 1
        if snapshot or price is None or not isfinite(price) or price <= 0:
            c['snapshot' if snapshot else 'missing_or_invalid_last'] += 1
            return []
        if not all(isfinite(x) for x in (source_ts, observed_ts)):
            c['invalid_time'] += 1
            return []
        if not -0.25 <= observed_ts - source_ts <= 30:
            c['time_rejected'] += 1
            return []
        points = self.history[symbol]
        if points and source_ts <= points[-1][0]:
            c['nonmonotonic'] += 1
            return []
        if points and source_ts - points[-1][0] > 30:
            c['gap_reset'] += 1
            self._reset_symbol(symbol)
            points = self.history[symbol]
        c['accepted'] += 1
        self._last_source[symbol] = source_ts
        self._last_age[symbol] = observed_ts - source_ts
        points.append((source_ts, price))
        while len(points) > 1 and points[1][0] <= source_ts - 915:
            points.popleft()
        if source_ts > observed_ts:
            c['future_suppressed'] += 1
            return []
        events = []
        for seconds, threshold in self.windows:
            cutoff = source_ts - seconds
            base = next((p for p in reversed(points) if p[0] <= cutoff), None)
            if base is None or cutoff - base[0] > 15:
                c[f'window_{seconds}_missing_base'] += 1
                continue
            c[f'window_{seconds}_covered'] += 1
            change = 100 * (price / base[1] - 1)
            direction = "UP" if change >= threshold - 1e-9 else "DOWN" if change <= -threshold + 1e-9 else None
            c[f'window_{seconds}_threshold' if direction else f'window_{seconds}_below_threshold'] += 1
            for side in ("UP", "DOWN"):
                key = (symbol, seconds, side)
                if side != direction:
                    self.active.discard(key)
            if direction:
                key = (symbol, seconds, direction)
                if key not in self.active:
                    c['candidate_emitted'] += 1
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
