
"""Conservative field-wise reconstruction from partial Finam quotes.
No forward fill of last trade; daily volume acceleration is a research feature.
"""
from collections import Counter, defaultdict, deque
from math import isfinite

BOOK_MAX_AGE = 5.0
VOLUME_MAX_AGE = 5.0
VOLUME_GAP = 30.0
BOUNDARY_TOLERANCE = 10.0


def finite(x):
    return x is not None and isfinite(x)


class MarketState:
    def __init__(self):
        self.stats = defaultdict(Counter)
        self.reset()

    def reset(self):
        self.sides = defaultdict(dict)
        self.volumes = defaultdict(deque)
        self.last_book = {}
        self.last_message = {}

    def update(self, symbol, source, observed, fields, snapshot=False):
        """fields: only explicitly present values; side time in UTC epoch seconds."""
        c = self.stats[symbol]
        if not finite(source) or not finite(observed) or not -0.25 <= observed-source <= 30:
            c["rejected_message_time"] += 1
            return None
        previous = self.last_message.get(symbol)
        if previous is not None and observed-previous > VOLUME_GAP:
            self.sides.pop(symbol, None)
            self.volumes.pop(symbol, None)
            self.last_book.pop(symbol, None)
            c["gap_reset"] += 1
        self.last_message[symbol] = observed
        sides = self.sides[symbol]
        changed = False
        for side in ("bid", "ask"):
            if side not in fields and side+"_time" not in fields:
                continue
            stamp = fields.get(side+"_time")
            old = sides.get(side)
            if not finite(stamp) or stamp > observed:
                # A price change without a trustworthy time invalidates that side.
                sides.pop(side, None)
                c["side_missing_or_future_time"] += 1
                continue
            if old is not None and stamp < old[0]:
                c["side_out_of_order"] += 1
                continue
            if side not in fields:
                # Cannot infer the matching price for a new timestamp.
                if old is None or stamp != old[0]:
                    sides[side] = (stamp, None)
                continue
            value = fields[side]
            value = value if finite(value) and value > 0 else None
            if old is not None and stamp == old[0] and old[1] != value:
                # Conflicting same-time data: do not guess which price is current.
                sides[side] = (stamp, None)
                c["side_conflict"] += 1
                continue
            new = (stamp, value)
            if new != old:
                sides[side] = new
                changed = True
        if not snapshot and "volume" in fields:
            v = fields["volume"]
            points = self.volumes[symbol]
            if not finite(v) or v < 0:
                points.clear()
                c["volume_invalid"] += 1
            elif points and source <= points[-1][0]:
                if source == points[-1][0] and v != points[-1][1]:
                    points.clear()
                    c["volume_conflict"] += 1
                else:
                    c["volume_out_of_order_or_duplicate"] += 1
            else:
                if points and (v < points[-1][1] or source-points[-1][0] > VOLUME_GAP):
                    points.clear()
                    c["volume_reset"] += 1
                points.append((source, v))
                c["volume_samples"] += 1
                while len(points)>1 and points[1][0] <= source-135:
                    points.popleft()
        if snapshot or source > observed or not changed:
            return None
        if not all(s in sides for s in ("bid", "ask")):
            c["book_incomplete"] += 1
            return None
        bt, bid = sides["bid"]
        at, ask = sides["ask"]
        if not finite(bid) or not finite(ask) or not 0 < bid <= ask:
            c["book_invalid_or_crossed"] += 1
            return None
        if not all(0 <= observed-t <= BOOK_MAX_AGE for t in (bt, at)):
            c["book_stale_side"] += 1
            return None
        # Both sides must be fresh. Oldest side is the conservative book timestamp.
        t = min(bt, at)
        if t <= self.last_book.get(symbol, float("-inf")):
            c["book_not_advanced"] += 1
            return None
        self.last_book[symbol] = t
        c["usable_books"] += 1
        return t, bid, ask

    def volume_feature(self, symbol, source, observed):
        """Compare two adjacent ~60s rates; only observed, time-ordered samples."""
        if not finite(source) or not finite(observed) or source > observed:
            return None
        points = self.volumes.get(symbol, ())
        p = [x for x in points if x[0] <= min(source, observed)]
        if not p or not 0 <= observed-p[-1][0] <= VOLUME_MAX_AGE:
            return None
        end = p[-1]
        def at_or_before(t):
            q = next((x for x in reversed(p) if x[0] <= t), None)
            return q if q and t-q[0] <= BOUNDARY_TOLERANCE else None
        middle = at_or_before(end[0]-60)
        start = at_or_before(end[0]-120)
        if not middle or not start or not start[0]<middle[0]<end[0]:
            return None
        prior = (middle[1]-start[1])/(middle[0]-start[0])
        recent = (end[1]-middle[1])/(end[0]-middle[0])
        if prior <= 0 or recent < 0:
            return None
        return {"volume_rate_ratio":round(recent/prior, 5),
                "recent_volume_per_second":round(recent, 5),
                "prior_volume_per_second":round(prior, 5),
                "volume_asof":end[0], "volume_method":"adjacent_60s_daily_counter_deltas",
                "volume_accelerated":recent >= 2*prior}

    def summary(self):
        return {s:dict(c) for s,c in self.stats.items()}


def self_test():
    m = MarketState()
    assert m.update("V",100,100,{"bid":99,"bid_time":100},True) is None
    assert m.update("V",101,101,{"ask":100,"ask_time":101}) == (100,99,100)
    assert m.update("V",102,102,{"last":101}) is None
    assert m.update("V",103,103,{"bid":98,"bid_time":99}) is None
    assert m.update("V",104,104,{"bid":99.5,"bid_time":104}) == (101,99.5,100)
    assert m.update("V",110,110,{"bid":99.6,"bid_time":110}) is None
    assert m.update("V",111,111,{"ask":0,"ask_time":111}) is None
    assert m.update("V",112,112,{"ask":100}) is None
    m.reset()
    assert m.update("V",113,113,{"ask":100,"ask_time":113}) is None
    for t in range(120,241,10):
        v=1000+min(t-120,60)+3*max(0,t-180)
        m.update("V",t,t,{"volume":v})
    f=m.volume_feature("V",240,240)
    assert f and f["volume_rate_ratio"]==3 and f["volume_accelerated"]
    assert m.volume_feature("V",240,246) is None
    m.update("V",241,241,{"volume":1})
    assert m.volume_feature("V",241,241) is None
    m.reset()
    assert m.volume_feature("V",241,241) is None
    print("market state self-test OK")

if __name__ == "__main__":
    self_test()
