"""Join historical statement evidence and news reviews for human research."""
import json
from pathlib import Path
from collections import defaultdict
from portfolio_engine.fundamentals.fundamental_review import load_public_rows, build_packets

def combine(packets, news):
    if news.get("research_only") is not True:
        raise ValueError("Expected research artifact")
    profiles={p["instrument"]:{"instrument":p["instrument"],"statement":p,"news":[]} for p in packets}
    grouped=defaultdict(list)
    for result in news["results"]:
        for review in result["reviews"]:
            identity=tuple(review[k] for k in ("source","news_id","version","content_sha256"))
            grouped[identity].append((result["provider"],review))
    for identity, entries in grouped.items():
        tickers=sorted(set(t for _,r in entries for t in r["tickers"]))
        impacts={r["impact"] for _,r in entries}
        for ticker in tickers:
            p=profiles.setdefault(ticker,{"instrument":ticker,"statement":None,"news":[]})
            p["news"].append({"identity":list(identity),"scope":"multi_issuer" if len(tickers)>1 else "single_candidate",
                "agreement":len(entries)>1 and len(impacts)==1,
                "issuer_specific_effect_verified":False,
                "reviews":[{"provider":provider,**r} for provider,r in entries if ticker in r["tickers"]]})
    for p in profiles.values():
        p["limitations"]=["News impact is unverified; no automatic attribution or scoring."]
        if p["statement"] is None: p["limitations"].append("No comparable statement pair.")
        if not p["news"]: p["limitations"].append("No news in this bounded pilot.")
    return {"research_only":True,"trading_enabled":False,"profiles":list(profiles.values()),"provider_failures":news.get("failures",[])}

def main():
    news=json.loads(Path("news_review.json").read_text(encoding="utf-8"))
    report=combine(build_packets(load_public_rows()),news)
    Path("issuer_evidence_profile.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("ISSUER_PROFILE_COUNT",len(report["profiles"]))

if __name__=="__main__": main()
