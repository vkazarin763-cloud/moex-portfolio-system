"""Longitudinal, offline research-only evidence and headline-lead change monitor."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from .held_thesis_audit import guard, timestamp, number, observations

VERSION = 1
NEWS_CAP = 512
HEX = re.compile(r"[a-f0-9]{64}")


def digest(x):
    return sha256(x).hexdigest()


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def hashed(x):
    return digest(canonical(x))


def hashcheck(x):
    if not isinstance(x, str) or not HEX.fullmatch(x):
        raise ValueError("invalid sha256")
    return x


def source(ref):
    if not isinstance(ref, dict):
        raise ValueError("source reference")
    period = date.fromisoformat(ref["period"]).isoformat()
    url = ref["url"]
    if not isinstance(url,str) or not url.startswith("https://"):
        raise ValueError("unverified source locator")
    return dict(period=period, url=url, pdf_sha256=hashcheck(ref["pdf_sha256"]),
                raw_sha256=hashcheck(ref["raw_sha256"]) if ref.get("raw_sha256") else None)


def source_list(refs):
    result = [source(x) for x in refs]
    if len({canonical(x) for x in result}) != len(result):
        raise ValueError("duplicate source revision")
    return sorted(result, key=canonical)


def scope_extract(row):
    raw = row["current_reporting_scope"]
    a = raw.get("assessment") or {}
    return dict(status=raw["status"], basis=a.get("basis"), review=a.get("review"),
                assurance_complete=a.get("assurance_complete") is True,
                source=source(raw["source_ref"]) if raw.get("source_ref") else None,
                scope_next_action=row.get("scope_next_action"))


def observation_map(thesis, ledger):
    # Rebuild from exact reviewed ledger instead of trusting arbitrary thesis metrics.
    actual = observations(ledger)
    if actual != thesis["historical_observations"]:
        raise ValueError("thesis/ledger historical observation mismatch")
    result = {}
    for item in actual:
        # Keep precise metadata. Do not equate similarly named metrics across modules.
        refs = source_list(item["source_refs"])
        for k, arr in item["metrics"].items():
            if len(arr) != 2 or arr[0] is None:
                raise ValueError("metric shape")
            key = "|".join((item["module"],item["window"],k))
            if key in result:
                raise ValueError("duplicate observation identity")
            result[key] = dict(module=item["module"],window=item["window"],metric=k,
                               period=item["period_end"],unit=item["unit"],
                               values=[str(number(x)) if x is not None else None for x in arr],
                               proxy_construction=item["proxy_construction"] if k=="cash_after_reported_purchases_proxy" else None,
                               source_refs=refs, artifact_sha256=hashcheck(item["artifact_sha256"]))
    return result


def events_for(news, observed):
    if news is None:
        return {}
    guard(news)
    result = {}
    for row in news["rows"]:
        ticker = row["ticker"]
        if ticker in result:
            raise ValueError("duplicate news ticker")
        event_map = {}
        for e in row["events"]:
            ident, version = e["id"], e["version"]
            if type(ident) not in (int,str) or not str(ident) or type(version) is not int or version < 1:
                raise ValueError("headline identity")
            if timestamp(e["published_at"]) > observed:
                continue # beyond paper snapshot
            if type(e.get("deleted")) is not bool or not isinstance(e.get("source"),str) or not isinstance(e.get("title"),str):
                raise ValueError("headline metadata")
            key=e["source"]+":"+str(ident)
            out=dict(source=e["source"],id=ident,version=version,published_at=e["published_at"],
                     title=e["title"][:300], deleted=e["deleted"],
                     content_sha256=hashed([e["title"],e.get("excerpt"),e["published_at"],e["deleted"]]))
            if key in event_map:
                raise ValueError("duplicate headline identity")
            event_map[key]=out
        result[ticker]=dict(status=row["status"],events=event_map)
    return result


def current_snapshot(ledger, thesis, news, ledger_hash, thesis_hash, news_hash):
    guard(ledger);guard(thesis)
    if thesis["input_sha256"]["reviewed_ledger"] != ledger_hash:
        raise ValueError("thesis/ledger hash mismatch")
    if news is not None and thesis["input_sha256"]["news"] != news_hash:
        raise ValueError("thesis/news hash mismatch")
    if ledger["as_of"] != thesis["as_of"] or ledger["paper_observed_at"] != thesis["paper_observed_at"]:
        raise ValueError("snapshot binding mismatch")
    cutoff=date.fromisoformat(ledger["as_of"])
    observed=timestamp(ledger["paper_observed_at"])
    if observed.astimezone(ZoneInfo("Europe/Moscow")).date()>cutoff:
        raise ValueError("future paper observation")
    by_ticker={}
    for row in ledger["rows"]:
        if any(row.get(k) is not False for k in ("approved","eligible","valuation_packet_ready")):
            raise ValueError("ledger approval")
        for t in row["tickers"]:
            if t in by_ticker:
                raise ValueError("duplicate ledger ticker")
            by_ticker[t]=row
    news_map=events_for(news, observed)
    rows={}
    seen_fills=set()
    for r in thesis["rows"]:
        t=r["ticker"]
        if t in rows or t not in by_ticker or any(r.get(k) is not False for k in ("approved","eligible","execution_allowed","valuation_packet_ready")):
            raise ValueError("thesis identity or approval")
        l=by_ticker[t]
        if r["issuer"]!=l["issuer"] or r["current_period"]!=l["effective_period"] or r["current_reporting_scope"]!=l["current_reporting_scope"] or r["primary_numeric"]!=l["primary_numeric"]:
            raise ValueError("thesis/ledger scope mismatch")
        if r["direction"] not in ("LONG","SHORT") or timestamp(r["original_entry_at"])>observed:
            raise ValueError("position lifecycle")
        fid=r["original_fill_id"]
        if not isinstance(fid,str) or not fid or fid in seen_fills:
            raise ValueError("duplicate original fill")
        seen_fills.add(fid)
        period=l["effective_period"]
        if period is not None and date.fromisoformat(period)>cutoff:
            raise ValueError("future source period")
        metrics=observation_map(r,l)
        if any(date.fromisoformat(x["period"])>cutoff for x in metrics.values()):
            raise ValueError("future metric period")
        n=news_map.get(t,dict(status="not_supplied",events={}))
        if news is not None:
            current_count=r["news_window"]["matched_event_count_before_snapshot"]
            if t in news_map and current_count!=sum(not x["deleted"] for x in n["events"].values()):
                raise ValueError("thesis/news count mismatch")
        rows[t]=dict(ticker=t,issuer=r["issuer"],direction=r["direction"],
                     original_fill_id=fid,original_entry_at=r["original_entry_at"],
                     original_thesis_sha256=hashed([r["original_reason"],r["original_risk"]]),
                     period=period,scope=scope_extract(l),primary_numeric=r["primary_numeric"],
                     evidence_tier=r["evidence_tier"],metrics=metrics,
                     flags=sorted(set(r["quality_flags"])),route=l.get("route_candidate"),
                     news_status=n["status"],news_current=n["events"])
    if set(rows)!=set(by_ticker) or len(rows)!=ledger["summary"]["positions"]:
        raise ValueError("snapshot population mismatch")
    return dict(as_of=cutoff.isoformat(),paper_observed_at=ledger["paper_observed_at"],
                input_sha256=dict(ledger=ledger_hash,thesis=thesis_hash,news=news_hash),
                rows=rows)


def pair(old,new):
    return dict(previous=old,current=new)


def observation_changes(old, now, old_scope, new_scope):
    """Report source and extraction observations, never a speculative economic delta."""
    changed=[]
    for key in sorted(set(old)|set(now)):
        a,b=old.get(key),now.get(key)
        if a is None:
            changed.append(dict(identity=key,status="newly_available_evidence",current=b,
                                delta=None));continue
        if b is None:
            changed.append(dict(identity=key,status="evidence_not_present_in_latest_audit",previous=a,
                                delta=None));continue
        # Artifact hash alone changes when another issuer is added to a module;
        # it is not issuer-level evidence change.
        x={k:v for k,v in a.items() if k!="artifact_sha256"}
        y={k:v for k,v in b.items() if k!="artifact_sha256"}
        if x==y:
            continue
        defn=("unit","proxy_construction")
        if any(a[k]!=b[k] for k in defn):
            status="metric_definition_or_unit_changed"
        elif any(old_scope[k]!=new_scope[k] for k in ("basis","review","status")):
            status="reporting_scope_changed_not_comparable"
        elif a["period"]!=b["period"]:
            status="source_period_regressed" if b["period"]<a["period"] else "new_period_not_independently_comparable"
        elif a["source_refs"]!=b["source_refs"]:
            status="source_revision_changed" if {x["pdf_sha256"] for x in a["source_refs"]}!={x["pdf_sha256"] for x in b["source_refs"]} else "source_locator_or_archive_container_changed"
        elif a["values"]!=b["values"]:
            status="same_source_extraction_changed"
        else:
            status="observation_metadata_changed"
        changed.append(dict(identity=key,status=status,**pair(a,b),delta=None,
                            limitation="No independent normalization and perimeter proof; a data change is not economic deterioration or thesis invalidation."))
    return changed


def headlines(old_history, latest, review_at, *, baseline=False):
    """Keep bounded rolling lead identities; absence from a later window is not deletion."""
    history={k:dict(v) for k,v in old_history.items()}
    new, revised, deleted, issues=[],[],[],[]
    for key,e in latest.items():
        prev=history.get(key)
        if prev is None:
            if not baseline:
                (deleted if e["deleted"] else new).append(dict(identity=key,current=e))
            history[key]=dict(event=e,first_seen_at=review_at,last_seen_at=review_at)
            continue
        p=prev["event"]
        if e["version"]<p["version"]:
            issues.append(dict(identity=key,status="older_headline_revision_ignored"));continue
        if e["version"]==p["version"] and e!=p:
            issues.append(dict(identity=key,status="same_version_headline_conflict_ignored"));continue
        if e["version"]>p["version"]:
            (deleted if e["deleted"] else revised).append(dict(identity=key,**pair(p,e)))
        history[key]=dict(event=e,first_seen_at=prev["first_seen_at"],last_seen_at=review_at)
    overflow=max(0,len(history)-NEWS_CAP)
    if overflow:
        for key in sorted(history,key=lambda k:(timestamp(history[k]["last_seen_at"]),k))[:overflow]:
            del history[key]
    return history,dict(newly_observed_leads=new,revised_leads=revised,explicitly_deleted_leads=deleted,
                        integrity_issues=issues,history_pruned=overflow,materiality_verified=False,
                        limitation="Finam matched headlines are leads, not verified corporate events; bounded window absence never means deletion.")


def build(snapshot, review_at, previous=None):
    now=timestamp(review_at)
    as_of=date.fromisoformat(snapshot["as_of"])
    if now.astimezone(ZoneInfo("Europe/Moscow")).date()<as_of or now<timestamp(snapshot["paper_observed_at"]):
        raise ValueError("review precedes snapshot")
    snap_sha=hashed(snapshot)
    prior_rows={}
    parent_sha=None
    duplicate=False
    if previous is not None:
        guard(previous)
        if previous.get("version")!=VERSION or previous.get("snapshot_sha256")!=hashed(previous["snapshot"]) or previous.get("news_history_sha256")!=hashed(previous["news_history"]):
            raise ValueError("previous snapshot integrity mismatch")
        old=previous["snapshot"]
        oldat=timestamp(previous["reviewed_at"])
        if now<oldat or date.fromisoformat(old["as_of"])>as_of or timestamp(old["paper_observed_at"])>timestamp(snapshot["paper_observed_at"]):
            raise ValueError("out-of-order snapshot")
        duplicate=previous["snapshot_sha256"]==snap_sha
        if now==oldat and not duplicate:
            raise ValueError("conflicting snapshot timestamp")
        prior_rows=old["rows"]
        parent_sha=previous["snapshot_sha256"]
    history={}
    changes=[]
    for t,r in sorted(snapshot["rows"].items()):
        past=prior_rows.get(t)
        if past is not None and past["issuer"]!=r["issuer"]:
            raise ValueError("ticker identity conflict")
        # A new opening is a new thesis baseline, not a financial change.
        lifecycle="baseline" if previous is None else "new_position_baseline" if past is None else "new_lifecycle_baseline" if past["original_fill_id"]!=r["original_fill_id"] else "existing_lifecycle"
        if lifecycle=="existing_lifecycle" and any(past[k]!=r[k] for k in ("direction","original_entry_at","original_thesis_sha256")):
            raise ValueError("original opening thesis changed without new fill")
        baseline=lifecycle!="existing_lifecycle"
        prior_history=previous["news_history"].get(t,{}) if previous is not None and not baseline else {}
        news_baseline=baseline or (not prior_history and past is not None and past["news_status"]=="not_supplied")
        news_history,event_changes=headlines(prior_history,r["news_current"],review_at,baseline=news_baseline or duplicate)
        if duplicate:
            # Suppress duplicate lead/change alerts, retain prior rolling state.
            news_history=prior_history
            event_changes=dict(newly_observed_leads=[],revised_leads=[],explicitly_deleted_leads=[],integrity_issues=[],history_pruned=0,materiality_verified=False)
        history[t]=news_history
        rec=dict(ticker=t,issuer=r["issuer"],lifecycle=lifecycle,
                 original_fill_id=r["original_fill_id"],previous_snapshot_as_of=previous["snapshot"]["as_of"] if previous is not None else None,
                 current_snapshot_as_of=snapshot["as_of"],financial_changes=[],news_changes=event_changes,news_baseline=news_baseline,
                 previous_news_status=past["news_status"] if past else None,current_news_status=r["news_status"],
                 thesis_invalidated=False,execution_allowed=False)
        if not baseline and not duplicate:
            for field in ("period","scope","primary_numeric","evidence_tier","route"):
                if past[field]!=r[field]:
                    rec["financial_changes"].append(dict(status=field+"_changed",**pair(past[field],r[field]),
                                                         limitation="Change of observed evidence, not necessarily a post-entry economic event."))
            rec["financial_changes"].extend(observation_changes(past["metrics"],r["metrics"],past["scope"],r["scope"]))
            if past["flags"]!=r["flags"]:
                rec["review_flags_changed"]=dict(added=sorted(set(r["flags"])-set(past["flags"])),
                                                   removed=sorted(set(past["flags"])-set(r["flags"])))
        changes.append(rec)
    no_longer_held=sorted(set(prior_rows)-set(snapshot["rows"]))
    summary=dict(positions=len(changes),baseline_positions=sum(x["lifecycle"]!="existing_lifecycle" for x in changes),
                 no_longer_present=len(no_longer_held),
                 changed_evidence_positions=sum(bool(x["financial_changes"]) for x in changes),
                 observed_evidence_changes=dict(Counter(y["status"] for x in changes for y in x["financial_changes"])),
                 newly_observed_headline_leads=sum(len(x["news_changes"]["newly_observed_leads"]) for x in changes),
                 revised_headline_leads=sum(len(x["news_changes"]["revised_leads"]) for x in changes),
                 explicitly_deleted_headline_leads=sum(len(x["news_changes"]["explicitly_deleted_leads"]) for x in changes),
                 verified_material_corporate_events=0, independently_confirmed_thesis_invalidations=0)
    return dict(research_only=True,trading_enabled=False,version=VERSION,
                status="baseline" if previous is None else "duplicate_snapshot" if duplicate else "compared_observations",
                reviewed_at=review_at,snapshot_sha256=snap_sha,previous_snapshot_sha256=parent_sha,
                snapshot=snapshot,news_history=history,news_history_sha256=hashed(history),
                no_longer_present=no_longer_held,changes=changes,summary=summary,
                limitations=["Source period can predate the original entry; recovery date is not a new economic development.",
                             "No independent comparable perimeter/normalization verified; no computed financial deltas.",
                             "No absence-based event or thesis conclusions; headline leads only, not verified material news.",
                             "First observation or changed lifecycle establishes baseline; no trade recommendations or strategy changes."])


def load(path):
    raw=path.read_bytes()
    return digest(raw),json.loads(raw)


def run(ledger_path,thesis_path,news_path,previous_path,review_at):
    lh,ledger=load(ledger_path);th,thesis=load(thesis_path)
    nh,news=load(news_path) if news_path else (None,None)
    previous=load(previous_path)[1] if previous_path else None
    return build(current_snapshot(ledger,thesis,news,lh,th,nh),review_at,previous)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("ledger","thesis","output"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--news",type=Path);p.add_argument("--previous",type=Path)
    p.add_argument("--reviewed-at",default=None)
    a=p.parse_args()
    if a.output.resolve() in {x.resolve() for x in (a.ledger,a.thesis,a.news,a.previous) if x}:
        raise ValueError("output must not overwrite input")
    r=run(a.ledger,a.thesis,a.news,a.previous,a.reviewed_at or datetime.now(timezone.utc).isoformat())
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    print("HELD THESIS CHANGE MONITOR",r["status"],json.dumps(r["summary"],ensure_ascii=False))


if __name__=="__main__":
    main()
