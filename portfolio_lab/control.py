"""Read-only exact plan. No book.cycle, execution, storage or live acquisition."""
import argparse
import hashlib
import importlib
import json
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import TypedDict

from .sessions import digest

PIN = "838cda361e03ac5b95ae09c63f37af52455655a6"
MODEL = "control.paper.strategy.plan@" + PIN
SLOTS = ("research", "verified", "news", "market", "book")
UNITS = dict(currency="RUB", price="RUB/share", quantity="shares", cash="kopeck")


class Slot(TypedDict):
    revision: int
    source: str
    as_of: str
    sha256: str
    payload: dict


class Book(TypedDict):
    at: str
    cash: int
    positions: dict[str, int]


class Packet(TypedDict):
    schema: str
    strategy: str
    units: dict[str, str]
    mode: str
    as_of: str
    universe: list[str]
    slots: dict[str, Slot]
    sha256: str


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


@contextmanager
def planner(source=None):
    """Isolate the seven authenticated dependencies from the working tree."""
    manifest = json.loads(Path(__file__).with_name("control.sha256.json").read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, expected in manifest.items():
            blob = (source/"portfolio_engine"/name).read_bytes() if source else subprocess.check_output(
                ["git", "show", PIN+":portfolio_engine/"+name], stderr=subprocess.DEVNULL)
            require(hashlib.sha256(blob).hexdigest() == expected, "pin_mismatch")
            dest = root/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob)
        alias = "_control_" + root.name
        module = ModuleType(alias)
        module.__path__ = [tmp]
        sys.modules[alias] = module
        try:
            yield importlib.import_module(alias+".paper.strategy")
        finally:
            for key in list(sys.modules):
                if key == alias or key.startswith(alias+"."):
                    del sys.modules[key]


@dataclass(frozen=True)
class Snapshot:
    raw: bytes
    clock: datetime
    sha256: str

    @classmethod
    def parse(cls, raw: bytes):
        def unique(pairs):
            require(len(dict(pairs)) == len(pairs), "duplicate_field")
            return dict(pairs)
        data = json.loads(raw, object_pairs_hook=unique)
        require(data.get("schema") == "exact-control/1" and data.get("strategy") == PIN, "schema_or_pin")
        require(data["units"] == UNITS and data["mode"] in ("synthetic","archive"), "units_or_mode")
        clock = datetime.fromisoformat(data["as_of"])
        require(clock.tzinfo and clock <= datetime.now(timezone.utc), "clock")
        require(data["sha256"] == digest({k:v for k,v in data.items() if k != "sha256"}), "snapshot_hash")
        return cls(raw, clock, data["sha256"])


def plan_snapshot(snapshot: Snapshot, strategy):
    data: Packet = json.loads(snapshot.raw)
    now = snapshot.clock
    slots = data["slots"]
    require(set(slots) == set(SLOTS), "incomplete_slots")
    for key, slot in slots.items():
        require(type(slot["revision"]) is int and slot["revision"] > 0
                and isinstance(slot["source"], str) and slot["source"].strip()
                and slot["as_of"] == data["as_of"] and isinstance(slot["payload"], dict)
                and digest(slot["payload"]) == slot["sha256"], "slot_integrity")
    book: Book
    research, verified, news, market, book = (slots[k]["payload"] for k in SLOTS)
    require(strategy.fresh(research["at"], now, 8*86400)
            and research["discovery"]["status"] == "complete"
            and type(research["reports"]["recalculated_count"]) is int
            and research["reports"]["recalculated_count"] > 0, "research_gap")
    require(type(verified["research_revision"]) is int and verified["research_revision"] == slots["research"]["revision"]
            and isinstance(verified["rows"],dict) and verified["rows"], "revision_or_missing_verified")
    require(news["complete"] is True and isinstance(news["watch"], list)
            and all(isinstance(k,str) for k in news["watch"])
            and strategy.fresh(news["at"],now,21600), "news_gap")
    require(isinstance(market["quotes"],dict) and market["errors"] in ({},[]) and strategy.fresh(market["observed"],now,120), "market_gap")
    require(type(book["cash"]) is int and book["cash"] >= 0 and isinstance(book["positions"],dict)
            and book["at"] == data["as_of"], "book")
    quotes = market["quotes"]
    rows = verified["rows"]
    universe = data["universe"]
    require(isinstance(universe,list) and all(isinstance(s,str) for s in universe)
            and len(universe) == len(set(universe))
            and set(universe) == set(rows) == set(quotes)
            and set(book["positions"]) <= set(universe), "incomplete_universe")
    instruments = {r["secid"]:r for r in strategy.checkpoint()["identity"]["instruments"]}
    for symbol in universe:
        q = quotes[symbol]
        qty = book["positions"].get(symbol,0)
        require(isinstance(rows[symbol],dict) and type(qty) is int and
                q["isin"] == instruments[symbol]["isin"] and q["level"] == instruments[symbol]["listlevel"],
                "identity")
        require(strategy.eligible(q, now) and datetime.fromisoformat(q["at"]) <=
                datetime.fromisoformat(market["observed"]), "quote_quality")
        row = rows[symbol]
        require(row.get("isin") == q["isin"] and row.get("lot") == q["lot"], "identity")
        require(row.get("unit") == row.get("reporting_currency") == "RUB", "units_or_mode")
    targets, neutral, decisions = strategy.plan(quotes, rows, news, now)
    weights = {t.instrument:dict(direction=t.direction.value, weight=str(t.weight)) for t in targets}
    held = {s for s,n in book["positions"].items() if n}
    return dict(model=MODEL, mode=data["mode"], as_of=data["as_of"], sha256=snapshot.sha256,
                status="planned" if weights or neutral else "blocked",
                targets=weights, neutral=sorted(neutral), exit_candidates=sorted(held & neutral),
                held_without_target=sorted(held-neutral-set(weights)),
                decisions={k:decisions[k] for k in universe}, execution=False)


def evaluate(raw: bytes, source=None):
    try:
        snapshot = Snapshot.parse(raw)
        with planner(source) as strategy:
            return plan_snapshot(snapshot, strategy)
    except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError, ImportError,
            OSError, subprocess.CalledProcessError) as exc:
        allowed = {"snapshot_hash","schema_or_pin","clock","units_or_mode","slot_integrity",
                   "incomplete_slots","research_gap","news_gap","revision_or_missing_verified",
                   "market_gap","book","incomplete_universe","identity","quote_quality","pin_mismatch"}
        reason = str(exc) if str(exc) in allowed else "invalid_contract_or_unavailable_pin"
        return dict(model=MODEL, status="blocked", reason=reason, execution=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("--source",type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.snapshot.read_bytes(), args.source), indent=2))
