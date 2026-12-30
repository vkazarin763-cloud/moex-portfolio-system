"""12-month industrial equity policy. Research inputs never self-promote."""
from datetime import date, datetime
from decimal import Decimal
import re

from ..models import Assessment, Direction, Evidence
from ..portfolio_manager import construct_target
from ..fundamentals.cashflow_quality import assess, number
from .listing import active
from .market import checkpoint, eligible, fresh


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def metric(row, name):
    v = number(row.get(name))
    require(v is not None, "missing_or_invalid_" + name)
    return v


def evaluate(t, issuer, q, row, now):
    if t in {"EUTR", "SMLT"}:
        expected = active(checkpoint()["identity"]["instruments"], now).get(t)
        require(expected and q["isin"] == expected["isin"] and q["level"] == expected["listlevel"],
                "current_listing_required")
    if "rolling_packet" in row:
        from ..cashflows.rolling import attach
        row = attach(row, row["rolling_packet"], now)
    require(row.get("approved") is True and row.get("sector") and row["sector"] != "bank",
            "independent_industrial_review_required")
    require(row["issuer_key"] == issuer and row["isin"] == q["isin"], "identity")
    require(row["accounting_basis"] == "IFRS_GROUP_TTM" and row["reporting_currency"] == "RUB"
            and row["unit"] == "RUB" and row["primary"]["unit"] == "RUB", "basis")
    start, end = [date.fromisoformat(row[k]) for k in ("period_start", "period_end")]
    evidence = Evidence("issuer", datetime.fromisoformat(row["published"]),
                        datetime.fromisoformat(row["retrieved"]), row["url"], row["sha256"])
    require(evidence.is_point_in_time_valid(now) and evidence.published_at <= evidence.retrieved_at
            and end <= evidence.published_at.date() and 0 <= (now.date()-end).days <= 210
            and 364 <= (end-start).days <= 365 and evidence.reference.startswith("https://")
            and re.fullmatch("[a-f0-9]{64}", evidence.content_hash), "dated_primary")
    require(not assess(row, primary=row["primary"])["issues"], "unreconciled_cash_flow")
    require(row["nonqualified_allowed"] is True and row["lot"] == q["lot"]
            and row["tradable"] is True and fresh(row["broker_at"], now, 900), "broker_permissions")
    require(row["events_clear"] is True and fresh(row["events_at"], now, 86400), "corporate_review")
    rev, profit, fcf, debt, ebitda, shares, dividend, roe, prior, value = [
        metric(row, k) for k in ("revenue","profit","fcf","net_debt","ebitda","shares",
                                 "dividend_ps","roe","previous_fcf","value_12m")]
    require(min(rev, ebitda, shares, value) > 0 and dividend >= 0 and row["share_basis_verified"] is True
            and row["valuation_verified"] is True, "valuation_basis")
    price = (metric(q, "ask")+metric(q, "bid"))/2
    leverage, yield_fcf = debt/ebitda, fcf/(price*shares)
    upside = (value+dividend)/price-1
    details = dict(margin=str(profit/rev), roe=str(roe), net_debt_ebitda=str(leverage),
                   earnings_yield=str(profit/(price*shares)), fcf_yield=str(yield_fcf),
                   fcf_change=str(fcf-prior), total_upside_12m=str(upside))
    direction = None
    if (profit > 0 and roe > 0 and fcf > 0 and fcf >= prior and leverage <= 3
            and yield_fcf >= Decimal(".06") and upside >= Decimal(".20")):
        direction = Direction.LONG
    elif (fcf < prior and (fcf < 0 or leverage > 4) and upside < 0):
        rate = metric(row, "borrow_apr")
        require(row["shortable"] is True and fresh(row["borrow_at"], now, 900)
                and 0 <= rate <= 1 and type(row["borrow_qty"]) is int and row["borrow_qty"] > 0,
                "borrow_unverified")
        if -upside-rate >= Decimal(".20"):
            direction = Direction.SHORT
            upside += rate
    if not direction:
        return None, details
    thesis = "declining FCF and downside after borrow" if direction == Direction.SHORT else "cash yield and upside"
    return Assessment(t, direction, min(Decimal(100), abs(upside)*100), Decimal(60),
                      Decimal(70), thesis, (evidence,)), details


def plan(quotes, verified, news, now):
    decisions, candidates, neutral = {}, [], set()
    for group in checkpoint()["identity"]["issuer_groups"]:
        for t in group["tickers"]:
            try:
                require(t in verified, "missing_verified_report")
                require(t in quotes and eligible(quotes[t], now), "market")
                require(news.get("complete") is True and fresh(news.get("at"), now, 6*3600), "news_gap")
                require(not set(group["tickers"]).intersection(news["watch"]), "review_news")
                a, metrics = evaluate(t, group["issuer_key"], quotes[t], verified[t], now)
                decisions[t] = dict(metrics=metrics, reason=a.thesis if a else "no_edge")
                if a:
                    candidates.append(a)
                else:
                    neutral.add(t)
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                decisions[t] = dict(reason=str(exc) if isinstance(exc, ValueError) else "invalid_input")
    for instrument in checkpoint()["identity"]["instruments"]:
        decisions.setdefault(instrument["secid"], {"reason":"issuer_unresolved"})
    unique = {}
    for a in sorted(candidates, key=lambda a: (-a.score, a.instrument)):
        unique.setdefault(verified[a.instrument]["issuer_key"], a)
    target = construct_target(list(unique.values()), now, max_positions=50)
    return target.positions, neutral, decisions


def research_check(ticker,issuer,quotes,rows,news,now):
    """Apply the paper gates without calling allocation, book or execution."""
    from ..fundamentals.common_valuation_horizon import hypothetical_total_return
    blocked=[]
    q=quotes.get(ticker)
    r=rows.get(ticker)
    try:
        if not q or not eligible(q,now):
            blocked.append("market")
        if not r or r.get("approved") is not True:
            blocked.append("independent_review")
        if news.get("complete") is not True or not fresh(news.get("at"),now,21600):
            blocked.append("news_gap")
        elif ticker in news["watch"]:
            blocked.append("news_review")
        if blocked:
            return dict(blocked=blocked,expected_return=None)
        evaluate(ticker,issuer,q,r,now)
        price=(metric(q,"bid")+metric(q,"ask"))/2
        value=hypothetical_total_return(price,metric(r,"value_12m"),metric(r,"dividend_ps"))
        return dict(blocked=[],expected_return=str(value))
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError) as exc:
        return dict(blocked=blocked+[str(exc) if isinstance(exc,ValueError) else "invalid_input"],expected_return=None)
