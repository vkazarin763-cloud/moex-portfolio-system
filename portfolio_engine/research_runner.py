"""Orchestrate one read-only MOEX/Finam downside research cycle.

Persistence is opt-in. This module has no broker order-placement capability.
The configured runner rejects persistence and uses only Finam authentication and GET data endpoints.
"""
from __future__ import annotations

# Data-only probe rerun: Finam timestamp parser now accepts RFC3339 payloads.

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Mapping, Protocol

from portfolio_engine.data.finam_news import FinamNewsEvent
from portfolio_engine.data.market_features import MarketFeatureError, build_downside_snapshot
from portfolio_engine.data.moex_iss import MoexISSClient, MoexISSError, MoexShare
from portfolio_engine.execution.finam_readonly import FinamNewsPageLimitError, FinamReadOnlyClient
from portfolio_engine.fundamentals.research import FundamentalAssessment, assess_fundamentals
from portfolio_engine.fundamentals.interfax_disclosure import InterfaxDisclosureClient, ingest_interfax_statements
from portfolio_engine.fundamentals.issuer_mapping import InstrumentIssuerMapping, load_issuer_registry
from portfolio_engine.fundamentals.quality_scoring import FundamentalQualityScore, score_fundamental_quality
from portfolio_engine.fundamentals.statements import FinancialStatement
from portfolio_engine.research_cycle import evaluate_and_record_virtual_short
from portfolio_engine.storage.supabase_short_trade_store import SupabaseShortTradeStore


class NewsReader(Protocol):
    def get_all_news_history(self, start: datetime, end: datetime, **kwargs) -> tuple[FinamNewsEvent, ...]: ...


class ShareMarketReader(Protocol):
    def search_shares(self, query: str = "", *, limit: int = 100) -> tuple[MoexShare, ...]: ...
    def get_share_quote(self, secid: str, boardid: str): ...
    def get_daily_candles(self, secid: str, *, date_from: str, date_till: str,
                          market: str = "shares", limit: int = 100,
                          max_pages: int = 20): ...


@dataclass(frozen=True)
class ResearchRunSummary:
    scanned_shares: int
    listing_filtered_shares: int
    evaluated_shares: int
    eligible_theses: int
    proposed_trades: int
    persisted_trades: int
    news_events_fetched: int
    exclusions: tuple[str, ...]
    data_errors: tuple[str, ...]


def run_news_catalyst_downside_cycle(
    market: ShareMarketReader,
    news_client: NewsReader,
    *,
    decision_at: datetime,
    persist: bool = False,
    trade_store: SupabaseShortTradeStore | None = None,
    benchmark_secid: str = "IMOEX",
    date_from: str,
    date_till: str,
    news_lookback_days: int = 7,
    max_shares: int = 500,
) -> ResearchRunSummary:
    """Evaluate listing-level 1-3 shares; persist only when explicitly enabled.

    This phase uses Finam news catalysts only. No unverified financial metrics are
    synthesized. Missing history, quotes, spread, lot size or timestamps exclude
    a share. MOEX history may be subscription-restricted and failures are recorded.
    """
    from datetime import timedelta

    if decision_at.tzinfo is None or news_lookback_days <= 0:
        raise ValueError("timezone-aware decision_at and positive news lookback required")
    if not 1 <= max_shares <= 500:
        raise ValueError("max_shares must be between 1 and 500")
    if persist and trade_store is None:
        raise ValueError("trade_store is required when persist=True")

    shares = market.search_shares(limit=max_shares)
    eligible_shares = tuple(sorted(
        (s for s in shares if s.listing_level in (1, 2, 3)
         and s.lot_size is not None and s.lot_size > 0
         and s.primary_boardid),
        key=lambda s: s.secid,
    ))
    exclusions: list[str] = []
    errors: list[str] = []
    news = news_client.get_all_news_history(
        decision_at - timedelta(days=news_lookback_days), decision_at,
        page_size=100, max_pages=20,
    )
    benchmark = market.get_daily_candles(
        benchmark_secid, date_from=date_from, date_till=date_till,
        market="index", limit=100, max_pages=20,
    )
    proposed = eligible = persisted = evaluated = 0

    for share in eligible_shares:
        try:
            candles = market.get_daily_candles(
                share.secid, date_from=date_from, date_till=date_till,
                market="shares", limit=100, max_pages=20,
            )
            quote = market.get_share_quote(share.secid, share.primary_boardid)
            snapshot = build_downside_snapshot(
                share.secid, candles, quote, benchmark, as_of=decision_at
            )
            result = evaluate_and_record_virtual_short(
                snapshot, decision_at=decision_at, news_events=news,
                lot_size=share.lot_size,
                trade_store=trade_store if persist else None,
            )
            evaluated += 1
            if result.assessment.eligible_for_research:
                eligible += 1
            exclusions.extend(f"{share.secid}:{reason}" for reason in result.exclusions)
            if result.trade is not None:
                proposed += 1
                if persist:
                    persisted += 1
        except (MoexISSError, MarketFeatureError, ValueError) as exc:
            errors.append(f"{share.secid}:{type(exc).__name__}")
        except Exception as exc:
            # Keep one bad issuer from aborting the whole research batch.
            errors.append(f"{share.secid}:unexpected_{type(exc).__name__}")

    return ResearchRunSummary(
        scanned_shares=len(shares),
        listing_filtered_shares=len(eligible_shares),
        evaluated_shares=evaluated,
        eligible_theses=eligible,
        proposed_trades=proposed,
        persisted_trades=persisted,
        news_events_fetched=len(news),
        exclusions=tuple(exclusions),
        data_errors=tuple(errors),
    )


