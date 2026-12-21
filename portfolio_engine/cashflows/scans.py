"""Local OCR triage only. Never promote OCR digits."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from .disclosure import Cache
from .statements import pdf_pages, normalized
from zipfile import ZipFile
from io import BytesIO

MODEL="e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225"


def scan(raw,model):
    digest,pages=pdf_pages(raw)
    if sha256((model/"rus.traineddata").read_bytes()).hexdigest()!=MODEL:
        raise ValueError("unexpected model")
    if raw.startswith(b"PK"):
        with ZipFile(BytesIO(raw)) as z:
            raw=z.read(next(n for n in z.namelist() if n.lower().endswith(".pdf")))
    with TemporaryDirectory() as tmp:
        for i,page in enumerate(pages[:20],1):
            if len(page.strip())>100 or (i==len(pages) and not page):
                continue
            prefix=tmp+"/page"
            subprocess.run(["pdftoppm","-scale-to","2100","-gray","-singlefile","-f",str(i),"-l",str(i),"-",prefix],
                           input=raw,timeout=20,check=True,stderr=subprocess.PIPE)
            text=subprocess.check_output(["tesseract",prefix+".pgm","stdout","--tessdata-dir",str(model),
                                          "-l","rus","--psm","6"],timeout=45,stderr=subprocess.PIPE).decode()
            lines=[normalized(l) for l in text.splitlines()]
            clues=[l[:180] for l in lines if re.search(r"движении денежных|оке[иі]|консолидирован|миллионах|тыс\. руб|операционной деятельности|приобретение основных|\b(4100|4221)\b",l)]
            yield dict(pdf_sha256=digest,page=i,ocr_model=MODEL,clues=clues,eligible=False)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--cache",type=Path,required=True)
    p.add_argument("--model",type=Path,required=True)
    p.add_argument("tickers",nargs="+")
    args=p.parse_args()
    cache=Cache(args.cache,offline=True)
    rows=json.loads(Path("docs/portfolio/data/annual.json").read_text())["records"]
    for row in rows:
        if row["ticker"] in args.tickers and "archive" in row and "blocked" in row:
            raw,info=cache.read(row["document"])
            if info["sha256"]!=row["archive"]["sha256"]:
                raise ValueError("archive changed")
            for page in scan(raw,args.model):
                print(json.dumps(dict(page,ticker=row["ticker"],standard=row["standard"]),ensure_ascii=False),flush=True)
