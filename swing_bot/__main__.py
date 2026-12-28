"""Run an immutable offline replay or validate the pinned private archive."""
import argparse
import json
import os
import tempfile
from pathlib import Path
from .archive import audit
from .engine import run,signature
from .fixture import demo

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("audit");a.add_argument("--archive",required=True,type=Path)
    r=sub.add_parser("demo");r.add_argument("--output",required=True,type=Path)
    x=p.parse_args()
    if x.action=="audit":
        result=audit(x.archive)
    else:
        result=run(demo())
        os.umask(0o077)
        if x.output.exists():
            if x.output.is_symlink() or x.output.read_bytes()!=json.dumps(result,indent=2).encode():
                raise ValueError("replay_conflict")
        else:
            fd,path=tempfile.mkstemp(prefix=".swing-",dir=x.output.parent)
            try:
                with os.fdopen(fd,"w") as f:
                    json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
                os.link(path,x.output)  # atomically create, never overwrite
            finally:
                os.unlink(path)
        result={**result,"journal_sha256":signature(result),"models":{
            k:{a:b for a,b in v.items() if a!="trades"} for k,v in result["models"].items()}}
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":
    main()
