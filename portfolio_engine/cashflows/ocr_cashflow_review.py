"""Bounded two-render OCR candidate extraction from exact archived PDF revisions.
No approvals, publication-date inference, portfolio changes or broker access.
"""
import argparse
import csv
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from calendar import monthrange
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.request import urlopen
from .raw_source_cache import acquire
from .ocr_page_cache import acquire as acquire_page

from .statements import unpack_pdf, normalized

MODEL_SHA='e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225'
LIMIT=45_000_000
SOURCE=re.compile(r'https://www\.e-disclosure\.ru/portal/FileLoad\.ashx\?Fileid=\d+')
CFO=re.compile(r'чистые денежные средства,? (?:полученные от|использованные в) операционной деятельности')
CAPEX=re.compile(r'приобретение (?:объектов )?основных средств и нематериальных активов')
# Only unambiguous exact labels are eligible for this first research pilot.


def run_command(args, timeout):
    return subprocess.check_output(args,stderr=subprocess.PIPE,timeout=timeout)


def header_candidates(text):
    return bool(re.search(r'отчет.{0,45}денежн[ыи]х сред',normalized(text))) and 'содержание' not in normalized(text)


def discover(pdf, data, root):
    prefix=root/'h'
    run_command(['pdftoppm','-gray','-scale-to','1150','-f','1','-l','16','-W','1150','-H','245',str(pdf),str(prefix)],40)
    files=sorted(root.glob('h-*.pgm'))
    if not files:raise ValueError('no rendered pages')
    listing=root/'header-list.txt';listing.write_text(''.join(f'{x}\n' for x in files))
    raw=run_command(['tesseract',str(listing),'stdout','--tessdata-dir',str(data),'-l','rus','--psm','6'],60).decode().split('\f')
    if len(raw)==len(files)+1 and not raw[-1].strip():raw.pop()
    if len(raw)!=len(files):raise ValueError('ambiguous page alignment')
    pages={int(f.stem.split('-')[-1]) for f,t in zip(files,raw) if header_candidates(t)}
    # Adjacent page can be an investment continuation; full header must independently pass.
    candidates=sorted({n for p in pages for n in (p-1,p,p+1) if 1<=n<=len(files)})
    if len(candidates)>8:raise ValueError('too many candidate pages')
    return candidates


def read_tsv(tsv):
    words=[];width=height=0
    for r in csv.DictReader(tsv.splitlines(),delimiter='\t'):
        if r['level']=='1':width,height=int(r['width']),int(r['height'])
        if r['level']!='5' or not r.get('text','').strip():continue
        words.append(dict(text=r['text'],x=int(r['left'])+int(r['width'])/2,y=int(r['top'])+int(r['height'])/2,
                          conf=float(r['conf']),height=int(r['height']),width=int(r['width']),line=(r['block_num'],r['par_num'],r['line_num'])))
    if width<=0 or height<=0:raise ValueError('invalid page size')
    return width,height,words


def parse_amount_tokens(words):
    if not words or any(w['conf']<55 for w in words):raise ValueError('low numeric confidence')
    s=''.join(w['text'] for w in words).strip().replace('}',')')
    # No correction of ambiguous digits, decimal separators, or missing signs.
    if not re.fullmatch(r'\d{1,15}|\(\d{1,15}\)',s):raise ValueError('ambiguous amount')
    return -int(s[1:-1]) if s.startswith('(') else int(s)


