from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlparse
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import re

from .horizons import classify_horizon
from .parser import parse_signal
from .research_archive import ResearchArchive
from .tpulse_research import (
    TPULSE_FEED_URL,
    TPULSE_SOURCE,
    USER_AGENT,
    _feed_state,
    _has_explicit_trade_intent,
)
import requests


PROFILE_BASE = "https://www.tbank-online.com/invest/social/profile/"
POST_LINK_RE = re.compile(r"^/invest/social/profile/([^/]+)/([^/]+)/?$")

RU_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
MOSCOW = ZoneInfo("Europe/Moscow")
TICKER_MARKER_RE = re.compile(
    r"(?<![A-ZА-ЯЁ0-9])(?:\\$|#|тикер\\s*[:=]?\\s*|(?:MOEX|MISX)[:/])"
    r"([A-Z]{1,10}[0-9]{0,2})(?![A-ZА-ЯЁ0-9])",
    re.IGNORECASE,
)
PROFILE_LONG_ACTION_RE = re.compile(
    r"\\b(?:покупаю|покупаем|купил|купила|купили|"
    r"открываю\\s+(?:позицию\\s+)?(?:лонг|long)|"
    r"вхожу\\s+в\\s+(?:лонг|long)|"
    r"entering\\s+long|buying)\\b",
    re.IGNORECASE,
)
PROFILE_SHORT_ACTION_RE = re.compile(
    r"\\b(?:шорчу|открываю\\s+(?:позицию\\s+)?(?:шорт|short)|"
    r"вхожу\\s+в\\s+(?:шорт|short)|"
    r"entering\\s+short|shorting)\\b",
    re.IGNORECASE,
)


def _normalize_profile_date(label: str | None, now: datetime | None = None) -> str | None:
    """Normalize only public date labels that contain an explicit time."""
    if not label:
        return None
    reference = (now or datetime.now(timezone.utc)).astimezone(MOSCOW)
    value = " ".join(label.lower().replace("ё", "е").split())
    time_match = re.search(r"(?<!\\d)([01]?\\d|2[0-3]):([0-5]\\d)(?!\\d)", value)
    if not time_match:
        return None
    hour, minute = map(int, time_match.groups())
    day_offset = {"сегодня": 0, "вчера": -1, "позавчера": -2}
    day = next((offset for word, offset in day_offset.items() if word in value), None)
    if day is not None:
        local_dt = (reference.replace(hour=0, minute=0, second=0, microsecond=0)
                    + __import__("datetime").timedelta(days=day))
        local_dt = local_dt.replace(hour=hour, minute=minute)
        return local_dt.astimezone(timezone.utc).isoformat()
    match = re.search(r"(?<!\\d)([0-3]?\\d)\\s+([а-я]+)", value)
    if not match or match.group(2) not in RU_MONTHS:
        return None
    date_day, month = int(match.group(1)), RU_MONTHS[match.group(2)]
    year = reference.year
    try:
        local_dt = datetime(year, month, date_day, hour, minute, tzinfo=MOSCOW)
    except ValueError:
        return None
    # A December/January label may refer to the previous calendar year.
    if local_dt > reference.replace(second=59, microsecond=999999) + __import__("datetime").timedelta(days=1):
        try:
            local_dt = local_dt.replace(year=year - 1)
        except ValueError:
            return None
    return local_dt.astimezone(timezone.utc).isoformat()


