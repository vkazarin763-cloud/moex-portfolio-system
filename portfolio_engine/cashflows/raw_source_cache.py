"""Content-addressed public filing cache for independent read-only diagnostics.

Cache only bytes that match the *known* raw SHA-256. Callers remain responsible
for source URL/redirect policy, PDF extraction hash, accounting checks and
approval guards. The optional shared path never contains broker credentials.
"""
from contextlib import contextmanager
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import perf_counter
from threading import Lock
try:
    import fcntl
except ImportError:  # Windows is not the production runner.
    fcntl=None
_lock=Lock()
HEX=re.compile(r'[a-f0-9]{64}')

def bounded_read(path,expected,limit):
    if path is None or not path.is_file() or path.is_symlink():return None
    try:
        if not 0<path.stat().st_size<=limit:return None
        with path.open('rb') as f:raw=f.read(limit+1)
        if not 0<len(raw)<=limit or sha256(raw).hexdigest()!=expected:return None
        return raw
    except OSError:return None

def atomic_write(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    name=None
    try:
        with NamedTemporaryFile(dir=path.parent,prefix='raw-',delete=False) as f:
            name=f.name;f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(name,path);name=None
    finally:
        if name is not None:Path(name).unlink(missing_ok=True)

@contextmanager
def source_lock(path):
    if fcntl is None:
        with _lock:yield
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(path,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
        with os.fdopen(fd,'rb+') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            try:yield
            finally:fcntl.flock(f,fcntl.LOCK_UN)

def record(expected,role,decision,size,elapsed,write_failed=False):
    log=os.environ.get('PORTFOLIO_RAW_CACHE_LOG')
    if not log:return
    # Append a small line atomically; do not record URL, path, tokens, or payload.
    # A missing log must not prevent the independently verified filing analysis.
    role=re.sub(r'[^A-Za-z0-9_.-]','_',str(role))[:80] or 'unspecified'
    line=(json.dumps(dict(sha256=expected,role=role,decision=decision,bytes=size,elapsed_seconds=round(elapsed,6),cache_write_failed=write_failed),separators=(',',':'))+'\n').encode()
    try:
        p=Path(log);p.parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(p,os.O_APPEND|os.O_CREAT|os.O_WRONLY,0o600)
        try:os.write(fd,line)
        finally:os.close(fd)
    except OSError:pass

def acquire(expected,limit,legacy_path,download,*,role='unspecified'):
    """Verify legacy and shared bytes, atomically store verified network results.

    With no shared env this is backward-compatible with isolated persistent
    caches, now verifying bytes at reuse. With shared env, no new duplicate
    raw copies are written into the module directory. Corrupt cached bytes
    are never returned, and a failed download never replaces a good source.
    """
    if not isinstance(expected,str) or not HEX.fullmatch(expected) or not 0<limit<=45_000_000:raise ValueError('raw source identity or size policy')
    legacy=Path(legacy_path) if legacy_path is not None else None
    root=os.environ.get('PORTFOLIO_SHARED_RAW_CACHE')
    shared=Path(root)/(expected+'.raw') if root else None
    start=perf_counter()
    def store_verified(target,raw):
        if target is None:return False
        try:atomic_write(target,raw);return False
        except OSError:return True
    def one():
        raw=bounded_read(shared,expected,limit)
        if raw is not None:
            record(expected,role,'shared_hit',len(raw),perf_counter()-start)
            return raw
        raw=bounded_read(legacy,expected,limit)
        if raw is not None:
            failed=store_verified(shared,raw)
            record(expected,role,'legacy_hit',len(raw),perf_counter()-start,failed)
            return raw
        try:
            raw=download()
            if not isinstance(raw,bytes) or not 0<len(raw)<=limit or sha256(raw).hexdigest()!=expected:raise ValueError('source revision or size mismatch')
            target=shared or legacy
            failed=store_verified(target,raw)
            record(expected,role,'network_verified',len(raw),perf_counter()-start,failed)
            return raw
        except (ValueError,OSError) as exc:
            record(expected,role,'network_failed',0,perf_counter()-start)
            raise
    if shared:
        with source_lock(shared.with_suffix('.lock')):return one()
    return one()

def summarize(log):
    rows=[]
    if Path(log).exists():
        for line in Path(log).read_text().splitlines():
            if not line:continue
            x=json.loads(line)
            if not HEX.fullmatch(x['sha256']) or x['decision'] not in ('shared_hit','legacy_hit','network_verified','network_failed') or type(x['bytes']) is not int or x['bytes']<0:raise ValueError('invalid cache metric')
            rows.append(x)
    successful=[r for r in rows if r['decision']!='network_failed'];network=[r for r in rows if r['decision']=='network_verified']
    cold_pairs={(r['role'],r['sha256']) for r in successful}
    unique={r['sha256'] for r in successful}
    first={}
    for x in successful:
        k=x['role'],x['sha256']
        first.setdefault(k,x)
    avoided=[x for x in first.values() if x['decision']=='shared_hit']
    # Shared hits within the first request of a distinct role demonstrate
    # actual reuse. Counterfactual all-cold isolated roles is an upper
    # count, not measured network latency or warm-cache savings.
    return dict(research_only=True,trading_enabled=False,requests=len(rows),successful=len(successful),
                failed_requests=len(rows)-len(successful),unique_verified_sources=len(unique),
                verified_network_fetches=len(network),network_bytes=sum(r['bytes'] for r in network),
                network_elapsed_seconds=round(sum(r['elapsed_seconds'] for r in network),3),
                shared_hits=sum(r['decision']=='shared_hit' for r in successful),
                legacy_hits=sum(r['decision']=='legacy_hit' for r in successful),
                cache_write_failures=sum(bool(r.get('cache_write_failed')) for r in rows),
                cold_isolated_role_source_pairs=len(cold_pairs),
                cold_shared_deduplicated_source_count=len(unique),
                first_role_shared_hits=len(avoided),first_role_shared_hit_bytes=sum(r['bytes'] for r in avoided),
                limitations=['only instrumented exact-raw fetches; caches may already have warm role entries',
                'cold distinct role/source pair count versus unique sources is a counterfactual, not full workflow time',
                'no actual data validation, quote or trading policy change'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--log',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();out=summarize(a.log);a.output.write_text(json.dumps(out,indent=2)+'\n')
    print('RAW SOURCE CACHE',json.dumps(out))
if __name__=='__main__':main()
