"""Research-only downside continuation screener for MOEX equities.

This module ranks candidates for analyst review. It does not create orders,
assume short-sale availability, or treat a drawdown alone as a short signal.
All market inputs must be supplied with their observation timestamp by a
separate, verified data adapter.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional


D = Decimal


@dataclass(frozen=True)
class DownsideSnapshot:
    secid: str
    observed_at: datetime
    price: Decimal
    peak_20d: Decimal
    return_5d_pct: Decimal
    return_20d_pct: Decimal
    benchmark_return_20d_pct: Decimal
    volume_ratio_20d: Decimal
    spread_pct: Decimal
    quote_age_seconds: int
    negative_fundamental_evidence: bool
    negative_news_catalyst: bool
    positive_counter_catalyst: bool = False

    def __post_init__(self) -> None:
        if not self.secid.strip() or self.observed_at.tzinfo is None:
            raise ValueError("secid and timezone-aware observed_at are required")
        if self.price <= 0 or self.peak_20d <= 0:
            raise ValueError("prices must be positive")
        if self.volume_ratio_20d < 0 or self.spread_pct < 0:
            raise ValueError("volume ratio and spread cannot be negative")
        if self.quote_age_seconds < 0:
            raise ValueError("quote_age_seconds cannot be negative")


@dataclass(frozen=True)
class DownsideAssessment:
    secid: str
    score: Decimal
    eligible_for_research: bool
    reasons: tuple[str, ...]
    exclusions: tuple[str, ...]
    drawdown_20d_pct: Decimal
    relative_weakness_20d_pct: Decimal


def assess_downside(snapshot: DownsideSnapshot, *,
                    min_drawdown_pct: Decimal = D("8"),
                    min_relative_weakness_pct: Decimal = D("5"),
                    min_volume_ratio: Decimal = D("1.2"),
                    max_spread_pct: Decimal = D("1.5"),
                    max_quote_age_seconds: int = 180) -> DownsideAssessment:
    """Score persistent, corroborated weakness; return research eligibility only."""
    drawdown = (snapshot.price / snapshot.peak_20d - D("1")) * D("100")
    relative = snapshot.return_20d_pct - snapshot.benchmark_return_20d_pct
    reasons: list[str] = []
    exclusions: list[str] = []
    score = D("0")

    if drawdown <= -min_drawdown_pct:
        score += D("20")
        reasons.append("20d_drawdown_confirmed")
    else:
        exclusions.append("insufficient_20d_drawdown")

    if snapshot.return_5d_pct < 0 and snapshot.return_20d_pct < 0:
        score += D("15")
        reasons.append("negative_5d_and_20d_momentum")
    else:
        exclusions.append("downtrend_not_confirmed_on_both_horizons")

    if relative <= -min_relative_weakness_pct:
        score += D("15")
        reasons.append("underperforming_benchmark")
    else:
        exclusions.append("no_material_relative_weakness")

    if snapshot.volume_ratio_20d >= min_volume_ratio:
        score += D("10")
        reasons.append("volume_confirms_selling_pressure")
    else:
        exclusions.append("volume_confirmation_missing")

    if snapshot.negative_fundamental_evidence:
        score += D("20")
        reasons.append("negative_fundamental_evidence")
    if snapshot.negative_news_catalyst:
        score += D("20")
        reasons.append("negative_news_catalyst")
    if not snapshot.negative_fundamental_evidence and not snapshot.negative_news_catalyst:
        exclusions.append("no_fundamental_or_news_catalyst")

    if snapshot.positive_counter_catalyst:
        score -= D("25")
        exclusions.append("positive_counter_catalyst_present")

    if snapshot.quote_age_seconds > max_quote_age_seconds:
        exclusions.append("stale_quote")
    if snapshot.spread_pct > max_spread_pct:
        exclusions.append("spread_too_wide")

    # A research candidate needs corroboration beyond price weakness:
    # at least one fundamental/news catalyst, no positive counter-catalyst,
    # fresh quote and acceptable spread.
    eligible = (
        score >= D("60")
        and (snapshot.negative_fundamental_evidence or snapshot.negative_news_catalyst)
        and not snapshot.positive_counter_catalyst
        and snapshot.quote_age_seconds <= max_quote_age_seconds
        and snapshot.spread_pct <= max_spread_pct
        and drawdown <= -min_drawdown_pct
        and relative <= -min_relative_weakness_pct
    )
    if not eligible:
        exclusions.append("research_threshold_not_met")

    return DownsideAssessment(
        secid=snapshot.secid,
        score=max(D("0"), min(D("100"), score)),
        eligible_for_research=eligible,
        reasons=tuple(reasons),
        exclusions=tuple(dict.fromkeys(exclusions)),
        drawdown_20d_pct=drawdown,
        relative_weakness_20d_pct=relative,
    )
