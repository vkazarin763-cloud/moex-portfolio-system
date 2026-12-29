"""Positive evidence for experimental openings only. Receipts supplied out of band."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
import re
from . import financial_provenance as finance

BASE = "5ce4871ac0eb8e5f0dffe7f206351c0d8e28f9c7"
VERSION = "paper-entry/1"


@dataclass(frozen=True)
class Review:
    data: dict
    hypotheses: dict
    direction: dict
    cutoff: datetime
    root: str
    financial: tuple = ()


@dataclass(frozen=True)
class Decision:
    review: Review
    decided: datetime
    intent: str
    observation: str


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def check(ok):
    if not ok:
        raise ValueError("evidence")


def timestamp(s):
    t = datetime.fromisoformat(s)
    check(t.utcoffset() is not None)
    return t


def index(doc, key):
    rows = doc["rows"]
    check(type(rows) is list)
    out = {}
    for r in rows:
        k = r[key]
        check(isinstance(k, str) and k.strip() and k not in out)
        out[k] = r
    return out


def snapshot(data, hypotheses, preflight, direction, book, cutoff):
    for doc in (data, hypotheses, preflight, direction):
        fields(doc, "schema base research_only trading_enabled rows")
        check(doc["schema"] == VERSION and doc["base"] == BASE)
    check(cutoff.utcoffset() is not None)
    check(not book.get("last") or timestamp(book["last"]) < cutoff)
    return digest([VERSION, BASE, cutoff.isoformat(), data, hypotheses, preflight, direction, book])


def fresh(known, cutoff, now, seconds):
    t = timestamp(known)
    check(t <= cutoff <= now <= t + timedelta(seconds=seconds))
    return t


def fields(row, names):
    check(set(row) == set(names.split()))


def qualify(g, src, h, review, cutoff, now, financial=()):
    """Return no blockers only for a coherent, attributable positive packet."""
    try:
        t, issuer, side = g["ticker"], g["issuer_key"], g["hypothesis"]
        short = side == "SHORT_RESEARCH"
        check(short or side == "LONG_RESEARCH")
        check(re.fullmatch("[A-Z0-9]{1,12}", t) and issuer.strip())
        fields(g, "ticker issuer_key hypothesis broker_direction_pass broker_identity_pass listing_pass "
               "paper_research_allowed execution_allowed trade_lot_size blocked instrument news"
               + (" short_model_pass loan" if short else ""))
        check(g["blocked"] == [] and g["execution_allowed"] is False)
        check(all(g[k] is True for k in ("broker_identity_pass", "broker_direction_pass",
                                         "listing_pass", "paper_research_allowed")))
        fields(h, "ticker issuer_key hypothesis news_status analyst_present")
        fields(review, "ticker issuer_key hypothesis verdict status provider known_at subject source")
        for r in (h, review):
            check((r["ticker"], r["issuer_key"], r["hypothesis"]) == (t, issuer, side))
        fields(src, "issuer_key preliminary_metrics analyst financial")
        check(src["issuer_key"] == issuer)
        m, a = src["preliminary_metrics"], src["analyst"]
        fields(m, "ticker isin period as_of published_at known_at source metrics reasons")
        check(m["ticker"] == t and m["reasons"] == [] and type(m["metrics"]) is dict and m["metrics"])
        f = src["financial"]
        proof = finance.validate(f, financial, t, issuer, m["isin"], cutoff)
        check(proof.sector == "industrial" and timestamp(proof.expires) > now)
        check(timestamp(proof.reviewed_at) <= timestamp(a["known_at"]))
        check(all(m[k] == f[k] for k in ("period","as_of","published_at","known_at")))
        check(m["source"] == f["content_sha256"])
        check(digest(m["metrics"]) == digest({k:f["facts"][k] for k in ("net_income","fcf")}))
        seen = fresh(m["known_at"], cutoff, now, 210*86400)
        start, end = timestamp(m["period"]), timestamp(m["as_of"])
        check(start < end <= timestamp(m["published_at"]) <= seen and now-end <= timedelta(days=210))
        fields(a, "provider known_at subject source verdict")
        check(h["analyst_present"] is True and a["verdict"] == "supported")
        check(a["provider"] == "groq" and review["provider"] == "gigachat")
        check(review["verdict"] == "conditional_only" and review["status"] == "completed")
        check(a["subject"] == digest([VERSION, m, h]))
        check(review["subject"] == digest([VERSION, src, h, g]))
        check(seen <= fresh(a["known_at"], cutoff, now, 86400)
              <= fresh(review["known_at"], cutoff, now, 600))
        n = g["news"]
        fields(n, "symbol start end known_at coverage pending source")
        check(n["symbol"] == t+"@MISX" and h["news_status"] == "reviewed_clear")
        check(n["coverage"] == "complete" and n["pending"] == [])
        check(timestamp(n["start"]) <= cutoff-timedelta(days=3))
        check(fresh(n["end"], cutoff, now, 300) <= timestamp(n["known_at"])
              <= timestamp(review["known_at"]))
        i = g["instrument"]
        fields(i, "symbol isin board currency lot level eligibility trading permission broker_at listing_at broker_source listing_source")
        check(i["symbol"] == n["symbol"] and i["isin"] == m["isin"]
              and re.fullmatch("RU[A-Z0-9]{9}[0-9]", i["isin"]))
        check(i["board"] == "TQBR" and i["currency"] == "RUB" and i["trading"] == "open")
        check(type(i["level"]) is int and i["level"] in (1,2,3))
        check(i["eligibility"] == "nonqual_permitted" and i["permission"] == side)
        check(type(i["lot"]) is int and i["lot"] > 0 and str(i["lot"]) == g["trade_lot_size"])
        for k in ("broker_at","listing_at"):
            check(fresh(i[k], cutoff, now, 600) <= timestamp(review["known_at"]))
        hashes = [m["source"], a["source"], review["source"], n["source"],
                  i["broker_source"], i["listing_source"]]
        if short:
            loan = g["loan"]
            fields(loan, "isin shares known_at expires apr basis risk_rate margin_per_share_rub dividends source")
            check(g["short_model_pass"] is True and loan["isin"] == i["isin"])
            check(type(loan["shares"]) is int and loan["shares"] >= i["lot"])
            check(fresh(loan["known_at"], cutoff, now, 120) <= timestamp(review["known_at"]))
            check(timestamp(loan["expires"]) >= now+timedelta(days=1))
            check(loan["apr"] == "0.13" and loan["basis"] == "ACT/365" and loan["dividends"] == "clear")
            for key in ("risk_rate", "margin_per_share_rub"):
                check(re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,9})?", loan[key]) and Decimal(loan[key]) > 0)
            check(Decimal(loan["risk_rate"]) <= 1)  # existing model reserves one extra notional
            hashes.append(loan["source"])
        check(len(set(hashes)) == len(hashes) and all(re.fullmatch("[a-f0-9]{64}", x) for x in hashes))
        return []
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        return ["positive_evidence_missing_or_invalid"]


def authorize(decision, previous, preflight, quotes, selection, now):
    """Recheck the reviewed universe and bind the frozen choice before later quotes."""
    try:
        r = decision.review
        docs = (r.data, r.hypotheses, preflight, r.direction)
        check(all(d["research_only"] is True and d["trading_enabled"] is False for d in docs))
        fields(quotes, "schema base research_only trading_enabled quotes")
        check(quotes["schema"] == VERSION and quotes["base"] == BASE)
        check(r.root == snapshot(*docs, previous, r.cutoff))
        check(r.cutoff <= decision.decided < now <= r.cutoff+timedelta(seconds=300))
        check(not previous.get("last") or timestamp(previous["last"]) < r.cutoff)
        check(decision.intent == digest([r.root, decision.decided.isoformat(), selection]))
        check(decision.observation == digest([decision.intent, quotes]))
        assets = index(r.data, "issuer_key")
        hypotheses, reviews = index(r.hypotheses, "ticker"), index(r.direction, "ticker")
        allowed = {}
        for t,g in index(preflight, "ticker").items():
            if qualify(g, assets.get(g["issuer_key"]), hypotheses.get(t), reviews.get(t), r.cutoff, now, r.financial):
                continue
            q = quotes["quotes"].get(t)
            if not q:
                continue
            fields(q, "timestamp bid ask bid_at ask_at received_at bid_shares ask_shares isin symbol board session")
            i = g["instrument"]
            check(q["session"] == "open" and all(q[k] == i[k] for k in ("isin","symbol","board")))
            sides = [timestamp(q[k]) for k in ("bid_at","ask_at")]
            check(decision.decided < min(sides) and max(sides) <= timestamp(q["received_at"]) <= now)
            check(timestamp(q["timestamp"]) == min(sides) and now-min(sides) <= timedelta(seconds=120))
            check(all(type(q[k]) is int and q[k] >= i["lot"] for k in ("bid_shares","ask_shares")))
            check(all(isinstance(q[k], str) and re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,9})?",q[k])
                      for k in ("bid","ask")))
            if "loan" in g:
                check(Decimal(g["loan"]["margin_per_share_rub"]) <= Decimal(q["ask"]))
            allowed[t] = assets[g["issuer_key"]]["financial"]["industry"]
        return allowed
    except (AttributeError, KeyError, ValueError, TypeError, ArithmeticError):
        return {}
