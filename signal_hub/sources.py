from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .parser import parse_signal
from .options import parse_option_idea

# Public pages only. Telegram sources are public preview pages; no private groups or user sessions.
PUBLIC_SOURCES = {
    "smart-lab": ["https://smart-lab.ru/allsignals/list/"],
    "tradingview": [
        "https://www.tradingview.com/markets/stocks-russia/ideas/",
        "https://ru.tradingview.com/symbols/RUS-MOEX/ideas/",
    ],
    "etpinvest": ["https://etpinvest.ru/quote/moex/signals/"],
    "fast-signals": ["https://fast-signals.ru/"],
    "bcs-options": ["https://bcs-express.ru/profit/tags/%D0%BE%D0%BF%D1%86%D0%B8%D0%BE%D0%BD%D1%81%D0%B5%D1%81"],\n    "telegram-options": [
        # Official exchange channel: option market commentary and strategy posts.
        # Only posts with explicit action, underlying, strike and expiry become ideas.
        "https://t.me/s/MoscowExchangeOfficial",
    ],
    "telegram-futures": [
        "https://t.me/s/moex_derivatives",
        "https://t.me/s/faq_moex",
        "https://t.me/s/futures_signal_intraday_trading",
        # Individual iQuant futures channels confirmed from its public channel directory.
        "https://t.me/s/ng_moex",
        "https://t.me/s/cny_moex",
        "https://t.me/s/ri_moex",
        "https://t.me/s/mgnt_moex",
        "https://t.me/s/br_moex",
    ],
    "telegram-signals-moex": [
        "https://t.me/s/signals_moex",
        "https://t.me/s/moex_signals_free",
        "https://t.me/s/finamalert",
        "https://t.me/s/mx_moex",
        "https://t.me/s/sr_moex",
        "https://t.me/s/sv_moex",
        "https://t.me/s/ng_moex",
        "https://t.me/s/ed_moex",
        "https://t.me/s/all_stocks_moex",
        "https://t.me/s/IntradingMoex",
        "https://t.me/s/futures_signal_intraday_trading",
        "https://t.me/s/robrf",
        "https://t.me/s/moexmon",
        "https://t.me/s/invday_stocks",
        "https://t.me/s/torg_oil_metals",
    ],
}

SIGNAL_HINT = re.compile(
    r"\b(long|short|buy|sell|\bлонг\b|\bшорт\b|покуп|продаж|сигнал|цель|тейк|стоп)\b",
    re.I,
)


def _published_at(node) -> str | None:
    time_node = node.find("time")
    if time_node:
        value = time_node.get("datetime") or time_node.get_text(" ", strip=True)
        if value:
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
    return None


def _candidate_nodes(soup: BeautifulSoup):
    nodes = soup.select("article, tr, [class*='signal'], [class*='idea'], [class*='post'], [class*='message']")
    seen = set()
    for node in nodes:
        text = node.get_text(" ", strip=True)
        if len(text) >= 20 and text not in seen and SIGNAL_HINT.search(text):
            seen.add(text)
            yield node
    if not seen:
        body = soup.body or soup
        text = body.get_text(" ", strip=True)
        if len(text) >= 30 and SIGNAL_HINT.search(text):
            yield body


def collect_page(source: str, url: str, timeout: int = 20) -> list[dict]:
    response = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (compatible; MOEXSignalResearch/1.0)"})
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    collected = []
    for node in _candidate_nodes(soup):
        raw = node.get_text(" ", strip=True)
        if not raw:
            continue
        link = node.find("a", href=True)
        item_url = urljoin(url, link["href"]) if link else url
        author_node = node.select_one("[class*='author'], [class*='username'], [class*='name']")
        author = author_node.get_text(" ", strip=True)[:120] if author_node else None
        signal = parse_signal(source, item_url, raw, _published_at(node), author)
        collected.append(signal.to_dict())
    return collected


def collect_all(ledger, source_names: list[str] | None = None) -> dict:
    names = source_names or list(PUBLIC_SOURCES)
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "pages": [], "signals_saved": 0}
    for name in names:
        if name not in PUBLIC_SOURCES:
            report["pages"].append({"source": name, "error": "Unknown source"})
            continue
        for url in PUBLIC_SOURCES[name]:
            try:
                signals = collect_page(name, url)
                option_ideas = 0
                for signal in signals:
                    ledger.save_signal(signal)
                    idea = parse_option_idea(signal.get("raw_text", ""))
                    if idea:
                        ledger.save_option_idea(signal["signal_id"], idea)
                        option_ideas += 1
                report["signals_saved"] += len(signals)
                report.setdefault("option_ideas_detected", 0)
                report["option_ideas_detected"] += option_ideas
                report["pages"].append({"source": name, "url": url, "candidates": len(signals), "status": "ok"})
            except Exception as exc:
                report["pages"].append({"source": name, "url": url, "status": "error", "error": str(exc)[:300]})
    return report
