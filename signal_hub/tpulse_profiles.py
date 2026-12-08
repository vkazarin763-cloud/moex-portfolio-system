from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlparse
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
                            # The UI label is retained verbatim; relative Russian
                            # dates are not converted into fabricated timestamps.
                            published_at = None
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
                                and _has_explicit_trade_intent(
                                    raw_text, parsed.direction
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
            "Relative publication labels are preserved without inventing timestamps."
        ),
    }
