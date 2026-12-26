"""Point-in-time issuer expectations. No price or portfolio outputs."""
import argparse
import hashlib
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import urlsplit

from . import public_ingest as nv
from . import sber_disclosure as sb
from .forecast_registry import atomic_new, digest, explicit_decimal, parse_clock, parse_day, strict_json

ROOT = Path(__file__).resolve().parents[2]/"research/expectations"
DOM_PIN = "9ebf6c0071ab63140be99582477c5fc6c05f55d9b08a6de1d07dcc1c0f569995"
DOM_COMMIT = "dc3a215d6d17349fda23b2314faddf2be7733e52"
OBSERVED = "2026-12-26T09:26:51Z"
YDEX = [
    "https://ir.yandex.ru/press-releases?id=29-07-2026&year=2026",
    "https://ir.yandex.ru/financial-releases?report=q3&year=2026",
    "https://ir.yandex.ru/press-releases?id=10-12-2026-01&year=2026"
]
X5 = "https://www.x5.ru/api/news/x5-reports-13-0-revenue-growth-in-q3-2026-6-7-adj-ebitda-margin-pre-ifrs-16/media/3a0ce87c-ea2e-41cf-9ada-cb2ed340edb2#page=13"
X5_DATE = "https://www.x5.ru/en/news/x5-reports-13-0-revenue-growth-in-q3-2026-6-7-adj-ebitda-margin-pre-ifrs-16/?highlight=Press-center"
CHANNELS = ("consensus", "management", "single_analyst", "model", "actual")
KEYS = ("ticker","metric","scope","currency","unit","start","end")


def target(ticker, metric, scope, unit, currency=None, start="2026-01-01", end="2026-12-31"):
    if parse_day(start) > parse_day(end):
        raise ValueError("period")
    return dict(ticker=ticker, metric=metric, scope=scope, currency=currency,
                unit=unit, start=start, end=end)


