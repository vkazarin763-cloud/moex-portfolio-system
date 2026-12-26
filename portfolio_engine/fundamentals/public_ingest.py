"""Read fixed public issuer URLs only. Never follow redirects or run page scripts."""
import argparse
import concurrent.futures
import hashlib
import json
from decimal import Decimal as D
from datetime import date, timedelta
from .forecast_registry import digest, parse_clock, strict_json
import re
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from .forecast_registry import atomic_new

SBER = "https://www.sberbank.com/ru/investor-relations/"
URLS = {
    "list": "https://www.novatek.ru/ru/press/releases/",
    "fy": "https://www.novatek.ru/ru/investors/events/?id_4=7511",
    "n9": "https://www.novatek.ru/ru/investors/events/?id_4=7923",
    "n1": "https://www.novatek.ru/ru/press/releases/index.php?from_4=1&id_4=7704&result_15=ok",
    "s11": "https://www.sberbank.ru/ru/sberpress/all/article?blockID=1303&lang=ru&newsID=0b8aa2b1-aa3a-48ad-8198-c06852bd084a",
    "s12": SBER+"ir/news/article?blockID=8&lang=ru&newsID=bb49424c-bb24-4af5-a954-8bb6a5f1057c&regionID=77&type=NEWS",
    "s9": SBER+"groupresults/rpbu/sber_results_october_9month_for_investors",
    "s10": SBER+"groupresults/rpbu/sber_results_10month_for_investors_november",
    "x5": "https://x5.ru/ru/news/x5-obyavlyaet-o-roste-vyruchki-na-13-0-v-3-kv-2026-g",
    "xpdf": "https://www.x5.ru/wp-content/uploads/2026/10/q3_2026_trading_update_rus.pdf",
    "gmkn": "https://nornickel.ru/news-and-media/press-releases-and-news/nornikel-obyavlyaet-itogi-proizvodstvennoy-deyatelnosti-za-9m-2026-g/",
}
HOSTS = {"www.novatek.ru", "www.sberbank.com", "www.sberbank.ru", "x5.ru", "www.x5.ru", "nornickel.ru"}
MAX = 5_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def allowed(url):
    parsed = urlsplit(url)
    if url not in URLS.values() or parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise ValueError("origin")


def download(url):
    allowed(url)
    deadline = time.monotonic()+25
    client = urllib.request.build_opener(NoRedirect())
    with client.open(url, timeout=10) as reply:
        if reply.status != 200 or reply.geturl() != url:
            raise ValueError("response")
        expected = "application/pdf" if url.endswith(".pdf") else "text/html"
        if reply.headers.get_content_type() != expected:
            raise ValueError("content type")
        buf = bytearray()
        while True:
            part = reply.read1(65536)
            if time.monotonic() > deadline or len(buf)+len(part) > MAX:
                raise ValueError("limit")
            if not part:
                return bytes(buf)
            buf.extend(part)


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hide = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hide = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hide = False

    def handle_data(self, data):
        if not self.hide:
            self.parts.append(data)


def extract(raw, pdf):
    if not 0 < len(raw) <= MAX:
        raise ValueError("size")
    if pdf:
        if not raw.startswith(b"%PDF-"):
            raise ValueError("pdf")
        data = subprocess.run(["pdftotext", "-f", "1", "-l", "3", "-layout", "-", "-"],
                              input=raw, capture_output=True, timeout=10, check=True).stdout.decode()
    else:
        parser = Text()
        parser.feed(raw.decode("cp1251" if b"windows-1251" in raw[:4000].lower() else "utf8"))
        data = " ".join(parser.parts)
    return " ".join(data.lower().split())


DATES = {"fy": ("2026-01-20", "20 января 2026"), "n1": ("2026-04-15", "15 апреля 2026"),
         "n9": ("2026-10-14", "14 октября 2026"), "x5": ("2026-10-16", "16 октября 2026"),
         "xpdf": ("2026-10-16", "16 октября 2026")}
SCOPE = "production_including_JV_share"
UNIT = "million_boe"
BOE = "млн баррелей нефтяного эквивалента (бнэ)"
LABEL = "всего углеводородов, млн бнэ"
TABLE = "добыча углеводородов с учетом доли в добыче совместных предприятий"


def require(text, *items):
    for item in items:
        if item not in text:
            raise ValueError("missing "+item)


