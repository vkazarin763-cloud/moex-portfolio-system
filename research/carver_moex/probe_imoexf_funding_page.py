"""Probe the official MOEX IMOEXF trading-results page and CSV export routes."""
from __future__ import annotations

import re
import requests

BASE = "https://www.moex.com"
PAGE = BASE + "/ru/derivatives/contractresults.aspx?code=IMOEXF"
EXPORT = BASE + "/ru/derivatives/contractresults-exp.aspx"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}

def describe(label: str, response: requests.Response) -> None:
    print(f"\n[{label}] status={response.status_code} bytes={len(response.content)} "
          f"type={response.headers.get('Content-Type')} url={response.url}")
    print("preview:", repr(response.text[:350]))

def main() -> None:
    session = requests.Session()
    session.headers.update(HEADERS)
    page = session.get(PAGE, timeout=(15, 60))
    page.raise_for_status()
    describe("official trading-results page", page)

    html = page.text
    for pattern in (r"function\s+FResultsSubmit\b", r"contractresults-exp", r"SwapRate", r"фандинг", r"CSV"):
        print(f"\n=== SEARCH {pattern} ===")
        for match in list(re.finditer(pattern, html, re.I))[:12]:
            start, end = max(0, match.start() - 700), min(len(html), match.end() + 1200)
            print(html[start:end].replace("\r", " ").replace("\n", " ")[:2200])
    for script_src in re.findall(r"""<script[^>]+src=["']([^"']+)["']""", html, re.I):
        print("SCRIPT SRC:", script_src)
    for match in re.finditer(r'<form\b[^>]*>|<input\b[^>]*>|<select\b[^>]*>|<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>', html, re.I):
        tag = match.group(0)
        if any(word in tag.lower() for word in ("day1", "day2", "code", "csv", "export", "contractresults")):
            print("PAGE ELEMENT:", tag[:700])

    candidates = [
        {"day1": "20231114", "day2": "20261214", "code": "IMOEXF"},
        {"day1": "14.11.2023", "day2": "14.12.2026", "code": "IMOEXF"},
        {"from": "2023-11-14", "till": "2026-12-14", "code": "IMOEXF"},
        {"from": "14.11.2023", "till": "14.12.2026", "code": "IMOEXF"},
    ]
    page_candidates = [
        {"day1": "20231114", "day2": "20261214", "code": "IMOEXF"},
        {"day1": "20260101", "day2": "20261214", "code": "IMOEXF"},
        {"day1": "20261201", "day2": "20261215", "code": "IMOEXF"},
    ]
    for i, params in enumerate(page_candidates, 1):
        try:
            response = session.get(
                PAGE, params=params, headers={"Referer": PAGE}, timeout=(15, 60),
            )
            describe(f"trading-results form candidate {i} params={params}", response)
            print("SwapRate occurrences:", len(re.findall(r"SwapRate|фандинг|Funding", response.text, re.I)))
            for needle in ("SwapRate", "Фандинг", "Funding", "Результаты торгов", "Торгов"):
                pos = response.text.lower().find(needle.lower())
                if pos >= 0:
                    print(f"CONTEXT {needle}:", response.text[max(0,pos-500):pos+1200].replace("\\r"," ").replace("\\n"," ")[:1700])
        except requests.RequestException as exc:
            print(f"[page candidate {i}] ERROR: {exc}")

if __name__ == "__main__":
    main()
