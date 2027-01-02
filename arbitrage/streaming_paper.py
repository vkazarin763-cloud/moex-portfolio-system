"""Incremental equivalent of the bounded indicative paper model."""
from collections import Counter, deque
from decimal import Decimal
from arbitrage.intraday_research import quotes, pnl
from arbitrage.forward_paper import orphan_cost


class StreamingModel:
    def __init__(self, units):
        if type(units) is not int or units <= 0:
            raise ValueError("invalid exposure")
        self.raw_time = None
        self.units = units
        self.history = deque(maxlen=30)
        self.stats = Counter()
        self.tickets = []
        self.last = self.epoch = self.position = self.pending = None
        self.halted = False

    def feed(self, row):
        if self.halted:
            return
        units = self.units
        t, q = quotes(row, "strict_source_filter")
        if (len(row["epoch"]) != 3 or any(type(x) is not int or x < 0 for x in row["epoch"])
                or len(row["depth"]) != 4 or any(type(x) is not int or x < 0 for x in row["depth"])):
            raise ValueError("invalid depth or epoch")
        if self.raw_time is not None and t <= self.raw_time:
            raise ValueError("time regression")
        self.raw_time = t
        if self.last is not None and (t-self.last > 5000 or self.epoch != row["epoch"]):
            if self.position:
                self.position["reason"] = "gap"
                self.halted = True
            self.pending = self.position = None
            self.history.clear()
            self.last = None
            self.stats["reset"] += 1
        if self.last is not None and t-self.last < 1000:
            return
        self.last, self.epoch = t, row["epoch"]
        self.stats["samples"] += 1
        lb, la, rb, ra = q
        mid = (rb + ra - lb - la) / 2
        # Require a full matched block even under the raw-underlying interpretation.
        depth = row["depth"]
        liquid = len(depth) == 4 and all(type(x) is int and x >= units for x in depth)
        if not liquid:
            self.stats["thin"] += 1
        if self.halted:
            return
        if self.pending:
            signal, entering, narrow, target, original = self.pending
            self.pending = None
            if t-signal > 2000 or not liquid:
                self.stats["missed"] += 1
                if self.position:
                    self.position["reason"] = "exit_liquidity_or_delay"
                    self.halted = True
                    return
            elif entering:
                if (narrow and (la > original[1] or rb < original[2])) or (
                        not narrow and (lb < original[0] or ra > original[3])):
                    self.stats["moved"] += 1
                else:
                    self.position = dict(state="unresolved", reason="window_end", signal_ms=signal,
                                    opened_ms=t, entry=q, units=units, narrow=narrow, target=target,
                                    orphan_unwind_scenario=orphan_cost(q, units),
                                    entry_depth=depth, entry_source=row["source_book_ms"])
                    self.tickets.append(self.position)
            else:
                self.position.update(state="closed", reason="delayed_exit", closed_ms=t, exit=q,
                                exit_depth=depth, exit_source=row["source_book_ms"],
                                net_before_carry=pnl(self.position["entry"], q, narrow, units))
                self.position["net_after_orphan_stress"] = (self.position["net_before_carry"]
                                                       - self.position["orphan_unwind_scenario"])
                self.position = None
        elif self.position:
            narrow, target = self.position["narrow"], self.position["target"]
            if t-self.position["opened_ms"] >= 30000 or (ra-lb <= target if narrow else rb-la >= target):
                self.pending = t, False, narrow, target, q
        elif liquid and len(self.history) >= 10:
            mean = sum(self.history) / len(self.history)
            std = (sum((x-mean)**2 for x in self.history)/(len(self.history)-1)).sqrt()
            if std > 0 and abs(mid-mean) >= 2*std:
                narrow = mid > mean
                center, half = (lb+la)/2 + mean, (ra-rb)/2
                if (center > half and pnl(q, (lb, la, center-half, center+half),
                                          narrow, units) > 1 + orphan_cost(q, units)):
                    self.pending = t, True, narrow, mean, q
                    self.stats["signals"] += 1
                else:
                    self.stats["below_cost"] += 1
        self.history.append(mid)

    def result(self):
        return dict(counts=dict(self.stats), tickets=self.tickets)

    def checkpoint(self):
        """Diagnostic snapshot; not a restart or execution authorization."""
        from copy import deepcopy
        return deepcopy(dict(units=self.units, history=list(self.history),
                             counts=dict(self.stats), tickets=self.tickets,
                             last=self.last, epoch=self.epoch,
                             position=self.position, pending=self.pending,
                             halted=self.halted))
