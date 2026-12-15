"""Probe the official MOEX IMOEXF trading-results form submission."""
from __future__ import annotations

import re
from html.parser import HTMLParser
import requests

BASE = "https://www.moex.com"
PAGE = BASE + "/ru/derivatives/contractresults.aspx?code=IMOEXF"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}

class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_form = False
        self.form_name = None
        self.values = {}
        self.select_name = None
        self.select_options = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and a.get("name") == "FResults":
            self.in_form = True
            self.form_name = a.get("name")
        elif self.in_form and tag == "input" and a.get("name"):
            self.values[a["name"]] = a.get("value", "")
        elif self.in_form and tag == "select":
            self.select_name = a.get("name")
            self.select_options = []
        elif self.in_form and tag == "option" and self.select_name:
            self.select_options.append((a.get("value", ""), "selected" in a))

    def handle_endtag(self, tag):
        if self.in_form and tag == "select" and self.select_name:
            selected = next((v for v, yes in self.select_options if yes),
                            self.select_options[0][0] if self.select_options else "")
            self.values[self.select_name] = selected
            self.select_name = None
            self.select_options = []
        elif tag == "form" and self.in_form:
            self.in_form = False

def describe(label: str, response: requests.Response) -> None:
    print(f"\\n[{label}] status={response.status_code} bytes={len(response.content)} "
          f"type={response.headers.get('Content-Type')} url={response.url}")
    print("preview:", repr(response.text[:300]))

