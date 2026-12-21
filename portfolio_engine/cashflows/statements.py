"""Extract annual statement evidence from bounded ZIP/PDF documents."""
from hashlib import sha256
from io import BytesIO
import re
import subprocess
from zipfile import ZipFile


def unpack_pdf(raw):
    fmt=None
    if raw.startswith(bytes.fromhex("377abcaf271c")):
        fmt="7zip"
    elif raw.startswith(b"Rar!\x1a\x07\x01"):
        fmt="rar5"
    elif raw.startswith(b"PK"):
        with ZipFile(BytesIO(raw)) as z:
            if any(m.compress_type==9 for m in z.infolist()):
                from tempfile import NamedTemporaryFile
                if len(z.infolist())!=1 or not z.infolist()[0].filename.lower().endswith(".pdf"):
                    raise ValueError("ambiguous Deflate64")
                size=z.infolist()[0].file_size
                if not 0<size<=45_000_000:
                    raise ValueError("oversized Deflate64")
                with NamedTemporaryFile() as tmp:
                    tmp.write(raw)
                    tmp.flush()
                    with subprocess.Popen(["timeout","20","unzip","-p",tmp.name],stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL) as proc:
                        raw=proc.stdout.read(size+1)
                        if len(raw)!=size:
                            proc.kill()
                            raise ValueError("Deflate64 size")
                        if proc.wait(timeout=22):
                            raise ValueError("Deflate64 CRC")
    if fmt:
        try:
            import libarchive
            from libarchive.exception import ArchiveError
        except ImportError as exc:
            raise RuntimeError("libarchive-c missing") from exc
        pdf=None
        try:
            with libarchive.memory_reader(bytes(raw),format_name=fmt) as archive:
                for i,entry in enumerate(archive):
                    if i>=30:
                        raise ValueError("archive member limit")
                    name=entry.pathname or ""
                    if isinstance(name,bytes):
                        name=name.decode("utf8","replace")
                    if not name.lower().endswith(".pdf"):
                        continue
                    if pdf is not None or not entry.isfile or not 0<entry.size<=45_000_000:
                        raise ValueError("ambiguous or oversized archive")
                    pdf=bytearray()
                    for block in entry.get_blocks():
                        pdf.extend(block)
                        if len(pdf)>entry.size:
                            raise ValueError("archive size mismatch")
        except ArchiveError as exc:
            raise ValueError(fmt+" rejected") from exc
        raw=bytes(pdf or b"")
    if raw.startswith(b"PK"):
        with ZipFile(BytesIO(raw)) as archive:
            members=archive.infolist()
            pdfs=[m for m in members if m.filename.lower().endswith(".pdf")]
            if len(pdfs)==2:
                # Select a unique Russian-language copy or exclude an explicit reference appendix.
                pdfs=[m for m in pdfs if not re.search(r"справочная информация|[-_]eng[-_]|[-_]e\.pdf$",m.filename,re.I)]
            if len(members)>30 or len(pdfs)!=1 or pdfs[0].file_size>45_000_000:
                raise ValueError("ambiguous or oversized archive")
            raw=archive.read(pdfs[0])
    if not raw.startswith(b"%PDF-") or len(raw)>45_000_000:
        raise ValueError("invalid PDF")
    return raw


def pdf_pages(raw):
    raw=unpack_pdf(raw)
    out=subprocess.run(["pdftotext","-layout","-f","1","-l","32","-","-"],
                       input=raw,capture_output=True,timeout=25,check=True)
    if len(out.stdout)>5_000_000:
        raise ValueError("oversized text")
    return sha256(raw).hexdigest(),out.stdout.decode("utf8").replace("\xa0"," ").split("\f")


def normalized(text):
    return " ".join(text.lower().replace("ё","е").split())