def _has_profile_trade_evidence(raw_text: str, instrument: str | None, direction: str | None) -> bool:
    """Require a marked ticker and an explicit, direction-matched trading action."""
    if not instrument or direction not in {"LONG", "SHORT"}:
        return False
    symbol = instrument.split("@", 1)[0].upper()
    marked_symbols = {match.group(1).upper() for match in TICKER_MARKER_RE.finditer(raw_text)}
    if symbol not in marked_symbols:
        return False
    action = PROFILE_LONG_ACTION_RE if direction == "LONG" else PROFILE_SHORT_ACTION_RE
    if not action.search(raw_text):
        return False
    # Explicit negation and conditional setups are not executed entries.
    if re.search(
        r"\\b(?:не\\s+(?:покупаю|покупаем|шорчу|открываю|вхожу)|"
        r"если\\b|можно\\s+рассмотреть|планирую|буду\\s+покупать|"
        r"жду\\s+подтвержден)\\b",
        raw_text,
        re.IGNORECASE,
    ):
        return False
    return True



def discover_public_authors(
    url: str = TPULSE_FEED_URL, timeout: int = 25, limit: int = 5
) -> list[dict[str, str]]:
    """Discover author profile URLs only from the public SSR feed."""
    response = requests.get(
        url,
        timeout=timeout,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
        },
    )
    response.raise_for_status()
    html = response.content.decode("utf-8-sig")
    feed = _feed_state(html)
    authors: dict[str, dict[str, str]] = {}
    for post in feed["items"]:
        if post.get("discriminator") != "post":
            continue
        owner = post.get("owner") or {}
        nickname = str(owner.get("nickname") or "").strip()
        if not nickname or nickname in authors:
            continue
        authors[nickname] = {
            "nickname": nickname,
            "author": str(owner.get("displayName") or nickname),
            "profile_url": PROFILE_BASE + quote(nickname, safe="._-") + "/",
        }
        if len(authors) >= max(1, min(int(limit), 10)):
            break
    return list(authors.values())


def _post_id_from_href(href: str, nickname: str) -> str | None:
    parsed = urlparse(href)
    match = POST_LINK_RE.match(parsed.path)
    if not match or match.group(1) != nickname:
        return None
    return match.group(2)


