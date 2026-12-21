"""Bounded OCR: locate statement headings before full resolution recognition."""
from hashlib import sha256
from pathlib import Path
import json
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from .queue import DATA, Cache
from .scans import MODEL
from .statements import unpack_pdf, normalized


def recognize(pdf,model,root,first,last,header):
    prefix=str(root/"image")
    cmd=["pdftoppm","-gray","-scale-to","1150" if header else "2100",
         "-f",str(first),"-l",str(last)]
    if header:
        cmd+=["-W","1150","-H","215"]
    subprocess.run(cmd+["-",prefix],input=pdf,timeout=60,check=True,stderr=subprocess.PIPE)
    images=sorted(root.glob("image-*.pgm"))
    listing=root/"pages.txt"
    listing.write_text("".join(str(p)+"\n" for p in images))
    output=subprocess.check_output(["tesseract",str(listing),"stdout","--tessdata-dir",str(model),
        "-l","rus","--psm","6"],timeout=90,stderr=subprocess.PIPE).decode().split("\f")
    if len(output)!=len(images) and not (len(output)==len(images)+1 and not output[-1].strip()):
        raise ValueError(f"OCR page alignment {len(output)} vs {len(images)}")
    return {int(f.stem.split("-")[-1]):s for f,s in zip(images,output)}


def extract(pdf,model):
    if sha256((model/"rus.traineddata").read_bytes()).hexdigest()!=MODEL:
        raise ValueError("model")
    with TemporaryDirectory() as d:
        headers=recognize(pdf,model,Path(d),1,20,True)
    targets=[i for i,h in headers.items() if re.search(r"движени. денежных|денежн.{1,5} потоках",normalized(h))
             and not re.search("содержание|\\.{5}",h)]
    pages={}
    for i in targets[:2]:
        with TemporaryDirectory() as d:
            pages.update(recognize(pdf,model,Path(d),i,i,False))
    return dict(headers=headers,pages=pages)


def read_pdf(cache,row):
    raw,meta=cache.read(row["url"])
    if meta["sha256"]!=row["archive"]["sha256"]:
        raise ValueError("archive revision")
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=row["pdf_sha256"]:
        raise ValueError("PDF revision")
    return pdf


def trial(args):
    row,cache,model,out=args
    start=monotonic()
    dest=out/(row["pdf_sha256"]+".json")
    if dest.exists():
        return
    try:
        result=extract(read_pdf(Cache(cache,True),row),model)
    except Exception as exc:
        print(row["ticker"],type(exc).__name__,str(exc)[:80],flush=True)
        return
    result.update(seconds=round(monotonic()-start,3))
    tmp=dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,ensure_ascii=False))
    tmp.replace(dest)


if __name__=="__main__":
    from concurrent.futures import ProcessPoolExecutor
    import sys
    cache,model,out=map(Path,sys.argv[1:])
    out.mkdir(exist_ok=True)
    rows=[r for r in json.loads((DATA/"queue.json").read_text()).values() if r.get("blocked")=="no text layer"]
    with ProcessPoolExecutor(2) as pool:
        for n in (5,10,20,46):
            start=monotonic()
            list(pool.map(trial,[(r,cache,model,out) for r in rows[:n]]))
            rows=rows[n:]
            print(n,monotonic()-start,flush=True)
