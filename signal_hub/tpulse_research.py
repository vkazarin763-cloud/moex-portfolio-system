from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from .horizons import classify_horizon
from .parser import parse_signal
from .research_archive import ResearchArchive

TPULSE_FEED_URL = "https://www.tbank-online.com/invest/pulse/?appId=supreme"
TPULSE_SOURCE = "tbank-pulse-research"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# A ticker + direction + entry/stop levels is not enough: reviews, watchlists,
# and hypothetical setups often contain all three. Require an explicit present-
# tense action that matches the parsed direction.
GENERAL_OPEN_INTENT_RE = re.compile(
    r"\b(?:вхожу|захожу|открываю|открываем)\s+(?:в\s+)?(?:позици\w*|сделк\w*)\b|"
    r"\b(?:entering|opening)\s+(?:a\s+)?position\b",
    re.IGNORECASE,
)
LONG_OPEN_INTENT_RE = re.compile(
    r"\b(?:вхожу|захожу|открываю|открываем)\s+(?:в\s+)?(?:лонг|long)\b|"
    r"\b(?:покупаю|покупаем)\b|\b(?:entering|going)\s+long\b|\bbuying\b",
    re.IGNORECASE,
)
SHORT_OPEN_INTENT_RE = re.compile(
    r"\b(?:вхожу|захожу|открываю|открываем)\s+(?:в\s+)?(?:шорт|short)\b|"
    r"\bшорчу\b|\b(?:entering|going)\s+short\b|\bshorting\b",
    re.IGNORECASE,
)
# Explicit negation or lack of confirmation overrides otherwise positive
# keywords. This deliberately errs on the side of excluding uncertain posts.
NEGATED_OPEN_INTENT_RE = re.compile(
    r"\b(?:не|not|never)\s+(?:(?:буду|стал(?:а|и)?|собираюсь)\s+)?"
    r"(?:вхожу|захожу|открываю|открываем|входить|открывать|покупаю|покупаем|"
    r"покупать|шорчу|шортить|entering|opening|buying|shorting)\b",
    re.IGNORECASE,
)
UNCONFIRMED_SETUP_RE = re.compile(
    r"\b(?:не\s+подтвержд[её]н\w*|пока\s+не\s+подтвержд[её]н\w*|"
    r"жду\s+подтвержден\w*|без\s+подтвержден\w*|"
    r"not\s+confirmed|awaiting\s+confirmation)\b",
    re.IGNORECASE,
)


def _has_explicit_trade_intent(raw_text: str, direction: str | None) -> bool:
    if not direction:
        return False
    if NEGATED_OPEN_INTENT_RE.search(raw_text) or UNCONFIRMED_SETUP_RE.search(raw_text):
        return False
    if direction == "LONG" and LONG_OPEN_INTENT_RE.search(raw_text):
        return True
    if direction == "SHORT" and SHORT_OPEN_INTENT_RE.search(raw_text):
        return True
    return bool(
        GENERAL_OPEN_INTENT_RE.search(raw_text)
        and re.search(r"\b(?:LONG|SHORT|ЛОНГ|ШОРТ)\b", raw_text, re.IGNORECASE)
    )


