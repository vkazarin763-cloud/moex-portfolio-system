from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse


def _clean_author(value: str | None) -> str:
    value = (value or "").strip().lower()
    value = re.sub(r"^@", "", value)
    value = re.sub(r"^https?://(?:www\\.)?", "", value)
    value = re.sub(r"[^a-zа-яё0-9_.-]+", " ", value, flags=re.I)
    return " ".join(value.split())[:120]


def telegram_channel(source_url: str | None) -> str | None:
    if not source_url:
        return None
    parsed = urlparse(source_url)
    host = (parsed.netloc or "").lower()
    if host not in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}:
        return None
    parts = [part for part in (parsed.path or "").split("/") if part]
    if parts and parts[0].lower() == "s":
        parts = parts[1:]
    if not parts or parts[0].lower() in {"share", "joinchat", "addstickers", "proxy", "c"}:
        return None
    return parts[0].lstrip("@").lower()


def provider_identity(source: str | None, source_url: str | None,
                      author: str | None = None) -> str:
    """Return a conservative identity; unknown authors never become invented providers."""
    source_key = (source or "unknown").strip().lower()
    channel = telegram_channel(source_url)
    if channel and source_key.startswith("telegram"):
        return f"telegram:{channel}"
    if source_key == "etpinvest":
        return "etpinvest:platform"
    if source_key in {"smart-lab", "tradingview"}:
        normalized_author = _clean_author(author)
        return (f"{source_key}:author:{normalized_author}"
                if normalized_author else f"{source_key}:unattributed")
    return f"{source_key}:platform"


def content_fingerprint(raw_text: str | None) -> str:
    """Fingerprint normalized text so exact cross-provider copies are not corroboration."""
    value = (raw_text or "").lower()
    value = re.sub(r"https?://\\S+", " ", value)
    value = re.sub(r"@[a-z0-9_]+", " ", value)
    value = re.sub(r"(?:👍|🔥|❤|❤️|👏|💬)\\s*\\d+", " ", value)
    value = re.sub(r"\\b\\d+\\s*(?:views?|просмотр(?:а|ов)?)\\b", " ", value)
    value = re.sub(r"\\s+\\d{1,2}:\\d{2}\\s*$", " ", value)
    value = re.sub(r"[^\\w]+", " ", value, flags=re.UNICODE)
    normalized = " ".join(value.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
