"""Typed, independently supplied financial records. No automatic fair values."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal as D
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

from ..fundamentals.valuation_engine import bank_value, sotp_equity

INDUSTRIES = {"industrial": {"energy","materials","manufacturing","consumer"},
              "bank": {"bank"}, "holding": {"holding"}}
ROUTES = {"industrial": "corporate_fcff", "bank": "bank_ri_ddm", "holding": "holding_sotp_nav"}


@dataclass(frozen=True)
class Receipt:
    """External registry and reviewed extraction. Never construct from the candidate."""
    ticker: str
    issuer: str
    isin: str
    share_class: str
    sector: str
    route: str
    industry: str
    document: bytes
    binding: str
    reviewed_at: str
    expires: str
    reviewer: str
    scenario: str | None = None


def digest(record):
    return sha256(json.dumps(record, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def check(ok):
    if not ok:
        raise ValueError("financial_provenance")


def clock(text):
    t = datetime.fromisoformat(text)
    check(t.utcoffset() is not None)
    return t


def amount(x):
    check(type(x) in (int, float) and D(str(x)).is_finite() and abs(D(str(x))) < D("1e23"))
    return D(str(x))


def validate_basis(sector, facts):
    """Only model compatibility, never return a valuation."""
    if sector == "industrial":
        check(set(facts) == {"cfo","capex","fcf","net_income"})
        cfo,capex,fcf,_ = [amount(facts[k]) for k in ("cfo","capex","fcf","net_income")]
        check(capex >= 0 and cfo-capex == fcf)
    elif sector == "bank":
        check(set(facts) == {"common_book","shares","capital_payout_limit","roe",
                             "payout","terminal_roe","growth","cost_of_equity"})
        v = {k:amount(x) for k,x in facts.items()}
        check(type(facts["shares"]) is int and v["shares"] > 0 and v["common_book"] > 0)
        check(0 < v["payout"] <= v["capital_payout_limit"] < 1)
        result = bank_value(v["common_book"]/v["shares"], v["roe"], v["payout"],
                            v["terminal_roe"], v["growth"], v["cost_of_equity"])
        check(result[-1] <= v["capital_payout_limit"])
    elif sector == "holding":
        check(set(facts) == {"segments","unallocated_debt","unallocated_cash","unallocated_claims"})
        check(type(facts["segments"]) is dict and facts["segments"])
        parts = []
        for name,x in facts["segments"].items():
            check(isinstance(name,str) and name.strip() == name and name and amount(x) >= 0)
            parts.append(dict(segment_id=name, unit="million RUB",
                              attributable_equity_value=amount(x)/1000000))
        bridge = {k:amount(x)/1000000 for k,x in facts.items() if k != "segments"}
        check(sotp_equity(parts,unit="million RUB",**bridge) > 0)
    else:
        check(False)


def validate(record, proofs, ticker, issuer, isin, cutoff):
    """A proof tuple is supplied by the trusted caller, outside serialized inputs."""
    check(type(proofs) is tuple and all(type(x) is Receipt for x in proofs))
    matches = [p for p in proofs if p.ticker == ticker or p.isin == isin]
    check(len(matches) == 1)
    p = matches[0]
    check(set(record) == set("schema ticker issuer isin share_class sector route industry perimeter currency scale "
                             "period as_of published_at known_at url content_sha256 version revision facts".split()))
    check(record["schema"] == "financial/1" and record["version"] == "original")
    check(type(record["revision"]) is int and record["revision"] == 0)
    check(re.fullmatch("INN:[0-9]{10}", issuer) and re.fullmatch("[A-Z0-9]{1,12}",ticker)
          and re.fullmatch("RU[A-Z0-9]{9}[0-9]",isin))
    check((ticker,issuer,isin) == (p.ticker,p.issuer,p.isin))
    check(all(record[k] == getattr(p,k) for k in ("ticker","issuer","isin","share_class","sector","route","industry")))
    check(p.industry in INDUSTRIES[p.sector])
    check(all((x.sector,x.route,x.industry) == (p.sector,p.route,p.industry)
              for x in proofs if x.issuer == issuer))
    check(p.share_class == "ordinary" and ROUTES.get(p.sector) == p.route)
    check(record["perimeter"] == "IFRS_GROUP_TTM" and record["currency"] == "RUB")
    check(type(record["scale"]) is int and record["scale"] == 1)
    check(p.binding == digest(record) and re.fullmatch("[a-f0-9]{64}",p.reviewer))
    check(type(p.document) is bytes and p.document and sha256(p.document).hexdigest() == record["content_sha256"])
    check(p.reviewer not in (p.binding,record["content_sha256"]))
    url = urlsplit(record["url"])
    check(url.scheme == "https" and url.hostname and not url.username and not url.password)
    start,end,pub,seen = (clock(record[k]) for k in ("period","as_of","published_at","known_at"))
    check((end.date()-start.date()).days in (364,365) and end <= pub <= seen <= clock(p.reviewed_at)
          <= cutoff < clock(p.expires) and cutoff-end <= timedelta(days=210))
    validate_basis(p.sector, record["facts"])
    return p
