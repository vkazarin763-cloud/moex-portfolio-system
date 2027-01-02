"""Once, public disclosure only. Output selected public table lines, never PDF."""
import re,time,sys,json,subprocess
from pathlib import Path
from http.client import HTTPSConnection
from hashlib import sha256
from portfolio_engine.cashflows.statements import unpack_pdf
from short_direction.filing_sample import cohort

seen=set()
for t,(d,_) in cohort(json.loads(Path(sys.argv[1]).read_bytes())["rows"]).items():
    path=d["url"].removeprefix("https://www.e-disclosure.ru")
    assert re.fullmatch(r"/portal/FileLoad\.ashx\?Fileid=\d+",path) and path not in seen and len(seen)<11
    seen.add(path)
    time.sleep(1)
    try:
        c=HTTPSConnection("www.e-disclosure.ru",timeout=15)
        c.request("GET",path)
        with c.getresponse() as r:
            print("DOC",t,r.status)
            if r.status in (403,429,503): break
            if r.status!=200: continue
            raw=r.read(45000001)
        assert sha256(raw).hexdigest()==d["source_sha256"]
        pdf=unpack_pdf(raw)
        assert sha256(pdf).hexdigest()==d["pdf_sha256"]
        pages=subprocess.run(["pdftotext","-layout","-f","1","-l","28","-","-"],input=pdf,capture_output=True,timeout=25,check=True).stdout.decode().split("\f")
        print("DOC",t,"MATCH",d["source_sha256"]," ".join(pages[0].split())[:186])
        for n,page in enumerate(pages,1):
            lines=[re.sub(r'\s{2,}',' | ',x.strip().replace("\xa0"," ")) for x in page.splitlines()]
            if not any(re.search(r'выручк|операционн.*(?:деятельн|прибыл|убыт)|прибыл.*операционн|процентные расходы',l,re.I) and re.search('[0-9]',l) for l in lines): continue
            if not any('2025' in l for l in lines): continue
            for l in lines:
                if re.search(r'2024|пересчита|млн|тыс\.|тысяч|миллион|выручк|операционн|чистые денежные|потоки денежных|процентные расход|финансовые расход|проценты уплачен|деятельности .*?[0-9]|прибыль за год|убыток за год',l,re.I) and len(l)<178:
                    print("ROW",t,n,l)
    except Exception as e:
        print("DOC",t,"STOPFILE",type(e).__name__)