def parse(key, text, retrieved):
    t = text.replace("ё", "е").replace(" ,", ",")
    published, stamp = DATES[key]
    if date.fromisoformat(published) > parse_clock(retrieved).date():
        raise ValueError("future publication")
    require(t, stamp)
    if key in ("xpdf", "x5"):
        require(t, "x5", "13,0%", "выручки", "3 кв. 2026", "30 сентября 2026")
        if not re.search(r"росте выручки на 13,0% в 3 кв\. 2026", t):
            raise ValueError("headline")
        return dict(published=published, ticker="X5", scope="preliminary_consolidated",
                    period="2026Q3", unit="pct_yoy", revenue_growth="13.0")
    require(t, "новатэк", "предварительные производственные показатели", TABLE)
    table = t.split(TABLE, 1)[1]
    row = dict(published=published, ticker="NVTK", scope=SCOPE, unit=UNIT, preliminary=True)
    if key == "fy":
        require(t, "в 2025 году добыча углеводородов составила 673 "+BOE)
        require(table, LABEL+" 673 667 0,9%")
        return dict(row, period="FY2025", production="673")
    if key == "n1":
        require(t, "первый квартал 2026", "в первом квартале добыча углеводородов составила 174,7 "+BOE)
        require(table, LABEL+" 174,7 169,1 3,3%")
        return dict(row, period="2026Q1", production="174.7", prior="169.1")
    require(t, "в третьем квартале добыча углеводородов составила 168,2 "+BOE,
            "за девять месяцев 2026 года добыча углеводородов составила 514,4 млн бнэ")
    require(table, "3 кв. 2026", "3 кв. 2025", "9 мес. 2026", "9 мес. 2025",
            "168,2 161,4 4,2% "+LABEL+" 514,4 498,1 3,3%",
            "природный газ, млрд куб. м 64,80 62,66 3,4%")
    return dict(row, period="9M2026", production="514.4", prior="498.1",
                growth_pct="3.3", q3="168.2", prior_q3="161.4", q3_growth_pct="4.2",
                gas_bcm="64.80", prior_gas_bcm="62.66")


def discover(raw):
    html = raw.decode("cp1251" if b"windows-1251" in raw[:4000].lower() else "utf8")
    links = re.findall(r'<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.I | re.S)
    ids = set()
    for path, label in links:
        match = re.search(r"[?&]id_4=(\d{1,8})(?:&|$)", path.replace("&amp;", "&"))
        if match and "производственные показатели" in " ".join(label.lower().split()):
            ids.add(match[1])
    if not ids:
        raise ValueError("no production releases")
    return sorted(ids)


def inspect(key):
    url = URLS[key]
    row = dict(key=key, url=url, status="unavailable")
    try:
        raw = download(url)
        row.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest(), status="parse_failed")
        retrieved = datetime.now(timezone.utc).isoformat()
        if key == "list":
            ids = discover(raw)
            row.update(status="listed", ids=ids,
                       pending_review=sorted(set(ids)-INDEX))
        elif key in DATES:
            row.update(facts=parse(key, extract(raw, key == "xpdf"), retrieved), status="validated")
        else:
            row.update(error="no_reviewed_layout")
    except Exception as exc:
        row.update(error=type(exc).__name__, code=getattr(exc, "code", None))
        if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError):
            row["check"] = str(exc)[:110]
        if isinstance(exc, urllib.error.URLError):
            row["reason"] = type(exc.reason).__name__
    row["retrieved"] = datetime.now(timezone.utc).isoformat()
    return row


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def snapshot(rows, asof):
    now = parse_clock(asof)
    if now.date() != date(2026, 12, 26):
        raise ValueError("vintage closed")
    selected = {}
    for r in rows:
        k = r["key"]
        if k not in ("fy", "n1", "n9", "x5"):
            continue
        if k in selected or r["status"] != "validated" or r["url"] != URLS[k]:
            raise ValueError("missing or conflicting source")
        if not timedelta() <= now-parse_clock(r["retrieved"]) <= timedelta(hours=6):
            raise ValueError("stale or future intake")
        if not re.fullmatch("[a-f0-9]{64}", r["sha256"]):
            raise ValueError("hash")
        f = r["facts"]
        if f["published"] != DATES[k][0] or (k != "x5" and
                (f["scope"], f["unit"], f["ticker"]) != (SCOPE, UNIT, "NVTK")):
            raise ValueError("source dimensions")
        selected[k] = r
    if len(selected) != 4:
        raise ValueError("incomplete")
    fy, first, nine = [selected[k]["facts"] for k in ("fy", "n1", "n9")]
    if [f["period"] for f in (fy, first, nine)] != ["FY2025", "2026Q1", "9M2026"]:
        raise ValueError("anchor period")
    growth = D(nine["growth_pct"])/100
    upper = D(nine["q3_growth_pct"])/100
    def scenarios(anchor, known):
        return {k: str(known+anchor*(1+rate)) for k, rate in
                [("seasonal", D(0)), ("stress", -growth), ("base", growth), ("high", upper)]}
    result = dict(asof=asof, sources=selected, scope=SCOPE, unit=UNIT,
                method="seasonal carry, reverse 9M growth, repeat 9M growth, repeat Q3 growth",
                consensus=None, ticker="NVTK", trading=False,
                FY2026_nowcast=scenarios(D(fy["production"])-D(nine["prior"]), D(nine["production"])),
                Q1_2027_forecast=scenarios(D(first["production"]), D(0)))


    if digest(result) != PIN:
        raise ValueError("not original observation")
    return result


