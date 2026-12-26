"""One bounded public TQBR read per invocation, no background scheduler."""
import argparse
import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from portfolio_engine.data.moex_iss import MoexISSClient, MoexISSError, _parse_moex_time, _rows
from .__main__ import run, stamp


def kopecks(value):
    price = Decimal(str(value))*100
    if not price.is_finite() or price != int(price) or price <= 0:
        raise ValueError("unsupported tick")
    return int(price)


def batch(client, symbols):
    payload = client._get("engines/stock/markets/shares/boards/TQBR/securities.json", {
        "securities": ",".join(symbols), "iss.only":"securities,marketdata",
        "securities.columns":"SECID,BOARDID,LOTSIZE,CURRENCYID",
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
            quotes[k] = dict(source="MOEX_ISS", at=at.isoformat(), lot=meta["LOTSIZE"],
                             bid=kopecks(r["BID"]), ask=kopecks(r["OFFER"]),
                             depth_lots=min(r["BIDDEPTH"], r["OFFERDEPTH"]))
        except (ValueError, TypeError, KeyError, ArithmeticError, MoexISSError):
            continue
    return quotes


def cycle(client, symbols, db, packet=None):
    if not 1 <= len(symbols) <= 50 or len(set(symbols)) != len(symbols) or any(
            not re.fullmatch("[A-Z0-9]{1,12}", k) for k in symbols):
        raise ValueError("invalid universe")
    try:
        quotes = batch(client, symbols)
        ok = True
    except (MoexISSError, ValueError, KeyError, TypeError):
        quotes, ok = {}, False
    now = datetime.now(timezone.utc)
    s = dict(mode="offline", as_of=now.isoformat(), api_ok=ok, currency="RUB",
             unit="kopeck/share", assets={k:dict(quote=quotes.get(k)) for k in symbols})
    if packet:
        if (packet["mode"] != "offline" or set(packet["assets"]) != set(symbols)
                or not 0 <= (now-stamp(packet["prepared_at"])).total_seconds() <= 180):
            raise ValueError("incompatible evidence packet")
        for key in ("regime", "tariff"):
            s[key] = packet.get(key)
        for k in symbols:
            for key in ("assessment", "evidence", "history", "volatility_bps"):
                if key in packet["assets"][k]:
                    s["assets"][k][key] = packet["assets"][k][key]
    result = run(json.dumps(s).encode(), db, calls=1)
    result["missing_quotes"] = sorted(set(symbols)-quotes.keys())
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--packet", type=Path)
    args = parser.parse_args()
    client = MoexISSClient(timeout=8)
    client.http.trust_env = False
    client.http.max_redirects = 0
    print(json.dumps(cycle(client, args.symbols.split(","), args.db,
                           json.loads(args.packet.read_bytes()) if args.packet else None)))
