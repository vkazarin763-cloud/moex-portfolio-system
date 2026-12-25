"""Offline current paper thesis evidence audit: no order or position write path."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime
from decimal import Decimal as D, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo


def guard(obj):
    if obj.get("research_only") is not True or obj.get("trading_enabled") is not False:
        raise ValueError("not a read-only research artifact")


def digest(raw):
    return sha256(raw).hexdigest()


def number(x):
    if isinstance(x, bool):
        raise ValueError("invalid number")
    v = D(str(x))
    if not v.is_finite():
        raise ValueError("nonfinite number")
    return v


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt


def original_fills(book, observed):
    """Match active lifecycle opening fill; do not infer missing history."""
    pos, latest, seen = {}, {}, set()
    for f in book["fills"]:
        if f.get("indicative") is not True or f.get("execution_allowed") is not False:
            raise ValueError("nonpaper fill")
        key = f["id"]
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError("fill identity")
        seen.add(key)
        t, q = f["ticker"], f["qty"]
        at = timestamp(f["at"])
        if type(q) is not int or q == 0 or at > observed:
            raise ValueError("fill quantity or time")
        old, prior = pos.get(t, 0), latest.get(t)
        if prior is not None and at < prior:
            raise ValueError("out of order fills")
        latest[t] = at
        if not old:
            pos[t] = q
            # One-lot pilot, one opening fill per lifecycle.
            continue
        if old * q > 0 or old * (old + q) < 0:
            raise ValueError("unexpected paper add or reversal")
        pos[t] = old + q
    if {t: q for t, q in pos.items() if q} != {
        t: r["qty"] for t, r in book["positions"].items()
    }:
        raise ValueError("fill/position quantity mismatch")
    active = {}
    counts = {}
    for f in book["fills"]:
        t, q = f["ticker"], f["qty"]
        if not counts.get(t, 0):
            active[t] = f
        counts[t] = counts.get(t, 0) + q
        if counts[t] == 0:
            del active[t]
    return active


def claims(reason):
    # Lexical topics are just review cues, never semantic or model approvals.
    text = reason.casefold()
    # Match the common mixed Latin/Cyrillic spelling of P/E.
    text = re.sub(r"(?<!\w)[pр]\s*/\s*[eе](?!\w)", "p/e", text)
    out = {}
    for name, pattern in {
        "valuation": r"\bp\s*/?\s*e\b|\bpe\b|\bнедооцен",
        "roe": r"\broe\b|рентабельност\w*(?:\s+собственн\w*\s+капитал\w*)?",
        "debt": r"net\s*debt|\bдолг\w*|долгов\w*",
        "profit": r"прибыл\w*|\bnet income\b",
        "revenue": r"выручк\w*",
        "cash": r"\bfcf\b|денежн\w*\s+поток\w*",
    }.items():
        if re.search(pattern, text):
            out[name] = True
    neg = bool(re.search(r"отрицательн\w*\s+(?:свободн\w*\s+)?денежн\w*\s+поток|отрицательн\w*\s+fcf|fcf\s*\(?\s*[-−]\d", text))
    pos = bool(re.search(r"положительн\w*\s+(?:свободн\w*\s+)?денежн\w*\s+поток|положительн\w*\s+fcf|\bfcf\s+\d", text))
    if "cash" in out:
        out["cash_sign"] = "ambiguous" if neg == pos else ("positive" if pos else "negative")
        out["cash_metric"] = "fcf_claim" if re.search(r"\bfcf\b|свободн\w*\s+денежн\w*\s+поток", text) else "unspecified_cash_flow"
    return out


def vals(fields, key):
    """Current and comparable values retain printed unit, period and sign."""
    if key not in fields:
        return None
    r = fields[key]
    if isinstance(r, list):
        if len(r) != 2:
            raise ValueError("metric pair")
        return [str(number(x)) for x in r]
    return [str(number(r)), None]


def add_pair(a, b):
    if a is None or b is None:
        return None
    return [str(number(x)+number(y)) if x is not None and y is not None else None
            for x, y in zip(a, b)]


PROXY_KEYS = {
    "primary": ("after_purchases", "cfo_less_investing_purchases"),
    "cash": ("cfo_less_purchases",),
    "large": ("cfo_less_purchases",),
    "priority": ("cfo_less_reported_purchases",),
    "remaining": ("cfo_less_reported_purchases",),
    "annual": ("cfo_less_purchases",),
    "fresh": ("cfo_less_purchases",),
}


def observations(row):
    """Selected historical quantities, not normalized FCF, debt or ROE."""
    result = []
    for e in row.get("evidence", []):
        if e["kind"] not in {"primary_historical", "financial_historical",
                             "grid_historical", "grid_balance",
                             "qualified_historical", "limited_scope_historical"}:
            continue
        if e["period"] != row["effective_period"]:
            raise ValueError("noncurrent evidence period")
        mod = e["module"]
        for window, fields in [("latest_period", e["fields"]),
                               ("historical_ttm", e.get("historical_ttm"))]:
            if not fields or window == "latest_period" and e.get("historical_ttm") == fields:
                continue # grid historical fields are already TTM
            metrics = {k: vals(fields, k) for k in (
                "revenue", "operating_profit", "profit", "owner_profit", "group_profit",
                "parent_profit", "cfo", "owner_equity", "assets", "net_interest",
                "regulatory_total_capital", "borrowings_less_cash",
                "cbr_bank_n1_0_pct", "cbr_group_n20_0_pct",
                "cash_after_reported_purchases_and_interest",
                "cfo_less_purchases_and_acquisitions",
                "cfo_less_purchases_and_financing_lease_payments",
                "cfo_less_purchases_and_separate_payments", "creation_intangibles",
                "potentially_callable_debt", "short_debt_if_reclassified", "cfo_less_purchases_ex_customer_advance_changes", "cfo_less_purchases_and_lease_principal",
                "cfo_less_purchases_and_financing_payments", "cfo_less_purchases_and_construction_principal", "cfo_less_purchases_exploration_and_lease", "construction_principal", "exploration",
                "dividend_payable_reported") if k in fields}
            proxy = next(((k, vals(fields, k)) for k in PROXY_KEYS.get(mod, ()) if k in fields), None)
            if mod == "grid_cash":
                metrics["cfo"] = vals(fields, "cfo_anchor")
                p = add_pair(metrics["cfo"], vals(fields, "capex_anchor"))
                proxy = ("cfo_anchor_plus_signed_capex_anchor", p) if p else None
            if mod == "fresh" and proxy is None and "purchases" in fields and "cfo" in fields:
                p = add_pair(vals(fields, "cfo"), vals(fields, "purchases"))
                proxy = ("cfo_plus_signed_reported_purchases", p) if p else None
            if proxy:
                metrics["cash_after_reported_purchases_proxy"] = proxy[1]
            if not metrics:
                continue
            result.append(dict(window=window, period_end=e["period"], unit=e["unit"],
                               module=mod, metrics=metrics, proxy_construction=proxy[0] if proxy else None,
                               artifact_sha256=e["artifact_sha256"], source_refs=e["source_refs"]))
    return result


def compare_cash(tags, observations_, financial):
    if "cash" not in tags:
        return None
    if financial:
        return dict(status="sector_metric_mismatch" if tags["cash_metric"] == "fcf_claim" else "sector_cash_definition_needs_review", note="Industrial FCF is not a suitable stand-alone bank/holding valuation metric; unspecified flow needs sector-appropriate definition.")
    sign = tags["cash_sign"]
    if sign == "ambiguous":
        return dict(status="original_sign_not_explicit")
    results = []
    for o in observations_:
        metrics = o["metrics"]
        keys = ["cash_after_reported_purchases_proxy"] if tags["cash_metric"] == "fcf_claim" else ["cfo", "cash_after_reported_purchases_proxy"]
        for k in keys:
            arr = metrics.get(k)
            if not arr or arr[0] is None:
                continue
            value = number(arr[0])
            actual = "positive" if value > 0 else "negative" if value < 0 else "zero"
            results.append(dict(metric=k, window=o["window"], module=o["module"], period=o["period_end"],
                                actual_sign=actual, comparison="same_sign_context" if actual == sign else "different_sign_counterpoint",
                                value=arr[0], unit=o["unit"]))
    if not results:
        return dict(status="no_comparable_cash_metric")
    return dict(status="counterpoint_needs_review" if any(r["comparison"] != "same_sign_context" for r in results)
                else "historical_context_same_sign_only", comparisons=results,
                note="Period/definition not reconciled to entry claim. Reported purchases proxy is not normalized FCF; different sign is a review cue, not a disproval.")


def exact_growth_check(ticker, reason, obs):
    # A narrowly matched, explicitly dated entry fact may be checked against
    # like-for-like current/prior primary statement fields, with source rounding.
    match = re.search(r"Рост выручки \((\d+\.\d+) vs (\d+\.\d+) млрд\) и операционного денежного потока \((\d+\.\d+) vs (\d+\.\d+) млрд\) за 1П2026", reason)
    if ticker != "FIXR" or match is None:
        return None
    item = next((o for o in obs if o["window"] == "latest_period" and
                 o["period_end"] == "2026-06-30" and o["module"] == "priority" and
                 o["unit"].startswith("RUB million") and
                 all(k in o["metrics"] for k in ("revenue", "cfo"))), None)
    if item is None:
        return dict(status="dated_fields_missing")
    actual = item["metrics"]["revenue"] + item["metrics"]["cfo"]
    expected = [D(x) for x in match.groups()]
    matched = all((number(x)/1000).quantize(D(1).scaleb(y.as_tuple().exponent), rounding=ROUND_HALF_UP) == y
                  for x, y in zip(actual, expected))
    return dict(status="dated_numeric_subclaim_matches" if matched else "dated_numeric_subclaim_differs",
                claim_values_billion=[str(x) for x in expected], actual_values_million=actual,
                period="2026-06-30", module=item["module"], source_refs=item["source_refs"],
                note="Only the two dated revenue/CFO subclaims; peer valuation and full thesis remain unverified.")


def build(paper, coverage, ledger, basis, news, cutoff):
    for obj in (paper, coverage, ledger, basis):
        guard(obj)
    observed = timestamp(paper["observed_at"])
    if observed.astimezone(ZoneInfo("Europe/Moscow")).date() > cutoff:
        raise ValueError("future paper observation")
    for obj in (coverage, ledger, basis):
        if obj["paper_observed_at"] != paper["observed_at"] or obj["as_of"] != cutoff.isoformat():
            raise ValueError("inconsistent observation/cutoff")
    if len({x["issuer"] for x in ledger["rows"]}) != len(ledger["rows"]):
        raise ValueError("duplicate issuer")
    by_ticker = {}
    for r in ledger["rows"]:
        if any(r.get(k) is not False for k in ("approved", "eligible", "valuation_packet_ready")):
            raise ValueError("research approval mismatch")
        if type(r["position_count"]) is not int or r["position_count"] != len(r["tickers"]):
            raise ValueError("position count mismatch")
        for t in r["tickers"]:
            if t in by_ticker:
                raise ValueError("duplicate ticker")
            by_ticker[t] = r
    by_basis = {r["issuer"]: r for r in basis["rows"]}
    if len(by_basis) != len(basis["rows"]) or set(by_basis) != {r["issuer"] for r in ledger["rows"]}:
        raise ValueError("basis coverage mismatch")
    for r in ledger["rows"]:
        b = by_basis[r["issuer"]]
        if r["tickers"] != b["tickers"] or r["effective_period"] != b["period"]:
            raise ValueError("basis row identity or period mismatch")
        expected_scope = dict(status=b["status"], assessment=b.get("assessment"), source_ref=b.get("ref"), blocker=b.get("blocker"))
        if r["current_reporting_scope"] != expected_scope:
            raise ValueError("scope overlay mismatch")
    book = paper["book"]
    if set(by_ticker) != set(book["positions"]):
        raise ValueError("ledger position population mismatch")
    fills = original_fills(book, observed)
    if news is not None:
        guard(news)
        by_news = {r["ticker"]: r for r in news["rows"]}
        if len(by_news) != len(news["rows"]):
            raise ValueError("duplicate news identity")
    else:
        by_news = {}
    quantity_marks = {}
    rows = []
    for t, p in sorted(book["positions"].items()):
        r = by_ticker[t]
        f = fills[t]
        if p.get("execution_allowed") is not False or r["issuer"] != p["issuer"]:
            raise ValueError("paper position identity/permission mismatch")
        q = p["qty"]
        if type(q) is not int or q == 0 or number(p["mark"]) <= 0:
            raise ValueError("invalid position")
        gross = abs(q)*number(p["mark"])
        quantity_marks[r["issuer"]] = quantity_marks.get(r["issuer"], D(0))+gross
        reason, risk = f.get("reason", ""), f.get("risk", "")
        if reason != p.get("reason") or risk != p.get("risk"):
            raise ValueError("entry text mismatch")
        if not isinstance(reason, str) or not isinstance(risk, str):
            raise ValueError("entry text type")
        tags = claims(reason)
        flags = []
        if not reason.strip() or not risk.strip():
            flags.append("original_thesis_or_risk_missing")
        if re.search(r"неизвест|неопределенн\w*.*период|период.*неопределенн", risk.casefold()+" "+reason.casefold()):
            flags.append("original_period_or_data_uncertain")
        period = r["effective_period"]
        if period and not 0 <= (cutoff-date.fromisoformat(period)).days <= 210 and r["effective_period_current"]:
            raise ValueError("claimed current report is stale or future")
        if not r["effective_period_current"]:
            flags.append("stale_or_missing_current_report_period")
        if not r["primary_numeric"]:
            flags.append("current_numeric_evidence_missing")
        if r.get("scope_next_action"):
            flags.append(r["scope_next_action"])
        if r.get("route_candidate") is None:
            flags.append("sector_route_unverified")
        if tags.get("valuation"):
            flags.append("valuation_claim_not_independently_verified")
        if tags.get("roe"):
            flags.append("normalized_roe_not_independently_verified")
        if tags.get("debt"):
            flags.append("entry_debt_metric_definition_not_reconciled")
        if tags.get("profit"):
            flags.append("profit_claim_definition_or_period_not_reconciled")
        if tags.get("revenue"):
            flags.append("revenue_claim_definition_or_period_not_reconciled")
        if t == "YDEX" and "Q3 2026" in reason and r["effective_period"] < "2026-09-30":
            flags.append("named_2026_q3_source_not_present_in_current_ledger")
        obs = observations(r)
        financial = r.get("route_candidate") in {"bank_or_bank_group", "financial_or_holding"}
        comparison = compare_cash(tags, obs, financial)
        if comparison and comparison["status"] in {"sector_metric_mismatch", "sector_cash_definition_needs_review", "counterpoint_needs_review", "no_comparable_cash_metric", "original_sign_not_explicit"}:
            flags.append(comparison["status"])
        exact = exact_growth_check(t, reason, obs)
        if exact and exact["status"] != "dated_numeric_subclaim_matches":
            flags.append(exact["status"])
        checked = by_news.get(t)
        news_count = None
        if checked is not None:
            events = checked["events"]
            # News matches are leads, not confirmed material events; no interpretation.
            news_count = sum(not x.get("deleted") and timestamp(x["published_at"]) <= observed for x in events)
        if checked is None or checked.get("status") != "bounded_history_complete":
            flags.append("current_news_window_not_established")
        if not flags:
            flags.append("original_thesis_requires_independent_review")
        rows.append(dict(ticker=t, issuer=r["issuer"], direction="LONG" if q > 0 else "SHORT",
                         gross_mark_rub=str(gross), mark_is_fresh=p.get("mark_fresh") is True,
                         original_entry_at=f["at"], original_fill_id=f["id"],
                         original_reason=reason, original_risk=risk, topics=tags,
                         current_period=r["effective_period"], evidence_tier=r["evidence_tier"],
                         current_reporting_scope=r.get("current_reporting_scope"),
                         primary_numeric=r["primary_numeric"], historical_observations=obs,
                         historical_cash_claim_review=comparison, dated_subclaim_check=exact,
                         news_window=dict(status=checked.get("status") if checked else "not_supplied",
                                          matched_event_count_before_snapshot=news_count,
                                          materiality_verified=False),
                         latest_selection_reviewed=t in paper.get("paper_selection",{}).get("reviewed_tickers",[]),
                         quality_flags=sorted(set(flags)), thesis_status="requires_independent_review",
                         evaluation_checklist=r["forward_drivers_required"],
                         approved=False, eligible=False, execution_allowed=False, valuation_packet_ready=False))
    for r in ledger["rows"]:
        if quantity_marks[r["issuer"]] != number(r["gross_mark_rub"]):
            raise ValueError("gross mark identity mismatch")
    total = sum(quantity_marks.values(), D(0))
    if total != number(ledger["summary"]["gross_mark_rub"]) or len(rows) != ledger["summary"]["positions"]:
        raise ValueError("portfolio total mismatch")
    counts = Counter(flag for row in rows for flag in row["quality_flags"])
    # Review queue is a work list, not a directional ranking or portfolio policy.
    queue = sorted((dict(ticker=r["ticker"], gross_mark_rub=r["gross_mark_rub"], flags=r["quality_flags"]) for r in rows),
                   key=lambda r: ("verify_auditor_qualification_and_perimeter" not in r["flags"],
                                  "counterpoint_needs_review" not in r["flags"],
                                  "sector_metric_mismatch" not in r["flags"], -number(r["gross_mark_rub"]), r["ticker"]))
    summary = dict(positions=len(rows), original_fill_matched=len(rows),
                   original_thesis_independently_verified=0,
                   numerical_primary=sum(r["primary_numeric"] for r in rows),
                   dated_subclaims_matched=sum((r.get("dated_subclaim_check") or {}).get("status")=="dated_numeric_subclaim_matches" for r in rows),
                   gross_mark_rub=str(total), flags=dict(sorted(counts.items())))
    return dict(research_only=True, trading_enabled=False, as_of=cutoff.isoformat(),
                paper_observed_at=paper["observed_at"], summary=summary, rows=rows, research_review_queue=queue,
                limitations=["Original entry claims were not necessarily dated or independently sourced.",
                             "Current source period may predate entry; this is recovered evidence, not necessarily a new economic development.",
                             "No normalized valuation or automated thesis verdict; unrelated facts and price changes do not refute an entry thesis.",
                             "News coverage is bounded; matches are leads, not interpreted news.",
                             "No position changes, no trade recommendations, no order transport."])


def load(path):
    raw = path.read_bytes()
    return digest(raw), json.loads(raw)


def run(paper_path, coverage_path, ledger_path, basis_path, news_path, date_):
    ph, paper = load(paper_path)
    ch, coverage = load(coverage_path)
    lh, ledger = load(ledger_path)
    bh, basis = load(basis_path)
    nh, news = load(news_path) if news_path else (None, None)
    if coverage["paper_sha256"] != ph or ledger["coverage_sha256"] != ch or ledger["reporting_basis_artifact_sha256"] != bh:
        raise ValueError("artifact hash mismatch")
    if len({coverage["state_sha256"], ledger["state_sha256"], basis["state_sha256"]}) != 1 or basis["coverage_sha256"] != ch or ledger["scope_audit_source_sha256"] != basis["ledger_sha256"]:
        raise ValueError("reviewed ledger state/provenance mismatch")
    result = build(paper, coverage, ledger, basis, news, date_)
    result["input_sha256"] = dict(paper=ph, coverage=ch, reviewed_ledger=lh, reporting_basis=bh, news=nh)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("paper", "coverage", "ledger", "basis", "output"):
        parser.add_argument("--"+k, type=Path, required=True)
    parser.add_argument("--news", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    a = parser.parse_args()
    result = run(a.paper, a.coverage, a.ledger, a.basis, a.news, a.as_of)
    if a.output.resolve() in {p.resolve() for p in (a.paper,a.coverage,a.ledger,a.basis,a.news) if p}:
        raise ValueError("cannot overwrite input")
    a.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    print("HELD THESIS AUDIT", json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
