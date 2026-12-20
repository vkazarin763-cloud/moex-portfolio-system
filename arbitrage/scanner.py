"""Unified research scanner. Pure computation: no network or order submission.

Each task has explicit scenario assumptions and verified quantity units.
A positive scenario is not a forecast or authorization to trade.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable
from arbitrage.pricing import Book, nonnegative
from arbitrage.cash_carry import dated_scenario
from arbitrage.perpetual import perpetual_scenario
from arbitrage.calendar_spread import calendar_scenario
from arbitrage.statistical import OnlineSpread

D = Decimal


@dataclass(frozen=True)
class Task:
    name: str
    strategy: str
    symbols: tuple[str, str]
    evaluate: Callable
    units_verified: bool
    costs_verified: bool

    def __post_init__(self):
        if not self.name or len(self.symbols) != 2 or self.symbols[0] == self.symbols[1]:
            raise ValueError("invalid task identity")
        if self.strategy not in ("dated", "perpetual", "calendar", "statistical"):
            raise ValueError("unknown strategy")
        if not callable(self.evaluate):
            raise ValueError("evaluator required")
        if type(self.units_verified) is not bool or type(self.costs_verified) is not bool:
            raise ValueError("verification flags must be booleans")


@dataclass(frozen=True)
class ScanRow:
    task: str
    strategy: str
    status: str
    reason: str
    net_cash: Decimal | None = None
    detail: object = None


def scenario_task(name, strategy, symbols, *, args, assumptions,
                  units_verified=False, costs_verified=False):
    """Build a task with explicit direction, costs and exit scenario.

    Assumptions are copied to prevent accidental mutation of the mapping.
    The scanner supplies the same now_ms for every task in one scan.
    """
    funcs = {"dated": dated_scenario, "perpetual": perpetual_scenario,
             "calendar": calendar_scenario}
    if strategy not in funcs:
        raise ValueError("not a scenario strategy")
    fn = funcs[strategy]
    params = dict(assumptions)
    if "now_ms" in params:
        raise ValueError("clock is supplied by scanner")
    prefix = tuple(args)

    def evaluate(left, right, now_ms):
        return fn(*prefix, left, right, now_ms=now_ms, **params)
    return Task(name, strategy, tuple(symbols), evaluate, units_verified, costs_verified)


def statistical_task(name, engine: OnlineSpread, *, narrowing_cost, widening_cost,
                     units_verified=False, costs_verified=False):
    nonnegative(narrowing_cost, "narrowing_cost")
    nonnegative(widening_cost, "widening_cost")

    def evaluate(left, right, now_ms):
        return engine.observe(left, right, now_ms=now_ms,
                              narrowing_cost=narrowing_cost, widening_cost=widening_cost)
    return Task(name, "statistical", (engine.left.symbol, engine.right.symbol),
                evaluate, units_verified, costs_verified)


def scan(tasks, books: dict[str, Book], *, now_ms: int, min_net_cash: Decimal):
    """Return one result per task; invalid inputs cannot become candidates."""
    from arbitrage.pricing import integer
    integer(now_ms, "now_ms", 1)
    nonnegative(min_net_cash, "min_net_cash")
    tasks = tuple(tasks)
    if len({t.name for t in tasks}) != len(tasks):
        raise ValueError("duplicate task name")
    rows = []
    for task in tasks:
        def emit(status, reason, net=None, detail=None):
            rows.append(ScanRow(task.name, task.strategy, status, reason, net, detail))
        if not task.units_verified or not task.costs_verified:
            emit("blocked", "unverified_units_or_costs")
            continue
        left, right = (books.get(s) for s in task.symbols)
        if not isinstance(left, Book) or not isinstance(right, Book):
            emit("blocked", "missing_book")
            continue
        if left.symbol != task.symbols[0] or right.symbol != task.symbols[1]:
            emit("blocked", "book_identity_mismatch")
            continue
        if left.bid >= left.ask or right.bid >= right.ask:
            emit("blocked", "locked_or_crossed_book")
            continue
        try:
            result = task.evaluate(left, right, now_ms)
            if task.strategy == "statistical":
                if result is None:
                    emit("observing", "sample_interval")
                    continue
                net = result.net_scenario_per_bundle
                if result.candidate and net is not None and net > min_net_cash:
                    emit("scenario_candidate", result.reason, net, result)
                else:
                    emit("observing", "scanner_net_threshold" if result.candidate else result.reason,
                         net, result)
            else:
                net = result.result.net_cash
                emit("scenario_candidate" if net > min_net_cash else "rejected",
                     "positive_modeled_net" if net > min_net_cash else "insufficient_net",
                     net, result)
        except (ValueError, ArithmeticError, TypeError, AttributeError) as exc:
            # Do not log arbitrary exception text (could contain external input).
            emit("blocked", "evaluation_" + type(exc).__name__)
    return tuple(rows)
