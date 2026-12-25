"""Optional revision-bound TSV cache. Parsing and dual-resolution checks stay in callers."""
import argparse
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from time import perf_counter
from .raw_source_cache import atomic_write, source_lock

MAX_TSV=16_000_000
HEADER=b'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext'
OPTIONS=['pdftoppm','-gray','-r','{dpi}','-f','{page}','-l','{page}','-singlefile',
         'tesseract','--tessdata-dir','{data}','-l','rus','--psm','6','-c','tessedit_create_tsv=1']

def digest(p):
    with Path(p).open('rb') as f:return sha256_file(f)

def sha256_file(f):
    h=sha256()
    for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

@lru_cache(maxsize=8)
def executable_identity(path, size, mtime_ns, ctime_ns, option):
    # Include the actual executable and reported dependency/version string.
    p=subprocess.run([path,option],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=10,check=True)
    return [digest(path),sha256(p.stdout).hexdigest()]

def tool_identity(name, option):
    p=Path(shutil.which(name) or name).resolve(strict=True); s=p.stat()
    return executable_identity(str(p),s.st_size,s.st_mtime_ns,s.st_ctime_ns,option)

def page_key(pdf,data,page,dpi):
    if type(page) is not int or page<1 or type(dpi) is not int or not 1<=dpi<=600:raise ValueError('OCR page parameters')
    identity=dict(schema=1,pdf=digest(pdf),model=digest(data/'rus.traineddata'),
                  page=page,dpi=dpi,options=OPTIONS,
                  poppler=tool_identity('pdftoppm','-v'),tesseract=tool_identity('tesseract','--version'),
                  environment={k:os.environ.get(k) for k in ('OMP_THREAD_LIMIT','OMP_NUM_THREADS','LANG','LC_ALL','LC_CTYPE')})
    return sha256(json.dumps(identity,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def validate(raw):
    if not 0<len(raw)<=MAX_TSV or raw.split(b'\n',1)[0].rstrip(b'\r')!=HEADER:
        raise ValueError('invalid TSV')
    return raw.decode('utf-8')

def load(path,key):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_TSV+256:return None
        with path.open('rb') as f:raw=f.read(MAX_TSV+257)
        stored,checksum,payload=raw.split(b'\n',2)
        if stored!=key.encode() or checksum!=sha256(payload).hexdigest().encode():return None
        return validate(payload)
    except (OSError,ValueError,UnicodeError):return None

def metric(key,decision,elapsed,failed=False):
    log=os.environ.get('PORTFOLIO_OCR_CACHE_LOG')
    if not log:return
    try:
        p=Path(log);p.parent.mkdir(parents=True,exist_ok=True)
        line=(json.dumps(dict(key=key,decision=decision,seconds=round(elapsed,6),write_failed=failed))+'\n').encode()
        fd=os.open(p,os.O_APPEND|os.O_CREAT|os.O_WRONLY,0o600)
        try:os.write(fd,line)
        finally:os.close(fd)
    except OSError:pass

def acquire(pdf,data,page,dpi,compute):
    cache=os.environ.get('PORTFOLIO_OCR_CACHE')
    if not cache:return compute()
    start=perf_counter()
    try:
        key=page_key(pdf,data,page,dpi)
    except (OSError,subprocess.SubprocessError):
        out=compute();metric(None,'uncached',perf_counter()-start);return out
    path=Path(cache)/(key+'.tsv')
    # Cache failure must not block source processing; computation failures must
    # propagate unchanged. Use a separate lock-enter boundary.
    lock=source_lock(path.with_suffix('.lock'))
    try:lock.__enter__()
    except OSError:
        out=compute();metric(key,'uncached',perf_counter()-start);return out
    try:
        hit=load(path,key)
        if hit is not None:
            metric(key,'hit',perf_counter()-start);return hit
        try:out=compute()
        except Exception:
            metric(key,'failed',perf_counter()-start);raise
        raw=out.encode('utf-8')
        failed=False
        try:
            validate(raw)
            # Never store results if the PDF/model/tool revision changed during OCR.
            if page_key(pdf,data,page,dpi)!=key:raise ValueError('OCR input changed')
            atomic_write(path,key.encode()+b'\n'+sha256(raw).hexdigest().encode()+b'\n'+raw)
        except (OSError,ValueError,subprocess.SubprocessError):failed=True
        metric(key,'computed',perf_counter()-start,failed)
        return out
    finally:lock.__exit__(None,None,None)

def summarize(log):
    rows=[json.loads(line) for line in Path(log).read_text().splitlines()] if Path(log).exists() else []
    counts={x:sum(r['decision']==x for r in rows) for x in ('hit','computed','uncached','failed')}
    if sum(counts.values())!=len(rows):raise ValueError('unknown OCR cache metric')
    return dict(research_only=True,trading_enabled=False,requests=len(rows),**counts,
                rerenders_avoided=counts['hit'],write_failures=sum(bool(r['write_failed']) for r in rows),
                seconds_by_decision={x:round(sum(r['seconds'] for r in rows if r['decision']==x),6) for x in counts},
                caveat='Only instrumented full-page TSV reads; excludes discovery and crop OCR. Sum seconds, not workflow wall time.')

def main():
    p=argparse.ArgumentParser();p.add_argument('--log',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();r=summarize(a.log);a.output.write_text(json.dumps(r,indent=2)+'\n');print('OCR CACHE',json.dumps(r))
if __name__=='__main__':main()
