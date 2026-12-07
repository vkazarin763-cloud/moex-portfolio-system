from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo
import re

import requests
from bs4 import BeautifulSoup

from .horizons import classify_horizon
from .parser import parse_signal
from .research_archive import ResearchArchive

BCS_RECOMMENDATIONS_URL = "https://bcs-express.ru/category/torgovye-rekomendacii"
USER_AGENT = "Mozilla/5.0 (compatible; MOEXSignalResearch/1.0)"


def _published_at(node) -> str | None:
    time_node = node.select_one("time[datetime]")
    value = time_node.get("datetime") if time_node else None
    if value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            pass

    # BCS pages may expose time only as visible text, e.g. "19.11.2026 в 15:21".
    match = re.search(
        r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})\s*(?:в\s*)?(\d{1,2}):(\d{2})",
        node.get_text(" ", strip=True),
    )
    if not match:
        return None
    day, month, year, hour, minute = map(int, match.groups())
    try:
        local = datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("Europe/Moscow"))
        return local.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def _article_links(soup: BeautifulSoup, index_url: str) -> list[str]:
    base = urlparse(index_url)
    links: list[str] = []
    for anchor in soup.select("a[href]"):
        href = anchor.get("href", "").strip()
        if not href:
            continue
        absolute = urljoin(index_url, href)
        parsed = urlparse(absolute)
        if parsed.netloc != base.netloc or parsed.path.rstrip("/") == base.path.rstrip("/"):
            continue
        if not any(marker in parsed.path.lower() for marker in (
            "torgovye-rekomendacii", "/profit/post/"
        )):
            continue
        if absolute not in links:
            links.append(absolute)
    return links


def collect_bcs_research(
    archive: ResearchArchive,
    url: str = BCS_RECOMMENDATIONS_URL,
    timeout: int = 20,
    limit: int = 20,
) -> dict:
    """Collect BCS public recommendation articles into an isolated research archive."""
    headers = {"User-Agent": USER_AGENT}
    response = requests.get(url, timeout=timeout, headers=headers)
    response.raise_for_status()
    index_soup = BeautifulSoup(response.text, "html.parser")
    index_text = index_soup.get_text(" ", strip=True)
    if len(index_text) < 80:
        return {
            "source": "bcs-express-research", "status": "blocked",
            "articles_found": 0, "ideas_saved": 0,
            "note": "The public index returned too little readable text; no ideas were inferred",
        }

    links = _article_links(index_soup, url)[:max(1, min(limit, 50))]
    saved = 0
    duplicates = 0
    errors = []
    for article_url in links:
        try:
            article_response = requests.get(article_url, timeout=timeout, headers=headers)
            article_response.raise_for_status()
            soup = BeautifulSoup(article_response.text, "html.parser")
            node = soup.select_one("article, main, [class*='article'], [class*='content']")
            if node is None:
                node = soup.body
            if node is None:
                continue
            raw_text = node.get_text(" ", strip=True)
            title_node = soup.select_one("h1")
            title = title_node.get_text(" ", strip=True) if title_node else ""
            raw = (title + " " + raw_text).strip()
            if len(raw) < 80:
                continue
            published_at = _published_at(soup)
            author_node = soup.select_one(
                "[class*='author'] a, [class*='author'], [rel='author'], "
                "[class*='expert'] a, [class*='expert']"
            )
            author = author_node.get_text(" ", strip=True)[:120] if author_node else None
            parsed = parse_signal("bcs-express-research", article_url, raw, published_at, author)
            digest = hashlib.sha256((article_url + "|" + raw[:3000]).encode("utf-8")).hexdigest()[:24]
            item = {
                "idea_id": digest,
                "source": "bcs-express-research",
                "source_url": article_url,
                "author": author,
                "published_at": published_at,
                "instrument": parsed.instrument,
                "direction": parsed.direction,
                "horizon": classify_horizon(raw),
                "raw_text": raw,
                "collected_at": datetime.now(timezone.utc).isoformat(),
                "metadata": {
                    "title": title,
                    "parse_notes": parsed.parse_notes,
                    "completeness": parsed.completeness,
                    "status": "research_only",
                },
            }
            if archive.save(item):
                saved += 1
            else:
                duplicates += 1
        except Exception as exc:
            errors.append({"url": article_url, "error": str(exc)[:200]})

    return {
        "source": "bcs-express-research",
        "status": "ok" if saved or duplicates else ("empty" if links else "no_candidates"),
        "articles_found": len(links),
        "ideas_saved": saved,
        "duplicates": duplicates,
        "errors": errors[:5],
        "archive": str(archive.path),
        "scoring_eligible": False,
        "telegram_eligible": False,
    }
