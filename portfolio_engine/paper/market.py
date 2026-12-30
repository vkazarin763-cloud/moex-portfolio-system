"""Public observations only. Never infer quote time from HTTP receipt."""
import json
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from datetime import datetime, timezone
from pathlib import Path
from hashlib import sha256
from math import isfinite

from .listing import active, matches_board
from ..data.moex_iss import MoexISSClient, MoexISSError, _rows, _parse_moex_time, MOSCOW


def checkpoint():
    data = (Path(__file__).parents[1] / "data/public_research_checkpoint_2026_12_20.json").read_bytes()
    if sha256(data.rstrip(b"\n")).hexdigest() != "4e3033d28c8ad06be66028036422803c6e86f8183f12d615abf18411e0dead01":
        raise ValueError("Unreviewed research checkpoint")
    return json.loads(data)


def fresh(stamp, now, seconds=120):
    try:
        parsed = datetime.fromisoformat(stamp)
        return bool(parsed.tzinfo and now.tzinfo and 0 <= (now - parsed).total_seconds() <= seconds)
    except (TypeError, ValueError, AttributeError, OverflowError):
        return False


def timestamp(row):
    # SYSTIME alone may be fresh for an old quote.
    try:
        system = _parse_moex_time(row.get("SYSTIME"))
        update = row.get("UPDATETIME")
        if system and update:
            day = system.astimezone(MOSCOW).date()
            observed = _parse_moex_time(f"{day} {update}")
            if observed is not None and observed <= system:
                return observed.isoformat()
    except (MoexISSError, TypeError, ValueError, AttributeError, OverflowError):
        # One malformed instrument has no usable timestamp; do not throw
        # away unrelated instruments in the same response.
        return None


def eligible(q, now):
    return (isinstance(q, dict) and q.get("open") is True
            and fresh(q.get("at"), now) and type(q.get("level")) is int and q["level"] in (1, 2, 3)
            and type(q.get("lot")) is int and q["lot"] > 0
            and all(type(q.get(k)) in (int, float) and isfinite(q[k]) and q[k] > 0
                    for k in ("bid", "ask", "turnover", "tick"))
            and q["turnover"] >= 10_000_000 and 1 <= q["ask"]/q["bid"] <= 1.005)


def observe():
    client = MoexISSClient()
    client.http.mount("https://iss.moex.com/", HTTPAdapter(max_retries=Retry(
        total=2, backoff_factor=1, status_forcelist=(500, 502, 503, 504), raise_on_status=False)))
    universe = checkpoint()["identity"]["instruments"]
    known = active(universe, datetime.now(timezone.utc))
    result = {"quotes": {}, "indices": {}, "errors": {}, "live": False}
    for market in ("shares/boards/TQBR", "index"):
        try:
            params = {"iss.only": "securities,marketdata"} if market != "index" else {"iss.only": "marketdata"}
            data = client._get(f"engines/stock/markets/{market}/securities.json", params)
            if market == "index":
                for row in _rows(data, "marketdata"):
                    if row["SECID"] in ("IMOEX", "MCFTR"):
                        result["indices"][row["SECID"]] = dict(price=row.get("CURRENTVALUE"), at=timestamp(row))
                continue
            securities = _rows(data, "securities")
            meta = {r["SECID"]: r for r in securities}
            if len(meta) != len(securities):
                raise ValueError("ambiguous_market_row")
            for r in _rows(data, "marketdata"):
                t = r["SECID"]
                if t not in known or t not in meta:
                    continue
                m = meta[t]
                if (not matches_board(known[t], m)
                        or m.get("CURRENCYID") not in ("SUR", "RUB")):
                    continue
                result["quotes"][t] = dict(bid=r.get("BID"), ask=r.get("OFFER"), lot=m.get("LOTSIZE"),
                    tick=m.get("MINSTEP"), at=timestamp(r), level=m["LISTLEVEL"], isin=m["ISIN"],
                    turnover=r.get("VALTODAY"), open=r.get("TRADINGSTATUS") == "T")
        except Exception as exc:
            result["errors"][market] = str(exc) if isinstance(exc, MoexISSError) else type(exc).__name__
            result["indices" if market == "index" else "quotes"].clear()
    now = datetime.now(timezone.utc)
    result["observed"] = now.isoformat()
    result["liquid_fresh"] = sum(eligible(q, now) for q in result["quotes"].values())
    return result


if __name__ == "__main__":
    result = observe()
    Path("observation.json").write_text(json.dumps(result, allow_nan=False))
    print("MOEX", len(result["quotes"]), {k:v for k,v in result.items() if k != "quotes"})
    if not result["quotes"] or result["errors"] or not all(k in result["indices"] for k in ("IMOEX", "MCFTR")):
        raise SystemExit(1)
