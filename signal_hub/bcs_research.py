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
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _meta(soup: BeautifulSoup, *selectors: str) -> str | None:
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            value = (node.get("content") or node.get_text(" ", strip=True) or "").strip()
            if value:
                return value
    return None


def _published_at(node) -> str | None:
    time_node = node.select_one("time[datetime]")
    value = time_node.get("datetime") if time_node else None
    if not value and isinstance(node, BeautifulSoup):
        value = _meta(
            node,
            'meta[property="article:published_time"]',
            'meta[property="og:article:published_time"]',
            'meta[name="date"]',
        )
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


def _response_diagnostics(response, soup: BeautifulSoup) -> dict:
    text = soup.get_text(" ", strip=True)
    excerpt = re.sub(r"\s+", " ", text)[:300]
    return {
        "http_status": getattr(response, "status_code", None),
        "final_url": getattr(response, "url", None),
        "content_type": getattr(response, "headers", {}).get("Content-Type"),
        "response_bytes": len(getattr(response, "content", b"") or getattr(response, "text", "").encode("utf-8")),
        "visible_text_chars": len(text),
        "html_title": soup.title.get_text(" ", strip=True)[:160] if soup.title else None,
        "response_excerpt": excerpt,
    }


def _request_headers(referer: str | None = None) -> dict[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    if referer:
        headers["Referer"] = referer
    return headers


def collect_bcs_research(
    archive: ResearchArchive,
    url: str = BCS_RECOMMENDATIONS_URL,
    timeout: int = 20,
    limit: int = 20,
) -> dict:
    """Collect publicly available BCS recommendation metadata/text into an isolated archive."""
    response = requests.get(url, timeout=timeout, headers=_request_headers())
    response.raise_for_status()
    index_soup = BeautifulSoup(response.text, "html.parser")
    index_text = index_soup.get_text(" ", strip=True)
    diagnostics = _response_diagnostics(response, index_soup)
    if len(index_text) < 80:
        return {
            "source": "bcs-express-research",
            "status": "blocked",
            "articles_found": 0,
            "ideas_saved": 0,
            "duplicates": 0,
            "diagnostics": diagnostics,
            "note": "The index response contained too little readable text; no ideas were inferred",
            "scoring_eligible": False,
            "telegram_eligible": False,
        }

    links = _article_links(index_soup, url)[:max(1, min(limit, 50))]
    saved = 0
    duplicates = 0
    metadata_only = 0
    errors = []
    for article_url in links:
        try:
            article_response = requests.get(
                article_url, timeout=timeout, headers=_request_headers(url)
            )
            article_response.raise_for_status()
            soup = BeautifulSoup(article_response.text, "html.parser")

            title = (
                _meta(soup, 'meta[property="og:title"]', 'meta[name="twitter:title"]')
                or (soup.select_one("h1").get_text(" ", strip=True) if soup.select_one("h1") else "")
            )
            description = _meta(
                soup,
                'meta[property="og:description"]',
                'meta[name="description"]',
                'meta[name="twitter:description"]',
            ) or ""
            article_node = soup.select_one("article")
            if article_node is None:
                article_node = soup.select_one("main")
            if article_node is None:
                article_node = soup.body
            visible_text = article_node.get_text(" ", strip=True) if article_node else ""
            # Exclude navigation/recommendation widgets where possible. OpenGraph metadata
            # is still retained when the article body is behind a subscription wall.
            raw = " ".join(part for part in (title, description, visible_text) if part).strip()
            if len(raw) < 20:
                errors.append({
                    "url": article_url,
                    "error": "No usable public title, description, or article text",
                    "diagnostics": _response_diagnostics(article_response, soup),
                })
                continue

            published_at = _published_at(soup)
            author = _meta(
                soup,
                'meta[name="author"]',
                'meta[property="article:author"]',
                'meta[name="article:author"]',
            )
            if not author:
                author_node = soup.select_one(
                    "[class*='author'] a, [class*='author'], [rel='author'], "
                    "[class*='expert'] a, [class*='expert']"
                )
                author = author_node.get_text(" ", strip=True) if author_node else None
            author = author[:120] if author else None

            parsed = parse_signal("bcs-express-research", article_url, raw, published_at, author)
            digest = hashlib.sha256((article_url + "|" + raw[:3000]).encode("utf-8")).hexdigest()[:24]
            body_available = bool(visible_text and len(visible_text) >= 300)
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
                    "description": description,
                    "parse_notes": parsed.parse_notes,
                    "completeness": parsed.completeness,
                    "access_level": "public_article_text" if body_available else "public_metadata_only",
                    "status": "research_only",
                },
            }
            if archive.save(item):
                saved += 1
                if not body_available:
                    metadata_only += 1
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
        "metadata_only": metadata_only,
        "errors": errors[:5],
        "index_diagnostics": diagnostics,
        "archive": str(archive.path),
        "scoring_eligible": False,
        "telegram_eligible": False,
    }
