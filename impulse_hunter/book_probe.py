
"""Read-only independent order-book stream diagnostics.

Two interpretations are deliberately measured separately. Never feed an
unverified reconstruction into PaperStudy. Row timestamps are event times,
not proof that an unchanged level is stale. No raw depth or mpid is logged.
Only consistent, fresh reconstructed deltas may be emitted for paper research.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation
from math import isfinite

MAX_ROWS = 10000
MAX_AGE = 5.0
MAX_CLOCK_SKEW = 0.1


def dec(value):
    try:
        x = Decimal(value)
        return x if x.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def top(levels):
    bids = [p for side, p, _ in levels if side == "buy_size"]
    asks = [p for side, p, _ in levels if side == "sell_size"]
    if not bids or not asks or max(bids) >= min(asks):
        return None
    return max(bids), min(asks)


class BookProbe:
    def __init__(self):
        self.stats = Counter()
        self.reset()

    def reset(self):
        self.levels = None
        self.last_event = None
        self.last_received = None

    def usable(self):
        return self.levels is not None and top(self.levels) is not None

    def frame(self, rows, snapshot, observed):
        """rows are (side, price, size, action, mpid, event_time) tuples."""
        c = self.stats
        c["frames"] += 1
        c["snapshots" if snapshot else "updates"] += 1
        c["rows"] += len(rows)
        if self.last_received is not None and observed-self.last_received > 30:
            self.levels = None
            self.last_event = None
            c["receive_gap_reset"] += 1
        if self.last_received is not None:
            c["max_receive_gap_ms"] = max(c["max_receive_gap_ms"],
                round(1000 * (observed-self.last_received)))
        self.last_received = observed
        if snapshot and not rows:
            # Empty outside trading hours. Invalidate previous depth but keep
            # listening. A delta without a new seed still requires resync.
            self.levels = None
            self.last_event = None
            c["empty_snapshots"] += 1
            return
        parsed = []
        stamps = []
        bad = not rows or len(rows) > MAX_ROWS
        for side, price, size, action, mpid, stamp in rows:
            c["action_" + str(action)] += 1
            if stamp is None or not isfinite(stamp):
                c["rows_without_time"] += 1
                bad = True
            elif stamp > observed:
                c["rows_future_time"] += 1
                if stamp - observed > MAX_CLOCK_SKEW:
                    bad = True
                else:
                    c["rows_clock_skew_tolerated"] += 1
                    stamps.append(stamp)
            else:
                stamps.append(stamp)
            if (side not in ("buy_size", "sell_size") or price is None or price <= 0
                    or action not in (0, 1, 2, 3)
                    or (action != 1 and (size is None or size <= 0))):
                c["invalid_rows"] += 1
                bad = True
                continue
            parsed.append(((side, price, mpid), size, action))
        latest = max(stamps) if stamps else None
        fresh = latest is not None and 0 <= observed-latest <= MAX_AGE
        if fresh and not snapshot:
            c["fresh_event_frames"] += 1
        if bad:
            self.levels = None
            self.last_event = None
            c["invalid_frames"] += 1
            return
        keys = [k for k, _, _ in parsed]
        # Full-frame hypothesis only: not a certified executable book.
        full = None
        if len(set(keys)) == len(keys) and all(a != 1 for _, _, a in parsed):
            full = top({k: s for k,s,_ in parsed})
            if full is not None:
                c["two_sided_frame_hypothesis"] += 1
                if fresh and not snapshot:
                    c["fresh_two_sided_frame_hypothesis"] += 1
        # Snapshot+delta hypothesis: explicit actions only. Reject ambiguity
        # atomically; wait for another snapshot after any inconsistent update.
        if snapshot:
            self.levels = None
            self.last_event = None
            if full is None:
                c["invalid_snapshot"] += 1
                return
            self.levels = {k:s for k,s,_ in parsed}
            self.last_event = latest
            c["snapshot_seeded"] += 1
        else:
            if self.levels is None:
                c["unseeded_updates"] += 1
                return
            if latest is None or (self.last_event is not None and latest < self.last_event):
                c["delta_time_rejected"] += 1
                self.levels = None
                return
            trial = self.levels.copy()
            for k, size, action in parsed:
                if action == 1 and k in trial:
                    del trial[k]
                elif action == 2 and k not in trial:
                    trial[k] = size
                elif action == 3 and k in trial:
                    trial[k] = size
                else:
                    c["delta_ambiguous_or_inconsistent"] += 1
                    self.levels = None
                    return
            if len(trial) > MAX_ROWS:
                c["delta_capacity_rejected"] += 1
                self.levels = None
                return
            self.levels = trial
            self.last_event = latest
            c["delta_applied"] += 1
        reconstructed = top(self.levels)
        if reconstructed is not None and fresh and not snapshot:
            c["fresh_reconstructed_hypothesis"] += 1
            if full is not None:
                c["hypotheses_agree" if reconstructed == full else "hypotheses_disagree"] += 1
                if reconstructed != full:
                    self.levels = None
                    return None
            bid, ask = reconstructed
            # Positive size at top is already required; units/lot remain unverified.
            b, a = float(bid), float(ask)
            if isfinite(b) and isfinite(a) and b > 0 and a > b:
                c["paper_eligible_frames"] += 1
                return latest, b, a
        return None

    def response(self, response, observed, symbol, on_frame=None):
        if 'error' in response.DESCRIPTOR.fields_by_name and response.HasField('error') and response.error.code:
            self.stats['provider_errors'] += 1
            self.reset()
            if on_frame:
                on_frame(None, False, False)
            raise RuntimeError('order_book_provider_error')
        for book in response.order_book:
            if book.symbol != symbol:
                self.stats["unexpected_symbol"] += 1
                self.reset()
                if on_frame:
                    on_frame(None, False, False)
                continue
            rows = []
            for row in book.rows:
                side = row.WhichOneof("side")
                stamp = row.timestamp
                t = stamp.seconds + stamp.nanos / 1e9 if stamp.seconds > 0 else None
                rows.append((side, dec(row.price.value),
                             dec(getattr(row, side).value) if side else None,
                             int(row.action), row.mpid, t))
            snapshot = bool(book.is_data_snapshot)
            received = observed.timestamp()
            if on_frame and self.last_received is not None and received-self.last_received > 30:
                # Even a new snapshot cannot bridge an observation gap.
                on_frame(None, False, False)
            result = self.frame(rows, snapshot, received)
            if on_frame:
                on_frame(result, snapshot, self.usable())

    def summary(self):
        return dict(self.stats)


def self_test():
    b = BookProbe()
    def row(side, price, size, action, t):
        return (side, dec(price), dec(size), action, "", t)
    bid = row("buy_size", "99", "2", 0, 100)
    ask = row("sell_size", "101", "3", 0, 100)
    b.frame([bid,ask], True, 100)
    assert b.stats["snapshot_seeded"] == 1
    b.frame([row("buy_size","100","1",2,101)], False, 101)
    assert top(b.levels) == (Decimal(100), Decimal(101))
    b.frame([row("buy_size","100",None,1,102)],False,102)
    assert top(b.levels) == (Decimal(99),Decimal(101))
    assert b.stats["fresh_reconstructed_hypothesis"] == 2
    b.frame([bid,ask],False,103)
    assert b.stats["fresh_two_sided_frame_hypothesis"] == 1 and b.levels is None
    b.reset()
    b.frame([bid,ask],False,104)
    assert b.levels is None and b.stats["unseeded_updates"] == 1
    b.frame([bid,ask],True,105)
    b.frame([row("buy_size","100","1",2,106)],False,105)
    assert b.levels is None and b.stats["invalid_frames"] == 1
    print("order book diagnostic self-test OK")


if __name__ == "__main__":
    self_test()