def main() -> None:
    session = requests.Session()
    session.headers.update(HEADERS)
    page = session.get(PAGE, timeout=(15, 60))
    page.raise_for_status()
    describe("official trading-results page", page)

    parser = FormParser()
    parser.feed(page.text)
    values = parser.values
    print("FResults initial controls:", values)
    print("SwapRate in initial page:", len(re.findall(r"SwapRate", page.text, re.I)))
    for pattern in (r'<form[^>]+name="FResults"[^>]*>', r'FResultsSubmit', r'contractresults[^"]+\\.js', r'WebMethod|PageMethods'):
        print(f"\\n=== SOURCE MATCH {pattern} ===")
        for match in list(re.finditer(pattern, page.text, re.I))[:10]:
            print(repr(page.text[max(0, match.start()-1200):match.end()+2600]))
    script_sources = re.findall(r'<script[^>]+src="([^"]+)"', page.text, re.I)
    print("SCRIPT SOURCES:", script_sources)
    print("IFRAMES:", re.findall(r'<iframe[^>]+>', page.text, re.I))
    for term in ("contractresults", "FResults", "SwapRate", "result-table", "results-table", "table-container"):
        hits = list(re.finditer(term, page.text, re.I))
        print(f"HTML term {term}: {len(hits)}")
        for hit in hits[:4]:
            print(repr(page.text[max(0, hit.start()-300):hit.end()+500]))
    # The app manifest exposes the lazy-loaded ContractResults view chunk.
    # Fetch it explicitly: it is not listed as a script tag in the initial HTML.
    module_url = BASE + "/js/newmoex/js/views-ContractResults.d76cf2e7.js"
    try:
        module = session.get(module_url, timeout=(15, 60))
        describe("lazy ContractResults module", module)
        print("LAZY MODULE FINAL URL:", module.url)
        print("LAZY MODULE SIZE:", len(module.content))
        print("LAZY MODULE PREFIX:", repr(module.text[:1200]))
        for term in ("SwapRate", "contractresults", "funding", "api/", "fetch(", "axios", "iss", "tradingresults", "export", "download", "https://", "http://", "baseURL", "baseUrl", "url:", "endpoint"):
            hits = list(re.finditer(re.escape(term), module.text, re.I))
            if hits:
                print(f"CONTRACT RESULTS MODULE term {term}: {len(hits)}")
                for hit in hits[:30]:
                    print(repr(module.text[max(0, hit.start()-1000):hit.end()+1800]))
    except requests.RequestException as exc:
        print("CONTRACT RESULTS MODULE FETCH ERROR", repr(exc))

    # Resolve the shared API wrapper imported by the ContractResults chunk.
    vendor_url = BASE + "/js/newmoex/js/chunk-vendors.js"
    try:
        vendor = session.get(vendor_url, timeout=(15, 60))
        describe("newmoex shared vendor bundle", vendor)
        for term in ("b413", "history.cursor", "SwapRate", "issBaseUrl", "iss.moex.com", "api/"):
            hits = [m.start() for m in re.finditer(re.escape(term), vendor.text, re.I)]
            if hits:
                print(f"VENDOR TERM {term}: {len(hits)}")
                for pos in hits[:12]:
                    print(repr(vendor.text[max(0, pos-1800):pos+5000]))
    except requests.RequestException as exc:
        print("VENDOR BUNDLE FETCH ERROR", repr(exc))

    # Shared app bundle may define the imported MOEX API service module.
    app_url = BASE + "/js/newmoex/js/app.js?v=20261209125942345"
    try:
        app = session.get(app_url, timeout=(15, 60))
        describe("newmoex app bundle API lookup", app)
        for term in ("b413:function", '"b413":function', "history.cursor", "SwapRate", "issBaseUrl", "iss.moex.com", "api/"):
            hits = [m.start() for m in re.finditer(re.escape(term), app.text, re.I)]
            if hits:
                print(f"APP BUNDLE TERM {term}: {len(hits)}")
                for pos in hits[:20]:
                    print(repr(app.text[max(0, pos-2200):pos+6000]))
    except requests.RequestException as exc:
        print("APP BUNDLE FETCH ERROR", repr(exc))

    # Verify whether the public ISS history route exposes the same daily rows.
    iss_url = "https://iss.moex.com/iss/history/engines/futures/markets/forts/securities/IMOEXF.json"
    try:
        iss_response = session.get(
            iss_url,
            params={"from": "2023-11-14", "till": "2026-12-14",
                    "iss.meta": "off", "iss.only": "history,history.cursor"},
            timeout=(15, 60),
        )
        describe("public ISS historical IMOEXF route", iss_response)
        print("ISS response body:", repr(iss_response.text[:6000]))
        if iss_response.ok:
            payload = iss_response.json()
            history = payload.get("history", {})
            print("ISS history columns:", history.get("columns"))
            print("ISS history rows:", len(history.get("data", [])))
            print("ISS history first rows:", history.get("data", [])[:5])
            print("ISS cursor:", payload.get("history.cursor", {}).get("data", [])[:3])
    except (requests.RequestException, ValueError) as exc:
        print("ISS HISTORY REQUEST ERROR", repr(exc))

    # Search likely MOEX futures bundles for the data endpoint and table loader.
    likely_scripts = [src for src in script_sources if any(key in src for key in
        ("main-future", "library-future", "main-ru", "common.js", "main.js", "newmoex", "mx.assets", "mx.auth"))]
    for src in likely_scripts:
        url = src if src.startswith("http") else BASE + (src if src.startswith("/") else "/" + src)
        try:
            js = session.get(url, timeout=(15, 60))
            describe("script " + src, js)
            for term in ("ContractResults", "SwapRate", "funding", "api/", "fetch(", "axios", "view.ContractResults"):
                hits = list(re.finditer(re.escape(term), js.text, re.I))
                if hits:
                    print(f"APP JS {src} term {term}: {len(hits)}")
                    for hit in hits[:12]:
                        print(repr(js.text[max(0, hit.start()-700):hit.end()+1400]))
            if "newmoex" in src or "mx.assets" in src:
                for line in js.text.splitlines():
                    if any(term in line.lower() for term in ("contractresults", "swaprate", "funding", "api/", "futures")):
                        print("APP JS LINE:", line[:1800])
            for term in ("SwapRate", "contractresults", "FResults", "ajax", "history"):
                hits = list(re.finditer(re.escape(term), js.text, re.I))
                if hits:
                    print(f"JS {src} term {term}: {len(hits)}")
                    for hit in hits[:5]:
                        print(repr(js.text[max(0, hit.start()-500):hit.end()+900]))
        except requests.RequestException as exc:
            print("SCRIPT FETCH ERROR", url, repr(exc))

    # FResultsSubmit() populates hidden day1/day2 from the day/month/year selects,
    # then submits every control in the GET form. Reproduce that browser behavior.
    ranges = [
        ("2023-11-14", "2026-12-14"),
        ("2026-01-01", "2026-12-14"),
    ]
    for index, (start, end) in enumerate(ranges, 1):
        payload = dict(values)
        for prefix, date in (("day1", start), ("day2", end)):
            year, month, day = date.split("-")
            payload[prefix] = year + month + day
            payload[prefix + "day"] = str(int(day))
            payload[prefix + "month"] = str(int(month))
            payload[prefix + "year"] = year
        response = session.get(PAGE, params=payload, headers={"Referer": PAGE},
                               timeout=(15, 60))
        describe(f"full FResults submit {index} {start}..{end}", response)
        html = response.text
        print("SwapRate occurrences:", len(re.findall(r"SwapRate", html, re.I)))
        print("Funding/SwapRate snippets:")
        for match in list(re.finditer(r"SwapRate|фандинг|Funding", html, re.I))[:8]:
            print(repr(html[max(0, match.start()-250):match.end()+500]))
        print("table row count:", len(re.findall(r"<tr\\b", html, re.I)))
        print("HTML table headings:", re.findall(r"<th\\b[^>]*>(.*?)</th>", html, re.I)[:30])

if __name__ == "__main__":
    main()
