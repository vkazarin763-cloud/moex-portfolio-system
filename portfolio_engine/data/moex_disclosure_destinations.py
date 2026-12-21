"""Discover disclosure destinations published in official MOEX security cards."""
import json,re,time
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode,urlsplit,parse_qs
from portfolio_engine.data.issuer_disclosure_inventory import fetch,Links,clean

HOSTS={"www.moex.com","moex.com"}
BASE="https://www.moex.com/ru/listing/securities-cards.aspx"
INN_LABEL=r"ИНН\s*\(при наличии\)\s*([0-9]{10,12})(?!\d)"
ISIN_LABEL=r"Международный код\s*\(номер\)\s*идентификации ценных бумаг\s*\(ISIN\)\s*\(при наличии\)\s*([A-Z0-9]{12})(?![A-Z0-9])"
DISC_LABEL="Адрес страницы распространителя информации для раскрытия информации"
ISSUER_LABEL="Адрес страницы в сети интернет для раскрытия информации"

def parse_card(html,inn,isin):
    parser=Links()
    parser.feed(html)
    parser.close()
    visible=clean(" ".join(parser.visible))
    if re.findall(INN_LABEL,visible,re.I)!=[inn] or re.findall(ISIN_LABEL,visible,re.I)!=[isin]:
        return {"status":"identity_not_confirmed","interfax_ids":[]}
    # Restrict to the labeled disclosure fields, not footer, news, or unrelated links.
    section=visible.partition(ISSUER_LABEL)[2]
    section=section.split("Под Регистрационным номером",1)[0][:2000]
    published_ids=set()
    for match in re.finditer(r"https?://(?:www\.)?e-disclosure\.ru/portal/company\.aspx\?id\s*=\s*(\d+)(?!\d)",section,re.I):
        if int(match.group(1))>0: published_ids.add(int(match.group(1)))
    if DISC_LABEL not in section:
        return {"status":"disclosure_field_missing","interfax_ids":[]}
    issuer_section=section.split(DISC_LABEL,1)[0].strip()
    websites=[]
    for url in re.findall(r"https?://[^\s<>]+",issuer_section):
        p=urlsplit(url)
        if p.hostname and not p.username and not p.password and p.port in (None,80,443):
            websites.append(url)
    return {"status":"interfax_candidate" if len(published_ids)==1 else "disclosure_destination_ambiguous_or_missing",
            "interfax_ids":sorted(published_ids),"issuer_websites":sorted(set(websites)),
            "identity_confirmed_on_moex_card":True,
            "ifrs_index_candidates":[f"https://www.e-disclosure.ru/portal/files.aspx?id={x}&type=4" for x in sorted(published_ids)] if len(published_ids)==1 else []}

def main():
    raw=Path("issuer_identity_candidates.json").read_bytes()
    queue_raw=Path("ifrs_source_queue.json").read_bytes()
    i,q=json.loads(raw),json.loads(queue_raw)
    for d in (i,q):
        if d.get("research_only") is not True or d.get("trading_enabled") is not False: raise ValueError("Research only")
    if q["identity_sha256"]!=sha256(raw).hexdigest(): raise ValueError("Identity hash mismatch")
    instruments={r["secid"]:r for r in i["instruments"]}
    rows=[]
    # Prioritize no-RAS sources, then listing level; pilot only.
    pending=sorted((r for r in q["rows"] if r["status"]=="source_discovery_required"),
        key=lambda r:(r["ras_status"]=="reports_found",min(instruments[t]["listlevel"] for t in r["tickers"]),r["issuer_key"]))
    for group in pending[:20]:
        inn=group["issuer_key"].split(":",1)[1]
        share=min((instruments[t] for t in group["tickers"]),key=lambda x:(x["listlevel"],x["secid"]))
        isin=share["isin"]
        if not re.fullmatch(r"[A-Z0-9]{12}",isin): raise ValueError("Invalid ISIN")
        url=BASE+"?"+urlencode({"code":isin})
        row={"issuer_key":group["issuer_key"],"tickers":group["tickers"],"isin":isin,"card_url":url,"status":"unavailable"}
        try:
            final,body,html=fetch(url,HOSTS)
            if urlsplit(final).path.lower()!=urlsplit(BASE).path.lower(): raise ValueError("Card path mismatch")
            row.update(parse_card(html,inn,isin))
            row["source_sha256"]=sha256(body).hexdigest()
        except Exception as e:
            row["error_type"]=type(e).__name__
            if isinstance(e,RuntimeError) and re.fullmatch(r"HTTP \d{3}",str(e)): row["http_error"]=str(e)
        rows.append(row)
        print("MOEX_CARD",",".join(row["tickers"]),row["status"],row.get("interfax_ids",[]),row.get("http_error",""),flush=True)
        if row.get("http_error") in ("HTTP 401","HTTP 403","HTTP 429"): break
        time.sleep(1)
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
      "identity_sha256":sha256(raw).hexdigest(),"queue_sha256":sha256(queue_raw).hexdigest(),"rows":rows,
      "limitations":["MOEX card links are official source candidates, not verified reports or current financial values.",
      "Interfax destination must independently match exact issuer INN before report ingestion. No access bypass."]}
    Path("moex_disclosure_destinations.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    print("MOEX_CARD_COVERAGE",len(pending),len(rows),json.dumps(dict(Counter(r["status"] for r in rows))),flush=True)
if __name__=="__main__": main()
