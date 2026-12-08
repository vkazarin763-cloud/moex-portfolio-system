from __future__ import annotations

from typing import Any

from .core import AgentOpinion, AIReviewer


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
                    f"Primary AI provider failed: {type(primary_error).__name__}"
                ) from primary_error
            try:
                return self.fallback.review(candidate)
            except Exception as fallback_error:
                raise RuntimeError(
                    "Both AI providers failed: "
                    f"primary={type(primary_error).__name__}, "
                    f"fallback={type(fallback_error).__name__}"
                ) from fallback_error
