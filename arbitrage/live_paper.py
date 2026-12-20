"""Bounded live price-only mean-reversion experiment, NOT an execution engine.

All results are indicative: raw book units and account tariff are unverified.
One matched bundle, prior observations only, no forced fills or carry claims.
No network calls or trading endpoints in this module.
"""
from collections import deque, Counter
from decimal import Decimal as D
from math import lcm
from uuid import uuid4

from arbitrage.pricing import Instrument, Fee, LegCosts
from arbitrage.live_basis import observe_basis


# Dec 20 metadata. Futures quantity is contracts; stock quantity is broker lots.
# These are sizing assumptions for a model, not verification of displayed depth.
UNITS = {"SBER@MISX": 1, "GAZP@MISX": 10, "LKOH@MISX": 1, "ROSN@MISX": 1,
         "SBERF@RTSX": 100, "GAZPF@RTSX": 100, "LKH7@RTSX": 10, "LKM7@RTSX": 10,
         "RNH7@RTSX": 100, "RNM7@RTSX": 100}


def instrument(symbol, scale):
    units = UNITS[symbol]
    return Instrument(symbol, "RUB", units, units*scale, units*scale)


def costs(inst, long):
    # Provisional brokerage only. Additional unknown charges use a reserve.
    sell = Fee(D(".0028") if inst.symbol.endswith("@MISX") else D(".0008"), D(0))
    buy = Fee(D(0), D(0))
    return LegCosts(buy, sell) if long else LegCosts(sell, buy)


class Experiment:
    def __init__(self, pair, journal, *, window=30, min_samples=10,
                 sample_ms=1000, hold_ms=30000):
        if not 2 <= min_samples <= window or sample_ms < 1 or hold_ms < 1:
            raise ValueError("invalid experiment settings")
        self.pair, self.journal = pair, journal
        self.left = instrument(pair.left, pair.left_scale)
        self.right = instrument(pair.right, pair.right_scale)
        self.history = deque(maxlen=window)
        self.min_samples, self.sample_ms, self.hold_ms = min_samples, sample_ms, hold_ms
        self.last = None
        self.last_source = None
        self.position = None
        self.counts = Counter()

    def observe(self, books, now_ms):
        report = observe_basis(self.pair, books, now_ms=now_ms,
                               max_age_ms=2000, max_skew_ms=1000)
        if report["status"] != "observed":
            self.counts[report["status"]] += 1
            if self.last is not None and now_ms-self.last > 10000:
                self.history.clear()
            return
        lb, rb = books[self.pair.left], books[self.pair.right]
        source = (lb.timestamp_ms, rb.timestamp_ms, lb.bid, lb.ask, rb.bid, rb.ask)
        if self.last is not None and now_ms-self.last < self.sample_ms or source == self.last_source:
            return
        if self.last is not None and now_ms-self.last > 10000:
            self.history.clear()
        self.last, self.last_source = now_ms, source
        mid = D(report["mid_basis_rub_per_share"])
        self.counts["samples"] += 1
        if self.position is not None:
            pid, opened, narrowing, target = self.position
            exit_basis = D(report["widening_basis_rub_per_share" if narrowing else
                                  "narrowing_basis_rub_per_share"])
            target_hit = exit_basis <= target if narrowing else exit_basis >= target
            if target_hit or now_ms-opened >= self.hold_ms:
                try:
                    self.journal.close_position(pid, *( (lb,rb) if narrowing else (rb,lb)),
                        carry_cash=D(0), now_ms=now_ms, max_age_ms=2000, max_skew_ms=1000,
                        reason="mean_reversion" if target_hit else "time_limit")
                except ValueError:
                    self.counts["exit_not_eligible"] += 1
                else:
                    self.position = None
                    self.counts["closed"] += 1
            self.history.append(mid)
            return
        if len(self.history) >= self.min_samples:
            mean = sum(self.history)/len(self.history)
            std = (sum((x-mean)**2 for x in self.history)/(len(self.history)-1)).sqrt()
            if std > 0 and abs(mid-mean) >= 2*std:
                narrowing = mid > mean
                long, short = (self.left,self.right) if narrowing else (self.right,self.left)
                a,b = (lb,rb) if narrowing else (rb,lb)
                hedge = lcm(long.hedge_units_per_lot, short.hedge_units_per_lot)
                nl,ns = hedge//long.hedge_units_per_lot, hedge//short.hedge_units_per_lot
                lc,sc = costs(long,True),costs(short,False)
                turnover = nl*a.ask*long.turnover_multiplier+ns*b.bid*short.turnover_multiplier
                # Illustrative buffer: 0.1% of entry combined notional, not actual exchange fees.
                reserve = turnover*D(".001")
                # Model exit at prior mean, holding the long leg at its current bid.
                # Subtract both exit spreads from the assumed mid-to-mid convergence.
                friction = (lb.ask-lb.bid)*self.pair.left_scale/2 + (rb.ask-rb.bid)*self.pair.right_scale/2
                entry_basis = D(report["narrowing_basis_rub_per_share" if narrowing else
                                       "widening_basis_rub_per_share"])
                modeled = ((entry_basis-mean if narrowing else mean-entry_basis)-friction)*hedge
                # Both exit commissions estimated at current quotes, not actual fills.
                fees = (lc.entry.cash(long,a.ask,nl)+sc.entry.cash(short,b.bid,ns)
                        +lc.exit.cash(long,a.bid,nl)+sc.exit.cash(short,b.ask,ns))
                if modeled-fees-reserve > D("1"):
                    pid = uuid4().hex
                    self.journal.open_position(pid,"statistical",long,short,a,b,
                        long_costs=lc,short_costs=sc,bundles=1,reserve_cash=reserve,
                        units_verified=False,costs_verified=False,now_ms=now_ms,
                        max_age_ms=2000,max_skew_ms=1000)
                    self.position = (pid,now_ms,narrowing,mean)
                    self.counts["opened"] += 1
                else:
                    self.counts["below_cost_threshold"] += 1
        else:
            self.counts["warming_up"] += 1
        self.history.append(mid)
