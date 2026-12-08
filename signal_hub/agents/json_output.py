from __future__ import annotations

import json
import re
from typing import Any


def parse_json_object(content: Any, provider: str) -> dict[str, Any]:
    """Parse a model's JSON object, tolerating Markdown fences and short preambles."""
    raw = str(content or "").strip()
    if not raw:
        raise RuntimeError(f"{provider} returned an empty response")

    # Strip common Markdown code fences without assuming a language label.
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        raw = fenced.group(1).strip()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as original_error:
        # Some model versions prepend a sentence despite an explicit JSON-only prompt.
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            excerpt = re.sub(r"\s+", " ", raw)[:220]
            raise RuntimeError(
                f"{provider} returned non-JSON output: {excerpt!r}"
            ) from original_error
        try:
            data = json.loads(raw[start:end + 1])
        except json.JSONDecodeError as exc:
            excerpt = re.sub(r"\s+", " ", raw)[:220]
            raise RuntimeError(
                f"{provider} returned malformed JSON: {excerpt!r}"
            ) from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"{provider} response must be a JSON object")
    return data
