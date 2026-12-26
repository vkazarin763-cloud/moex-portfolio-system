"""Append-only prospective forecast registry and post-horizon diagnostics.

This module stores research hypotheses, not recommendations or a learned trading
rule. It never writes portfolio state. Exact artifact bytes are hashed at intake;
source metadata is checked for provenance and chronology, not independently
validated as the truth of an issuer's disclosure.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, time, timezone
from decimal import Decimal as D, InvalidOperation, localcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

SCHEMA = 1
CASES = ("downside", "base", "upside")
HEX = re.compile(r"[a-f0-9]{64}")
TOKEN = re.compile(r"[A-Za-z0-9_.-]{1,120}")
ISSUER = re.compile(r"INN:\d{10,12}")
NUMBER = re.compile(r"-?\d{1,32}(?:\.\d{1,20})?")
MAX_INPUT = 16_000_000
UTC = timezone.utc
FORECAST_KEY = ("issuer", "ticker", "metric", "unit", "scope", "period_start", "period_end",
                "case", "forecast_as_of", "method_id", "method_version")
ACTUAL_KEY = ("issuer", "ticker", "metric", "unit", "scope", "period_start", "period_end")
SOURCE_KEYS = ("source_document_sha256", "source_url", "source_locator", "published_at", "observed_at")


def strict_json(raw):
    def pairs(xs):
        result = {}
        for k,v in xs:
            if k in result:
                raise ValueError("duplicate JSON object key")
            result[k]=v
        return result
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda x: (_ for _ in ()).throw(ValueError("nonfinite JSON value")))


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                             allow_nan=False).encode()).hexdigest()


def explicit_decimal(value):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not NUMBER.fullmatch(value):
        raise ValueError("use finite exact decimal strings, not floats")
    try:
        n = D(value)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal") from exc
    out = format(n, "f")
    return out.rstrip("0").rstrip(".") if n and "." in out else (out if n else "0")


def parse_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("explicit ISO calendar day required")
    return date.fromisoformat(value)


def parse_clock(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("timezone-aware ISO timestamp required")
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("naive timestamp")
    return t.astimezone(UTC)


def canon_clock(value):
    return parse_clock(value).isoformat()


def cutoff_clock(value):
    # A date-only research cutoff means end of that day; constrain availability
    # independently by the first real register timestamp, not the implied time.
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return datetime.combine(parse_day(value), time.max, UTC)
    return parse_clock(value)


def canon_cutoff(value):
    return value if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else canon_clock(value)


def checked_hash(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError("exact SHA-256 required")
    return value


def checked_text(value, key, *, maxlen=200):
    if not isinstance(value, str) or not value.strip() or value != value.strip() or len(value) > maxlen:
        raise ValueError("invalid " + key)
    if any(ord(x) < 32 or ord(x) == 127 for x in value):
        raise ValueError("invalid " + key)
    return value


def checked_token(value, key):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError("invalid " + key)
    return value


def common(record):
    r = dict()
    if not isinstance(record, dict) or not isinstance(record.get("issuer"), str) or not ISSUER.fullmatch(record["issuer"]):
        raise ValueError("issuer identity must be an INN")
    r["issuer"] = record["issuer"]
    for k in ("ticker", "metric"):
        r[k] = checked_token(record[k], k)
    r["unit"] = checked_text(record["unit"], "unit")
    r["scope"] = checked_text(record.get("scope", "unspecified"), "scope")
    start = parse_day(record["period_start"])
    end = parse_day(record["period_end"])
    if start > end:
        raise ValueError("forecast interval reversed")
    r.update(period_start=start.isoformat(), period_end=end.isoformat())
    return r


def forecast_payload(record):
    r = common(record)
    if record.get("case") not in CASES:
        raise ValueError("explicit scenario case required")
    r["case"] = record["case"]
    r["method_id"] = checked_token(record["method_id"], "method_id")
    r["method_version"] = checked_token(record["method_version"], "method_version")
    r["forecast_as_of"] = canon_cutoff(record["forecast_as_of"])
    r["source_observed_at"] = canon_cutoff(record["source_observed_at"])
    r["source_artifact_sha256"] = checked_hash(record["source_artifact_sha256"])
    r["predicted"] = explicit_decimal(record["predicted"])
    r["status"] = "explicit_hypothesis_not_forecast"
    # Preserve the remaining scenario parameters, source refs, and anchor
    # fingerprints, if supplied; changes to them are not an idempotent replay.
    metadata = record.get("input_metadata", {})
    extras = {k:v for k,v in record.items() if k not in r and k not in ("recorded_at","input_metadata")}
    if not isinstance(metadata, dict) or metadata and extras:
        raise ValueError("ambiguous forecast input metadata")
    metadata = metadata or extras
    if metadata:
        encoded = json.dumps(metadata,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()
        if len(encoded)>200_000:
            raise ValueError("forecast metadata exceeds bound")
        r["input_metadata"] = strict_json(encoded)
    if record.get("status") != r["status"]:
        raise ValueError("no promoted forecast or scenario allowed")
    if cutoff_clock(r["source_observed_at"]) > cutoff_clock(r["forecast_as_of"]):
        raise ValueError("source observed after cutoff")
    return r


def actual_payload(record):
    r = common(record)
    if r["scope"] == "unspecified":
        raise ValueError("actual observation needs exact reporting scope")
    if record.get("status") != "primary_actual_reviewed":
        raise ValueError("only source-reviewed primary observations")
    r["status"] = record["status"]
    r["actual"] = explicit_decimal(record["actual"])
    r["source_artifact_sha256"] = checked_hash(record["source_artifact_sha256"])
    r["source_json_pointer"] = checked_text(record["source_json_pointer"], "source JSON pointer", maxlen=500)
    if not r["source_json_pointer"].startswith("/"):
        raise ValueError("absolute JSON pointer required")
    r["source_document_sha256"] = checked_hash(record["source_document_sha256"])
    r["source_url"] = checked_text(record["source_url"], "source URL", maxlen=1500)
    if not re.fullmatch(r"https://[^\s]+", r["source_url"]):
        raise ValueError("HTTPS source URL required")
    r["source_locator"] = checked_text(record["source_locator"], "source locator")
    r["published_at"] = canon_cutoff(record["published_at"])
    r["observed_at"] = canon_cutoff(record["observed_at"])
    # Actual for complete reporting period must be published strictly after
    # that fiscal period closes, and observed not before its publication.
    if cutoff_clock(r["published_at"]).date() <= parse_day(r["period_end"]):
        raise ValueError("actual published before period completed")
    publication, observation = cutoff_clock(r["published_at"]), cutoff_clock(r["observed_at"])
    if observation < publication and not (len(r["published_at"]) == 10 and publication.date() == observation.date()):
        raise ValueError("actual observed before publication")
    return r


def key_digest(kind, payload):
    fields = FORECAST_KEY if kind == "forecast" else ACTUAL_KEY + ("source_document_sha256",)
    return digest([kind, {f: payload[f] for f in fields}])


def chronology(kind, payload, event_at):
    t = parse_clock(event_at)
    if kind == "forecast":
        as_of = cutoff_clock(payload["forecast_as_of"])
        # Date-only cutoff has no intraday time; the actual evidence still must
        # have been observed before the real register timestamp.
        same_day_date = len(payload["forecast_as_of"]) == 10 and as_of.date() == t.date()
        if as_of > t and not same_day_date:
            raise ValueError("forecast cutoff after registry timestamp")
        source_seen = cutoff_clock(payload["source_observed_at"])
        same_day_source = len(payload["source_observed_at"]) == 10 and source_seen.date() == t.date()
        if source_seen > t and not same_day_source:
            raise ValueError("source observed after registry timestamp")
        if t.date() >= parse_day(payload["period_start"]) or as_of.date() >= parse_day(payload["period_start"]):
            raise ValueError("prospective forecasts must be registered before target period starts")
    else:
        seen = cutoff_clock(payload["observed_at"])
        same_day_seen = len(payload["observed_at"]) == 10 and seen.date() == t.date()
        if seen > t and not same_day_seen:
            raise ValueError("actual observed after registry timestamp")


def genesis(illustrative):
    return digest({"schema_version":SCHEMA,"research_only":True,"trading_enabled":False,"illustrative":illustrative})


def empty_registry(illustrative=False):
    return dict(schema_version=SCHEMA, research_only=True, trading_enabled=False,
                illustrative=illustrative, events=[], head_sha256=genesis(illustrative))


def validate_registry(registry, expected_head=None):
    if (not isinstance(registry, dict) or registry.get("schema_version") != SCHEMA or
        registry.get("research_only") is not True or registry.get("trading_enabled") is not False or
        type(registry.get("illustrative")) is not bool or not isinstance(registry.get("events"), list) or
        set(registry) != {"schema_version","research_only","trading_enabled","illustrative","events","head_sha256"}):
        raise ValueError("invalid registry schema or research guard")
    seen = set()
    prev = genesis(registry['illustrative'])
    prior_clock = None
    for event in registry["events"]:
        if set(event) != {"kind", "id", "payload", "recorded_at", "intake_sha256", "previous_sha256", "event_sha256"}:
            raise ValueError("invalid registry event")
        kind = event["kind"]
        if kind not in ("forecast", "actual"):
            raise ValueError("unknown event")
        checked_hash(event["intake_sha256"])
        fn = forecast_payload if kind == "forecast" else actual_payload
        if fn(event["payload"]) != event["payload"]:
            raise ValueError("noncanonical payload")
        ident = key_digest(kind, event["payload"])
        if ident != event["id"] or ident in seen:
            raise ValueError("duplicate or invalid identity")
        clock = parse_clock(event["recorded_at"])
        if event["recorded_at"] != clock.isoformat() or (prior_clock is not None and clock < prior_clock):
            raise ValueError("registry timestamp regression")
        chronology(kind, event["payload"], event["recorded_at"])
        if event["previous_sha256"] != prev or event["event_sha256"] != digest(
            {k: v for k, v in event.items() if k != "event_sha256"}):
            raise ValueError("registry chain mismatch")
        seen.add(ident)
        prev = event["event_sha256"]
        prior_clock = clock
    if registry["head_sha256"] != prev or expected_head is not None and checked_hash(expected_head) != prev:
        raise ValueError("registry head mismatch")
    return registry


def parse_bundle(raw, kind):
    if not isinstance(raw, bytes) or len(raw) > MAX_INPUT:
        raise ValueError("bounded exact artifact bytes required")
    obj = strict_json(raw)
    if not isinstance(obj, dict) or obj.get("research_only") is not True or obj.get("trading_enabled") is not False:
        raise ValueError("artifact must be research-only and trading disabled")
    rows = obj.get("forecast_records" if kind == "forecast" else "actual_records")
    if not isinstance(rows, list) or len(rows) > 20000:
        raise ValueError("bounded explicit records required")
    # Reject duplicate keys in one intake even if equal; callers should supply
    # coherent batches. Duplicates across runs are explicitly idempotent.
    fn = forecast_payload if kind == "forecast" else actual_payload
    result = []
    seen = set()
    for item in rows:
        rec = fn(item)
        ident = key_digest(kind, rec)
        if ident in seen:
            raise ValueError("duplicate record in intake")
        seen.add(ident)
        result.append((ident, rec))
    return sorted(result), sha256(raw).hexdigest()


def load_source_artifacts(artifacts):
    result = {}
    for raw in artifacts or ():
        if not isinstance(raw, bytes) or len(raw)>MAX_INPUT:
            raise ValueError("source artifacts must be bounded exact bytes")
        obj = strict_json(raw)
        if not isinstance(obj, dict) or obj.get("research_only") is not True or obj.get("trading_enabled") is not False:
            raise ValueError("source artifact must be research-only and trading disabled")
        result[sha256(raw).hexdigest()] = obj
    return result


def json_pointer(obj, pointer):
    for raw in pointer.split("/")[1:]:
        if re.search(r"~(?![01])", raw):
            raise ValueError("malformed source JSON pointer")
        k = raw.replace("~1","/").replace("~0","~")
        if isinstance(obj, list):
            if not re.fullmatch(r"0|[1-9]\d*", k) or int(k)>=len(obj):
                raise ValueError("missing source row")
            obj = obj[int(k)]
        elif isinstance(obj,dict) and k in obj:
            obj = obj[k]
        else:
            raise ValueError("missing source row")
    return obj


def verify_source_binding(kind, rec, sources):
    source = sources.get(rec["source_artifact_sha256"])
    if source is None:
        raise ValueError("missing exact source artifact bytes")
    if kind == "actual":
        row = json_pointer(source, rec["source_json_pointer"])
        if not isinstance(row, dict):
            raise ValueError("actual source pointer must resolve to reviewed observation row")
        proof = dict(row, source_artifact_sha256=rec["source_artifact_sha256"],
                     source_json_pointer=rec["source_json_pointer"])
        if actual_payload(proof) != rec:
            raise ValueError("actual differs from exact reviewed source row")


def append_registry(previous, *, forecast=None, actual=None, recorded_at=None,
                    expected_prior_head=None, illustrative=False, source_artifacts=()):
    """Return a new registry; mutate neither prior nor the input artifact."""
    if type(illustrative) is not bool:
        raise ValueError("explicit illustrative flag")
    if recorded_at is not None and not illustrative:
        raise ValueError("explicit simulation clock requires illustrative mode")
    sources = load_source_artifacts(source_artifacts)
    if previous is not None and expected_prior_head is None:
        raise ValueError("trusted prior registry head required")
    prior = validate_registry(previous if previous is not None else empty_registry(illustrative), expected_prior_head)
    if prior["illustrative"] != illustrative:
        raise ValueError("illustrative and genuine registries must stay separate")
    timestamp = datetime.now(UTC).isoformat() if recorded_at is None else canon_clock(recorded_at)
    if prior["events"] and parse_clock(timestamp) < parse_clock(prior["events"][-1]["recorded_at"]):
        raise ValueError("cannot append before previous registry timestamp")
    events = list(prior["events"])
    by_id = {e["id"]: e for e in events}
    head = prior["head_sha256"]
    for kind, raw in (("forecast", forecast), ("actual", actual)):
        if raw is None:
            continue
        rows, intake = parse_bundle(raw, kind)
        for ident, rec in rows:
            if ident in by_id:
                if by_id[ident]["payload"] != rec:
                    raise ValueError("immutable record conflict; use new cutoff/version or source revision")
                # An exact semantic re-run is idempotent, regardless of intake
                # JSON serialization; first intake and timestamp stay intact.
                continue
            chronology(kind, rec, timestamp)
            verify_source_binding(kind, rec, sources)
            event = dict(kind=kind, id=ident, payload=rec, recorded_at=timestamp,
                         intake_sha256=intake, previous_sha256=head)
            event["event_sha256"] = digest(event)
            head = event["event_sha256"]
            events.append(event)
            by_id[ident] = event
    return validate_registry(dict(prior, events=events, head_sha256=head))


def match_key(payload):
    return tuple(payload[k] for k in ACTUAL_KEY)


def evaluate(registry, as_of=None):
    validate_registry(registry)
    cutoff = datetime.now(UTC) if as_of is None else parse_clock(as_of)
    forecasts, actuals = [], defaultdict(list)
    evaluation_head = genesis(registry["illustrative"])
    for event in registry["events"]:
        if parse_clock(event["recorded_at"]) > cutoff:
            continue
        evaluation_head = event["event_sha256"]
        if event["kind"] == "forecast":
            forecasts.append(event)
        else:
            actuals[match_key(event["payload"])].append(event)
    rows, buckets, ranges = [], defaultdict(list), defaultdict(dict)
    for f in forecasts:
        p = f["payload"]
        base = dict(forecast_id=f["id"], issuer=p["issuer"], ticker=p["ticker"],
                    method_id=p["method_id"], method_version=p["method_version"],
                    metric=p["metric"], unit=p["unit"], scope=p["scope"],
                    period_start=p["period_start"], period_end=p["period_end"],
                    case=p["case"], forecast_as_of=p["forecast_as_of"],
                    recorded_at=f["recorded_at"], predicted=p["predicted"],
                    status="pending", actual_id=None)
        if p["scope"] == "unspecified":
            base["status"] = "blocked_scope_unspecified"
        elif cutoff.date() <= parse_day(p["period_end"]):
            base["status"] = "pending_horizon"
        elif not actuals.get(match_key(p)):
            base["status"] = "pending_source_observation"
        else:
            # First actual intake is frozen, even if a later document restates
            # the number. Later source versions are visible but not a re-score.
            candidates = actuals[match_key(p)]
            a = candidates[0]
            q = a["payload"]
            with localcontext() as ctx:
                ctx.prec = 100
                predicted, observed = D(p["predicted"]), D(q["actual"])
                err = predicted - observed
                base.update(status="evaluated_hypothesis", actual=q["actual"], actual_id=a["id"],
                            actual_source_sha256=q["source_document_sha256"],
                            actual_recorded_at=a["recorded_at"],
                            later_actual_revisions=len(candidates)-1,
                            signed_error=format(err, "f"), absolute_error=format(abs(err), "f"),
                            absolute_percentage_error_pct=(format(abs(err)/abs(observed)*100, ".10f") if observed else None))
                bkey = (p["method_id"], p["method_version"], p["metric"], p["unit"], p["scope"], p["case"])
                buckets[bkey].append((err, observed))
                rkey = tuple(p[k] for k in FORECAST_KEY if k != "case")
                ranges[rkey][p["case"]] = (predicted, observed, a["id"])
        rows.append(base)
    summaries = []
    for key, vals in sorted(buckets.items()):
        with localcontext() as ctx:
            ctx.prec = 100
            n = D(len(vals))
            pct = [abs(e)/abs(a)*100 for e,a in vals if a]
            summary = dict(zip(("method_id","method_version","metric","unit","scope","case"),key),
                           evaluated_count=len(vals), signed_bias=format(sum(e for e,a in vals)/n, ".10f"),
                           mae=format(sum(abs(e) for e,a in vals)/n, ".10f"),
                           rmse=format((sum(e*e for e,a in vals)/n).sqrt(), ".10f"),
                           mape_pct=format(sum(pct)/D(len(pct)), ".10f") if pct else None,
                           mape_denominator_count=len(pct))
        summaries.append(summary)
    interval_rows = []
    for key, cases in sorted(ranges.items()):
        if set(cases) != set(CASES):
            continue
        lo, actual, aid = cases["downside"]
        mid, mid_actual, mid_aid = cases["base"]
        hi, hi_actual, hi_aid = cases["upside"]
        if len({aid,mid_aid,hi_aid}) != 1 or len({actual,mid_actual,hi_actual}) != 1:
            raise ValueError("scenario observation mismatch")
        # A downside cost or other inverse metric can legitimately be larger;
        # use numeric envelope, not directional profit assumptions.
        values = [lo,mid,hi]
        interval_rows.append(dict(zip((k for k in FORECAST_KEY if k!="case"),key),
                                  actual_id=aid, actual_within_scenario_envelope=min(values)<=actual<=max(values)))
    return dict(schema_version=SCHEMA, research_only=True, trading_enabled=False,
                illustrative=registry["illustrative"], as_of=cutoff.isoformat(), registry_head_sha256=registry["head_sha256"],
                evaluation_prefix_head_sha256=evaluation_head,
                forecast_count=len(rows), evaluated_hypothesis_count=sum(r["status"]=="evaluated_hypothesis" for r in rows),
                distinct_actual_count=len({r["actual_id"] for r in rows if r["actual_id"]}),
                pending_horizon_count=sum(r["status"]=="pending_horizon" for r in rows),
                pending_actual_count=sum(r["status"]=="pending_source_observation" for r in rows),
                blocked_scope_count=sum(r["status"]=="blocked_scope_unspecified" for r in rows),
                evaluated_case_groups=summaries, completed_scenario_envelopes=len(interval_rows),
                actual_within_scenario_envelopes=sum(r["actual_within_scenario_envelope"] for r in interval_rows),
                scenario_envelope_rows=interval_rows, rows=rows,
                limitations=["hypothesis errors are not validated predictive skill or realized trading returns",
                             "compare error metrics only within identical method, version, metric, unit, scope and case",
                             "revisions do not overwrite the first observed actual; reruns retain first immutable timestamp",
                             "exact intake and source artifact bytes checked; actual values bind to reviewed source JSON rows",
                             "date-only evidence provides date-level chronology; no new intraday timestamp inferred",
                             "primary documents not independently fetched here",
                             "forecast count is not a sample of independent bets; no learning or automated rule changes"])


def read_bytes(path):
    if path is None:
        return None
    with path.open("rb") as f:
        raw = f.read(MAX_INPUT+1)
    if len(raw) > MAX_INPUT:
        raise ValueError("input exceeds bound")
    return raw


def atomic_new(path, obj):
    if path.exists():
        raise ValueError("output exists; choose a fresh path")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile("w", dir=path.parent, prefix=".forecast-", encoding="utf-8", delete=False) as f:
            tmp = Path(f.name)
            json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        # Hard-link creates the destination atomically without overwriting an
        # existing immutable file, even if a concurrent run chose the same path.
        os.link(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path)
    parser.add_argument("--expected-prior-head")
    parser.add_argument("--forecast", type=Path)
    parser.add_argument("--actual", type=Path)
    parser.add_argument("--source-artifact", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--evaluation", type=Path, required=True)
    parser.add_argument("--illustrative", action="store_true")
    parser.add_argument("--illustrative-recorded-at")
    args = parser.parse_args()
    if args.illustrative_recorded_at and not args.illustrative:
        parser.error("simulated clock allowed only for explicitly illustrative registry")
    if args.output == args.evaluation or args.output.exists() or args.evaluation.exists():
        parser.error("fresh distinct output paths required")
    if args.prior is None and args.forecast is None and args.actual is None:
        parser.error("provide a prior registry or research records")
    prior = strict_json(read_bytes(args.prior)) if args.prior else None
    registry = append_registry(prior, forecast=read_bytes(args.forecast), actual=read_bytes(args.actual),
                               recorded_at=args.illustrative_recorded_at,
                               expected_prior_head=args.expected_prior_head, illustrative=args.illustrative,
                               source_artifacts=[read_bytes(p) for p in args.source_artifact])
    evaluated = evaluate(registry, as_of=args.illustrative_recorded_at)
    atomic_new(args.output, registry)
    atomic_new(args.evaluation, evaluated)
    print("FORECAST REGISTRY", {k: evaluated[k] for k in ("forecast_count","evaluated_hypothesis_count",
          "pending_horizon_count","pending_actual_count","blocked_scope_count","distinct_actual_count")})
    print("head_sha256", registry["head_sha256"])


if __name__ == "__main__":
    main()

