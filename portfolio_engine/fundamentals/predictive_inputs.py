"""Reviewed public observations. No network access or execution integrations."""
from decimal import Decimal as D

from . import anticipatory_macro_context as macro
from . import business_driver_scenarios as drivers
from . import forecast_registry as registry
from ..paper.anticipatory import calendar

CUTOFF = "2026-12-26T09:05:25Z"
BASE = "bae98740a569367cd6c7c3bfad693e4f9ea37f66"
NVTK = "https://www.novatek.ru/ru/investors/events/?id_4=7923"
X5 = "https://www.x5.ru/ru/news/x5-obyavlyaet-o-roste-vyruchki-na-130-v-3-kv-2026-g"
DIMENSIONS = ("ticker", "metric", "scope", "unit", "currency", "period_start", "period_end")


def number(value):
    return D(registry.explicit_decimal(value))


def dimensions(row):
    return {k: row[k] for k in DIMENSIONS}


def observations():
    reviewed = drivers.build(drivers.REVIEW_DAY)
    for row in reviewed["rows"]:
        drivers.check(row, row["ticker"])
    g, y, p = drivers.gche, drivers.ydex, drivers.phor
    rows = []

    def add(ticker, metric, scope, unit, value, source, locator, currency=None,
            start="2026-01-01", end="2026-09-30", preliminary=False):
        row = dict(ticker=ticker, metric=metric, scope=scope, unit=unit, currency=currency,
                   period_start=start, period_end=end, value=str(value), locator=locator,
                   published=source["published"], url=source["url"], observed=CUTOFF,
                   preliminary=preliminary, revision=0)
        if "raw_sha256" in source:
            row["source_sha256"] = source["raw_sha256"]
        rows.append(dict(row, evidence_id=registry.digest(row)))

    for key, metric, unit in [
        ("reported_group_sales_thousand_tonnes", "sales_volume", "kt"),
        ("issuer_price_factor_pct", "price_factor_yoy", "pct"),
    ]:
        add("GCHE", metric, "group", unit, g.OPERATIONS["9m26_"+key],
            g.SOURCES["9m26"], "9m26_"+key)
    source = y.build(drivers.REVIEW_DAY)["source"][0]
    for segment in ("ride", "ecommerce"):
        add("YDEX", "gtv", "city_"+segment, "billion", y.CITY[segment][0],
            source, "CITY."+segment+".GTV", "RUB")
    add("PHOR", "product_revenue", "group_IAS34", "million", p.ROWS["product_revenue"][1],
        p.SOURCES[1], "9M26 product revenue; qualified interim review", "RUB")
    production = dict(url=NVTK, published="2026-10-14")
    for metric, unit, value in [("hydrocarbons", "million_boe", "514.4"),
                                ("hydrocarbons_yoy", "pct", "3.3"),
                                ("gas", "bcm", "64.80")]:
        add("NVTK", metric, "issuer_production", unit, value, production,
            "9M production paragraph", preliminary=True)
    add("X5", "revenue_yoy", "consolidated", "pct", "13.0",
        dict(url=X5, published="2026-10-16"), "Q3 headline",
        start="2026-07-01", preliminary=True)
    add("CBR", "policy_rate", "decision", "pct_pa", "14.00",
        dict(url=macro.KEY, published="2026-12-18"), "key rate press release",
        start="2026-12-18", end="2026-12-18")
    return rows


def context():
    events = [e for e in calendar() if e["source"] == macro.KEY]
    survey = {k: str(current) for k, _, _, current, _, _ in macro.FIELDS
              if k in ("usd_rub_annual_mean", "policy_rate_annual_mean_pct")}
    return dict(calendar=events, annual_2027_economist_medians=survey,
                published="2026-12-09", observed=CUTOFF, url=macro.SURVEY,
                source_sha256=macro.SURVEY_HASH, issuer_consensus=None,
                spot_fx=None, meeting_consensus=None)


def index(rows):
    approved = {r["evidence_id"] for r in observations()}
    found = {}
    for row in rows:
        raw = dict(row)
        identifier = raw.pop("evidence_id")
        observed = registry.parse_clock(row["observed"])
        if (observed > registry.parse_clock(CUTOFF) or
                not registry.parse_day(row["period_end"]) <= registry.parse_day(row["published"])
                <= observed.date()):
            raise ValueError("unavailable at cutoff")
        if registry.digest(raw) != identifier or identifier not in approved:
            raise ValueError("unreviewed revision")
        key = (row["ticker"], row["metric"], row["scope"])
        if key in found:
            raise ValueError("duplicate series")
        found[key] = row
    return found


def project(rows):
    data = index(rows)
    forecasts = []
    missing = []

    def model(key, growth, method, extra=()):
        if key not in data or any(k not in data for k in extra):
            missing.append(key[0])
            return
        row = data[key]
        if (row["period_start"], row["period_end"]) != ("2026-01-01", "2026-09-30"):
            raise ValueError("unmatched anchor")
        target = dict(dimensions(row), period_start="2027-01-01", period_end="2027-09-30")
        anchor = number(row["value"])
        cases = {case: str(anchor*(1+rate)) for case, rate in growth.items()}
        f = dict(target=target, evidence=[data[k]["evidence_id"] for k in (key, *extra)],
                 method=method, growth_fraction={k: str(v) for k, v in growth.items()},
                 scenarios=cases, range=[cases["downside"], cases["upside"]],
                 naive_flat=str(anchor), as_of=CUTOFF, market_expectation=None)
        forecasts.append(dict(f, forecast_id=registry.digest(f)))

    g, y = drivers.gche, drivers.ydex
    model(("GCHE", "sales_volume", "group"),
          {k: D(v[0])/100 for k, v in g.SCENARIOS.items()}, "V1 volume shock applied to matched 9M")
    for segment in ("ride", "ecommerce"):
        model(("YDEX", "gtv", "city_"+segment),
              {k: D(v["city"][segment][0]) for k, v in y.CASES.items()}, "V1 segment GTV shock")
    yoy = ("NVTK", "hydrocarbons_yoy", "issuer_production")
    rate = number(data[yoy]["value"])/100 if yoy in data else D(0)
    model(("NVTK", "hydrocarbons", "issuer_production"),
          dict(downside=-rate, base=rate, upside=2*rate),
          "YoY persistence; reverse or double observed growth in stress cases", (yoy,))
    return forecasts, missing
