"""Index existing issuer disclosure evidence separately from annual RAS proxies."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from ..paper.market import checkpoint


def collect(directory):
    valid = {t:g["issuer_key"] for g in checkpoint()["identity"]["issuer_groups"] for t in g["tickers"]}
    result = []
    for path in sorted(directory.glob("*evidence*.json")):
        raw = path.read_bytes()
        batch = json.loads(raw)
        if not isinstance(batch,dict) or not batch.get("documents"):
            continue
        if batch.get("research_only") is not True or batch.get("trading_enabled") is not False:
            raise ValueError("Unexpected disclosure scope")
        for document in batch["documents"]:
            if not isinstance(document.get("metrics"),list):
                continue
            end = date.fromisoformat(document["period_end"])
            published = document.get("published_date")
            if published and date.fromisoformat(published) < end:
                raise ValueError("Invalid publication date")
            if not document["source_url"].startswith("https://"):
                raise ValueError("Missing disclosure URL")
            for metric in document["metrics"]:
                if not metric.get("unit") or not Decimal(str(metric["value"])).is_finite():
                    raise ValueError("Invalid amount or unit")
                method = metric.get("method") or batch.get("source_kind") or document["status"]
                result.append(dict(issuer_key=valid[document["ticker"]], ticker=document["ticker"],
                    period_end=end.isoformat(), published_at=published, source=document["source_url"],
                    document_sha256=document.get("sha256"), evidence_file=path.name,
                    evidence_sha256=sha256(raw).hexdigest(), status=document["status"],
                    method=method, metric=metric["metric"],value=metric["value"],unit=metric["unit"],
                    details={k:v for k,v in metric.items() if k not in ("metric","unit","value","prior")},
                    limitations=document.get("limitations",[]),eligible=False))
    return dict(research_only=True,trading_enabled=False,observations=result,
                limitations=["Evidence rows can overlap. Do not sum, rank or treat repeated sources as independent.",
                             "Issuer-defined FCF and adjusted FCF are separate observations. No inferred CFO."])


if __name__ == "__main__":
    result = collect(Path(__file__).parents[1]/"fundamentals")
    Path("issuer_metrics.json").write_text(json.dumps(result,ensure_ascii=False,indent=1,sort_keys=True)+"\n")
    print("CASH issuer evidence",len(result["observations"]))