def page_values(tsv, name, year, months, retry_label=None):
    width,height,words=read_tsv(tsv)
    top=[w for w in words if w['y']<height*.25]
    h=normalized(' '.join(w['text'] for w in top))
    # Require title, company, exact currency and cumulative reporting period.
    if not re.search(r'консолидированный отчет о движении денежных (?:средств|средетв)',h):return {}
    if ' '+normalized(name)+' ' not in ' '+re.sub(r'[^а-яa-z0-9 ]',' ',h)+' ':return {}
    if 'в тысячах российских рублей' not in h or not re.search({3:r'три месяца.*31 марта',6:r'шесть месяцев.*30 июня',9:r'девять месяцев.*30 сентября'}[months],h):return {}
    if re.search(r'млн|миллионах|доллар|евро',h):return {}
    cols=[]
    for y in (year,year-1):
        xs=[w['x'] for w in top if w['text']==str(y) and w['conf']>=65 and w['x']>width*.5]
        if len(xs)!=1:return {}
        cols.append(xs[0])
    left,right=cols
    if not width*.52<left<right<width*.98 or right-left<width*.1:return {}
    lower=left-width*.11; divider=(left+right)/2
    lines=defaultdict(list)
    for w in words:lines[w['line']].append(w)
    results=defaultdict(list);prev=''
    for row in lines.values():
        if max(w['y'] for w in row)<height*.16:continue
        row=sorted(row,key=lambda w:w['x'])
        label=normalized(' '.join(w['text'] for w in row if w['x']<lower)).strip(' :')
        # A previous line can be the first part of the final operating total.
        # OCR can merge the final wrapped word with the previous line. Re-read only
        # its bounding region; never infer or substitute a missing word.
        if (retry_label and label!='деятельности' and label and
            re.fullmatch(r'чистые денежные средства,? (?:полученные от|использованные в) операционной',prev)
            and any(lower<=w['x']<divider for w in row) and any(w['x']>=divider for w in row)):
            label_words=[w for w in row if w['x']<lower]
            if len(label_words)==1 and label_words[0]['conf']<55:
                reread=retry_label(label_words[0])
                if reread=='деятельности':label=reread
        candidate=prev+' '+label if label=='деятельности' else label
        prev=label
        metric='cfo' if CFO.fullmatch(candidate) else 'signed_purchases' if CAPEX.fullmatch(candidate) else None
        if not metric:continue
        try:
            vals=[parse_amount_tokens([w for w in row if lower<=w['x']<divider]),parse_amount_tokens([w for w in row if w['x']>=divider])]
            if metric=='signed_purchases' and max(vals)>0:raise ValueError('purchase sign')
            results[metric].append(dict(value=vals[0],prior=vals[1],label=candidate))
        except ValueError:
            # Keep ambiguity rather than dropping a defective occurrence.
            results[metric].append(None)
    return dict(results)


def read_page(pdf, data, root, page, dpi):
    def compute():
        prefix=root/f'p{page}-{dpi}'
        run_command(['pdftoppm','-gray','-r',str(dpi),'-f',str(page),'-l',str(page),'-singlefile',str(pdf),str(prefix)],20)
        out=root/f'o{page}-{dpi}'
        run_command(['tesseract',str(prefix)+'.pgm',str(out),'--tessdata-dir',str(data),'-l','rus','--psm','6','-c','tessedit_create_tsv=1'],35)
        return out.with_suffix('.tsv').read_text()
    return acquire_page(pdf,data,page,dpi,compute)


def pass_values(pdf,data,root,pages,name,year,months,dpi):
    found=defaultdict(list)
    for page in pages:
        def retry(w):
            # Tight re-render of a low-confidence wrapped label, not a numeric cell.
            prefix=root/f'crop-{page}-{dpi}'
            x=max(0,int(w['x']-w['width']/2-w['height']*1.17)); y=max(0,int(w['y']-w['height']*.19))
            width=int(w['width']+w['height']*3.75); height=max(12,int(w['height']*.64))
            run_command(['pdftoppm','-gray','-r',str(dpi),'-f',str(page),'-l',str(page),'-singlefile','-x',str(x),'-y',str(y),'-W',str(width),'-H',str(height),str(pdf),str(prefix)],15)
            raw=run_command(['tesseract',str(prefix)+'.pgm','stdout','--tessdata-dir',str(data),'-l','rus','--psm','7'],15).decode()
            return normalized(raw).strip(' ._—')
        d=page_values(read_page(pdf,data,root,page,dpi),name,year,months,retry_label=retry)
        for k,vals in d.items():
            found[k].extend([dict(v,page=page) if v is not None else None for v in vals])
    return {k:v[0] for k,v in found.items() if len(v)==1 and v[0] is not None}


