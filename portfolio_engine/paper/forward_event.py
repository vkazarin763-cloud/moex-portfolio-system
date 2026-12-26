"""One pre-registered observation. No signals, broker, orders, simulated fills or scheduling."""
import argparse
import hashlib
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

from ..fundamentals.forecast_registry import atomic_new, digest, parse_clock, strict_json, explicit_decimal
from ..fundamentals.public_ingest import NoRedirect, frozen, MAX

ROOT = Path(__file__).resolve().parents[2]/"research/forward"
PIN = "206c65b45c81703ea129d3937c99e7ae1662954fbadd41be5ad4ca20fbdf2456"
COMMIT = "74d2b5961076edff29238c39aa046d6ea04d67a9"
REGISTERED = "2026-12-26T09:18:57Z"
MSK = timezone(timedelta(hours=3))
ISS = "https://iss.moex.com/iss/history/engines/stock/markets/"
FIELDS = {"NVTK": ("shares/boards/TQBR", "LEGALCLOSEPRICE"), "MCFTR": ("index", "CLOSE")}


def registration():
    raw = (ROOT/"nvtk.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("registration changed")
    r = strict_json(raw)
    vintage = frozen()
    if (r["evidence"] != digest(vintage)
            or D(vintage["sources"]["n9"]["facts"]["growth_pct"]) <= 0
            or not parse_clock(vintage["asof"]) <= parse_clock(r["decision_utc"]) <= parse_clock(REGISTERED)):
        raise ValueError("invalid evidence")
    return dict(r, registered_at=REGISTERED, commit=COMMIT, registration_sha256=PIN)


def ensure(path, data):
    if path.exists():
        if digest(strict_json(path.read_bytes())) != digest(data):
            raise ValueError("conflicting observation")
    else:
        atomic_new(path, data)


def url(symbol, day):
    market, field = FIELDS[symbol]
    return (ISS+market+"/securities/"+symbol+".json?from="+day+"&till="+day+
            "&iss.meta=off&iss.only=history&history.columns=TRADEDATE,SECID,BOARDID,"+field)


def timing(day, now):
    # Collect the same day after the main close or before noon next day (MSK).
    earliest = parse_clock(day+"T20:00:00+03:00")
    if now < earliest:
        return "pending"
    if now > earliest+timedelta(hours=16):
        return "unverified_missed_window"
    return "open"


def read_mark(symbol, day, raw, observed):
    if timing(day, observed) != "open" or observed <= parse_clock(REGISTERED):
        raise ValueError("backdating")
    if not 0 < len(raw) <= MAX:
        raise ValueError("size")
    history = strict_json(raw)["history"]
    field = FIELDS[symbol][1]
    columns = history["columns"]
    if len(columns) != len(set(columns)) or set(columns) != {"TRADEDATE","SECID","BOARDID",field}:
        raise ValueError("unexpected columns")
    values, = history["data"]
    row = dict(zip(columns, values, strict=True))
    if (row["TRADEDATE"] != day or row["SECID"] != symbol or
            (symbol == "NVTK" and row["BOARDID"] != "TQBR")):
        raise ValueError("series mismatch")
    value = D(explicit_decimal(str(row[field])))
    if value <= 0:
        raise ValueError("invalid mark")
    return dict(symbol=symbol, date=day, board=row["BOARDID"], field=field, value=str(value),
                url=url(symbol, day), sha256=hashlib.sha256(raw).hexdigest(), observed=observed.isoformat())


def capture(symbol, day):
    r = registration()
    if day not in (r["entry_date"], r["exit_date"]) or timing(day, utc()) != "open":
        raise ValueError("window")
    target = url(symbol, day)
    limit = time.monotonic()+25
    with urllib.request.build_opener(NoRedirect()).open(target, timeout=10) as response:
        if response.status != 200 or response.geturl() != target:
            raise ValueError("response")
        data = bytearray()
        while True:
            part = response.read1(65536)
            if time.monotonic() > limit or len(data)+len(part) > MAX:
                raise ValueError("limit")
            if not part:
                break
            data.extend(part)
    return dict(mark=read_mark(symbol, day, data, utc()), raw=data.decode("utf8"))


def validate(pair, day, now):
    if set(pair) != set(FIELDS):
        raise ValueError("incomplete marks")
    for symbol, item in pair.items():
        mark = item["mark"]
        seen = parse_clock(mark["observed"])
        if seen > now or read_mark(symbol, day, item["raw"].encode(), seen) != mark:
            raise ValueError("modified or future mark")
    return [D(pair[k]["mark"]["value"]) for k in ("NVTK","MCFTR")]


def evaluate(start, end, evidence, document, now):
    r = registration()
    p0, i0 = validate(start, r["entry_date"], now)
    p1, i1 = validate(end, r["exit_date"], now)
    from urllib.parse import urlsplit
    source = urlsplit(evidence["url"])
    if (source.scheme != "https" or source.netloc not in ("www.novatek.ru","www.moex.com","iss.moex.com")
            or not source.path.strip("/") or not document or len(document) > MAX
            or hashlib.sha256(document).hexdigest() != evidence["sha256"]
            or evidence["registration"] != PIN or evidence["ticker"] != "NVTK"
            or evidence["from_exclusive"] != r["entry_date"] or evidence["through"] != r["exit_date"]
            or evidence["currency"] != "RUB" or evidence["no_splits"] is not True
            or evidence["reviewed_complete"] is not True
            or not max(parse_clock(x["mark"]["observed"]) for x in end.values())
            <= parse_clock(evidence["observed"]) <= now):
        raise ValueError("unverified dividends or corporate actions")
    div = D(explicit_decimal(evidence["gross_per_share"]))
    if div < 0:
        raise ValueError("dividend")
    weight = D(r["weight_bp"])
    gross = weight*((p1+div)/p0-1)
    turnover = weight*(1+p1/p0)
    fee = turnover*r["commission_bp_each_way"]/10000
    spread = turnover*r["half_spread_bp_each_way"]/10000
    passive = weight*(i1/i0-1)
    net = gross-fee-spread
    return dict(registration=PIN, start=digest(start), end=digest(end), review=evidence,
                unit="NAV_bp", gross=str(gross), commission=str(fee), spread=str(spread),
                cash_control="0", net=str(net), passive=str(passive), vs_cash=str(net),
                vs_index=str(net-passive), simulated=True)


def utc():
    return datetime.now(timezone.utc)


def run(directory, review=None):
    r = registration()
    if utc() < parse_clock(REGISTERED):
        raise ValueError("clock")
    folder = directory/r["id"]
    ensure(folder/"registration.json", r)
    pairs = []
    for name in ("entry_date","exit_date"):
        day = r[name]
        path = folder/(day+".json")
        if not path.exists():
            state = timing(day, utc())
            if state != "open":
                return name, state
            try:
                pair = {symbol:capture(symbol, day) for symbol in FIELDS}
                validate(pair, day, utc())
            except (OSError, ValueError, KeyError, TypeError, TimeoutError):
                return name, "unverified_missing_or_invalid_marks"
            atomic_new(path, pair)
        pair = strict_json(path.read_bytes())
        validate(pair, day, utc())
        pairs.append(pair)
    if review is None:
        return "dividends", "unverified"
    info = strict_json(review.read_bytes())
    document = review.with_suffix(".source")
    if document.stat().st_size > MAX:
        raise ValueError("oversized evidence")
    result = evaluate(*pairs, info, document.read_bytes(), utc())
    ensure(folder/"result.json", result)
    return "comparison", "recorded"


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("directory", type=Path)
    cli.add_argument("--dividends", type=Path)
    args = cli.parse_args()
    print(*run(args.directory, args.dividends))
