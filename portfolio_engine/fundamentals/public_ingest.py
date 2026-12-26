"""Read fixed public issuer URLs only. Never follow redirects or run page scripts."""
import argparse
import concurrent.futures
import hashlib
import json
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


def inspect(key):
    url = URLS[key]
    row = dict(key=key, url=url, status="unavailable")
    try:
        raw = download(url)
        row.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest(), status="parse_failed")
        t = extract(raw, key == "xpdf")
        row.update(length=len(t), dates=re.findall(r"\d{1,2} [а-я]+ 2026|\d{2}\.\d{2}\.2026", t)[:5],
                   matches=re.findall(r".{0,35}(?:чистая прибыль |добыча углеводородов |13,0%|производство никеля).{0,105}", t)[:3])
    except Exception as exc:
        row.update(error=type(exc).__name__, code=getattr(exc, "code", None))
    row["retrieved"] = datetime.now(timezone.utc).isoformat()
    return row


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("dest", type=Path)
    args = cli.parse_args()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(inspect, URLS))
    for r in rows:
        print(r, flush=True)
    atomic_new(args.dest, rows)


if __name__ == "__main__":
    main()
