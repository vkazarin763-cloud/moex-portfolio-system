"""Cross-check FY24 originals against FY25 comparative columns in the same currency."""
import json
from .queue import DATA


def compare_years(rows,previous):
    paired={(r["issuer"],r["year"]):r for r in rows if "primary" in r}
    for (issuer,y),r in paired.items():
        if y!=2025 or (issuer,2024) not in paired:
            continue
        old=paired[issuer,2024]
        a=old["primary"]
        b=previous.get(r["pdf_sha256"],r["primary"])
        comparable=a["currency"]==b["currency"] and b.get("previous_cfo") is not None
        match=comparable and a["cfo"]*10**a["scale"]==b["previous_cfo"]*10**b["scale"]
        yield dict(ticker=r["ticker"],issuer=issuer,original_pdf=old["pdf_sha256"],later_pdf=r["pdf_sha256"],
                   original=[a["cfo"],a["scale"],a["currency"]],
                   comparative=[b.get("previous_cfo"),b["scale"],b["currency"]],
                   check=("same" if match else "difference") if comparable else "unsupported",
                   perimeter_verified=False,eligible=False)


if __name__=="__main__":
    previous={r["pdf_sha256"]:r["primary"] for r in map(json.loads,(DATA/"comparatives.jsonl").read_text().splitlines())}
    print(json.dumps(list(compare_years(json.loads((DATA/"queue.json").read_text()).values(),previous)),indent=2))
