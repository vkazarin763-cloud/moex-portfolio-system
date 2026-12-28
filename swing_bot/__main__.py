"""Run an immutable offline replay, import a private WATCH cohort or validate observations."""
import argparse
import json
import os
import tempfile
from pathlib import Path
from .archive import audit
from .engine import run,signature
from .fixture import demo
from .observe import read_file,decode,import_cohort,cohort_summary,observe


def save_private(path,result):
    os.umask(0o077)
    expected=json.dumps(result,indent=2).encode()
    if path.exists() or path.is_symlink():
        if path.is_symlink() or path.read_bytes()!=expected:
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
    x=p.parse_args()
    if x.action=="audit":
        result=audit(x.archive)
    elif x.action=="import-watch":
        cohort=import_cohort(read_file(x.archive),decode(read_file(x.receipt)),x.captured_at)
        save_private(x.output,cohort)
        result=cohort_summary(cohort)
    elif x.action=="observe":
        result=observe(decode(read_file(x.cohort)),decode(read_file(x.packet)))
    else:
        result=run(demo())
        save_private(x.output,result)
        result={**result,"journal_sha256":signature(result),"models":{
            k:{a:b for a,b in v.items() if a!="trades"} for k,v in result["models"].items()}}
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":
    main()