PIN = "b690309ee5932e929b86ea06735270222900b2d7b5358853c8950a9b13dd489f"
FILE = Path(__file__).resolve().parents[2]/"research/nvtk-20261226.json"
INDEX = {"7704", "7805", "7923"}


def frozen():
    raw = FILE.read_bytes()
    record = strict_json(raw)
    if hashlib.sha256(raw).hexdigest() != PIN or canonical(record).encode() != raw:
        raise ValueError("noncanonical archive")
    return snapshot(record["sources"].values(), record["asof"])


def report(rows):
    original = frozen()["sources"]
    changes = {}
    for row in rows:
        k = row["key"]
        if k in changes or row["url"] != URLS[k]:
            raise ValueError("identity conflict")
        if row["status"] != "validated":
            changes[k] = row["status"]
            continue
        old = original.get("x5" if k == "xpdf" else k)
        if old is None or old["facts"] != row["facts"]:
            changes[k] = "facts_changed"
        elif k == "xpdf":
            changes[k] = ("same_pdf" if row["sha256"] ==
                          "7762079d095b3094ef49804ebae6e6575adb8f2905828f1c36ee38e557c148a8"
                          else "pdf_changed_same_headline")
        else:
            changes[k] = "same" if old["sha256"] == row["sha256"] else "bytes_changed_same_fields"
    return dict(rows=rows, changes=changes, vintage=PIN,
                validated=sum(r["status"] == "validated" for r in rows))


PERIODS = {"FY2026_nowcast": ("2026-12-31", "за 12 месяцев 2026 года"),
           "Q1_2027_forecast": ("2027-03-31", "за первый квартал 2027 года")}


def score(actual, raw, now):
    # Manual first-release approval plus independent checks on the original HTML.
    record = frozen()
    target = actual["target"]
    end, phrase = PERIODS[target]
    published, seen = parse_clock(actual["published"]), parse_clock(actual["observed"])
    if not (parse_clock(record["asof"]).date() < date.fromisoformat(end) < published.date()
            and published <= seen <= now):
        raise ValueError("actual not yet observable")
    if (actual["vintage"] != PIN or actual["first_release"] is not True
            or actual["scope"] != SCOPE or actual["unit"] != UNIT
            or not re.fullmatch(r"https://www\.novatek\.ru/ru/investors/events/\?id_4=\d{4,8}", actual["url"])
            or not actual["url"].endswith("="+actual["release_id"])
            or actual["release_id"] in INDEX | {"7511"}
            or actual["sha256"] != hashlib.sha256(raw).hexdigest()):
        raise ValueError("unmatched release")
    t = extract(raw, False).replace("ё", "е")
    require(t, "новатэк", "предварительные производственные показатели", phrase, TABLE)
    months = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    require(t, f"москва, {published.day} {months[published.month-1]} {published.year} года")
    table = t.split(TABLE, 1)[1]
    match = re.search(re.escape(LABEL)+r" (\d{1,4}(?:,\d{1,3})?) (\d{1,4}(?:,\d{1,3})?)(?= )", table)
    if not match:
        raise ValueError("missing production row")
    value, prior = (D(x.replace(",", ".")) for x in match.groups())
    expected = D(record["sources"]["fy" if target == "FY2026_nowcast" else "n1"]["facts"]["production"])
    if prior != expected or value <= 0:
        raise ValueError("restatement or invalid production")
    f = record[target]
    return dict(evidence=actual, value=str(value), evaluated_at=now.isoformat(),
                base_error=str(abs(value-D(f["base"]))), seasonal_error=str(abs(value-D(f["seasonal"]))),
                inside=D(f["stress"]) <= value <= D(f["high"]))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("dest", type=Path)
    cli.add_argument("--replay", action="store_true")
    cli.add_argument("--actual", type=Path)
    args = cli.parse_args()
    record = frozen()
    print("canonical bytes", len(canonical(record).encode()), PIN)
    if args.actual:
        if args.replay:
            cli.error("choose one mode")
        info = strict_json(args.actual.read_bytes())
        if not re.fullmatch("[a-f0-9]{64}", info["sha256"]):
            raise ValueError("hash")
        path = args.actual.parent/info["sha256"]
        if path.stat().st_size > MAX:
            raise ValueError("file size")
        result = score(info, path.read_bytes(), datetime.now(timezone.utc))
        atomic_new(args.dest/(info["target"]+".json"), result)
        return
    if args.replay:
        atomic_new(args.dest, record)
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(inspect, URLS))
    result = report(rows)
    for r in rows:
        print(r["key"], r["status"], r.get("reason"), r.get("code"), r.get("pending_review"))
    print("validated", result["validated"], result["changes"])
    atomic_new(args.dest, result)


if __name__ == "__main__":
    main()
