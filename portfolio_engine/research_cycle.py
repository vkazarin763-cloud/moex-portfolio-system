"""Timestamp-safe research pipeline joining MOEX quotes, Finam news and the paper short ledger."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Iterable, Protocol
from portfolio_engine.downside_screen import DownsideAssessment, DownsideSnapshot, assess_downside
from portfolio_engine.models import Evidence
from portfolio_engine.data.finam_news import FinamNewsEvent
from portfolio_engine.virtual_short_ledger import ShortFeeModel, ShortTrade, open_short

class VirtualTradeStore(Protocol):
    def save_if_new(self, trade: ShortTrade, *, evidence_keys: tuple[str, ...] = ()) -> bool: ...


@dataclass(frozen=True)
class DownsideCycleResult:
    assessment: DownsideAssessment
    thesis_id: str | None
    trade: ShortTrade | None
    exclusions: tuple[str, ...]

def evaluate_and_record_virtual_short(snapshot: DownsideSnapshot, *, decision_at: datetime,
        news_events: Iterable[FinamNewsEvent] = (),
        fundamental_evidence: Iterable[Evidence] = (), lot_size: int,
        existing_thesis_ids: set[str] | frozenset[str] = frozenset(),
        fee_model: ShortFeeModel = ShortFeeModel(),
        trade_store: VirtualTradeStore | None = None) -> DownsideCycleResult:
    """Evaluate one share. Persist thesis_id with a UNIQUE constraint for retry safety."""
    if decision_at.tzinfo is None:
        raise ValueError("decision_at must be timezone-aware")
    if lot_size <= 0:
        raise ValueError("verified positive lot_size is required")
    if snapshot.observed_at > decision_at:
        assessment = assess_downside(snapshot)
        return DownsideCycleResult(assessment, None, None, ("future_quote",))

    age = int((decision_at - snapshot.observed_at).total_seconds())
    valid_fundamentals = tuple(e for e in fundamental_evidence
                               if e.is_point_in_time_valid(decision_at))
    supplied_news = tuple(news_events)
    matched_news = tuple(e for e in supplied_news if not e.deleted
        and snapshot.secid in e.symbols and e.published_at is not None
        and e.received_at is not None and e.published_at <= decision_at
        and e.received_at <= decision_at)
    exclusions = []
    if any(snapshot.secid in e.symbols and not e.deleted
           and (e.published_at is None or e.received_at is None) for e in supplied_news):
        exclusions.append("news_missing_point_in_time_timestamp")

    enriched = DownsideSnapshot(
        secid=snapshot.secid, observed_at=snapshot.observed_at, price=snapshot.price,
        peak_20d=snapshot.peak_20d, return_5d_pct=snapshot.return_5d_pct,
        return_20d_pct=snapshot.return_20d_pct,
        benchmark_return_20d_pct=snapshot.benchmark_return_20d_pct,
        volume_ratio_20d=snapshot.volume_ratio_20d, spread_pct=snapshot.spread_pct,
        quote_age_seconds=age, negative_fundamental_evidence=bool(valid_fundamentals),
        negative_news_catalyst=bool(matched_news),
        positive_counter_catalyst=snapshot.positive_counter_catalyst)
    assessment = assess_downside(enriched)
    if exclusions:
        assessment = DownsideAssessment(assessment.secid, assessment.score, False,
            assessment.reasons, tuple(dict.fromkeys((*assessment.exclusions, *exclusions))),
            assessment.drawdown_20d_pct, assessment.relative_weakness_20d_pct)
    if not assessment.eligible_for_research:
        return DownsideCycleResult(assessment, None, None, assessment.exclusions)

    keys = [f"F:{e.reference}:{e.content_hash}" for e in valid_fundamentals]
    keys += [f"N:{e.source}:{e.news_id}:{e.version}" for e in matched_news]
    thesis_id = sha256("|".join([snapshot.secid, *sorted(keys)]).encode()).hexdigest()
    if thesis_id in existing_thesis_ids:
        return DownsideCycleResult(assessment, thesis_id, None,
                                   ("duplicate_thesis_already_recorded",))
    trade = open_short(instrument=snapshot.secid, opened_at=decision_at,
        entry_price=snapshot.price, lots=1, lot_size=lot_size, fee_model=fee_model,
        thesis_id=thesis_id,
        note="Research-only downside continuation; verify borrowability separately.")
    if trade_store is not None and not trade_store.save_if_new(trade, evidence_keys=tuple(sorted(keys))):
        return DownsideCycleResult(assessment, thesis_id, None,
                                   ("duplicate_thesis_already_persisted",))
    return DownsideCycleResult(assessment, thesis_id, trade, ())
