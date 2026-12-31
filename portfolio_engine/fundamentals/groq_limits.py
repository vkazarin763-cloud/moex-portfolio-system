"""Privacy-preserving Groq quota diagnostics and local portfolio budget.

The provider's actual organization/project quota is authoritative. The local
accounting is limited to retained successful portfolio cycles and this run.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

TPM = 8000
TPD = 200000
MSK = timezone(timedelta(hours=3))


def quota_diagnostic(response):
    """Extract only known quota dimensions and numeric fields, never log the body."""
    try:
        body = response.json()
        error = body.get("error", {})
        message = error.get("message", "") if isinstance(error, dict) else ""
    except (ValueError, TypeError, AttributeError):
        message = ""
    if not isinstance(message, str):
        message = ""
    message = message[:4000]
    dimension = "unknown"
    patterns = {
        "TPD": r"tokens? per day|\bTPD\b",
        "RPD": r"requests? per day|\bRPD\b",
        "ITPM": r"input tokens? per minute|\bITPM\b",
        "OTPM": r"output tokens? per minute|\bOTPM\b",
        "TPM": r"tokens? per minute|\bTPM\b",
        "RPM": r"requests? per minute|\bRPM\b",
    }
    for key, pattern in patterns.items():
        if re.search(pattern, message, re.I):
            dimension = key
            break
    fields = {}
    for key in ("limit", "used", "requested"):
        match = re.search(r"\b" + key + r"\s*[:=]?\s*(\d[\d,]{0,11})(?![\d,])", message, re.I)
        if match:
            fields[key] = int(match.group(1).replace(",", ""))
    headers = {k.lower(): v for k, v in response.headers.items()}
    if dimension == "unknown" and headers.get("x-ratelimit-remaining-requests") == "0":
        dimension = "RPD"
    reason = dimension
    if dimension in ("TPM", "ITPM", "OTPM") and "requested" in fields and "limit" in fields and fields["requested"] > fields["limit"]:
        reason = "request_too_large"
    # Groq sometimes reports the delay only in the error message.
    match = re.search(r"(?:try again|retry)\s+in\s+((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)", message, re.I)
    retry = match.group(1).lower() if match else None
    return dict(dimension=dimension, reason=reason, retry_in=retry, **fields)


def local_budget(usage_path, *, prior_path="previous-paper/experimental-token-usage.json", now=None):
    """Return observed tokens and why to defer; not a provider quota query."""
    day = (now or datetime.now(MSK)).astimezone(MSK).date().isoformat()
    path = Path(usage_path)
    marker = path.with_suffix(".groq-daily-limit.json")
    total = 0
    try:
        if marker.exists():
            data = json.loads(marker.read_text())
            if data.get("reason") in ("RPD", "TPD"):
                return total, "provider_daily_limit_this_run"
        prior = Path(prior_path)
        if prior.exists():
            data = json.loads(prior.read_text())
            if data.get("date_msk") == day:
                count = data["daily"]["groq"]
                if type(count) is not int or count < 0:
                    raise ValueError("invalid historical usage")
                total += count
        if path.exists():
            for line in path.read_text().splitlines():
                event = json.loads(line)
                if event["provider"] == "groq":
                    count = event["total_tokens"]
                    if type(count) is not int or count < 0:
                        raise ValueError("invalid current usage")
                    total += count
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return total, "local_accounting_unavailable"
    # Reserve one full minute's allowance; do not pretend this is global usage.
    return total, "local_daily_budget" if total + TPM > TPD else None


def remember_daily_limit(usage_path, reason):
    if usage_path and reason in ("RPD", "TPD"):
        try:
            Path(usage_path).with_suffix(".groq-daily-limit.json").write_text(json.dumps({"reason": reason}))
        except OSError:
            print("GROQ DAILY LIMIT MARKER FAILED")