def _response_diagnostics(response, html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    return {
        "http_status": getattr(response, "status_code", None),
        "final_url": getattr(response, "url", None),
        "content_type": getattr(response, "headers", {}).get("Content-Type"),
        "response_bytes": len(getattr(response, "content", b"") or html.encode("utf-8")),
        "visible_text_chars": len(text),
        "html_title": soup.title.get_text(" ", strip=True)[:160] if soup.title else None,
    }


def _feed_state(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    state_node = soup.find("script", id="__TRAMVAI_STATE__", type="application/json")
    if state_node is None or not state_node.string:
        raise ValueError("Public Pulse page did not contain its SSR state")
    try:
        state = json.loads(state_node.string)
    except json.JSONDecodeError as exc:
        raise ValueError("Public Pulse SSR state was not valid JSON") from exc
    feed = (
        state.get("stores", {})
        .get("seoSsrData", {})
        .get("pulseGetMainPage", {})
        .get("feed", {})
    )
    if feed.get("isError"):
        raise ValueError("Public Pulse feed SSR state reports an error")
    data = feed.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("Public Pulse SSR state did not contain a feed item list")
    return data


def _published_at(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _post_url(nickname: str, post_id: str) -> str:
    return (
        "https://www.tbank.ru/invest/social/profile/"
        f"{quote(nickname, safe='._-')}/{quote(post_id, safe='-')}/"
    )


def collect_tpulse_research(
    archive: ResearchArchive,
    url: str = TPULSE_FEED_URL,
    timeout: int = 25,
    limit: int = 50,
) -> dict[str, Any]:
    """Archive publicly visible T-Pulse feed posts; never publish them as signals."""
    response = requests.get(
        url,
        timeout=timeout,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
        },
    )
    response.raise_for_status()
    # requests may guess an incorrect legacy charset for this page. The SSR
    # payload is UTF-8; decode response bytes explicitly to preserve Russian text.
    try:
        html = response.content.decode("utf-8-sig")
    except (AttributeError, UnicodeDecodeError) as exc:
        raise ValueError("Public Pulse HTML was not valid UTF-8") from exc
    diagnostics = _response_diagnostics(response, html)
    # Pulse posts live in the server-rendered JSON script, not necessarily in
    # visible HTML text. Validate the response payload size here and let the
    # strict SSR parser below reject missing or malformed feed state.
    if diagnostics["response_bytes"] < 100:
        return {
            "source": TPULSE_SOURCE,
            "status": "blocked_or_empty",
            "posts_found": 0,
            "posts_saved": 0,
            "trade_candidates": 0,
            "duplicates": 0,
            "diagnostics": diagnostics,
            "scoring_eligible": False,
            "telegram_eligible": False,
            "note": "The public page response was too small; no posts were inferred",
        }

    feed = _feed_state(html)
    items = feed["items"][: max(1, min(int(limit), 100))]
    saved = 0
    duplicates = 0
    candidates = 0
    directions = {"LONG": 0, "SHORT": 0}
    missing_dates = 0
    errors: list[dict[str, str]] = []

    for post in items:
        try:
            if post.get("discriminator") != "post":
                continue
            if post.get("publicationStatus", "published") != "published":
                continue
            content = post.get("content") or {}
            raw_text = content.get("body") if content.get("discriminator") == "simple" else None
            if not isinstance(raw_text, str) or not raw_text.strip():
                continue

            owner = post.get("owner") or {}
            nickname = str(owner.get("nickname") or "").strip()
            author = str(owner.get("displayName") or nickname).strip() or None
            post_id = str(post.get("id") or "").strip()
            if not nickname or not post_id:
                errors.append({"post_id": post_id or "unknown", "error": "Missing public author or post ID"})
                continue

            published_at = _published_at(post.get("publishedAt"))
            if not published_at:
                missing_dates += 1
            source_url = _post_url(nickname, post_id)
            parsed = parse_signal(TPULSE_SOURCE, source_url, raw_text, published_at, author)
            ambiguous_direction = any(
                "Both LONG and SHORT markers" in note for note in parsed.parse_notes
            )
            trade_candidate = bool(
                parsed.instrument
                and parsed.direction
                and not ambiguous_direction
                and _has_explicit_trade_intent(raw_text, parsed.direction)
            )
            if trade_candidate:
                candidates += 1
                directions[parsed.direction] += 1

            version = str(post.get("version") or "1")
            idea_id = hashlib.sha256(
                f"tpulse|{post_id}|{version}".encode("utf-8")
            ).hexdigest()[:24]
            item = {
                "idea_id": idea_id,
                "source": TPULSE_SOURCE,
                "source_url": source_url,
                "author": author,
                "published_at": published_at,
                "instrument": parsed.instrument,
                "direction": parsed.direction,
                "horizon": classify_horizon(raw_text),
                "raw_text": raw_text.strip(),
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "metadata": {
                    "post_id": post_id,
                    "post_version": version,
                    "owner_id": owner.get("id"),
                    "owner_nickname": nickname,
                    "publication_status": post.get("publicationStatus", "published"),
                    "trade_candidate_for_review": trade_candidate,
                    "entry_price": parsed.entry_price,
                    "stop_price": parsed.stop_price,
                    "target_prices": parsed.target_prices,
                    "parse_notes": parsed.parse_notes,
                    "completeness": parsed.completeness,
                    "feed_url": url,
                    "research_only": True,
                },
            }
            if archive.save(item):
                saved += 1
            else:
                duplicates += 1
        except Exception as exc:
            errors.append({
                "post_id": str(post.get("id") or "unknown"),
                "error": str(exc)[:200],
            })

    return {
        "source": TPULSE_SOURCE,
        "status": "ok" if saved or duplicates else "empty",
        "posts_found": len(items),
        "posts_saved": saved,
        "trade_candidates": candidates,
        "by_direction": directions,
        "duplicates": duplicates,
        "missing_publication_dates": missing_dates,
        "feed_has_next": bool(feed.get("hasNext")),
        "next_cursor_available": bool(feed.get("nextCursor")),
        "partial_feed": bool(feed.get("hasNext")),
        "pagination_status": (
            "cursor_present_but_no_documented_public_next_url"
            if feed.get("hasNext") and feed.get("nextCursor")
            else "no_next_page"
        ),
        "errors": errors[:10],
        "index_diagnostics": diagnostics,
        "archive": str(archive.path),
        "scoring_eligible": False,
        "telegram_eligible": False,
        "virtual_trade_eligible": False,
        "note": (
            "Only the publicly rendered first feed page is inspected. The SSR "
            "cursor is recorded but not sent to an undocumented endpoint; "
            "no login, hidden endpoints, or authenticated content is used"
        ),
    }
