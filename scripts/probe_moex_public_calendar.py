#!/usr/bin/env python3
"""Read-only probe of public MOEX calendar web pages; never downloads market candles."""
from __future__ import annotations
import json
import os
import re
import ssl
import urllib.request
from pathlib import Path

URLS = [
    "https://www.moex.com/ru/tradingcalendar?year=2026",
    "https://www.moex.com/a8470",
    "https://www.moex.com/media/files/news/nov-dec26-rus-eng.pdf",
]
OUT = Path("reports/moex_public_calendar_probe")
OUT.mkdir(parents=True, exist_ok=True)
cafile = os.environ.get("MOEX_CA_BUNDLE")
context = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
results = []
for index, url in enumerate(URLS, 1):
    item = {"url": url}
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; MOEXCalendarResearch/1.0)",
        "Accept": "text/html,application/pdf,*/*",
    })
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            body = response.read()
            content_type = response.headers.get("Content-Type", "")
            item.update(status=response.status, final_url=response.geturl(),
                        content_type=content_type, bytes=len(body))
            suffix = ".pdf" if "pdf" in content_type.lower() or url.endswith(".pdf") else ".html"
            path = OUT / f"source_{index}{suffix}"
            path.write_bytes(body)
            item["saved_as"] = str(path)
            if suffix == ".html":
                page = body.decode("utf-8", errors="replace")
                item["title"] = (re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S) or [None, ""])[1].strip()
                item["script_urls"] = re.findall(r'<script[^>]+src=["\\']([^"\\']+)', page, re.I)[:80]
                item["calendar_links"] = re.findall(r'''href=["']([^"']*(?:calendar|schedule|trading)[^"']*)["']''', page, re.I)[:80]
                item["calendar_data_markers"] = sorted(set(re.findall(
                    r"(?i)(?:stock_market|stock-market|tradingcalendar|calendarData|calendarEvents|off_days|trade_session_date)", page
                )))
    except Exception as exc:
        item.update(error=f"{type(exc).__name__}: {exc}")
    results.append(item)

report = {"sources": results, "read_only": True, "execution_enabled": False,
          "market_candles_requested": False, "custom_ca_bundle": bool(cafile)}
Path("reports/moex_public_calendar_probe.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
if not any("status" in item and item["status"] == 200 for item in results):
    raise SystemExit("No public MOEX calendar web source returned HTTP 200")
