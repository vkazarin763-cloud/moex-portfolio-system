"""Cross-check a repeated OCR reading without accepting it as verified."""
import json
import re
from pathlib import Path
from .queue import DATA, Cache, compare
from .scans import scan


def check(cache,model):
    rows=json.loads((DATA/"annual.json").read_text())["records"]
    for first in map(json.loads,(DATA/"ocr.jsonl").read_text().splitlines()):
        clues=first["clues"]
        if not any("движении денежных" in l for l in clues) or not any("миллионах российских рублей" in l for l in clues):
            continue
        row=next(r for r in rows if (r["ticker"],r["standard"])==(first["ticker"],first["standard"]))
        raw,meta=cache.read(row["document"])
        second=next(scan(raw,model,{first["page"]},4))
        if second["pdf_sha256"]!=first["pdf_sha256"] or meta!=row["archive"]:
            raise ValueError("revision")
        def amounts(lines):
            return [int(v.replace(" ","")) for l in lines for v in re.findall(
                r"чистые денежные средства от операционной деятельности[ .]+(\d{1,3} \d{3} \d{3}) \d{1,3} \d{3} \d{3}$",l)]
        a,b=amounts(clues),amounts(second["clues"])
        result=dict(second,psm=4,first=a,second=b,eligible=False)
        if a==b and len(a)==1 and any("миллионах российских рублей" in l for l in second["clues"]):
            result["table_check"]=compare(dict(value=str(a[0]),currency="RUB",scale=6),row["metrics"].get("cfo"))
        yield result


if __name__=="__main__":
    import sys
    for result in check(Cache(Path(sys.argv[1]),offline=True),Path(sys.argv[2])):
        print(json.dumps(result,ensure_ascii=False))
