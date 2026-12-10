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
    "smart-lab": ["https://smart-lab.ru/mobile/allsignals/?lenta=1"],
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


def _smartlab_mobile_published_at(value: str | None, now: datetime | None = None) -> str | None:
    """Parse Smart-Lab's Russian relative timestamps into an aware UTC timestamp."""
    if not value:
        return None
    from zoneinfo import ZoneInfo

    moscow = ZoneInfo("Europe/Moscow")
    current = now or datetime.now(moscow)
    if current.tzinfo is None:
        current = current.replace(tzinfo=moscow)
    text = value.strip().lower().replace("ё", "е")
    clock = re.search(r"(\d{1,2}):(\d{2})", text)
    if not clock:
        return None
    hour, minute = int(clock.group(1)), int(clock.group(2))
    if hour > 23 or minute > 59:
        return None

    if "сегодня" in text:
        day = current.astimezone(moscow).date()
    elif "вчера" in text:
        from datetime import timedelta
        day = current.astimezone(moscow).date() - timedelta(days=1)
    else:
        months = {
            "января": 1, "янв": 1, "февраля": 2, "фев": 2,
            "марта": 3, "мар": 3, "апреля": 4, "апр": 4,
            "мая": 5, "май": 5, "июня": 6, "июн": 6,
            "июля": 7, "июл": 7, "августа": 8, "авг": 8,
            "сентября": 9, "сен": 9, "сент": 9,
            "октября": 10, "окт": 10, "ноября": 11, "ноя": 11,
            "декабря": 12, "дек": 12,
        }
        match = re.search(r"(\d{1,2})\s+([а-я]+)(?:\s+(\d{4}))?", text)
        if match and match.group(2) in months:
            year = int(match.group(3) or current.astimezone(moscow).year)
            month = months[match.group(2)]
            day_number = int(match.group(1))
        else:
            numeric = re.search(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?", text)
            if not numeric:
                return None
            day_number, month = int(numeric.group(1)), int(numeric.group(2))
            year = int(numeric.group(3) or current.astimezone(moscow).year)
        try:
            day = datetime(year, month, day_number).date()
        except ValueError:
            return None

    try:
        local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=moscow)
    except ValueError:
        return None
    return local.astimezone(timezone.utc).isoformat()



def _smartlab_direction(raw_text: str) -> str | None:
    """Resolve only an unambiguous, explicit direction in a Smart-Lab card."""
    text = re.sub(r"\s+", " ", (raw_text or "").replace("ё", "е").lower())
    long_markers = (
        r"\b(?:лонг[а-я]*|лонгов[а-я]*|long|buy|покупк[а-я]*|покупа[а-я]*|"
        r"купил[а-я]*|закупа[а-я]*|докупа[а-я]*)\b",
        r"\b(?:на рост|на повышение|вверх|пробой(?:\s+уровня)?\s+вверх)\b",
        r"\b(?:лонговый|бычий)\s+(?:сценарий|сетап|тренд)\b",
        r"\b(?:входить|войти|открыть|открываем|набираю)\s+в?\s*лонг\b",
    )
    short_markers = (
        r"\b(?:шорт[а-я]*|шортов[а-я]*|short|sell|продаж[а-я]*|продав[а-я]*|"
        r"шортить|зашорт[а-я]*)\b",
        r"\b(?:на снижение|на понижение|вниз|пробой(?:\s+уровня)?\s+вниз)\b",
        r"\b(?:шортовый|медвежий)\s+(?:сценарий|сетап|тренд)\b",
        r"\b(?:входить|войти|открыть|открываем|набираю)\s+в?\s*шорт\b",
    )
    has_long = any(re.search(pattern, text, re.I) for pattern in long_markers)
    has_short = any(re.search(pattern, text, re.I) for pattern in short_markers)
    if has_long == has_short:
        return None
    return "LONG" if has_long else "SHORT"



def _smartlab_detail_text(html: str) -> str:
    """Extract the article body from a public Smart-Lab topic page."""
    article = BeautifulSoup(html, "html.parser")
    topic = article.select_one(".topic")
    candidates = []
    if topic:
        body = topic.select_one(":scope > div.content") or topic.select_one("div.content")
        if body:
            candidates.append(body)
    for selector in (".topic__text", ".post-content", "article", "main", "#content"):
        node = article.select_one(selector)
        if node and node not in candidates:
            candidates.append(node)
    for node in candidates:
        for junk in node.select("script, style, nav, form, .comments, .comment, .share, .toolbar"):
            junk.decompose()
        value = node.get_text(" ", strip=True)
        if len(value) >= 100:
            return re.sub(r"\s+", " ", value).strip()
    return ""




