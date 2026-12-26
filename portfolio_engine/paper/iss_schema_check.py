"""Read-only schema check, no prices or observations persisted."""
import urllib.request
import time
from datetime import datetime, timezone
from decimal import Decimal
from .forward_event import url, FIELDS
from ..fundamentals.public_ingest import MAX, NoRedirect
from ..fundamentals.forecast_registry import strict_json, explicit_decimal

DAY = "2026-12-25"


def probe(symbol):
    address = url(symbol, DAY)
    row = dict(day=DAY, symbol=symbol, url=address, field=FIELDS[symbol][1],
               checked=datetime.now(timezone.utc).isoformat(), schema_only=True, status="unavailable")
    try:
        deadline = time.monotonic()+25
        with urllib.request.build_opener(NoRedirect()).open(address, timeout=10) as response:
            if response.geturl() != address or response.status != 200:
                raise ValueError("origin")
            buf = bytearray()
            while True:
                part = response.read1(65536)
                if len(buf)+len(part) > MAX or time.monotonic() > deadline:
                    raise ValueError("limit")
                if not part:
                    break
                buf.extend(part)
        row["status"] = "incompatible"
        history = strict_json(buf)["history"]
        cols = history["columns"]
        if len(cols) != 4 or set(cols) != {"TRADEDATE","SECID","BOARDID",row["field"]}:
            raise ValueError("schema")
        row["columns"] = cols
        values, = history["data"]
        mark = dict(zip(cols,values,strict=True))
        if (mark["SECID"] != symbol or mark["TRADEDATE"] != DAY or
                (symbol == "NVTK" and mark["BOARDID"] != "TQBR") or
                Decimal(explicit_decimal(str(mark[row["field"]]))) <= 0):
            raise ValueError("unexpected row")
        row.update(status="verified",board=mark["BOARDID"])
    except Exception as exc:
        row.update(error=type(exc).__name__, code=getattr(exc,"code",None),
                   reason=type(getattr(exc,"reason",exc)).__name__)
    return row


if __name__ == "__main__":
    from pathlib import Path
    from ..fundamentals.forecast_registry import atomic_new
    checks = [probe(s) for s in FIELDS]
    print("schema only", checks)
    atomic_new(Path("schema.json"), checks)