def collect_public_author_profiles(
    archive: ResearchArchive,
    feed_url: str = TPULSE_FEED_URL,
    max_profiles: int = 5,
    max_scrolls: int = 5,
    max_posts_per_profile: int = 25,
    timeout_ms: int = 30000,
) -> dict[str, Any]:
    """Collect posts rendered by public author pages using ordinary browser scrolling.

    This intentionally uses only visible public profile pages. It does not log in,
    inspect/call private APIs, or follow closed-channel links.
    """
    authors = discover_public_authors(feed_url, limit=max_profiles)
    if not authors:
        return {
            "status": "empty", "profiles_visited": 0, "posts_found": 0,
            "posts_saved": 0, "duplicates": 0, "trade_candidates": 0,
            "scoring_eligible": False, "telegram_eligible": False,
            "note": "No public author profiles were discoverable in the feed",
        }

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is required for public profile scrolling; install "
            "playwright and its Chromium browser"
        ) from exc

    saved = duplicates = candidates = missing_dates = posts_found = 0
    directions = {"LONG": 0, "SHORT": 0}
    errors: list[dict[str, str]] = []
    visited = 0

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(
            user_agent=USER_AGENT,
            locale="ru-RU",
            viewport={"width": 1365, "height": 1000},
        )
        try:
            for author_info in authors:
                nickname = author_info["nickname"]
                try:
                    page.goto(
                        author_info["profile_url"],
                        wait_until="domcontentloaded",
                        timeout=timeout_ms,
                    )
                    page.locator('[data-qa-type="molecule-pulse-post"]').first.wait_for(
                        timeout=timeout_ms
                    )
                    previous_count = -1
                    for _ in range(max(0, min(int(max_scrolls), 10))):
                        count = page.locator(
                            '[data-qa-type="molecule-pulse-post"]'
                        ).count()
                        if count >= max_posts_per_profile or count == previous_count:
                            break
                        previous_count = count
                        page.evaluate(
                            "window.scrollTo(0, document.body.scrollHeight)"
                        )
                        page.wait_for_timeout(900)

                    cards = page.locator(
                        '[data-qa-type="molecule-pulse-post"]'
                    ).all()[: max(1, min(int(max_posts_per_profile), 50))]
                    visited += 1
                    for card in cards:
                        try:
                            links = card.locator(
                                'a[href*="/invest/social/profile/"]'
                            ).evaluate_all(
                                "(els) => els.map(el => el.href)"
                            )
                            post_url = next(
                                (
                                    href for href in links
                                    if _post_id_from_href(href, nickname)
                                ),
                                None,
                            )
                            if not post_url:
                                continue
                            post_id = _post_id_from_href(post_url, nickname)
                            content_node = card.locator(
                                '[data-qa-type="molecule-pulse-post-content"]'
                            )
                            raw_text = content_node.inner_text().strip()
                            if not raw_text or not post_id:
                                continue
                            posts_found += 1
                            published_label = card.locator(
                                '[data-qa-type="molecule-pulse-post-publish-date"]'
                            ).inner_text() if card.locator(
                                '[data-qa-type="molecule-pulse-post-publish-date"]'
                            ).count() else None
                            # Normalize only date labels with an explicit date/day and time.
                            published_at = _normalize_profile_date(published_label)
                            if not published_at:
                                missing_dates += 1
                            parsed = parse_signal(
                                TPULSE_SOURCE, post_url, raw_text,
                                published_at, author_info["author"],
                            )
                            ambiguous = any(
                                "Both LONG and SHORT markers" in note
                                for note in parsed.parse_notes
                            )
                            candidate = bool(
                                parsed.instrument and parsed.direction
                                and not ambiguous
                                and _has_profile_trade_evidence(
                                    raw_text, parsed.instrument, parsed.direction
                                )
                            )
                            if candidate:
                                candidates += 1
                                directions[parsed.direction] += 1
                            item = {
                                "idea_id": f"tpulse-profile:{nickname}:{post_id}",
                                "source": TPULSE_SOURCE,
                                "source_url": post_url,
                                "author": author_info["author"],
                                "published_at": published_at,
                                "instrument": parsed.instrument,
                                "direction": parsed.direction,
                                "horizon": classify_horizon(raw_text),
                                "raw_text": raw_text,
                                "collected_at": __import__("datetime").datetime.now(
                                    __import__("datetime").timezone.utc
                                ).isoformat(),
                                "metadata": {
                                    "post_id": post_id,
                                    "owner_nickname": nickname,
                                    "profile_url": author_info["profile_url"],
                                    "published_label": published_label,
                                    "trade_candidate_for_review": candidate,
                                    "entry_price": parsed.entry_price,
                                    "stop_price": parsed.stop_price,
                                    "target_prices": parsed.target_prices,
                                    "parse_notes": parsed.parse_notes,
                                    "completeness": parsed.completeness,
                                    "collection_method": "public_profile_browser_scroll",
                                    "research_only": True,
                                },
                            }
                            if archive.save(item):
                                saved += 1
                            else:
                                duplicates += 1
                        except Exception as exc:
                            errors.append({
                                "profile": nickname,
                                "error": str(exc)[:200],
                            })
                except Exception as exc:
                    errors.append({
                        "profile": nickname,
                        "error": str(exc)[:200],
                    })
        finally:
            browser.close()

    return {
        "status": "ok" if saved or duplicates else "empty",
        "profiles_discovered": len(authors),
        "profiles_visited": visited,
        "posts_found": posts_found,
        "posts_saved": saved,
        "duplicates": duplicates,
        "trade_candidates": candidates,
        "by_direction": directions,
        "missing_publication_dates": missing_dates,
        "errors": errors[:20],
        "scoring_eligible": False,
        "telegram_eligible": False,
        "virtual_trade_eligible": False,
        "note": (
            "Research-only collection from publicly rendered author profiles. "
            "No login, closed channels, hidden APIs, or private content. "
            "Only explicit date/time labels are normalized; ambiguous labels remain undated."
        ),
    }
