"""Local SQLite paper journal. No broker calls, no order submission.

Indicative positions are explicitly segregated from depth-checked simulations.
Even depth-checked positions assume simultaneous fills; neither is execution.
Fees are frozen at entry; carry is supplied explicitly at exit.
"""
from dataclasses import asdict
from decimal import Decimal as D
from math import lcm
import json
import sqlite3

from arbitrage.pricing import Instrument, Book, LegCosts, Fee, integer, nonnegative


def _dump(value):
    return json.dumps(value, default=str, sort_keys=True, allow_nan=False)


def _instrument(x):
    return Instrument(x["symbol"], x["currency"], x["hedge_units_per_lot"],
                      D(x["pnl_multiplier"]), D(x["turnover_multiplier"]))


def _costs(x):
    def fee(y):
        return Fee(D(y["rate"]), D(y["fixed_per_lot"]))
    return LegCosts(fee(x["entry"]), fee(x["exit"]))


def _books(long, short, lb, sb, now, max_age, max_skew):
    integer(now, "now_ms", 1)
    integer(max_age, "max_age_ms")
    integer(max_skew, "max_skew_ms")
    if long.symbol == short.symbol or long.currency != short.currency:
        raise ValueError("invalid pair")
    for inst, book in ((long, lb), (short, sb)):
        if not isinstance(book, Book) or inst.symbol != book.symbol or book.bid >= book.ask:
            raise ValueError("invalid book")
        if not 0 <= now-book.timestamp_ms <= max_age:
            raise ValueError("invalid book age")
    if abs(lb.timestamp_ms-sb.timestamp_ms) > max_skew:
        raise ValueError("book skew")


class PaperJournal:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS paper_positions (
            id TEXT PRIMARY KEY, strategy TEXT NOT NULL, pair_key TEXT NOT NULL,
            mode TEXT NOT NULL, opened_ms INTEGER NOT NULL,
            entry_json TEXT NOT NULL, closed_ms INTEGER, exit_json TEXT)""")
        self.db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS paper_one_open
            ON paper_positions(strategy, pair_key, mode) WHERE closed_ms IS NULL""")
        self.db.commit()

    def close(self):
        self.db.close()

    def open_position(self, position_id, strategy, long, short, lb, sb, *,
                      long_costs, short_costs, bundles, reserve_cash,
                      units_verified, costs_verified, now_ms, max_age_ms, max_skew_ms):
        if not isinstance(position_id, str) or not position_id.strip():
            raise ValueError("position id required")
        if strategy not in ("dated", "perpetual", "calendar", "statistical"):
            raise ValueError("unknown strategy")
        if type(units_verified) is not bool or type(costs_verified) is not bool:
            raise ValueError("explicit verification flags required")
        integer(bundles, "bundles", 1)
        nonnegative(reserve_cash, "reserve_cash")
        _books(long, short, lb, sb, now_ms, max_age_ms, max_skew_ms)
        hedge = lcm(long.hedge_units_per_lot, short.hedge_units_per_lot)*bundles
        nl, ns = hedge//long.hedge_units_per_lot, hedge//short.hedge_units_per_lot
        if units_verified and (lb.ask_lots < nl or sb.bid_lots < ns):
            raise ValueError("insufficient entry depth")
        mode = "depth_checked_model" if units_verified and costs_verified else "indicative_only"
        fee = long_costs.entry.cash(long, lb.ask, nl)+short_costs.entry.cash(short, sb.bid, ns)
        entry = dict(long=asdict(long), short=asdict(short), long_costs=asdict(long_costs),
                     short_costs=asdict(short_costs), long_lots=nl, short_lots=ns,
                     hedge_units=hedge, long_price=lb.ask, short_price=sb.bid,
                     entry_fee=fee, reserve_cash=reserve_cash, units_verified=units_verified,
                     costs_verified=costs_verified, long_book_ms=lb.timestamp_ms,
                     short_book_ms=sb.timestamp_ms)
        pair = _dump(sorted((long.symbol, short.symbol)))
        with self.db:
            self.db.execute("INSERT INTO paper_positions VALUES (?,?,?,?,?,?,NULL,NULL)",
                            (position_id, strategy, pair, mode, now_ms, _dump(entry)))
        return mode

    def close_position(self, position_id, lb, sb, *, carry_cash, now_ms,
                       max_age_ms, max_skew_ms, reason):
        if not isinstance(carry_cash, D) or not carry_cash.is_finite():
            raise ValueError("explicit finite carry required")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("exit reason required")
        row = self.db.execute("SELECT opened_ms, entry_json, mode FROM paper_positions "
                              "WHERE id=? AND closed_ms IS NULL", (position_id,)).fetchone()
        if row is None:
            raise ValueError("no open position")
        opened, raw, mode = row
        if now_ms <= opened:
            raise ValueError("exit must follow entry")
        e = json.loads(raw)
        long, short = _instrument(e["long"]), _instrument(e["short"])
        _books(long, short, lb, sb, now_ms, max_age_ms, max_skew_ms)
        if min(lb.timestamp_ms, sb.timestamp_ms) <= opened:
            raise ValueError("exit books must follow entry")
        nl, ns = e["long_lots"], e["short_lots"]
        if e["units_verified"] and (lb.bid_lots < nl or sb.ask_lots < ns):
            raise ValueError("insufficient exit depth")
        gross = (nl*long.pnl_multiplier*(lb.bid-D(e["long_price"])) +
                 ns*short.pnl_multiplier*(D(e["short_price"])-sb.ask))
        fees = (D(e["entry_fee"]) + _costs(e["long_costs"]).exit.cash(long, lb.bid, nl)
                + _costs(e["short_costs"]).exit.cash(short, sb.ask, ns))
        reserve = D(e["reserve_cash"])
        result = dict(mode=mode, currency=long.currency, gross_cash=gross, fees_cash=fees,
                      carry_cash=carry_cash, reserve_cash=reserve,
                      net_cash=gross-fees-carry_cash-reserve, reason=reason,
                      long_price=lb.bid, short_price=sb.ask,
                      long_book_ms=lb.timestamp_ms, short_book_ms=sb.timestamp_ms)
        with self.db:
            changed = self.db.execute("UPDATE paper_positions SET closed_ms=?, exit_json=? "
                "WHERE id=? AND closed_ms IS NULL", (now_ms, _dump(result), position_id))
            if changed.rowcount != 1:
                raise ValueError("position already closed")
        return result

    def summary(self):
        """Keep provisional results separate by strategy, mode and currency."""
        out = {}
        for strategy, mode, entry, exit_ in self.db.execute(
                "SELECT strategy,mode,entry_json,exit_json FROM paper_positions"):
            key = (strategy, mode, json.loads(entry)["long"]["currency"])
            stats = out.setdefault(key, dict(open=0, closed=0, wins=0, net_cash=D("0")))
            if exit_ is None:
                stats["open"] += 1
            else:
                net = D(json.loads(exit_)["net_cash"])
                stats["closed"] += 1
                stats["wins"] += int(net > 0)
                stats["net_cash"] += net
        return out
