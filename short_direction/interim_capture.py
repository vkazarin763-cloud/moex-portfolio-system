"""One-time capture of public metadata and selected lines for human review."""
from urllib.parse import urlsplit,urljoin
from http.client import HTTPSConnection
from datetime import datetime,timezone
from hashlib import sha256
import subprocess as sp
import re,html
urls={
  "MSNG": "https://www.mosenergo.ru/d/textpage/ce/206/fs_me_2609ru.pdf",
  "MSDATE": "https://www.mosenergo.ru/press/news/2026/11/813/",
  "SELG": "https://seligdar.ru/upload/investors/results-and-reports/Seligdar_9M2026_IFRS_rus.pdf",
  "PRMD": "https://promomed.pro/novosti/rezultaty-promomed-za-1-polugodie-2026-operezhayushchiy-rost-i-liderstvo-vyruchka-i-ebitda-76-podtverzhdenie-prognoza-na-2026-god/",
  "PR9": "https://promomed.pro/novosti/promomed-anonsiruet-silnoe-zavershenie-goda-vyruchka-za-9-mes-113-prognoz-po-godovoy-vyruchke-uvelichen-do-70/",
  "PHINDEX": "https://www.phosagro.ru/ori/phosagro/godovaya-i-promezhutochnaya-bukhgalterskaya-otchetnost-obshchestva/"
}
seen=set()

def pdf(key,b):
    pages=sp.run(['pdftotext','-layout','-f','1','-l','48','-','-'],input=b,capture_output=True,timeout=20).stdout.decode().split('\f')
    for n,page in enumerate(pages,1):
        if n<10 and len(page.strip())<50:
            try:
                png=sp.run(['pdftoppm','-f',str(n),'-l',str(n),'-singlefile','-scale-to','1950','-png','-'],input=b,capture_output=True,timeout=20).stdout
                page=sp.run(['tesseract','stdin','stdout','-l','rus+eng','--psm','6'],input=png,capture_output=True,timeout=30).stdout.decode()
                print('OCR',key,n)
            except Exception: continue
        if n==1: print('TITLE',key,' '.join(page.split())[:165])
        hits=0
        for line in page.splitlines():
            line=" ".join(line.split())
            if re.search(r'выручка|операционн.*(?:прибыл|убыт|деятельност)|прибыл.*операцион|процентн.*расход|расход.*процент|проценты уплач|финансовые расход|финансовые затраты|пересчит|пересмотр|IAS.? 34|чистые денежные средства|изменени.*политик|за девять месяцев|тыс\. руб|млн руб|дисконт.*\d|20 ноября|30 октября|расходы по займам|уплаченные проценты|^денежны.*деятельности',line,re.I) and len(line)<160 and hits<13:
                print('LINE',key,n,line)
                hits+=1

def get(k,url):
    u=urlsplit(url)
    assert u.scheme=="https" and u.netloc in {urlsplit(x).netloc for x in urls.values()} and url not in seen and len(seen)<8
    seen.add(url)
    with_connection=HTTPSConnection(u.hostname,timeout=18)
    try:
        with_connection.request("GET",u.path+("?"+u.query if u.query else ""))
        with with_connection.getresponse() as r:
            print("GET",k,r.status,flush=True)
            if r.status in (403,429,503): raise SystemExit()
            if r.status!=200: return
            b=r.read(35000001)
            if len(b)>35000000:return
    finally: with_connection.close()
    print("HASH",k,sha256(b).hexdigest(),datetime.now(timezone.utc).isoformat(),len(b),flush=True)
    if b.startswith(b'%PDF'): return pdf(k,b)
    s=b.decode('utf8','replace')
    def clean(x):
        return ' '.join(html.unescape(re.sub('<[^>]+>',' ',x)).split())
    if k=="PHINDEX":
        for m in re.finditer(r'<a\b[^>]*href=["\x27]([^"\x27]+)["\x27][^>]*>(.*?)</a>',s,re.I|re.S):
            href=html.unescape(m[1])
            if '.pdf' not in href.lower():continue
            title=clean(m[2])
            context=clean(s[max(0,m.start()-450):m.end()+450])
            if not re.search("2026|9m26",context+href,re.I):continue
            print("LINK",href[:150],title[:95],context[:125])
            if re.search("МСФО|IFRS|консолидир",title+' '+href,re.I) and re.search("9.мес|девять|9m|30.09|9месяц",title+' '+href,re.I) and re.search('2026|9m26',title+' '+href,re.I):
                return get("PHOR",urljoin(url,href))
        return
    plain=clean(re.sub(r'<(script|style)\b.*?</\1>','',s,flags=re.I|re.S))
    print('META',k,plain[:100])
    for v in list(re.finditer(r'13:31|02.11.2026|2 ноября 2026|31.08.2026|23.11.2026|22,8|40,6|1,8 млрд|операционной деятельности|IAS 34|31 августа 2026|23 ноября 2026',plain,re.I))[:12]:
        print("TEXT",k,plain[max(0,v.start()-62):v.end()+70])

for key,url in urls.items():
    try: get(key,url)
    except Exception as e: print('FAILFILE',key,type(e).__name__)