def _tradingview_detail_text(html: str) -> str:
    """Extract readable analysis from a public TradingView idea page."""
    page = BeautifulSoup(html, "html.parser")
    for junk in page.select("script, style, nav, footer, form, [class*='comments'], [class*='sidebar']"):
        junk.decompose()
    selectors = (
        "[class*='articleContent']", "[class*='content-']",
        "[class*='tv-chart-view__text']", "[class*='description']",
        "article", "main",
    )
    for selector in selectors:
        for node in page.select(selector):
            value = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
            if len(value) >= 100:
                return value[:12000]
    return ""

def _candidate_nodes(soup: BeautifulSoup, source: str | None = None):
    # Smart-Lab mobile all-signals feed has one self-contained post card per idea.
    # Prefer it so authors, timestamps and post links are preserved independently.
    if source == "smart-lab":
        mobile_cards = soup.select(".main__post-card")
        if not mobile_cards:
            # Some Smart-Lab responses omit the outer class but retain the
            # stable feed container and topic id on each card.
            mobile_cards = soup.select(".news-feed__list [tid]")
        if mobile_cards:
            yield from mobile_cards
            return
        # Legacy desktop all-signals page fallback.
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
            ".post-card__name-link",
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
    user_agent = (
        "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
        if source == "smart-lab"
        else "Mozilla/5.0 (compatible; MOEXSignalResearch/1.0)"
    )
    response = requests.get(
        url, timeout=timeout,
        headers={
            "User-Agent": user_agent,
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    collected = []
    smartlab_detail_fetches = 0
    smartlab_detail_enriched = 0
    tradingview_detail_fetches = 0
    if source == "etpinvest":
        return _collect_etpinvest_positions(soup, url)
    for node in _candidate_nodes(soup, source):
        published_at = _published_at(node)
        smartlab_body = (
            node.select_one(
                ".post-card__body, .post-card__content, .post-card__description, "
                ".post-card__message, [class*='post-card__text']"
            ) if source == "smart-lab" else None
        )
        if source == "smart-lab" and smartlab_body:
            title_node = node.select_one(".post-card__title, .post-card__heading, h1, h2, h3")
            text_node = smartlab_body.select_one(
                ".post-card__text, .post-card__description, .post-card__message, "
                "[class*='post-card__text'], [class*='post-card__content']"
            )
            title = title_node.get_text(" ", strip=True) if title_node else ""
            body_text = (
                text_node.get_text(" ", strip=True)
                if text_node else smartlab_body.get_text(" ", strip=True)
            )
            # Keep the full visible body when Smart-Lab changes its inner text class;
            # title-only previews remain unclassified rather than receiving a guessed side.
            raw = " ".join(part for part in (title, body_text) if part)
            date_node = node.select_one(
                ".post-card__date, .post-card__info time, time[datetime], time"
            )
            if date_node:
                date_value = (
                    date_node.get("datetime")
                    or date_node.get("data-timestamp")
                    or date_node.get_text(" ", strip=True)
                )
                published_at = (
                    _published_at(node)
                    or _smartlab_mobile_published_at(date_value)
                    or published_at
                )
            if not published_at:
                for attribute in ("data-published-at", "data-date", "data-timestamp"):
                    date_value = node.get(attribute)
                    if date_value:
                        published_at = _smartlab_mobile_published_at(str(date_value))
                        if published_at:
                            break
            post_link = node.select_one(
                "a.post-card__link[href], a.post-card__title-link[href]"
            )
            item_url = urljoin(url, post_link["href"]) if post_link else url
        else:
            raw = node.get_text(" ", strip=True)
            if source == "tradingview":
                link = node.select_one('a[href*="/chart/"], a[href*="/ideas/"]')
            else:
                link = node.find("a", href=True)
            item_url = urljoin(url, link["href"]) if link else url
        # Some live Smart-Lab cards no longer expose the expected
        # .post-card__body wrapper. In that layout the whole card text still
        # contains its visible relative publication label (e.g. "Сегодня в 05:30").
        # Recover only an explicit date+time phrase; never infer a timestamp
        # from a signal's arbitrary clock value.
        if source == "smart-lab" and not published_at:
            date_phrase = re.search(
                r"(?:сегодня|вчера)\s+(?:в\s*)?\d{1,2}:\d{2}"
                r"|\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря|янв|фев|мар|апр|май|июн|июл|авг|сен|сент|окт|ноя|дек)"
                r"(?:\s+\d{4})?\s+(?:в\s*)?\d{1,2}:\d{2}"
                r"|\d{1,2}[./]\d{1,2}(?:[./]\d{4})?\s+(?:в\s*)?\d{1,2}:\d{2}",
                raw, re.I,
            )
            if date_phrase:
                published_at = _smartlab_mobile_published_at(date_phrase.group(0))
        # Feed cards frequently contain only a headline or a short preview.
        # Fetch a bounded number of linked public topic pages to recover the actual
        # analysis. Keep the card timestamp/author and never replace a longer preview.
        smartlab_detail_used = False
        if (
            source == "smart-lab"
            and len(raw) < 100
            and item_url != url
            and smartlab_detail_fetches < 8
        ):
            smartlab_detail_fetches += 1
            try:
                detail_response = requests.get(
                    item_url, timeout=min(timeout, 8),
                    headers={"User-Agent": user_agent, "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"},
                )
                detail_response.raise_for_status()
                detail_text = _smartlab_detail_text(detail_response.text)
                if len(detail_text) >= max(100, len(raw) + 40):
                    raw = detail_text
                    smartlab_detail_enriched += 1
                    smartlab_detail_used = True
            except requests.RequestException:
                # A missing/blocked article must not fail the whole feed collection.
                pass
        if (
            source == "tradingview"
            and len(raw) < 180
            and item_url != url
            and tradingview_detail_fetches < 8
        ):
            tradingview_detail_fetches += 1
            try:
                detail_response = requests.get(
                    item_url, timeout=min(timeout, 8),
                    headers={"User-Agent": user_agent, "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"},
                )
                detail_response.raise_for_status()
                detail_text = _tradingview_detail_text(detail_response.text)
                if len(detail_text) >= max(100, len(raw) + 40):
                    raw = detail_text
            except requests.RequestException:
                pass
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
        author = _extract_provider_author(node, source)
        signal = parse_signal(source, item_url, raw, published_at, author)
        if source == "smart-lab" and smartlab_detail_used:
            signal.parse_notes.append("Full text fetched from the linked public Smart-Lab topic page")
        if source == "smart-lab" and signal.direction is None:
            # Smart-Lab uses natural-language labels that vary by author. Apply
            # a conservative fallback only when the card contains one direction.
            smartlab_direction = _smartlab_direction(raw)
            if smartlab_direction:
                signal.direction = smartlab_direction
                signal.parse_notes.append("Direction resolved from an unambiguous Smart-Lab card phrase")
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
                page_report = {
                    "source": name, "url": url,
                    "candidates": len(signals), "status": "ok",
                }
                if name == "smart-lab":
                    page_report["parse_diagnostics"] = {
                        "with_instrument": sum(bool(item.get("instrument")) for item in signals),
                        "with_direction": sum(item.get("direction") in {"LONG", "SHORT"} for item in signals),
                        "with_publication_time": sum(bool(item.get("published_at")) for item in signals),
                        "unresolved_instrument": sum(not item.get("instrument") for item in signals),
                        "unresolved_direction": sum(item.get("direction") not in {"LONG", "SHORT"} for item in signals),
                        # Keep only short samples so the run log explains parser misses
                        # without copying an unbounded feed into the workflow output.
                        "unparsed_direction_examples": [
                            str(item.get("raw_text", ""))[:220]
                            for item in signals
                            if item.get("direction") not in {"LONG", "SHORT"}
                        ][:3],
                        "long_unparsed_direction_examples": [
                            str(item.get("raw_text", ""))[:300]
                            for item in sorted(
                                (item for item in signals
                                 if item.get("direction") not in {"LONG", "SHORT"}),
                                key=lambda item: len(str(item.get("raw_text", ""))),
                                reverse=True,
                            )
                        ][:3],
                        "cards_with_extended_text": sum(
                            len(str(item.get("raw_text", ""))) >= 100 for item in signals
                        ),
                        "missing_publication_time_examples": [
                            str(item.get("raw_text", ""))[:180]
                            for item in signals if not item.get("published_at")
                        ][:3],
                    }
                report["pages"].append(page_report)
            except Exception as exc:
                report["pages"].append({"source": name, "url": url, "status": "error", "error": str(exc)[:300]})
    return report
