"""Exact-revision recovery of two difficult annual cash statements.

These are unapproved historical observations only. Special-purpose and limited
reporting are not comparable full IFRS, and cannot authorize a trade or TTM.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import subprocess
from .statements import columns, normalized, unpack_pdf
from .scans import MODEL

GMKN=('GMKN','INN:8401005730',2025,12)
UWGN=('UWGN','INN:7705522866',2025,12)
SOURCES={
 GMKN:('https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1911516',
       '7bc8054dc819884b1849657b91990c2b66ff6ab56ca85f4fab14d36632bd41cf',
       'fb9b1529ad2da3fbe5513ef6ba3629baa70e536e6d3258fcf428d55dd653d73a'),
 UWGN:('https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1923683',
       '33d3cbf8f84721b2328499d42cdb413811e397f2afe1888cd416e602dc66a5d3',
       '0876a6c18b07882a591d86294e0abc7e06b35c38b814419a084903232e36155d'),
}

def obs(value,page,label):
    return dict(value=value,scale=6,currency='RUB',page=page,label=label)

def cash_values(cfo,ppe,ints,page,*,combined=False,lease=None):
    if ppe>0 or ints>0:raise ValueError("cash payment sign")
    cap=-ppe-ints
    # The UWGN combined line includes OTHER non-current assets; do not
    # call it pure PPE. Keep its narrow reported meaning visible.
    label='purchase of property and other non-current assets' if combined else 'purchase of PPE'
    out=dict(cfo=obs(cfo,page,'net operating cash flow'),cash_capex=dict(value=cap,scale=6,currency='RUB',method='negative sum of reported purchase rows'),
             fcf_proxy=dict(value=cfo-cap,scale=6,currency='RUB',method='cfo - reported purchase rows'))
    if combined:
        out['ppe_and_other_noncurrent_assets']=obs(ppe,page,label)
    else:out['ppe']=obs(ppe,page,label)
    out['intangibles']=obs(ints,page,'purchase of intangible assets')
    if lease is not None:
        if lease>0:raise ValueError('lease payment sign')
        out['lease_principal']=obs(lease,13,'repayment of lease liabilities')
        out['after_purchases_and_lease_principal']=dict(value=cfo-cap+lease,scale=6,currency='RUB',method='cfo - reported purchases + signed lease principal')
    return out

def gmkn_page(text):
    h=normalized(text[:550])
    if not all(x in h for x in ('норильский никель','раскрываемый консолидированный отчет о движении денежных средств','в миллионах российских рублей','31 декабря 2025, 2024 и 2023')):
        raise ValueError('GMKN statement scope/identity/units')
    lines=text.splitlines()
    headers=[l for l in lines[:14] if re.split(r'\s{2,}',l.strip())[-3:]==['2025','2024','2023']]
    if len(headers)!=1:raise ValueError('GMKN three-year column heading')
    def find(label,previous=None):
        hits=[]
        for i,l in enumerate(lines):
            if normalized(re.split(r'\s{2,}',l.strip())[0])!=label:continue
            if previous is not None and (i==0 or normalized(lines[i-1])!=previous):continue
            hits.append(columns(l,3))
        if len(hits)!=1:raise ValueError('GMKN row '+label)
        return hits[0]
    before=find('операционной деятельности','денежные средства, полученные от')
    cfo=find('операционной деятельности, нетто','денежные средства, полученные от')
    tax=find('налог на прибыль уплаченный')
    ppe=find('приобретение основных средств')
    ints=find('приобретение нематериальных активов')
    if any(a+b!=c for a,b,c in zip(before,tax,cfo)) or any(x>0 for x in ppe+ints):
        raise ValueError('GMKN cash arithmetic')
    return cash_values(cfo[0],ppe[0],ints[0],9),dict(years=[2025,2024,2023],cfo=cfo,ppe=ppe,intangibles=ints)

def compact(text):
    return re.sub(r'[^а-яa-z0-9]','',text.casefold().replace('ё','е'))

def ocr_line(text,label,expected,negative=False,alternatives=()):
    hits=[l for l in text.splitlines() if compact(l).startswith(label)]
    if len(hits)!=1:raise ValueError('UWGN missing/ambiguous row '+label)
    line=hits[0].replace('{','(').replace('}',')')
    # Both expected numeric columns are the reviewed exact value sequence.
    digits=''.join(re.findall(r'[0-9]',line))
    candidates=[''.join(str(abs(x)) for x in e) for e in (expected,)+tuple(alternatives)]
    if digits not in candidates:raise ValueError('UWGN reviewed digits mismatch '+label)
    # This applies to selected plain-label rows, all with both values of the
    # same sign. Lease notes are handled by a separate exact matcher below.
    if negative:
        if not (line.count('(')==line.count(')')==2):raise ValueError('UWGN negative rows')
    elif '(' in line or ')' in line:
        raise ValueError('UWGN unexpected sign')
    return expected[0]

def uwgn_pages(cash,finance):
    for text in (cash,finance):
        h=compact(text[:450])
        if not all(x in h for x in ('объединеннаявагоннаякомпания','движенииденежныхсредствспециальногоназначения','31декабря2025','миллионахроссийскихрублей','2024год','2025год')):
            raise ValueError('UWGN special-purpose title/identity')
    # Statement prints cumulative annual 2025 then restated 2024. The
    # 2024 pre-tax subtotal differs between OCR views; only 2025 is used.
    cfo=ocr_line(cash,'чистыеденежныесредстваполученныеотоперационнойдеятельности',[3659,7195])
    before=ocr_line(cash,'денежныесредстваполученныеотоперационнойдеятельности',[2697,17221],alternatives=([2697,27221],))
    tax_return=ocr_line(cash,'возвратналоганаприбыль',[30,243])
    # Zero in the prior column is printed as a dash; no prior value inferred.
    vat_return=ocr_line(cash,'возвратндс',[6522])
    tax=ocr_line(cash,'налогнаприбыльуплаченный',[-5445,-7763],negative=True)
    interest=ocr_line(cash,'финансовые расходы уплаченные'.replace(' ',''),[-145,-2506],negative=True)
    if before+tax_return+vat_return+tax+interest!=cfo:raise ValueError('UWGN operating cash arithmetic')
    lines=cash.splitlines()
    loc=[i for i,l in enumerate(lines[:-1]) if compact(l).startswith('выплатывсвязисприобретениемосновныхсредствипрочихвнеоборотных') and compact(lines[i+1]).startswith('активов')]
    if len(loc)!=1:raise ValueError('UWGN combined purchase caption')
    ppe=ocr_line(lines[loc[0]+1],'активов',[-2574,-857],negative=True)
    ints=ocr_line(cash,'приобретениенематериальныхактивов',[-223,-402],negative=True)
    lease_lines=[l.replace('{','(').replace('}',')') for l in finance.splitlines() if compact(l).startswith('погашениеобязательствпоаренде')]
    if len(lease_lines)!=1 or ''.join(re.findall(r'[0-9]',lease_lines[0]))!='15130156' or lease_lines[0].count('(')!=3 or lease_lines[0].count(')')!=3:
        raise ValueError('UWGN lease review')
    return cash_values(cfo,ppe,ints,12,combined=True,lease=-130)

def review(task,raw,pages,model):
    key=(task['ticker'],task['issuer'],task['year'],task['months'])
    if key not in SOURCES:return None
    url,rawhash,pdfhash=SOURCES[key]
    if task['url']!=url:return None
    if sha256(raw).hexdigest()!=rawhash or task.get('pdf_sha256')!=pdfhash:
        raise ValueError('exact reviewed annual source revision')
    if key==GMKN:
        values,comparison=gmkn_page(pages[8])
        return dict(values=values,comparison=comparison,method='native_exact_three_annual_columns',
                    identity='гмк норильский никель',issues=['limited reporting scope'])
    # Two independent raster resolutions, exact pinned OCR model and PDF.
    if sha256((model/'rus.traineddata').read_bytes()).hexdigest()!=MODEL:raise ValueError('OCR model hash')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=pdfhash:raise ValueError('UWGN PDF revision')
    results=[]
    with TemporaryDirectory() as td:
        root=Path(td);p=root/'report.pdf';p.write_bytes(pdf)
        for dpi in (220,300):
            texts=[]
            for n in (12,13):
                out=root/f'{n}-{dpi}'
                subprocess.run(['pdftoppm','-f',str(n),'-l',str(n),'-r',str(dpi),'-png','-singlefile',str(p),str(out)],capture_output=True,check=True,timeout=25)
                texts.append(subprocess.run(['tesseract',str(out)+'.png','stdout','--tessdata-dir',str(model),'-l','rus','--psm','6'],capture_output=True,check=True,timeout=35).stdout.decode())
            results.append(uwgn_pages(*texts))
    if results[0]!=results[1]:raise ValueError('UWGN OCR disagreement')
    return dict(values=results[0],method='two_render_exact_special_purpose_cash_rows',
                identity='объединенная вагонная компания',
                ocr=dict(model=MODEL,full_pages=[12,13],dpi=[220,300]),
                issues=['OCR requires independent review','special-purpose reporting scope','audit qualification observed','2024 restated comparative; OCR pre-tax subtotal conflict; only 2025 used'])
