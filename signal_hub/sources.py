from __future__ import annotations

import re
import hashlib
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .parser import MOEX_STOCK_TICKERS, parse_signal
from .options import parse_option_idea
from .option_strategy_parser import analyze_option_strategy, extract_option_legs, resolve_moex_underlying

# Public pages only. Telegram sources are public preview pages; no private groups or user sessions.
PUBLIC_SOURCES = {
    "smart-lab": ["https://smart-lab.ru/allsignals/list/"],
    "tradingview": [
        "https://www.tradingview.com/markets/stocks-russia/ideas/",
        "https://ru.tradingview.com/symbols/RUS-MOEX/ideas/",
    ],
    "etpinvest": ["https://etpinvest.ru/quote/moex/signals/"],
    "fast-signals": ["https://fast-signals.ru/"],
    "smart-lab-options": ["https://smart-lab.ru/options/"],
    "bcs-options": [
        # Direct article URLs discovered from BCS public search results. The tag index
        # is retained as a diagnostic only because it may return a JS anti-bot shell.
        "https://bcs-express.ru/profit/post/b6ff1e90-3fa9-4e11-a124-d4a370c791f3",
        "https://bcs-express.ru/profit/post/99fee925-d421-4a11-be29-0ba904f302d3",
        "https://bcs-express.ru/profit/post/73dacb1a-c68c-478e-bca3-23f095aad4da",
        "https://bcs-express.ru/profit/post/95715fc7-747a-4389-9660-60533e148ac9",
        "https://bcs-express.ru/profit/post/24664cc4-d827-4287-bc94-d0d3cb028ec1",
        "https://bcs-express.ru/profit/tags/%D0%BE%D0%BF%D1%86%D0%B8%D0%BE%D0%BD%D1%81%D0%B5%D1%81",
    ],
    "telegram-options": [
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
        "https://t.me/s/ed_moex",
        "https://t.me/s/all_stocks_moex",
        "https://t.me/s/IntradingMoex",
        "https://t.me/s/robrf",
        "https://t.me/s/moexmon",
        "https://t.me/s/invday_stocks",
        "https://t.me/s/torg_oil_metals",
    ],
}

