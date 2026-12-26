"""Predictive V2. Frozen observations, separate outcomes, no brokerage imports."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from hashlib import sha256
from urllib.parse import urlparse

from . import predictive_inputs as feed
from .forecast_registry import atomic_new, digest, parse_clock, parse_day, strict_json

# Public CI 51926067204, prior to first outcome. Pin beyond artifact retention.
PIN = "052e929a8e9990d0b3827e7bb2e1a11faa0fa93d78a595662cc3c71fd3751442"
ASOF = feed.CUTOFF
END = "2027-12-26T09:05:25Z"


def fixture():
    return dict(synthetic=True, quote_at=ASOF, quote_kopecks=10000,
                initial_bp=500, tilt_bp=50, fee_bp=4, half_spread_bp=6,
                model="synthetic_positive", borrow=None)


def portfolio(forecasts, example=None):
    """One cash-funded sleeve; weights are NAV bp. Never accept live pricing."""
    sim = example is not None
    reasons = []
    initial = delta = fee = spread = 0
    if not forecasts:
        reasons.append("missing_evidence")
    if not sim:
        reasons += ["no_calibrated_equity_model", "no_quote", "unknown_costs"]
    else:
        if set(example) != set(fixture()) or example["synthetic"] is not True:
            raise ValueError("simulation only")
        for k in ("quote_kopecks", "initial_bp", "tilt_bp", "fee_bp", "half_spread_bp"):
            if type(example[k]) is not int:
                raise ValueError("integer required")
        initial, delta = example["initial_bp"], example["tilt_bp"]
        if not 0 <= initial <= 1000 or example["quote_kopecks"] <= 0:
            raise ValueError("invalid baseline")
        age = parse_clock(ASOF)-parse_clock(example["quote_at"])
        if not timedelta() <= age <= timedelta(minutes=15):
            reasons.append("quote_time")
        if example["model"] != "synthetic_positive":
            reasons.append("model")
        if initial+delta < 0:
            reasons.append("long_only" if example["borrow"] is True else "unknown_borrow")
        if abs(delta) > 50 or initial+delta > 1000:
            reasons.append("risk")
        if not 0 <= example["fee_bp"] <= 20 or not 0 <= example["half_spread_bp"] <= 20:
            reasons.append("cost_limit")
        if not reasons:
            fee = abs(delta)*example["fee_bp"]
            spread = abs(delta)*example["half_spread_bp"]
    if reasons:
        delta = 0
    return dict(synthetic=sim, allocation_key=["TEST" if sim else "CASH", ASOF],
                horizon=END, control_bp=initial, shadow_bp=initial+delta,
                turnover_bp=abs(delta), fee_nav_bp=fee/10000, spread_nav_bp=spread/10000,
                blockers=reasons, test_inputs=example, expected_stock_return=None)


def freeze(sim=False):
    rows = feed.observations()
    forecasts, missing = feed.project(rows)
    record = dict(version=2, paper_only=True, source_base=feed.BASE,
                  observed_at=ASOF, synthetic_portfolio=sim, observations=rows,
                  context=feed.context(), forecasts=forecasts, missing=missing,
                  exclusions={"PHOR": "no matched physical series", "X5": "quarter only"},
                  portfolio=portfolio(forecasts, fixture() if sim else None))
    vintage = digest(record)
    if not sim and vintage != PIN:
        raise ValueError("public vintage drift")
    return dict(record, vintage=vintage)


def unique(records):
    seen = {}
    for row in records:
        if digest(row) != digest(freeze(row["synthetic_portfolio"])):
            raise ValueError("changed vintage")
        key = tuple(row["portfolio"]["allocation_key"])
        if key in seen and seen[key] != row:
            raise ValueError("allocation conflict")
        seen[key] = row
    return list(seen.values())


def score_forecast(record, actual, cutoff):
    """First comparable publication only. Independently reviewed extraction required."""
    forecast, = [f for f in record["forecasts"] if f["forecast_id"] == actual["forecast_id"]]
    target = forecast["target"]
    if actual["target"] != target or actual["revision"] != 0:
        raise ValueError("revision or incomparable disclosure")
    end = parse_day(target["period_end"])
    published = parse_clock(actual["published_at"])
    observed = parse_clock(actual["observed_at"])
    if not (parse_clock(ASOF).date() < parse_day(target["period_start"]) <= end
            < published.date() and published <= observed <= cutoff):
        raise ValueError("premature actual")
    source, = [r for r in record["observations"] if r["evidence_id"] == forecast["evidence"][0]]
    url = urlparse(actual["url"])
    if (url.scheme != "https" or url.hostname != urlparse(source["url"]).hostname
            or actual["url"] == source["url"] or not actual["locator"].strip()
            or not feed.registry.HEX.fullmatch(actual["source_sha256"])):
        raise ValueError("source binding")
    value = feed.number(actual["value"])
    if value < 0:
        raise ValueError("negative physical activity")
    base = feed.number(forecast["scenarios"]["base"])
    naive = feed.number(forecast["naive_flat"])
    lo, hi = map(feed.number, forecast["range"])
    return dict(actual=actual, absolute_error=str(abs(base-value)),
                flat_error=str(abs(naive-value)), inside_scenario_range=lo <= value <= hi)


def benchmark(book, marks, cutoff):
    horizon = parse_clock(book["horizon"])
    if (parse_clock(marks["at"]) != horizon or not horizon <= parse_clock(marks["observed"]) <= cutoff
            or marks["synthetic"] is not book["synthetic"]):
        raise ValueError("benchmark timing or mode")
    if parse_clock(marks["start_at"]) != parse_clock(ASOF):
        raise ValueError("benchmark start")
    if marks["series"] != "MCFTR":
        raise ValueError("gross total return index required")
    if not book["synthetic"]:
        # Passive comparator only. Historical closes never enter the model.
        for name, boundary in (("index_start", parse_clock(ASOF)), ("index_end", horizon)):
            doc = marks[name+"_source"]
            url = urlparse(doc["url"])
            close = parse_clock(doc["close_at"])
            if (url.scheme != "https" or url.hostname not in ("iss.moex.com", "www.moex.com")
                    or "MCFTR" not in doc["url"].upper()
                    or not feed.registry.HEX.fullmatch(doc["source_sha256"])
                    or not timedelta() <= boundary-close <= timedelta(days=4)
                    or not close <= parse_clock(doc["published_at"]) <= boundary):
                raise ValueError("unverified passive close")
        if book["control_bp"] or book["shadow_bp"]:
            raise ValueError("unpriced portfolio")
        start, finish = (feed.number(marks[k]) for k in ("index_start", "index_end"))
        if min(start, finish) <= 0:
            raise ValueError("invalid index level")
        market = 10000*(finish/start-1)
        return dict(control_bp="0", net_bp="0", passive_bp=str(market),
                    vs_control_bp="0", vs_passive_bp=str(-market), marks=marks)
    start, finish, total = (feed.number(marks[k]) for k in
                            ("index_start", "index_end", "asset_with_distributions_kopecks"))
    if min(start, finish, total) <= 0:
        raise ValueError("invalid mark")
    move = total/book["test_inputs"]["quote_kopecks"]-1
    control = book["control_bp"]*move
    net = book["shadow_bp"]*move-feed.number(str(book["fee_nav_bp"]))-feed.number(str(book["spread_nav_bp"]))
    market = 10000*(finish/start-1)
    return dict(control_bp=str(control), net_bp=str(net), passive_bp=str(market),
                vs_control_bp=str(net-control), vs_passive_bp=str(net-market), marks=marks)


def evaluate(record, bundle, cutoff):
    unique([record])
    if (bundle["vintage"] != record["vintage"] or bundle["synthetic"] is not record["synthetic_portfolio"]
            or cutoff <= parse_clock(ASOF)):
        raise ValueError("wrong vintage")
    scores = {}
    for actual in bundle["actuals"]:
        key = actual["forecast_id"]
        if key in scores:
            raise ValueError("duplicate actual")
        scores[key] = score_forecast(record, actual, cutoff)
    marks = bundle.get("marks")
    result = benchmark(record["portfolio"], marks, cutoff) if marks else None
    return dict(vintage=record["vintage"], synthetic=bundle["synthetic"],
                evaluated_at=cutoff.isoformat(), scores=scores, portfolio=result)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--synthetic", action="store_true")
    cli.add_argument("--actuals", type=Path)
    args = cli.parse_args()
    directory = args.directory / ("fixture" if args.synthetic else "paper")
    path = directory / "20261226.json"
    if args.actuals:
        record = strict_json(path.read_bytes())
        bundle = strict_json(args.actuals.read_bytes())
        if args.synthetic is not record["synthetic_portfolio"]:
            raise ValueError("wrong directory")
        now = parse_clock(END) if args.synthetic else datetime.now(timezone.utc)
        if not args.synthetic:
            sources = list(bundle["actuals"])
            if bundle.get("marks"):
                sources.extend(bundle["marks"][key+"_source"] for key in ("index_start", "index_end"))
            for row in sources:
                if not feed.registry.HEX.fullmatch(row["source_sha256"]):
                    raise ValueError("invalid hash")
                raw = (args.actuals.parent / row["source_sha256"]).read_bytes()
                if sha256(raw).hexdigest() != row["source_sha256"]:
                    raise ValueError("document mismatch")
        result = evaluate(record, bundle, now)
        if not result["scores"] and not result["portfolio"]:
            raise ValueError("empty result")
        if args.synthetic:
            atomic_new(directory / "evaluation.json", result)
        elif result["portfolio"] and not result["scores"]:
            atomic_new(directory / "benchmark.json", result)
        else:
            if result["portfolio"] or len(result["scores"]) != 1:
                raise ValueError("one reviewed publication per invocation")
            identifier = next(iter(result["scores"]))
            atomic_new(directory / (identifier+".json"), result)
        print("scores", len(result["scores"]), "benchmark", bool(result["portfolio"]))
    else:
        record = freeze(args.synthetic)
        if path.exists():
            unique([record, strict_json(path.read_bytes())])
            if strict_json(path.read_bytes()) != record:
                raise ValueError("conflicting snapshot")
        else:
            atomic_new(path, record)
        print(record["vintage"], len(record["observations"]), len(record["forecasts"]),
              record["portfolio"])


if __name__ == "__main__":
    main()
