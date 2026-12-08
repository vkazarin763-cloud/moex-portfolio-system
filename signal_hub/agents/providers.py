from __future__ import annotations

import os
import re
from typing import Any

from .core import AgentOpinion, AIReviewer


def _safe_error(error: Exception) -> str:
    """Keep useful provider diagnostics while redacting configured credentials."""
    message = " ".join(str(error).split())
    for name in ("GROQ_API_KEY", "GIGACHAT_CREDENTIALS"):
        secret = os.getenv(name, "").strip()
        if secret:
            message = message.replace(secret, "[REDACTED]")
    message = re.sub(r"(?i)(bearer|basic)\s+[A-Za-z0-9._~+/=-]+", r"\1 [REDACTED]", message)
    return message[:280] or type(error).__name__


class FallbackAIReviewer:
    """Try primary first; call secondary only when primary errors."""

    def __init__(self, primary: AIReviewer | None, fallback: AIReviewer | None) -> None:
        if primary is None and fallback is None:
            raise RuntimeError("No AI provider is configured")
        self.primary = primary
        self.fallback = fallback

    def review(self, candidate: dict[str, Any]) -> AgentOpinion:
        if self.primary is None:
            return self.fallback.review(candidate)  # type: ignore[union-attr]
        try:
            return self.primary.review(candidate)
        except Exception as primary_error:
            if self.fallback is None:
                raise RuntimeError(
                    f"Primary AI provider failed: {_safe_error(primary_error)}"
                ) from primary_error
            try:
                return self.fallback.review(candidate)
            except Exception as fallback_error:
                raise RuntimeError(
                    "Both AI providers failed: "
                    f"primary={_safe_error(primary_error)}; "
                    f"fallback={_safe_error(fallback_error)}"
                ) from fallback_error
