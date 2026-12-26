"""X5 FY2026 first-release intake, research only. Never place orders."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import re
import subprocess
import urllib.request
from urllib.parse import urljoin, urlsplit
from pathlib import Path
import tempfile
import time

from . import research_overview as overview
from . import public_ingest as nv
from .forecast_registry import atomic_new, parse_clock, strict_json

CALENDAR = "https://www.x5.ru/ru/investors/investors-calendar/"
HOSTS = {"x5.ru", "www.x5.ru"}
RELEASE_PREFIX = ("/ru/news/", "/api/news/", "/wp-content/uploads/")
MAX = nv.MAX


def allowed(url, calendar=False):
    u = urlsplit(url)
    if (u.scheme != "https" or u.netloc not in HOSTS or u.fragment or u.query
            or "%" in u.path or any(p in (".", "..") for p in u.path.split("/"))):
        raise ValueError("unapproved origin")
    if calendar:
        if url != CALENDAR:
            raise ValueError("not calendar")
    elif not u.path.startswith(RELEASE_PREFIX):
        raise ValueError("not issuer release")
    return url


def fetch(url, calendar=False):
    allowed(url, calendar)
    opener = urllib.request.build_opener(nv.NoRedirect())
    deadline = time.monotonic() + 25
    with opener.open(url, timeout=10) as reply:
        if reply.status != 200 or reply.geturl() != url:
            raise ValueError("response")
        mime = reply.headers.get_content_type()
        if mime not in ({"text/html"} if calendar else {"text/html", "application/pdf"}):
            raise ValueError("content type")
        raw = bytearray()
        while True:
            part = reply.read1(65536)
            if time.monotonic() > deadline or len(raw) + len(part) > MAX:
                raise ValueError("download limit")
            if not part:
                return bytes(raw)
            raw.extend(part)


class Calendar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.href = None
        self.label = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.label = []

    def handle_data(self, data):
        if self.href:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            try:
                url = allowed(urljoin(CALENDAR, self.href))
            except ValueError:
                pass
            else:
                self.links.append((url, " ".join(" ".join(self.label).split())))
            self.href = None


def discover(raw):
    if not 0 < len(raw) <= MAX:
        raise ValueError("calendar size")
    parser = Calendar()
    parser.feed(raw.decode("utf-8"))
    rows = {}
    for url, label in parser.links:
        t = (url+" "+label).lower()
        if "2026" in t and any(k in t for k in ("результат", "results", "revenue", "выручк")):
            rows[url] = label
    return dict(status="candidates_for_review", calendar_sha256=sha256(raw).hexdigest(),
                candidates=[dict(url=u, label=l) for u,l in sorted(rows.items())],
                exhaustive=False, automatic_first_release_proven=False)


def lines(raw):
    if not 0 < len(raw) <= MAX:
        raise ValueError("document size")
    if raw.startswith(b"%PDF-"):
        # PDF line layout; no OCR or inference, fail if the row is absent.
        s = subprocess.run(["pdftotext","-layout","-","-"],input=raw,
                           capture_output=True,timeout=10,check=True).stdout.decode()
    else:
        class Extract(HTMLParser):
            def __init__(self):
                super().__init__()
                self.parts = []
                self.hidden = 0
            def handle_starttag(self, tag, attrs):
                if tag in ("script","style"):
                    self.hidden += 1
                elif tag in ("tr","p","div","h1","h2","h3","br"):
                    self.parts.append("\n")
                elif tag in ("td","th"):
                    self.parts.append("  ")
            def handle_endtag(self, tag):
                if tag in ("script","style"):
                    self.hidden=max(0,self.hidden-1)
                elif tag in ("tr","p","div","h1","h2","h3"):
                    self.parts.append("\n")
            def handle_data(self, text):
                if not self.hidden:
                    self.parts.append(text)
        parser = Extract()
        parser.feed(raw.decode("utf-8"))
        s = "".join(parser.parts)
    return [" ".join(x.split()) for x in s.splitlines() if x.strip()]


def reviewed_actual(review, calendar_raw, raw, now, fixture=False):
    """Review is an explicit human/agent evidence assessment, not issuer metadata.
    Program verifies exact lines and provenance; reviewer must check chronological coverage.
    """
    if review.get("synthetic") is not fixture:
        raise ValueError("fixture boundary")
    found = discover(calendar_raw)
    if review["url"] not in {x["url"] for x in found["candidates"]}:
        raise ValueError("release not linked in reviewed calendar")
    row, _ = overview.extension()
    doc = lines(raw)
    if any("synthetic" in x.lower() for x in doc) != fixture:
        raise ValueError("fixture document boundary")
    if (review.get("first_release_reviewed") is not True
            or review.get("same_basis_reviewed") is not True
            or review.get("revision") != 0
            or not review.get("review_basis", "").strip()
            or review.get("calendar_sha256") != found["calendar_sha256"]
            or review.get("source_sha256") != sha256(raw).hexdigest()):
        raise ValueError("review missing or wrong hashes")
    # Require explicit table heading and ordered columns. If layout differs, stop.
    required = [review[k] for k in ("date_line","scope_line","unit_line","columns_line","revenue_line")]
    if any(doc.count(x) != 1 for x in required):
        raise ValueError("missing or ambiguous exact evidence line")
    date_line, scope_line, unit_line, columns_line, revenue_line = required
    pub = parse_clock(review["published"])
    observed = parse_clock(review["observed"])
    if not pub <= observed <= now:
        raise ValueError("chronology")
    months="января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    if not (pub.date().isoformat() in date_line or
            f"{pub.day} {months[pub.month-1]} {pub.year}" in date_line.lower()):
        raise ValueError("publication date not explicit")
    if scope_line.lower() not in ("консолидированные результаты до применения мсфо (ifrs) 16",
                                  "consolidated results pre-ifrs 16"):
        raise ValueError("unverified consolidation/IFRS16 basis")
    if unit_line.lower() not in ("млн руб.", "rub million", "млн рублей"):
        raise ValueError("unit/currency")
    if columns_line.lower() not in ("2026 2025", "12м 2026 12м 2025", "fy 2026 fy 2025"):
        raise ValueError("wrong periods or order")
    if not doc.index(scope_line)<doc.index(unit_line)<doc.index(columns_line)<doc.index(revenue_line):
        raise ValueError("unmatched table")
    # No retail line, no additional values or extra columns.
    m = re.fullmatch(r"(?:Выручка|Revenue) (\d{1,3}(?: \d{3}){2}|\d{7,8}) (\d{1,3}(?: \d{3}){2}|\d{7,8})",revenue_line,re.I)
    if not m:
        raise ValueError("wrong revenue row")
    value, prior = [n.replace(" ","") for n in m.groups()]
    if prior != "4642034":
        raise ValueError("prior restated or unmatched")
    actual=dict(target=row["target"],pin=row["pin"],first_release=True,same_basis=True,revision=0,
                locator=revenue_line,url=review["url"],sha256=sha256(raw).hexdigest(),
                published=review["published"],observed=review["observed"],
                prior_total_revenue=prior,value=value)
    overview.score_x5(row,actual,raw,now)
    return actual


def save_score(review, calendar_raw, raw, journal, now, fixture=False):
    actual=reviewed_actual(review,calendar_raw,raw,now,fixture)
    # Refuse overwrites. Use a dedicated fresh journal; fixture never touches real journal.
    if journal.exists() and (journal/"x5"/"first.json").exists():
        raise ValueError("first release already stored")
    journal.mkdir(parents=True,exist_ok=True)
    (journal/"documents").mkdir(exist_ok=True)
    path=journal/"documents"/actual["sha256"]
    if path.exists():
        if path.read_bytes()!=raw:
            raise ValueError("existing document hash mismatch")
    else:
        with path.open("xb") as f:
            f.write(raw)
    # Preserve exact review and calendar raw content independently.
    atomic_new(journal/"x5"/"review.json",review)
    calendar_path=journal/"documents"/sha256(calendar_raw).hexdigest()
    if not calendar_path.exists():
        with calendar_path.open("xb") as f:
            f.write(calendar_raw)
    elif calendar_path.read_bytes()!=calendar_raw:
        raise ValueError("existing calendar hash mismatch")
    atomic_new(journal/"x5"/"first.json",actual)
    result=overview.overview(journal,now=now)
    return dict(research_only=True,trading=False,synthetic=fixture,
                scorecard=result["scorecard"],
                x5=next(x for x in result["forecasts"] if x["source"]=="X5"))


def fixture_packet():
    # Deliberately fake values/date; NOT an observation.
    url="https://www.x5.ru/ru/news/synthetic-fy-2026-results"
    calendar=('<a href="'+url+'">Synthetic FY 2026 results</a>').encode()
    heading="Consolidated results pre-IFRS 16"
    row="Revenue 5 100 000 4 642 034"
    raw=("<p>SYNTHETIC TEST ONLY</p><p>2027-03-21</p><p>"+heading+
         "</p><p>RUB million</p><p>FY 2026 FY 2025</p><p>"+row+"</p>").encode()
    return dict(url=url,synthetic=True,first_release_reviewed=True,same_basis_reviewed=True,
                revision=0,review_basis="synthetic calendar and release only",calendar_sha256=sha256(calendar).hexdigest(),
                source_sha256=sha256(raw).hexdigest(),published="2027-03-21T12:00:00Z",
                observed="2027-03-21T13:00:00Z",date_line="2027-03-21",scope_line=heading,
                unit_line="RUB million",columns_line="FY 2026 FY 2025",revenue_line=row),calendar,raw


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=("discover","fixture","capture","score"))
    cli.add_argument("output",type=Path)
    cli.add_argument("--review",type=Path)
    cli.add_argument("--journal",type=Path)
    cli.add_argument("--url")
    args=cli.parse_args()
    if args.mode=="fixture":
        review,calendar,raw=fixture_packet()
        with tempfile.TemporaryDirectory() as tmp:
            result=save_score(review,calendar,raw,Path(tmp),parse_clock(review["observed"]),True)
    elif args.mode=="discover":
        try:
            result=discover(fetch(CALENDAR,True))
        except Exception as exc:
            result=dict(status="unavailable",error=type(exc).__name__,http_status=getattr(exc,"code",None))
        result.update(observed=datetime.now(timezone.utc).isoformat(),research_only=True,trading=False)
    elif args.mode=="capture":
        # Capture exact bytes for review, not score. Operator records publication time separately.
        if not args.url:
            cli.error("--url required")
        c=fetch(CALENDAR,True)
        d=fetch(args.url)
        discovered=discover(c)
        if args.url not in {x["url"] for x in discovered["candidates"]}:
            raise ValueError("not listed")
        # No document data published automatically.
        args.output.mkdir(parents=True,exist_ok=False)
        (args.output/"calendar.html").write_bytes(c)
        (args.output/"release.bin").write_bytes(d)
        atomic_new(args.output/"capture.json",dict(url=args.url,calendar_sha256=sha256(c).hexdigest(),
                    source_sha256=sha256(d).hexdigest(),observed=datetime.now(timezone.utc).isoformat(),lines=lines(d)))
        return
    else:
        if not args.review or not args.journal:
            cli.error("--review and --journal required")
        review=strict_json(args.review.read_bytes())
        # Fresh official download; exact reviewed hashes must match; no synthetic inputs.
        c=fetch(CALENDAR,True)
        d=fetch(review["url"])
        result=save_score(review,c,d,args.journal,datetime.now(timezone.utc))
    atomic_new(args.output,result)
    print(result.get("status",result.get("scorecard")))


if __name__=="__main__":
    main()