def packet():
    raw = (ROOT/"domrf-consensus-20261226.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != DOM_PIN:
        raise ValueError("DOMRF archive changed")
    return strict_json(raw)


def event(t, channel, action, value, published, source, *, count=None,
          independent=False, observed=OBSERVED, approximate=False, note=None):
    if set(t) != set(KEYS) or channel not in CHANNELS:
        raise ValueError("identity")
    target(**t)
    if parse_clock(published) > parse_clock(observed):
        raise ValueError("future information")
    if channel == "model":
        if source not in (nv.PIN, sb.PIN, DOM_PIN):
            raise ValueError("unbound model")
    elif urlsplit(source).scheme != "https" or not urlsplit(source).hostname:
        raise ValueError("public source required")
    if channel == "consensus":
        if independent is not True or type(count) is not int or count < 2:
            raise ValueError("independent panel required")
    elif channel == "single_analyst":
        if type(count) is not int or count != 1:
            raise ValueError("one analyst")
    elif count is not None or independent:
        raise ValueError("panel metadata forbidden")
    if action not in ("published","revised","withdrawn","reinstated"):
        raise ValueError("action")
    if channel == "actual" and (action != "published" or parse_clock(published).date() <= parse_day(t["end"])):
        raise ValueError("premature or revised actual")
    if (value is None) != (action == "withdrawn"):
        raise ValueError("withdrawals alone have no value")
    row = dict(target=t, channel=channel, action=action,
               value=None if value is None else explicit_decimal(value),
               published=published, observed=observed, source=source, count=count,
               independent=independent, approximate=approximate, note=note)
    return dict(row, id=digest(row))


def history(rows):
    last_seen = None
    prior = {}
    out = []
    for row in rows:
        fields = {k:v for k,v in row.items() if k not in ("id","target")}
        if event(row["target"], **fields) != row:
            raise ValueError("mutated row")
        seen = parse_clock(row["observed"])
        if last_seen is not None and seen < last_seen:
            raise ValueError("backdated intake")
        last_seen = seen
        key = (digest(row["target"]), row["channel"])
        old = prior.get(key)
        action = row["action"]
        if not old and action != "published":
            raise ValueError("no preceding state")
        if old:
            if parse_clock(row["published"]) <= parse_clock(old["published"]):
                raise ValueError("duplicate or backdated revision")
            allowed = ("reinstated",) if old["action"] == "withdrawn" else ("withdrawn","revised")
            if action not in allowed:
                raise ValueError("invalid transition")
        delta = str(D(row["value"])-D(old["value"])) if action == "revised" else None
        out.append(dict(row, previous=old["id"] if old else None, revision_delta=delta))
        prior[key] = row
    return out


def view(rows, t, cutoff, *, historical=False):
    # Publication-time reconstruction is NEVER proof of contemporaneous model knowledge.
    point = parse_clock(cutoff)
    state = {}
    for r in history(rows):
        if r["target"] != t or parse_clock(r["published"]) > point:
            continue
        if parse_clock(r["observed"]) > point and (not historical or r["channel"] == "model"):
            continue
        state[r["channel"]] = r
    channels = {}
    for k in CHANNELS:
        r = state.get(k)
        channels[k] = dict(status=r["action"], value=r["value"], id=r["id"]) if r else dict(status="missing",value=None)
    return dict(target=t, cutoff=cutoff, reconstruction=historical, channels=channels)


def surprise(rows, t, cutoff, *, historical=False):
    snap = view(rows, t, cutoff, historical=historical)
    actual = next((r for r in rows if r["id"] == snap["channels"]["actual"].get("id")), None)
    if actual is None:
        return None
    consensus = None
    for r in rows:
        if (r["target"] == t and r["channel"] == "consensus"
                and parse_clock(r["published"]) < parse_clock(actual["published"])
                and (historical or parse_clock(r["observed"]) <= parse_clock(cutoff))):
            consensus = r
    if consensus is None or consensus["action"] == "withdrawn":
        return None
    if (consensus["channel"] != "consensus" or actual["channel"] != "actual"
            or consensus["target"] != actual["target"] or consensus["independent"] is not True
            or consensus["count"] < 2 or parse_clock(consensus["published"]) >= parse_clock(actual["published"])):
        raise ValueError("incomparable consensus")
    if not historical and parse_clock(consensus["observed"]) >= parse_clock(actual["published"]):
        raise ValueError("retrospective evidence")
    anchor = D(consensus["value"])
    diff = D(actual["value"])-anchor
    return dict(delta=str(diff), pct=str(diff*100/abs(anchor)) if anchor else None,
                historical_only=historical, consensus_id=consensus["id"], actual_id=actual["id"])


def data():
    d = packet()
    src = d["sources"]
    h, f = d["consensus_history"], d["forward_group_profit_nowcast"]
    group = target("DOMRF","net_profit","group_IFRS","million","RUB")
    nine = dict(group, end=h["period"])
    rows = []
    def issuer(t, ch, value, key, **kwargs):
        rows.append(event(t,ch,"published",value,src[key]["published"],src[key]["url"],**kwargs))
    issuer(nine,"consensus",h["published_rounded_mean_mln"],"consensus",
           independent=True,count=h["sample_count"],note="published rounded mean")
    issuer(nine,"actual",h["actual_mln"],"q3",note="reported growth +39% YoY")
    issuer(group,"management",f["management_guidance_mln"],"m11")
    rows.append(event(group,"model","published",f["fy26_scenarios_mln"]["base"],f["as_of"],DOM_PIN))
    yd = target("YDEX","adjusted_EBITDA","group_non_IFRS","billion","RUB")
    revenue = target("YDEX","revenue_growth_yoy","group","percent")
    for i, (stamp, action, amount) in enumerate([
            ("2026-07-29","published","350"),("2026-10-29","withdrawn",None),
            ("2026-12-10","reinstated","350")]):
        when = stamp+"T23:59:59+03:00"
        rows.append(event(yd,"management",action,amount,when,YDEX[i],
                          approximate=amount is not None,note="first observed confirmation" if i==0 else None))
        if i < 2:
            rows.append(event(revenue,"management",action,"20" if i==0 else None,when,YDEX[i],
                              approximate=i==0))
    for metric, amount in (("revenue_growth_yoy","12"),("adjusted_EBITDA_margin","6"),("capex_to_sales","4")):
        t = target("X5",metric,"group_pre_IFRS16","percent")
        rows.append(event(t,"management","published",amount,"2026-10-29T23:59:59+03:00",X5,
                          approximate=True,note="issuer revision; previous numeric anchor unavailable"))
    sber = sb.reviewed()
    for field, start in (("FY_nowcast","2026-01-01"),("december_nowcast","2026-12-01")):
        t = target("SBER","net_profit","PAO_RAP_ex_SPOD_conditional","billion","RUB",start)
        rows.append(event(t,"model","published",sber[field]["base"],sber["asof"],sb.PIN))
    gas = nv.frozen()
    for field,start,end in (("FY2026_nowcast","2026-01-01","2026-12-31"),
                            ("Q1_2027_forecast","2027-01-01","2027-03-31")):
        t = target("NVTK","hydrocarbons",gas["scope"],gas["unit"],start=start,end=end)
        rows.append(event(t,"model","published",gas[field]["base"],gas["asof"],nv.PIN))
    return rows


def report():
    rows = data()
    states = []
    for t in {digest(r["target"]):r["target"] for r in rows}.values():
        item = view(rows,t,OBSERVED)
        c = item["channels"]
        model, mgmt = c["model"]["value"], c["management"]["value"]
        item["model_minus_management"] = str(D(model)-D(mgmt)) if model and mgmt else None
        panel = c["consensus"]["value"]
        item["model_minus_consensus"] = str(D(model)-D(panel)) if model and panel else None
        states.append(item)
    return dict(asof=OBSERVED, research_only=True, trading=False,
                source_commit=DOM_COMMIT, archive_sha256=DOM_PIN, x5_date_source=X5_DATE,
                web_sources="reviewed public web text, no original HTML/PDF bytes verified here",
                date_precision="YDEX and X5 use conservative Moscow end of release day",
                events=history(rows), current=states,
                historical_domrf=surprise(rows,rows[1]["target"],OBSERVED,historical=True))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("output",type=Path)
    args = cli.parse_args()
    result = report()
    if digest(result) != "b8df3ac89f2fd8c06892ded1a9bc24c37d4cbdc8b614ab687d213135ea8154d4":
        raise ValueError("unexpected vintage drift")
    atomic_new(args.output,result)
    print("report",digest(result),len(result["events"]),len(result["current"]))
    print("historical",result["historical_domrf"])


if __name__ == "__main__":
    main()
