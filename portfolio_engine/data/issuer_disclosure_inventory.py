"""Discover financial disclosure links on official indexes, without interpreting files."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
import codecs
import json
import re
import requests

SOURCES={
 "MTSS":("https://ir.mts.ru/investors/financial_center/financial_results",{"ir.mts.ru","storage.ir.mts.ru"}),
 "NVTK":("https://www.novatek.ru/ru/investors/results/",{"novatek.ru","www.novatek.ru"}),
 "PHOR":("https://www.e-disclosure.ru/portal/files.aspx?id=573&type=4",{"e-disclosure.ru","www.e-disclosure.ru"}),
 "PLZL":("https://polyus.com/ru/investors/results-and-reports/",{"polyus.com","www.polyus.com"}),
 "YDEX":("https://ir.yandex.ru/financial-releases",{"ir.yandex.ru","yastatic.net"}),
 "SBER":("https://www.sberbank.com/investor-relations/groupresults/msfo",{"www.sberbank.com","sberbank.com"}),
 "X5":("https://www.x5.ru/ru/investors/financial-and-operational-results/",{"www.x5.ru","x5.ru"}),
 "GMKN":("https://nornickel.ru/investors/disclosure/financials/",{"nornickel.ru","www.nornickel.ru"}),
}
TOPIC=re.compile(r"финансов|отч[её]тност|результат|мсфо|рсбу|financial|results|ifrs|report|quarter|операционн|производствен",re.I)
DOC=re.compile(r"\.(?:pdf|zip|xlsx|xls|docx?)(?:$|[?#])|fileload\.ashx",re.I)
PERIOD=re.compile(r"(?<!\d)20(?:2[0-9]|3[0-9])(?!\d)")
NOISE=re.compile(r"годов\w* отч[её]т|устойчив|esg|презентаци|дивиденд|аналитич|календар|политик|annual report|sustainability|presentation",re.I)
MAX_BYTES=8_000_000

def clean(s): return " ".join(s.split())
def safe_url(url,hosts):
    p=urlsplit(url)
    return p.scheme=="https" and p.hostname in hosts and p.username is None and p.password is None and p.port in (None,443)

class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.active=None; self.hidden=0; self.links=[]; self.visible=[]
    def handle_starttag(self,tag,attrs):
        if tag in {"script","style","noscript"}: self.hidden+=1
        if tag=="a" and not self.hidden:
            a=dict(attrs)
            self.active=[a.get("href") or "",a.get("title") or "",[]]
    def handle_data(self,data):
        if self.hidden: return
        self.visible.append(data)
        if self.active is not None: self.active[2].append(data)
    def handle_endtag(self,tag):
        if tag in {"script","style","noscript"} and self.hidden: self.hidden-=1
        if tag=="a" and self.active is not None:
            href,title,parts=self.active
            self.links.append((href,clean(" ".join(parts)) or clean(title)))
            self.active=None

def decode_html(raw,declared):
    # Some servers return malformed repeated Content-Type/charset values.
    candidates=[]
    if raw.startswith(codecs.BOM_UTF8): candidates.append("utf-8-sig")
    match=re.search(rb'charset\s*=\s*["\x27]?\s*([A-Za-z0-9._-]+)',raw[:8192],re.I)
    if declared and declared.lower()!="iso-8859-1":
        candidates.append(re.split(r'[,;\s]+',declared.strip())[0])
    if match: candidates.append(match.group(1).decode("ascii"))
    candidates.extend(["utf-8","cp1251"])
    for enc in dict.fromkeys(candidates):
        try: return raw.decode(enc,errors="strict")
        except (LookupError,UnicodeError): continue
    raise UnicodeError("Unable to decode HTML")

def fetch(url,hosts):
    # Bound redirects and bytes; only official HTTPS hosts, no credential forwarding.
    with requests.Session() as session:
        for _ in range(4):
            if not safe_url(url,hosts): raise ValueError("Non-allowlisted URL")
            with session.get(url,timeout=(8,15),stream=True,allow_redirects=False,
                             headers={"User-Agent":"IssuerDisclosureResearch/1.0","Accept":"text/html,application/xhtml+xml"}) as r:
                if r.status_code in (301,302,303,307,308):
                    url=urljoin(url,r.headers.get("Location",""))
                    continue
                if r.status_code!=200: raise RuntimeError("HTTP "+str(r.status_code))
                if "html" not in r.headers.get("Content-Type","").lower(): raise ValueError("Not HTML")
                chunks=[]; total=0
                for chunk in r.iter_content(65536):
                    total+=len(chunk)
                    if total>MAX_BYTES: raise ValueError("HTML too large")
                    chunks.append(chunk)
                raw=b"".join(chunks)
                return url,raw,decode_html(raw,r.encoding)
        raise ValueError("Redirect limit")

def scan(ticker,source,baseline_period):
    url,hosts=source
    now=datetime.now(timezone.utc).isoformat()
    out={"ticker":ticker,"index_url":url,"observed_at":now,"baseline_period_end":baseline_period,
         "status":"unavailable","candidates":[]}
    try:
        final,raw,html=fetch(url,hosts)
        parser=Links(); parser.feed(html); parser.close()
        visible=clean(" ".join(parser.visible))
        out.update(final_url=final,html_sha256=sha256(raw).hexdigest(),anchor_count=len(parser.links))
        if not TOPIC.search(visible) or len(visible)<200:
            out["status"]="unrecognized_or_script_rendered_index"
            return out
        found={}
        for href,title in parser.links:
            if not href or not title or href.startswith("#"): continue
            absolute=urljoin(final,href)
            if not safe_url(absolute,hosts): continue
            p=urlsplit(absolute)
            absolute=urlunsplit((p.scheme,p.netloc,p.path,p.query,""))
            if absolute==final: continue
            is_doc=bool(DOC.search(absolute))
            if not TOPIC.search(title) and not (is_doc and TOPIC.search(absolute)):
                continue
            if NOISE.search(title): continue
            years=sorted(set(PERIOD.findall(title+" "+p.path+" "+p.query)))
            if years and max(years)<baseline_period[:4]: continue
            if absolute not in found:
                found[absolute]={"url":absolute,"label":title[:300],"year_tokens":years,
                    "kind":"document_link" if is_doc else "possible_release_or_index",
                    "status":"unverified_link_not_new_report","period_end":None}
        out["candidates"]=list(found.values())[:150]
        out["candidate_count_before_cap"]=len(found)
        # HTML accessibility does not establish full disclosure coverage.
        out["status"]="index_observed" if found else "no_matching_links_or_dynamic_content"
        return out
    except (requests.RequestException,ValueError,RuntimeError,UnicodeError,LookupError) as e:
        out["error_type"]=type(e).__name__
        if isinstance(e,RuntimeError) and re.fullmatch(r"HTTP \d{3}",str(e)):
            out["http_error"]=str(e)
        return out

def main():
    baseline=json.loads(Path("portfolio_engine/data/research_baseline_2026_12_19.json").read_text())
    if baseline.get("research_only") is not True or baseline.get("trading_enabled") is not False:
        raise ValueError("Research baseline required")
    periods={p["ticker"]:p["report_period_end"] for p in baseline["profiles"]}
    if set(periods)!=set(SOURCES): raise ValueError("Universe mismatch")
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures={t:pool.submit(scan,t,SOURCES[t],periods[t]) for t in sorted(SOURCES)}
        rows=[]
        for t,f in futures.items():
            try: rows.append(f.result())
            except Exception as e:
                rows.append({"ticker":t,"index_url":SOURCES[t][0],
                    "observed_at":datetime.now(timezone.utc).isoformat(),
                    "baseline_period_end":periods[t],"status":"unavailable",
                    "error_type":type(e).__name__,"candidates":[]})
    report={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
        "baseline_as_of":baseline["as_of"],"financial_baseline_updated":False,"rows":rows,
        "limitations":["Initial inventory, not change detection. HTML links are not verified filings.",
            "No document contents downloaded. Reporting periods and accounting basis are not inferred from link dates.",
            "Dynamic pages, pagination, missing labels and inaccessible hosts can reduce coverage.",
            "An absent link does not establish absence of a new report. No external AI or trade actions."]}
    Path("issuer_disclosure_inventory.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Инвентаризация официальных раскрытий","Срез: "+report["observed_at"],
           "Первичная карта ссылок; не доказательство новых отчётов.","| Эмитент | Статус | Ссылки |","|---|---|---:|"]
    for row in rows:
        t=row["ticker"]
        print("DISCLOSURE_INDEX",t,row["status"],row.get("anchor_count",0),len(row["candidates"]),row.get("error_type",""))
        lines.append("| "+t+" | "+row["status"]+" | "+str(len(row["candidates"]))+" |")
        for c in row["candidates"][:5]:
            print("DISCLOSURE_LINK",t,json.dumps(c,ensure_ascii=False))
    lines+=["","## Ограничения"]+["- "+s for s in report["limitations"]]
    Path("issuer_disclosure_inventory.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("DISCLOSURE_COVERAGE",len(rows),sum(r["status"]=="index_observed" for r in rows),sum(len(r["candidates"]) for r in rows))
    if not any(r["status"]=="index_observed" for r in rows): raise SystemExit("No usable index")
if __name__=="__main__":
    main()