def consensus(a,b):
    fields={}
    for k in ('cfo','signed_purchases'):
        if k not in a or k not in b or a[k]!=b[k]:continue
        fields[k]=a[k]
    if len(fields)!=2:return None
    if max(fields['signed_purchases']['value'],fields['signed_purchases']['prior'])>0:return None
    return fields


def extract_pdf(raw,source,record,name,data):
    if sha256(raw).hexdigest()!=source['sha256']:raise ValueError('archive revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=record['pdf_sha256']:raise ValueError('PDF revision')
    if sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model revision')
    if record.get('months') not in (3,6,9) or type(record.get('year')) is not int:raise ValueError('interim only')
    if not name or len(name)<4:raise ValueError('issuer alias missing')
    with TemporaryDirectory() as tmp:
        root=Path(tmp);path=root/'report.pdf';path.write_bytes(pdf)
        pages=discover(path,data,root)
        if not pages:return dict(status='no_header',pages=[])
        a=pass_values(path,data,root,pages,name,record['year'],record['months'],200)
        b=pass_values(path,data,root,pages,name,record['year'],record['months'],300)
        fields=consensus(a,b)
        if fields is None:return dict(status='unresolved',pages=pages,pass_200=a,pass_300=b)
        obs=record.get('observations',{})
        for k,metric in [('cfo','cfo'),('signed_purchases','combined')]:
            v=fields[k]
            if metric in obs and (obs[metric]['value']!=v['value'] or obs[metric].get('prior',v['prior'])!=v['prior'] or obs[metric]['scale']!=3 or obs[metric]['currency']!='RUB'):
                return dict(status='archive_conflict',pages=pages)
        if 'cash_capex' in obs and (obs['cash_capex']['value']!=-fields['signed_purchases']['value'] or obs['cash_capex']['scale']!=3 or obs['cash_capex']['currency']!='RUB'):
            return dict(status='archive_conflict',pages=pages)
        fcf=fields['cfo']['value']+fields['signed_purchases']['value']
        return dict(status='two_render_candidate',pages=pages,fields=fields,fcf_proxy=fcf,prior_fcf_proxy=fields['cfo']['prior']+fields['signed_purchases']['prior'])


def fetch(source, directory):
    url=source['url']
    if not SOURCE.fullmatch(url) or not re.fullmatch('[a-f0-9]{64}',source['sha256']):raise ValueError('unsupported source')
    file=directory/(source['sha256']+'.raw')
    def download():
        with urlopen(url,timeout=25) as response:
            if not SOURCE.fullmatch(response.geturl()):raise ValueError('unexpected redirect')
            return response.read(LIMIT+1)
    return acquire(source['sha256'],LIMIT,file,download,role=directory.name)


def candidates(state,paper,limit,today=None):
    today=today or date.today()
    if paper.get('research_only') is not True or paper.get('trading_enabled') is not False:raise ValueError('paper only')
    from decimal import Decimal as D
    holdings=defaultdict(lambda:D(0))
    for p in paper['book']['positions'].values():holdings[p['issuer']]+=abs(D(str(p['qty'])))*D(str(p['mark']))
    rows=state['progress'];latest={}
    for key,r in rows.items():
        if r.get('issuer') not in holdings or r.get('months') not in (3,6,9) or type(r.get('year')) is not int:continue
        k=(r['year'],r['months'])
        if not 0<=(today-date(k[0],k[1],monthrange(*k)[1])).days<=210:continue
        old=latest.get(r['issuer'])
        if old is None or k>old[0]:latest[r['issuer']]=(k,[key])
        elif k==old[0]:old[1].append(key)
    out=[]
    for issuer,(_,ks) in sorted(latest.items(),key=lambda x:(-holdings[x[0]],x[0])):
        if len(ks)!=1:continue
        k=ks[0];r=rows[k]
        if ('source' in r and 'pdf_sha256' in r and not {'cfo','cash_capex'}<=r.get('observations',{}).keys()):out.append(k)
    return out[:limit]


def result_path(cache,r,name):
    return cache/(sha256(json.dumps([r.get('source'),r.get('pdf_sha256'),r.get('year'),r.get('months'),name,r.get('observations',{}),MODEL_SHA,sha256(Path(__file__).read_bytes()).hexdigest()],sort_keys=True).encode()).hexdigest()+'.json')


def cache_is_current(path,now):
    if not path.exists():return False
    try:
        r=json.loads(path.read_text())
        return r.get('status') in ('no_header','unresolved','archive_conflict','two_render_candidate') or (r.get('status')=='blocked' and now-datetime.fromisoformat(r['checked_at'])<timedelta(days=1))
    except (ValueError,TypeError,KeyError):return False


def main():
    p=argparse.ArgumentParser()
    for k in ('state','data','output','cache'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--paper',type=Path);p.add_argument('--keys',nargs='*');p.add_argument('--limit',type=int,default=3)
    a=p.parse_args();state=json.loads(a.state.read_text())
    if not 1<=a.limit<=6:raise ValueError('document limit')
    names={r['issuer']:r.get('name') for r in state['index']}
    a.cache.mkdir(parents=True,exist_ok=True);start=monotonic();now=datetime.now(timezone.utc);rows=[];cached=[]
    if a.keys is not None:
        keys=a.keys
        if len(keys)>a.limit or len(set(keys))!=len(keys):raise ValueError('document limit or duplicate')
    else:
        keys=[]
        for k in candidates(state,json.loads(a.paper.read_text()),1000):
            r=state['progress'][k];dest=result_path(a.cache,r,names.get(r['issuer']))
            if cache_is_current(dest,now):cached.append(dict(key=k,ticker=r['ticker'],**json.loads(dest.read_text())))
            elif len(keys)<a.limit:keys.append(k)
    def save():
        out=dict(research_only=True,trading_enabled=False,method='same OCR engine, two renders; separate source review still required',rows=rows,cached_rows=cached,checked_at=now.isoformat())
        a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
    save()
    for key in keys:
        if monotonic()-start>300:break
        r=state['progress'][key];src=r.get('source',{})
        row=dict(key=key,ticker=r.get('ticker'),issuer=r.get('issuer'),source=src,pdf_sha256=r.get('pdf_sha256'),currency='RUB',scale=3,year=r.get('year'),months=r.get('months'),approved=False,eligible=False,perimeter_verified=False)
        dest=result_path(a.cache,r,names.get(r['issuer']))
        try:
            if r.get('approved') is not False or r.get('eligible') is not False:raise ValueError('unexpected approval')
            if cache_is_current(dest,now):result=json.loads(dest.read_text());row['cached']=True
            else:
                # Store only bounded JSON in the persistent cache, not downloaded PDFs.
                with TemporaryDirectory() as tmp:
                    result=extract_pdf(fetch(src,Path(tmp)),src,r,names.get(r['issuer']),a.data)
        except (ValueError,KeyError,OSError,subprocess.SubprocessError) as e:result=dict(status='blocked',error=type(e).__name__+': '+str(e)[:120])
        result.update(checked_at=now.isoformat(),approved=False,eligible=False,perimeter_verified=False)
        tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(result,ensure_ascii=False));tmp.replace(dest)
        row.update(result);rows.append(row);print(row['ticker'],row['status'],row.get('fields'),row.get('error'),flush=True);save()
    print('OCR RESEARCH',len(rows),'new or explicit',len(cached),'cached',sum(r.get('status')=='two_render_candidate' for r in rows+cached),'candidates')


if __name__=='__main__':main()