def run_configured_news_catalyst_cycle(
    *,
    decision_at: datetime, date_from: str, date_till: str,
    persist: bool = False, max_shares: int = 500,
    market_client: ShareMarketReader | None = None,
    news_client: NewsReader | None = None,
    shares: tuple[MoexShare, ...] | None = None,
) -> FundamentalResearchRunSummary:
    """Run quote-independent fundamental discovery using Finam GET news only.

    date_from/date_till remain accepted for workflow compatibility; the
    fundamental research pass does not require market candles or live prices.
    The configured runner never persists and never writes to Supabase.
    """
    if persist:
        raise ValueError("Configured research runner is read-only; persistence is disabled")
    market = market_client or MoexISSClient()
    news = news_client or FinamReadOnlyClient.from_env()
    if news_client is None:
        news.authenticate()
    registry_path = Path(__file__).parent / "fundamentals" / "issuer_registry.json"
    issuer_mappings = load_issuer_registry(registry_path, as_of=decision_at)
    interfax_client = InterfaxDisclosureClient() if issuer_mappings else None
    return run_fundamental_research_cycle(
        market, news, decision_at=decision_at, max_shares=max_shares,
        issuer_mappings=issuer_mappings, interfax_client=interfax_client,
        shares=shares,
    )


@dataclass(frozen=True)
class FundamentalResearchRunSummary:
    scanned_shares: int
    listing_filtered_shares: int
    fundamental_assessed: int
    fundamental_evidence_complete: int
    fundamental_scored: int
    fundamental_candidates: int
    fundamental_unscored: int
    insufficient_fundamental_data: int
    ranked_instruments: tuple[str, ...]
    quality_scores: tuple[FundamentalQualityScore, ...]
    execution_ready: int
    execution_blocked: int
    execution_blocked_reasons: tuple[str, ...]
    news_events_fetched: int
    news_history_complete: bool
    news_history_warning: str | None
    assessments: tuple[FundamentalAssessment, ...]
    issuer_reports_attempted: int = 0
    financial_statements_ingested: int = 0
    financial_ingestion_errors: tuple[str, ...] = ()
    fundamental_analysis_at: datetime | None = None


