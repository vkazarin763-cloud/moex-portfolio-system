from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

# Balanced Telegram policy for MOEX stocks/futures only.
IMMEDIATE_THRESHOLD = 70
DIGEST_THRESHOLD = 45
MAX_SIGNAL_AGE_HOURS = 72


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def secondary_review_threshold(instrument: Any) -> int:
    """Equities may enter secondary review at 50; futures retain 55."""
    return 50 if str(instrument or "").strip().upper().endswith("@MISX") else 55


def is_secondary_review_candidate(result: dict[str, Any]) -> bool:
    """Return whether a fresh digest signal qualifies for secondary AI review.

    The lower equity threshold only opens the review queue. The agent pipeline
    still requires a valid Finam/H1 plan, AI approval, and technical or
    independent-source confirmation before any delivery.
    """
    try:
        age_hours = float(result.get("signal_age_hours"))
        score = int(result.get("score") or 0)
    except (TypeError, ValueError):
        return False
    return (
        result.get("decision") == "digest"
        and score >= secondary_review_threshold(result.get("instrument"))
        and 0 <= age_hours <= 12
    )


def evaluate_signal(
    signal: dict[str, Any],
    *,
    now: datetime | None = None,
    source_closed_trades: int = 0,
    source_win_rate_pct: float | None = None,
    h1_confirmed: bool = False,
    trend_confirmed: bool = False,
    independent_sources: int = 1,
    is_option: bool = False,
    verified_futures: set[str] | None = None,
) -> dict[str, Any]:
    """Score a stock/futures signal for Telegram without changing paper tracking.

    Missing evidence earns zero points; it is never inferred or fabricated.
    Option ideas are deliberately excluded from this notification policy.
    """
    reasons: list[str] = []
    rejection_reasons: list[str] = []
    if is_option:
        return {"eligible": False, "score": 0, "decision": "excluded",
                "reasons": ["options use a separate notification channel"]}

    instrument = str(signal.get("instrument") or "").upper()
    direction = str(signal.get("direction") or "").upper()
    suffix = instrument.rsplit("@", 1)[-1] if "@" in instrument else ""
    if suffix == "MISX":
        instrument_supported = True
    elif suffix in {"RTSX", "RUSX", "FORTS"}:
        # A recognized MOEX derivatives MIC is enough for publication.
        # Finam catalog resolution is an enrichment/execution capability, not
        # a publication gate. Missing verification earns no technical points.
        instrument_supported = True
        if instrument not in (verified_futures or set()):
            reasons.append(
                "Finam не подтвердил контракт; публикация информационная, "
                "без котировки и технического подтверждения"
            )
    else:
        instrument_supported = False
        rejection_reasons.append("instrument does not have a supported MOEX market suffix")
    if not instrument_supported and not rejection_reasons:
        rejection_reasons.append("instrument is not a supported MOEX stock/futures market")
    if direction not in {"LONG", "SHORT"}:
        rejection_reasons.append("direction must be LONG or SHORT")
    if rejection_reasons:
        return {"eligible": False, "score": 0, "decision": "rejected",
                "reasons": rejection_reasons}

    score = 15  # recognized MOEX market suffix + explicit direction

    published_at = signal.get("published_at")
    if not published_at:
        return {"eligible": False, "score": score, "decision": "rejected",
                "reasons": ["publication timestamp is missing"]}
    current = now or datetime.now(timezone.utc)
    age_hours = (current - _parse_datetime(published_at)).total_seconds() / 3600
    if age_hours < 0:
        return {"eligible": False, "score": score, "decision": "rejected",
                "reasons": ["publication timestamp is in the future"]}
    if age_hours <= 6:
        score += 20
    elif age_hours <= 24:
        score += 15
    elif age_hours <= MAX_SIGNAL_AGE_HOURS:
        score += 5
    else:
        return {"eligible": False, "score": score, "decision": "rejected",
                "reasons": ["signal is older than 72 hours"]}
    reasons.append(f"signal age: {age_hours:.1f}h")

    # Source reputation is only used after a meaningful closed-trade sample.
    if source_closed_trades >= 20 and source_win_rate_pct is not None:
        if source_win_rate_pct >= 55:
            score += 15
            reasons.append("source history: at least 55% wins over 20+ closed trades")
        elif source_win_rate_pct >= 45:
            score += 8
            reasons.append("source history: 45–54.9% wins over 20+ closed trades")
        else:
            reasons.append("source history below 45% wins")
    else:
        reasons.append("source reputation not scored: fewer than 20 closed trades")

    if h1_confirmed:
        score += 20
        reasons.append("H1 confirmation present")
    else:
        reasons.append("H1 confirmation unavailable")

    if trend_confirmed:
        score += 15
        reasons.append("trend/indicator confirmation present")
    else:
        reasons.append("trend/indicator confirmation unavailable")

    if independent_sources >= 2:
        score += 15
        reasons.append(f"confirmed by {independent_sources} independent sources")
    else:
        reasons.append("no independent-source confirmation")

    if score >= IMMEDIATE_THRESHOLD:
        decision = "immediate"
    elif score >= DIGEST_THRESHOLD:
        decision = "digest"
    else:
        decision = "archive"
    return {"eligible": True, "score": score, "decision": decision,
            "reasons": reasons, "signal_age_hours": round(age_hours, 2)}
