"""One bounded public TQBR read per invocation, no background scheduler."""
import argparse
import json
import re
import zipfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from portfolio_engine.data.moex_iss import MoexISSClient, MoexISSError, _parse_moex_time, _rows
from .__main__ import run, stamp, parse_time, INDICES
from .bridge import load_cycle
from .sessions import windows, MSK


def kopecks(value):
    price = Decimal(str(value))*100
    if not price.is_finite() or price != int(price) or price <= 0:
        raise ValueError("unsupported tick")
    return int(price)


def batch(client, symbols, *, identity=None):
    payload = client._get("engines/stock/markets/shares/boards/TQBR/securities.json", {
        "securities": ",".join(symbols), "iss.only":"securities,marketdata",
        "securities.columns":"SECID,BOARDID,LOTSIZE,CURRENCYID,ISIN,MINSTEP",
        "marketdata.columns":"SECID,BOARDID,BID,OFFER,BIDDEPTH,OFFERDEPTH,SYSTIME,UPDATETIME,TRADINGSTATUS"})
    def index(block):
        rows = {}
        for r in _rows(payload, block):
            k = r["SECID"]
            if k in symbols and r["BOARDID"] == "TQBR":
                if k in rows:
                    raise ValueError("ambiguous instrument")
                rows[k] = r
        return rows
    securities, market = index("securities"), index("marketdata")
    quotes = {}
    for k in symbols:
        r, meta = market.get(k), securities.get(k)
        if not r or not meta or meta["CURRENCYID"] not in ("SUR", "RUB") or r["TRADINGSTATUS"] != "T":
            continue
        try:
            system = _parse_moex_time(r["SYSTIME"])
            at = _parse_moex_time(r["SYSTIME"][:10]+" "+r["UPDATETIME"])
            if not 0 <= (system-at).total_seconds() <= 180:
                continue
            if identity is not None:
                if (not identity.get(k) or identity[k]!=meta.get("ISIN")
                        or type(meta["LOTSIZE"]) is not int or meta["LOTSIZE"]<=0
                        or any(Decimal(str(r[side])) % Decimal(str(meta["MINSTEP"])) for side in ("BID","OFFER"))
                        or Decimal(str(meta["MINSTEP"])) <= 0 or system > datetime.now(timezone.utc)):
                    continue
                quotes[k] = dict(source="MOEX_ISS",board="TQBR",isin=identity[k],at=at.isoformat(),
                                 lot=meta["LOTSIZE"],bid=kopecks(r["BID"]),ask=kopecks(r["OFFER"]),
                                 depth_raw=[r.get("BIDDEPTH"),r.get("OFFERDEPTH")],depth_lots=None)
                continue
            quotes[k] = dict(source="MOEX_ISS", at=at.isoformat(), lot=meta["LOTSIZE"],
                             bid=kopecks(r["BID"]), ask=kopecks(r["OFFER"]),
                             depth_lots=min(r["BIDDEPTH"], r["OFFERDEPTH"]))
        except (ValueError, TypeError, KeyError, ArithmeticError, MoexISSError):
            continue
    return quotes


def benchmarks(client):
    response = client._get("engines/stock/markets/index/securities.json", {"iss.only":"marketdata"})
    result = dict(source="MOEX_ISS", unit="points", observed={})
    for row in _rows(response, "marketdata"):
        k = row["SECID"]
        if k in INDICES and row.get("CURRENTVALUE") and row.get("UPDATETIME"):
            at = _parse_moex_time(row["SYSTIME"][:10]+" "+row["UPDATETIME"])
            result[k] = kopecks(row["CURRENTVALUE"])
            result["observed"][k] = at.isoformat()
    return result


def cycle(client, symbols, db, packet=None, calendar=None, main_cycle=None, indices=False):
    if not 1 <= len(symbols) <= 50 or len(set(symbols)) != len(symbols) or any(
            not re.fullmatch("[A-Z0-9]{1,12}", k) for k in symbols):
        raise ValueError("invalid universe")
    before = datetime.now(timezone.utc)
    window = windows(calendar, parse_time).get(before.astimezone(MSK).date().isoformat()) if calendar else None
    active = bool(window and window[0] <= before < window[1])
    calls = int(active)
    try:
        quotes = batch(client, symbols) if active else {}
        ok = active
    except (MoexISSError, ValueError, KeyError, TypeError):
        quotes, ok = {}, False
    levels = {}
    if ok and indices:
        calls += 1
        try:
            levels = benchmarks(client)
        except (MoexISSError, ValueError, KeyError, TypeError, ArithmeticError):
            levels = {}
    now = datetime.now(timezone.utc)
    s = dict(mode="offline", as_of=now.isoformat(), api_ok=ok, currency="RUB",
             unit="kopeck/share", assets={k:dict(quote=quotes.get(k)) for k in symbols})
    s["calendar"] = calendar
    if levels:
        s["indices"] = dict(levels, at=s["as_of"])
    if main_cycle:
        try:
            s["main_cycle"] = load_cycle(main_cycle, symbols, now)
        except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile):
            s["import_error"] = True
    if packet:
        try:
            if (packet["mode"] != "offline" or set(packet["assets"]) != set(symbols)
                    or not 0 <= (now-stamp(packet["prepared_at"])).total_seconds() <= 180):
                s["import_error"] = True
        except (ValueError, KeyError, TypeError):
            s["import_error"] = True
    if packet and not s.get("import_error"):
        for key in ("regime", "tariff", "depth_unit"):
            s[key] = packet.get(key)
        for k in symbols:
            for key in ("assessment", "evidence", "history", "volatility_bps"):
                if key in packet["assets"][k]:
                    s["assets"][k][key] = packet["assets"][k][key]
    return run(json.dumps(s).encode(), db, calls=calls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--calendar", required=True, type=Path)
    parser.add_argument("--main-cycle", type=Path)
    parser.add_argument("--indices", action="store_true")
    args = parser.parse_args()
    client = MoexISSClient(timeout=8)
    client.http.trust_env = False
    client.http.max_redirects = 0
    print(json.dumps(cycle(client, args.symbols.split(","), args.db,
                           json.loads(args.packet.read_bytes()) if args.packet else None,
                           json.loads(args.calendar.read_bytes()), args.main_cycle, args.indices)))