def amount(cell):
    if not re.fullmatch(r"(?:\(\s*)?(?:\d{1,3}(?:[ ,']\d{3})+|\d+)(?:\s*\))?",cell):
        raise ValueError("ambiguous amount")
    if cell.startswith("(")!=cell.endswith(")"):
        raise ValueError("broken negative")
    return int(re.sub(r"\D","",cell))*(-1 if cell.startswith("(") else 1)


def columns(line,n):
    cells=re.split(r"\s{2,}",line.strip())
    if len(cells)<n:
        raise ValueError("missing columns")
    return [amount(c) for c in cells[-n:]]


def ras(pages,inn,year):
    ids=re.findall(r"\bинн\s*:?\s*(\d{10})\b",normalized(" ".join(pages)))
    if not ids or ids[0]!=inn:
        raise ValueError("issuer INN")
    forms=[i for i,p in enumerate(pages) if "по окуд 0710005" in normalized(p)]
    if len(forms)!=1:
        raise ValueError("form 0710005")
    i=forms[0]
    h=normalized(pages[i])[:650]
    if ("отчет о движении денежных средств" not in h or
            re.findall(r"\b20\d\d\b",h)[-2:]!=[str(year),str(year-1)]):
        raise ValueError("RAS period")
    units=re.findall(r"единица измерения:? ((?:тыс\.?\s*|млн\.?\s*)?руб\.?) по океи (\d{3})\b",h)
    if len(units)!=1 or len(re.findall("океи",h))!=1:
        raise ValueError("OKEI absent or ambiguous")
    unit,code=units[0]
    expected,scale={"руб":("383",0),"тысруб":("384",3),"млнруб":("385",6)}[re.sub(r"[ .]","",unit)]
    if code!=expected:
        raise ValueError("OKEI conflict")
    text=pages[i]
    if i+1<len(pages) and "0710005" in pages[i+1][:140]:
        text+="\n"+pages[i+1]
    result=dict(page=i+1,unit=unit,okei=code,scale=scale,currency="RUB",inn=inn)
    for row,label in (("4100","сальдо денежных потоков от текущих операций"),("4221","внеоборотных активов")):
        matches=list(re.finditer(r"(?<!\S)"+row+r"\s+([^\n]+)",text))
        if len(matches)!=1:
            raise ValueError("row "+row)
        m=matches[0]
        if label not in normalized(text[max(0,m.start()-260):m.end()+210]):
            raise ValueError("label "+row)
        values=re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", m[1]))
        result[row]=columns(values.replace(") (",")  ("),2)[0]
    if result["4221"]>0:
        raise ValueError("payment sign")
    result.update(fcf_proxy=result["4100"]+result["4221"],method="0710005: 4100 + signed 4221")
    return result


