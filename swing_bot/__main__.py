"""Run an immutable offline replay, import a private WATCH cohort or validate observations."""
import argparse
import json
import os
import tempfile
from pathlib import Path
from .archive import audit
from .engine import run,signature
from .fixture import demo
from .observe import preflight,read_file,decode,import_cohort,cohort_summary,observe,observe_external


def save_private(path,result):
    expected=json.dumps(result,indent=2).encode()
    if path.exists() or path.is_symlink():
        if path.is_symlink() or read_file(path,private=True)!=expected:
            raise ValueError("replay_conflict")
    else:
        fd,temp=tempfile.mkstemp(prefix=".swing-",dir=path.parent)
        try:
            with os.fdopen(fd,"wb") as file:
                file.write(expected);file.flush();os.fsync(file.fileno())
            os.link(temp,path)
        finally:
            os.unlink(temp)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("audit");a.add_argument("--archive",required=True,type=Path)
    r=sub.add_parser("demo");r.add_argument("--output",required=True,type=Path)
    c=sub.add_parser("import-watch")
    c.add_argument("--archive",required=True,type=Path)
    c.add_argument("--receipt",required=True,type=Path)
    c.add_argument("--captured-at",required=True)
    c.add_argument("--output",required=True,type=Path)
    o=sub.add_parser("observe")
    o.add_argument("--cohort",required=True,type=Path)
    o.add_argument("--packet",required=True,type=Path)
    for flag in ("calendar","capture-receipt","receipt-pin"):
        o.add_argument("--"+flag)
    h=sub.add_parser("calendar-preflight")
    h.add_argument("--date",required=True)
    h.add_argument("--stock-response",default="not_requested",choices=("not_requested","empty","outage","present"))
    h.add_argument("--index",choices=("IMOEX","RUSFARIND"),default="IMOEX")
    x=p.parse_args()
    if x.action=="calendar-preflight":
        result=preflight(x.date,x.stock_response,x.index)
    elif x.action=="audit":
        result=audit(x.archive)
    elif x.action=="import-watch":
        cohort=import_cohort(read_file(x.archive),decode(read_file(x.receipt)),x.captured_at)
        save_private(x.output,cohort)
        result=cohort_summary(cohort)
    elif x.action=="observe":
        c,b=read_file(x.cohort),read_file(x.packet)
        if any((x.calendar,x.capture_receipt,x.receipt_pin)):
            if not all((x.calendar,x.capture_receipt,x.receipt_pin)):
                raise ValueError("incomplete_capture")
            result=observe_external(c,b,read_file(x.calendar),read_file(x.capture_receipt),x.receipt_pin)
        else:
            result=observe(decode(c),decode(b))
    else:
        result=run(demo())
        save_private(x.output,result)
        result={**result,"journal_sha256":signature(result),"models":{
            k:{a:b for a,b in v.items() if a!="trades"} for k,v in result["models"].items()}}
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":
    try:
        main()
    except Exception:
        raise SystemExit("offline_input_or_output_rejected") from None
