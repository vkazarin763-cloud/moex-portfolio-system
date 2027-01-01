"""PostgreSQL backend. Only opaque digests, counts and times cross the boundary."""
from dataclasses import dataclass
import os
import re

from .synthesis_budget import check, digest


@dataclass(frozen=True)
class Charge:
    policy: str
    route: str
    slot: str
    cycle: str
    request: str
    known: int
    expiry: int


def execute(c, op, amount):
    import psycopg
    # Single host, no redirect/fallback, explicit TLS verification outside loopback.
    env=os.environ
    host=env["PORTFOLIO_PG_HOST"]
    check(re.fullmatch(r"[a-z0-9.-]{1,200}",host))
    with psycopg.connect(host=host,port=5432,dbname="postgres",
                         user="portfolio_meter",password=env["PORTFOLIO_PG_PASSWORD"],
                         sslmode="disable" if host=="127.0.0.1" else "verify-full",
                         connect_timeout=4,options="-c statement_timeout=3500 -c lock_timeout=2000",
                         autocommit=True) as db:
        row=db.execute("SELECT portfolio_budget.apply_charge(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                       (op,c.policy,c.route,c.slot,c.cycle,c.request,amount,c.known,c.expiry)).fetchone()
        return row==(True,)


def reserve(payload, validator):
    e=os.environ
    source=e["PORTFOLIO_EVIDENCE_SHA256"]
    org=e["PORTFOLIO_ORG_SHA256"]
    pin=e["PORTFOLIO_POLICY_SHA256"]
    check(all(re.fullmatch("[a-f0-9]{64}",v) for v in (pin,source,org)))
    slot=e["PORTFOLIO_SLOT"]
    check(re.fullmatch("[0-9]{8}-(1130|1630)",slot))
    cycle=e["PORTFOLIO_CYCLE"]
    check(re.fullmatch("[a-zA-Z0-9_-]{1,80}",cycle))
    route=digest(["groq",payload["model"],org,"free_only"])
    req=digest(["synthesis/1",route,slot,source,payload,validator.__module__,validator.__qualname__])
    charge=Charge(pin,route,digest(slot),digest(cycle),req,
                  int(e["PORTFOLIO_EVIDENCE_AT"]),int(e["PORTFOLIO_EVIDENCE_UNTIL"]))
    check(execute(charge,"reserve",ceiling(payload)))
    return charge,req,None


def ceiling(payload):
    import json
    return len(json.dumps(payload,ensure_ascii=False).encode())+512+payload["max_tokens"]


def settle(charge,status,usage,validated):
    try:
        if status==200 and validated is not None and isinstance(usage,dict):
            a,b,c=(usage.get(k) for k in ("prompt_tokens","completion_tokens","total_tokens"))
            if all(type(n) is int and n>0 for n in (a,b,c)) and a+b==c:
                return execute(charge,"ok",c)
        return execute(charge,"429" if status==429 else "unknown",0)
    except Exception:
        raise ValueError("budget settlement unavailable") from None