# Research-only sources are deliberately excluded from PUBLIC_SOURCES and FAST_SOURCES.
# MOEXanalyst's public Telegram preview contains retrospective examples and its free
# website tier is delayed; do not treat these posts as fresh actionable signals.
RESEARCH_ONLY_SOURCES = {
    "moexanalyst": ["https://t.me/s/moexanalyst"],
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


def _candidate_nodes(soup: BeautifulSoup, source: str | None = None):
    # Smart-Lab's all-signals page renders one signal per h3.feed.title row.
    # Selecting the whole page (the previous fallback) loses row-level authors.
    if source == "smart-lab":
        rows = soup.select("h3.feed.title")
        if rows:
            yield from rows
            return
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



def _extract_provider_author(node, source: str) -> str | None:
    if source == "smart-lab":
        selectors = (
            ".inside a.user[href*='/profile/']",
            "a.user[href*='/profile/']",
            "a[href*='/profile/']", "a[href*='/user/']",
            ".author a", ".username a", ".user_name a",
            "[class*='author']", "[class*='username']",
        )
    elif source == "tradingview":
        selectors = (
            "[data-qa-id='ui-lib-card-link-author'] a[href*='/u/']",
            "address.cardAuthorWrap a[href*='/u/']",
            ".tv-widget-idea__author-link", ".tv-widget-idea__author",
            "a[href*='/u/']", "[class*='author']",
        )
    else:
        selectors = ("[class*='author']", "[class*='username']")
    for selector in selectors:
        candidate = node.select_one(selector)
        if candidate:
            value = candidate.get_text(" ", strip=True).strip()
            if source == "tradingview":
                profile = re.search(r"/u/([^/?#]+)/?", candidate.get("href", ""), re.I)
                if profile:
                    value = profile.group(1)
            if value.lower().startswith("by "):
                value = value[3:].strip()
            if value and value.lower() not in {"author", "автор"}:
                return value[:120]
    return None


def _collect_etpinvest_positions(soup: BeautifulSoup, url: str) -> list[dict]:
    """Extract active strategy positions from ETP Invest's single-instrument page."""
    strategy_table = None
    for table in soup.select("table.data-table"):
        header = [cell.get_text(" ", strip=True).lower() for cell in table.select("thead th")]
        if len(header) >= 2 and header[0] == "стратегия" and header[1] == "позиция":
            strategy_table = table
            break
    if strategy_table is None:
        return []

    collected = []
    rows = strategy_table.select("tbody tr") or strategy_table.select("tr")[1:]
    for row in rows:
        cells = row.find_all("td", recursive=False)
        if len(cells) < 3:
            continue
        position = cells[1].get_text(" ", strip=True).casefold()
        if position not in {"лонг", "шорт"}:
            continue
        strategy_anchor = cells[0].find("a", href=True)
        strategy_name = cells[0].get_text(" ", strip=True)
        entry_date_text = cells[2].get_text(" ", strip=True)
        if not strategy_name or not entry_date_text or entry_date_text in {"—", "-"}:
            continue
        try:
            published_at = datetime.strptime(entry_date_text, "%d.%m.%Y").replace(
                tzinfo=timezone.utc
            ).isoformat()
        except ValueError:
            published_at = None
        direction = "LONG" if position == "лонг" else "SHORT"
        item_url = urljoin(url, strategy_anchor["href"]) if strategy_anchor else url
        raw = (
            f"MOEX {direction} | ETP Invest strategy: {strategy_name} | "
            f"Position: {position} | Entry date: {entry_date_text}"
        )
        signal = parse_signal("etpinvest", item_url, raw, published_at, strategy_name)
        signal.instrument = "MOEX@MISX"
        signal.direction = direction
        signal.timeframe = "1D"
        signal.entry_text = f"Strategy position opened {entry_date_text}"
        signal.parse_notes.append(
            "Existing daily-strategy position, not a newly published intraday entry"
        )
        collected.append(signal.to_dict())
    return collected

def collect_page(source: str, url: str, timeout: int = 20) -> list[dict]:
    response = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (compatible; MOEXSignalResearch/1.0)"})
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    collected = []
    if source == "etpinvest":
        return _collect_etpinvest_positions(soup, url)
    for node in _candidate_nodes(soup, source):
        raw = node.get_text(" ", strip=True)
        if not raw:
            continue
        if source == "tradingview":
            # TradingView often stores the exchange ticker only in the symbol-badge URL
            # (for example /symbols/RUS-SBER/), not in visible card text or image alt text.
            for symbol_link in node.select('a[href*="/symbols/RUS-"]'):
                symbol_match = re.search(r"/symbols/RUS-([A-Z0-9]+)/?", symbol_link.get("href", ""), re.I)
                if symbol_match:
                    symbol = symbol_match.group(1).upper()
                    if symbol in MOEX_STOCK_TICKERS:
                        raw = f"MOEX:{symbol} {raw}"
                        break
        link = node.find("a", href=True)
        item_url = urljoin(url, link["href"]) if link else url
        author = _extract_provider_author(node, source)
        signal = parse_signal(source, item_url, raw, _published_at(node), author)
        collected.append(signal.to_dict())
    return collected


def collect_bcs_option_strategies(ledger, url: str, timeout: int = 25) -> dict:
    """Capture BCS multi-leg analyses without converting them into stock signals."""
    response = requests.get(url, timeout=timeout, headers={
        "User-Agent": "Mozilla/5.0 (compatible; MOEXSignalResearch/1.0)"
    })
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    page_text = soup.get_text(" ", strip=True)
    challenge_markers = ("js-challenge-loader", "captcha_frame", "проверка браузера")
    if len(page_text) < 80 and any(marker in response.text.lower() for marker in challenge_markers):
        return {"source": "bcs-options", "url": url, "strategies_saved": 0,
                "status": "blocked", "error": "JavaScript anti-bot challenge; no article content"}
    saved = 0
    seen = set()
    nodes = list(soup.select("article, [class*='post'], [class*='publication'], [class*='feed']"))
    if not nodes and len(page_text) >= 120:
        nodes = [soup.body or soup]
    for node in nodes:
        raw = node.get_text(" ", strip=True)
        if len(raw) < 120 or not re.search(
            r"опцион|CALL|PUT|колл|пут|стрэддл|стрэнгл", raw, re.I
        ) or not re.search(r"CALL|PUT|колл|пут|страйк|стрэддл|стрэнгл", raw, re.I):
            continue
        post_link = next((a.get("href") for a in node.select("a[href]")
                          if "/profit/post/" in a.get("href", "")), None)
        post_url = urljoin(url, post_link) if post_link else url
        if post_url in seen:
            continue
        seen.add(post_url)
        author_node = node.select_one("[class*='author'], [class*='username'], [class*='name']")
        author = author_node.get_text(" ", strip=True)[:120] if author_node else None
        market_info = resolve_moex_underlying(raw)
        underlying = market_info["symbol"]
        published_at = _published_at(node)
        legs = extract_option_legs(raw, published_at)
        analysis = analyze_option_strategy("", raw, legs)
        digest = hashlib.sha256((post_url + "|" + raw[:2000]).encode("utf-8")).hexdigest()[:24]
        ledger.save_option_strategy_idea({
            "strategy_id": digest, "source": "bcs-options", "source_url": post_url,
            "author": author, "published_at": published_at,
            "underlying_symbol": (f"{underlying}@FORTS" if market_info["market"] == "MOEX_FORTS"
                                 else f"{underlying}@MISX" if underlying else None),
            "strategy_type": f"{market_info['market']}:{analysis['content_class']}:{analysis['strategy_family']}",
            "parsed_legs": analysis["legs"],
            "parsing_status": ("non_moex" if market_info["market"] == "NON_MOEX" else
                               "ready_for_review" if analysis["is_actionable_candidate"] else "review_required"),
            "raw_text": raw, "collected_at": datetime.now(timezone.utc).isoformat(),
        })
        saved += 1
    status = "ok" if saved else ("empty" if len(page_text) >= 120 else "blocked")
    return {"source": "bcs-options", "url": url, "strategies_saved": saved,
            "status": status, "page_text_chars": len(page_text)}



def collect_smartlab_option_ideas(ledger, url: str, timeout: int = 20, limit: int = 18) -> dict:
    """Archive public Smart-Lab option posts for review; never infer trade actions."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; MOEXSignalResearch/1.0)"}
    response = requests.get(url, timeout=timeout, headers=headers)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    candidates = []
    seen = set()
    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "")
        if not re.search(r"/blog/(?:tradesignals/)?\d+\.php", href):
            continue
        post_url = urljoin(url, href)
        title = anchor.get_text(" ", strip=True)
        if post_url in seen:
            continue
        seen.add(post_url)
        candidates.append((post_url, title))
    saved = 0
    errors = []
    for post_url, title in candidates[:limit]:
        try:
            article_response = requests.get(post_url, timeout=timeout, headers=headers)
            article_response.raise_for_status()
            article = BeautifulSoup(article_response.text, "html.parser")
            topic = article.select_one(".topic")
            # Smart-Lab blog articles use .topic > .content; generic .content
            # selectors hit the hidden login modal before the actual article.
            node = topic.select_one("div.content") if topic else None
            if node is None:
                node = article.select_one("article, [class*='post-content']") or article.body
            raw = node.get_text(" ", strip=True) if node else ""
            title_node = topic.select_one("h1.title") if topic else article.select_one("h1")
            article_title = title_node.get_text(" ", strip=True) if title_node else title
            if len(raw) < 60 or not re.search(
                r"опцион|option|CALL|PUT|колл|пут|стрэддл|стрэнгл|тета|дельт|волатильност", 
                article_title + " " + raw, re.I
            ):
                continue
            # Tickers often appear in the article heading, not the body text.
            market_info = resolve_moex_underlying(f"{article_title} {raw}")
            underlying = market_info["symbol"]
            time_node = article.select_one("time[datetime]")
            published_at = _published_at(time_node.parent if time_node else node)
            if not published_at and topic:
                date_node = topic.select_one("li.date")
                date_text = date_node.get_text(" ", strip=True) if date_node else ""
                month_names = {
                    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
                    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
                    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
                }
                date_match = re.search(r"(\d{1,2})\s+([а-яё]+)\s+(\d{4})(?:,\s*(\d{1,2}):(\d{2}))?", date_text, re.I)
                if date_match and date_match.group(2).lower() in month_names:
                    day, month, year = int(date_match.group(1)), month_names[date_match.group(2).lower()], int(date_match.group(3))
                    hour, minute = int(date_match.group(4) or 0), int(date_match.group(5) or 0)
                    published_at = datetime(year, month, day, hour, minute, tzinfo=timezone.utc).isoformat()
            legs = extract_option_legs(raw, published_at)
            author_node = topic.select_one("li.author a") if topic else article.select_one("[class*='author'], [class*='username']")
            author = author_node.get_text(" ", strip=True)[:120] if author_node else None
            analysis = analyze_option_strategy(article_title, raw, legs)
            digest = hashlib.sha256((post_url + "|" + raw[:2000]).encode("utf-8")).hexdigest()[:24]
            ledger.save_option_strategy_idea({
                "strategy_id": digest, "source": "smart-lab-options",
                "source_url": post_url, "author": author,
                "published_at": published_at,
                "underlying_symbol": (f"{underlying}@FORTS" if market_info["market"] == "MOEX_FORTS"
                                     else f"{underlying}@MISX" if underlying else None),
                "strategy_type": f"{market_info['market']}:{analysis['content_class']}:{analysis['strategy_family']}",
                "parsed_legs": analysis["legs"],
                "parsing_status": ("non_moex" if market_info["market"] == "NON_MOEX" else
                                   "ready_for_review" if analysis["is_actionable_candidate"] else "review_required"),
                "raw_text": f"{title}. {raw}",
                "collected_at": datetime.now(timezone.utc).isoformat(),
            })
            saved += 1
        except Exception as exc:
            errors.append({"url": post_url, "error": str(exc)[:200]})
    status = "ok" if saved else ("empty" if candidates else "no_candidates")
    return {"source": "smart-lab-options", "url": url, "candidates": len(candidates),
            "strategies_saved": saved, "status": status, "errors": errors[:5]}


def collect_all(ledger, source_names: list[str] | None = None) -> dict:
    names = source_names or list(PUBLIC_SOURCES)
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "pages": [], "signals_saved": 0}
    for name in names:
        if name not in PUBLIC_SOURCES:
            report["pages"].append({"source": name, "error": "Unknown source"})
            continue
        for url in PUBLIC_SOURCES[name]:
            try:
                if name in {"bcs-options", "smart-lab-options"}:
                    report.setdefault("option_strategies", []).append(
                        (collect_bcs_option_strategies(ledger, url) if name == "bcs-options"
                         else collect_smartlab_option_ideas(ledger, url))
                    )
                    continue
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