def ifrs(pages,name,year):
    intro=normalized(" ".join(pages[:10]))
    alias={"мтс":"мобильные телесистемы","фск - россети":"федеральная сетевая компания"}.get(normalized(name),normalized(name))
    if len(alias)<4 or not re.search(r"(?<!\w)"+re.escape(alias)+r"(?!\w)",intro):
        raise ValueError("group name")
    if not re.search(r"мсфо|международн\w+ стандарт\w+ финансовой отчетности",intro):
        raise ValueError("IFRS evidence")
    found=[]
    for i,p in enumerate(pages):
        h=normalized(p)[:400]
        if not re.search(r"консолидированн\w+ отчет[ы]? о движении денежных средств",h[:230]):
            continue
        if not re.search(rf"31 декабря.{{0,70}}{year}|за {year} год",h) or re.search(r"месяц|квартал|полугоди",h):
            continue
        yrs=re.findall(r"\b20\d\d\b",h)
        if yrs and yrs[0]==str(year) and len(yrs)>1 and yrs[1]==yrs[0]:
            yrs=yrs[1:]
        if yrs[:2]!=[str(year),str(year-1)]:
            continue
        units=re.findall(r"(миллионах|млн\.?|тысячах|тыс\.?) (?:российских )?руб(?:лей|\.)?\b",h)
        usd=h.count("млн долл. сша")
        if usd==2 and not units and not re.search(r"руб|евро",h):
            unit,scale,currency="млн долл. США",6,"USD"
        elif len(units)==1 and not re.search(r"долл|евро",h):
            unit,scale,currency=units[0]+" руб",3 if units[0].startswith("т") else 6,"RUB"
        else:
            continue
        # Some issuers repeat the complete header on the next page.
        last=i
        if i+1<len(pages) and "инвестиционная деятельность" in normalized(pages[i+1])[:380]:
            following=pages[i+1]
            prefix=normalized(following).split("инвестиционная деятельность")[0]
            if "инвестиционная деятельность" in following.lower() and prefix==normalized(p).split("операционная деятельность")[0] and "операционная деятельность" in normalized(p):
                footer=re.split(r"(?im)^\s*показатели консолидированного отчета",p)[0]
                footer=re.sub(r"\n\s*\d{1,2}\s*$","",footer)
                p=footer+"\n"+following[following.lower().index("инвестиционная деятельность"):]
                last=i+1
        lines=[l.strip().lower().replace("ё","е") for l in p.splitlines() if l.strip()]
        for j,line in enumerate(lines):
            if j<3 or not re.match(
                r"(?:(?:движение денежных средств|денежные потоки) (?:от |по )?|использованные в )?инвестиционн",line
            ):
                continue
            end=j-1
            if lines[end].startswith("чистые денежные средства,") and not re.search(r"\d",lines[end]):
                end-=1
            k=end if re.search(r"\d",lines[end]) else end-1
            previous=lines[k-1] if not re.search(r"\d",lines[k-1]) else ""
            label=re.split(r"\s{2,}",lines[k])[0] if re.match("[а-я]",lines[k]) else ""
            continuation=lines[end] if end!=k and lines[end].startswith("деятельност") else ""
            context=normalized(" ".join([previous,label,continuation]))
            if not re.search(r"денежн.{1,80}операционной деятельности",context) or "до уплаты" in context:
                continue
            n=3 if yrs[2:3]==[str(year-2)] else 2
            if len(re.split(r"\s{2,}",lines[k]))!=n+bool(label):
                raise ValueError("ambiguous CFO columns")
            cfo,prior=columns(lines[k],n)[:2]
            result=dict(page=i+1,last_page=last+1,cfo=cfo,previous_cfo=prior,scale=scale,unit=unit,currency=currency,
                        disclosure="abridged" if re.search("раскрываем|обобщенн",h) else "unclassified",
                        method="Net operating cash flow before investing section",label=context)
            purchases={}
            previous={}
            for item in lines[j+1:]:
                if "финансовой деятельности" in item or "инвестиционной деятельности" in item:
                    break
                m=re.match(r"приобретени[ея] (?:объектов )?(основных средств и нематериальных активов|основных средств|нематериальных активов)(?=\s|$)",item)
                if not m:
                    continue
                key="combined" if " и " in m[1] else "ppe" if "основных" in m[1] else "intangibles"
                cells=re.split(r"\s{2,}",item[m.end():].strip())
                if (key in purchases or len(cells)<n or
                    (len(cells)>n and not (len(cells)==n+1 and cells[0].isdigit()))):
                    purchases={}
                    break
                try:
                    cash,old=columns(item[m.end():],n)[:2]
                except ValueError:
                    purchases={}
                    break
                if cash>0 or old>0:
                    purchases={}
                    break
                purchases[key]=cash
                previous[key]=old
            result["signed_purchases"]=purchases
            if set(purchases) in ({"combined"},{"ppe","intangibles"}):
                result.update(fcf_proxy=cfo+sum(purchases.values()),
                              previous_signed_purchases=previous,previous_fcf_proxy=prior+sum(previous.values()),
                              formula="CFO + signed cash purchases of PPE and intangibles")
            found.append(result)
            break
    if len(found)!=1:
        raise ValueError("ambiguous or missing IFRS cash flow")
    return found[0]
