"""Paired RUB observations only. No provider, journal writer or inferred source times."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal as D
from hashlib import sha256
import json
import re

KINDS = {"IMOEX": "price", "MCFTR": "total_return", "RGBITR": "total_return"}
POLICY = "paired-rub/1"
MAX_AGE = 120


@dataclass(frozen=True)
class Receipt:
    """From a separate trusted verifier. Never deserialize this from the quote itself."""
    series: str
    start: str
    digest: str
    flows: str
    history: str = ""


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def binding(series, start, at, basis, symbol, index, quotes, holdings, capital, ledger, cash, equity):
    return fingerprint([POLICY, series, start, at, basis, symbol, index, quotes,
                        holdings, str(capital), ledger, str(cash), str(equity), "no_external_flows"])


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def clock(text):
    t = datetime.fromisoformat(text)
    require(t.utcoffset() is not None, "clock")
    return t


def number(raw):
    v = D(str(raw))
    require(v.is_finite() and 0 < v < D("1e25"), "value")
    return v


def endpoint(symbol, index, book, quotes, at, basis, receipt):
    now = clock(at)
    require(book["last"] == at and book["fills"], "ledger")
    ledger = book["fills"][0]["id"]
    require(isinstance(ledger, str) and ledger.strip(), "ledger")
    require(isinstance(receipt, Receipt), "receipt")
    require(receipt.flows == "no_external_flows", "flows")
    require(re.fullmatch("[A-Za-z0-9_-]{1,64}", receipt.series), "series")
    require(clock(receipt.start) <= now, "start")
    require(index["symbol"] == symbol and index["kind"] == KINDS[symbol]
            and index["currency"] == "RUB" and index["unit"] == "points"
            and index["source"] == "MOEX", "series")
    require(set(quotes) == set(book["positions"]), "coverage")
    holdings = {k:p["qty"] for k,p in book["positions"].items()}
    require(receipt.digest == binding(receipt.series, receipt.start, at, basis, symbol,
            index, quotes, holdings, book["initial"], ledger, book["cash"], book["equity"]), "receipt")
    times, available = [], []

    def observed(row, keys):
        known = clock(row["known_at"])
        source = [clock(row[k]) for k in keys]
        require(max(source) <= known <= now, "future")
        require((now-min(source)).total_seconds() <= MAX_AGE, "stale")
        available.append(known)
        times.extend(source)
        return min(source)

    observed(index, ["at"])
    nav = D(str(book["cash"]))
    for ticker, p in book["positions"].items():
        q = quotes[ticker]
        require(q["symbol"] == ticker and q["currency"] == "RUB"
                and q["unit"] == "share" and q["source"] == ("MOEX" if basis=="mid" else "FINAM"),
                "component")
        earliest = observed(q, ["bid_at","ask_at"])
        bid, ask = number(q["bid"]), number(q["ask"])
        require(bid <= ask and type(p["qty"]) is int and p["qty"] != 0, "component")
        if basis == "mid":
            require(clock(q["at"]) == earliest, "component")
            mark = (bid+ask)/2
        else:
            require(book["valuation_complete"] is True and not book["stale_marks"]
                    and p["mark_fresh"] is True and p["mark_quality"] == "execution_fresh"
                    and clock(p["mark_at"]) == clock(q["timestamp"]) == earliest, "component")
            mark = bid if p["qty"] > 0 else ask
            require(number(p["mark"]) == mark, "mark")
        nav += mark*p["qty"]
    require(nav == number(book["equity"]), "nav")
    return dict(policy=POLICY, series=receipt.series, start=receipt.start, basis=basis,
                symbol=symbol, ledger=ledger, capital=str(number(book["initial"])),
                at=at, earliest=min(times).isoformat(), index_at=index["at"],
                known_at=max(available).isoformat(), index_known_at=index["known_at"],
                max_age_seconds=(now-min(times)).total_seconds(),
                equity=str(nav), price=str(number(index["price"])), receipt=receipt.digest)


def compare(symbol, index, book, quotes, at, basis, receipt, prior):
    """Only an explicit first observation can seed a series. Keep old anchors on failure."""
    old = prior if isinstance(prior, dict) else {}
    base, last = old.get("baseline"), old.get("latest")
    blocked = dict(status="comparison_blocked", synchronous=False, complete_marks=False,
                   baseline=base, latest=last, series=old.get("series"), kind=KINDS.get(symbol,"unsupported"))
    if "prior_provisional_baseline" in old:
        blocked["prior_provisional_baseline"] = old["prior_provisional_baseline"]
    try:
        require(symbol in KINDS and basis in ("exit","mid"), "series")
        require(prior is None or (isinstance(base,dict) and isinstance(last,dict)), "legacy_or_invalid_start")
        require(index is not None, "index_missing")
        point = endpoint(symbol,index,book,quotes,at,basis,receipt)
        if prior is None:
            require(receipt.history == "", "history")
            require(point["at"] == point["start"], "missing_start")
            base = point
        else:
            require(receipt.history == fingerprint([base, last]), "history")
            for edge in (base,last):
                require(all(edge[k] == point[k] for k in
                        ("policy","series","start","basis","symbol","ledger","capital")), "basis")
                require(clock(edge["earliest"]) <= clock(edge["index_at"]) <= clock(edge["at"])
                        and (clock(edge["at"])-clock(edge["earliest"])).total_seconds() <= MAX_AGE,
                        "basis_clock")
                require(clock(edge["index_at"]) <= clock(edge["index_known_at"])
                        <= clock(edge["known_at"]) <= clock(edge["at"]), "basis_clock")
                require(re.fullmatch("[0-9a-f]{64}", edge["receipt"]), "basis")
                number(edge["price"])
                number(edge["equity"])
            require(base["at"] == receipt.start and clock(base["at"]) <= clock(last["at"]), "start")
            require(old["series"] == receipt.series, "series")
            if last != base:
                require(clock(last["earliest"]) > clock(base["at"]), "history")
            if point != last:
                require(clock(point["earliest"]) > clock(last["at"]), "overlap_or_reverse")
        result = dict(status="baseline", synchronous=False, complete_marks=True,
                      series=receipt.series, kind=KINDS[symbol], baseline=base, latest=point,
                      start=base["at"], end=point["at"], index_at=point["index_at"])
        if point != base:
            model = number(point["equity"])/number(base["equity"])-1
            change = number(point["price"])/number(base["price"])-1
            result.update(status="indicative", synchronous=True, index_return=str(change),
                          portfolio_since_observation=str(model), index_return_pct=str(change*100),
                          model_return_pct=str(model*100), excess_pct_points=str((model-change)*100))
        return result
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError) as exc:
        blocked["reason"] = str(exc) if str(exc) in {
            "flows","series","clock","value","ledger","receipt","coverage","component","future","stale",
            "nav","basis","mark","basis_clock","history","legacy_or_invalid_start","index_missing",
            "start","missing_start","overlap_or_reverse"} else "invalid_metadata"
        return blocked
