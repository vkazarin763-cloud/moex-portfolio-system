"""Single-host, one fixed offline experiment. No dynamic plugins."""
import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
MANIFEST="18c8f48e90abfce571b832dc02373be573f55707393a3d4ca6f81406343a55a4"
WORKER="1be2376d270f976f0bb069c2ad445408b4ed46037de55c82c33ec54d47a852b4"
MODES=("experimental","strict","signed","mixed","swing","quota")


def require(value):
    if not value:
        raise ValueError("blocked")


def bounded(path):
    require(path.absolute()==path.resolve(strict=True))
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_size<=8_000_000)
    with path.open("rb") as stream:
        data=stream.read(8_000_001)
    require(len(data)==info.st_size)
    return data


def verified(path,pin):
    data=bounded(path)
    require(sha256(data).hexdigest()==pin)
    return data


def stage(inputs,target):
    # Materialize only the approved bytes. Never import checkout extras or caches.
    registry=json.loads(verified(HERE/"manifest.json",MANIFEST))
    require(set(registry)==set(MODES)|{"control"})
    (target/"worker.py").write_bytes(verified(HERE/"worker.py",WORKER))
    for name,row in registry.items():
        for rel,pin in row["files"].items():
            data=verified(inputs/name/rel,pin)
            dest=target/name/rel
            dest.parent.mkdir(exist_ok=True,parents=True)
            dest.write_bytes(data)


def execute(mode,src,out):
    work=out/mode
    work.mkdir(mode=0o700)
    env={"TMPDIR":str(work),"LANG":"C.UTF-8"}
    if mode in ("signed","mixed"):
        env["CONTROL_SOURCE"]=str(src/"control")
    result=subprocess.run([sys.executable,"-I","-B",src/"worker.py",mode,src/mode],
                          env=env,cwd=work,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=45)
    require(result.returncode==0 and result.stdout==b"checked\n")


def seal(out):
    rows=[]
    for p in sorted(out.rglob("*")):
        require(not p.is_symlink() and p.stat().st_uid==os.getuid())
        if p==out/"seal":
            continue
        require(not p.stat().st_mode&0o077)
        rows.append([str(p.relative_to(out)),None if p.is_dir() else sha256(bounded(p)).hexdigest()])
    require(all((out/m).is_dir() for m in MODES))
    expected={"experimental/private/demo-state/private.sqlite",
              "experimental/private/demo-quota/private.sqlite",
              "signed/signed-v6.sqlite","mixed/mixed-v2.sqlite"}
    require({k for k,h in rows if h is not None}==expected)
    return sha256(json.dumps([MANIFEST,WORKER,rows]).encode()).hexdigest().encode()


def sync_dir(path):
    fd=os.open(path,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def dispatch(inputs,root):
    require(sys.flags.isolated and not sys.flags.optimize)
    root=root.absolute()
    require(root==root.resolve())
    root.mkdir(mode=0o700,exist_ok=True)
    require(root.stat().st_uid==os.getuid() and stat.S_IMODE(root.stat().st_mode)==0o700)
    fd=os.open(root,os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        final=root/"committed"
        # A killed process may leave a scratch directory. Never adopt or erase it.
        require(all(n=="committed" or n.startswith(".trial-") for n in os.listdir(fd)))
        with tempfile.TemporaryDirectory(prefix=".trial-",dir=root) as tmp:
            tmp=Path(tmp)
            stage(inputs.absolute(),tmp)
            require(not final.is_symlink())
            if final.exists():
                require(bounded(final/"seal")==seal(final))
            else:
                out=tmp/"books"
                out.mkdir(mode=0o700)
                for mode in MODES:
                    execute(mode,tmp,out)
                (out/"seal").write_bytes(seal(out))
                for p in sorted(out.rglob("*"),reverse=True):
                    if p.is_dir():
                        sync_dir(p)
                    else:
                        with p.open("rb") as f:
                            os.fsync(f.fileno())
                sync_dir(out)
                out.rename(final)
                os.fsync(fd)
        return dict(schema="portfolio-rc2/1",status="offline_checked",trade_enabled=False,
                    live_eligible=0,comparable=False,shared_ledger=False,
                    components={mode:"synthetic_checked" if mode!="swing" else "calendar_only"
                                for mode in MODES},control="pinned_dependency")
    finally:
        os.close(fd)


if __name__=="__main__":
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument("--sources",type=Path,required=True)
    p.add_argument("--private",type=Path,required=True)
    args=p.parse_args()
    try:
        print(json.dumps(dispatch(args.sources,args.private),sort_keys=True))
    except Exception:
        print('{"schema":"portfolio-rc2/1","status":"blocked","trade_enabled":false}')
        raise SystemExit(2) from None