def run_fundamental_research_cycle(
    market: ShareMarketReader,
    news_client: NewsReader,
    *,
    decision_at: datetime,
    statements_by_instrument: Mapping[str, tuple[FinancialStatement, ...]] | None = None,
    issuer_mappings: tuple[InstrumentIssuerMapping, ...] = (),
    interfax_client: InterfaxDisclosureClient | None = None,
    news_lookback_days: int = 7,
    max_shares: int = 500,
    shares: tuple[MoexShare, ...] | None = None,
) -> FundamentalResearchRunSummary:
    """Discover and assess companies without requesting current quotes or candles.

    Until verified issuer mappings and statement ingestion are supplied, issuers
    are explicitly marked insufficient rather than assigned synthetic metrics.
    News is collected as separate evidence for subsequent event classification.
    Execution is intentionally not evaluated in this research-only pass.
    """
    if decision_at.tzinfo is None or decision_at.utcoffset() is None:
        raise ValueError("timezone-aware decision_at is required")
    if not 1 <= max_shares <= 500 or news_lookback_days <= 0:
        raise ValueError("max_shares must be 1..500 and news lookback must be positive")
    shares = tuple(shares) if shares is not None else market.search_shares(limit=max_shares)
    if len(shares) > max_shares:
        raise ValueError("provided share universe exceeds max_shares")
    eligible = tuple(sorted(
        (share for share in shares if share.listing_level in (1, 2, 3)
         and share.lot_size is not None and share.lot_size > 0
         and bool(share.primary_boardid)),
        key=lambda share: share.secid,
    ))
    news_complete = True
    news_warning = None
    try:
        news = news_client.get_all_news_history(
            decision_at - timedelta(days=news_lookback_days), decision_at,
            page_size=100, max_pages=20,
        )
    except FinamNewsPageLimitError as exc:
        # Keep the normalized recent events, but label the news evidence as
        # incomplete. A pagination cap must not suppress independent financial
        # statement research or be mistaken for a complete news scan.
        news = exc.events
        news_complete = False
        news_warning = f"page_limit_reached_after_{exc.pages_fetched}_pages"
    supplied = dict(statements_by_instrument or {})
    if interfax_client is not None and not issuer_mappings:
        raise ValueError("verified issuer mappings are required for Interfax report ingestion")
    if issuer_mappings and interfax_client is None:
        raise ValueError("interfax_client is required when verified issuer mappings are supplied")
    ingestion_errors: list[str] = []
    ingested_count = 0
    if issuer_mappings:
        for mapping in issuer_mappings:
            try:
                ingested = ingest_interfax_statements(
                    (mapping,), interfax_client, decision_at=decision_at,
                    reporting_basis="RAS", max_annual_reports=2,
                )
                for statement in ingested:
                    supplied[statement.instrument] = supplied.get(statement.instrument, ()) + (statement,)
                ingested_count += len(ingested)
            except Exception as exc:
                # A portal outage or malformed issuer page must not suppress
                # independent research for other verified issuers.
                ingestion_errors.append(f"{mapping.secid}:{type(exc).__name__}:{str(exc)[:120]}")
    available_statements = tuple(
        statement for statements in supplied.values() for statement in statements
    )
    analysis_at = max(
        (decision_at, *(statement.retrieved_at for statement in available_statements))
    )
    assessments = tuple(
        assess_fundamentals(share.secid, supplied.get(share.secid, ()), decision_at=analysis_at)
        for share in eligible
    )
    ready = sum(item.status == "ready_for_fundamental_scoring" for item in assessments)
    insufficient = len(assessments) - ready
    scoring_profiles = {mapping.secid: mapping.scoring_profile for mapping in issuer_mappings}
    quality_scores = tuple(
        (
            FundamentalQualityScore(
                instrument=share.secid,
                status="sector_specific_model_required",
                score=None,
                growth_score=None,
                profitability_score=None,
                stability_score=None,
                revenue_growth=None,
                net_margin=None,
                debt_to_equity=None,
                operating_cash_conversion=None,
                period_end=None,
                reasons=("bank_financial_statements_require_bank_specific_scoring_model",),
            )
            if scoring_profiles.get(share.secid, "industrial") == "bank"
            else score_fundamental_quality(
                share.secid, supplied.get(share.secid, ()), decision_at=analysis_at,
            )
        )
        for share in eligible
    )
    ranked = tuple(sorted(
        (item for item in quality_scores if item.status == "scored"),
        key=lambda item: (-item.score, item.instrument),
    ))
    scored_count = len(ranked)
    return FundamentalResearchRunSummary(
        scanned_shares=len(shares),
        listing_filtered_shares=len(eligible),
        fundamental_assessed=len(assessments),
        fundamental_evidence_complete=ready,
        fundamental_scored=scored_count,
        fundamental_candidates=scored_count,
        fundamental_unscored=len(eligible) - scored_count,
        insufficient_fundamental_data=insufficient,
        ranked_instruments=tuple(item.instrument for item in ranked),
        quality_scores=quality_scores,
        execution_ready=0,
        execution_blocked=len(eligible),
        execution_blocked_reasons=("execution_gate_not_run_in_research_cycle",),
        news_events_fetched=len(news),
        news_history_complete=news_complete,
        news_history_warning=news_warning,
        assessments=assessments,
        issuer_reports_attempted=len(issuer_mappings),
        financial_statements_ingested=ingested_count,
        financial_ingestion_errors=tuple(ingestion_errors),
        fundamental_analysis_at=analysis_at,
    )
