from __future__ import annotations

from .finam_marketdata import FinamMarketData
from .ledger import Ledger
from .ledger import _dt
from .options import resolve_option_contract
from .trade_management import evaluate_hourly_management
from .trade_comparison import simulate_exit_comparison
from .market_hours import MoexTradingCalendar, market_for_instrument
from datetime import date, datetime, timedelta, timezone
import math


def _fresh_closed_m1_quote(bars: list[dict], now: datetime,
                            max_age_seconds: int) -> dict | None:
    """Return the newest completed M1 close only when its close time is fresh."""
    candidates = []
    for bar in bars or []:
        try:
            if bar.get("is_data_snapshot") is True:
                continue
            started_at = _dt(bar["timestamp"])
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)
            closed_at = started_at.astimezone(timezone.utc) + timedelta(minutes=1)
            age_seconds = (now.astimezone(timezone.utc) - closed_at).total_seconds()
            if not 0 <= age_seconds <= max_age_seconds:
                continue
            raw_close = bar["close"]
            if isinstance(raw_close, dict):
                raw_close = raw_close.get("value")
            price = float(raw_close)
            raw_volume = bar["volume"]
            if isinstance(raw_volume, dict):
                raw_volume = raw_volume.get("value")
            volume = float(raw_volume)
            if (
                price <= 0 or not math.isfinite(price)
                or volume <= 0 or not math.isfinite(volume)
            ):
                continue
            candidates.append((closed_at, price))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    if not candidates:
        return None
    closed_at, price = max(candidates, key=lambda item: item[0])
    return {
        "price": price,
        "observed_at": closed_at.isoformat(),
        "source": "Finam Trade API · completed M1 candle",
    }


def sync_finam_prices(ledger: Ledger, client: FinamMarketData | None = None,
                      calendar: MoexTradingCalendar | None = None,
                      now: datetime | None = None,
                      max_quote_age_seconds: int = 300) -> dict:
    """Open/update paper entries only from fresh quotes during the current MOEX session.

    Historical last-trade quotes are never used to create backdated virtual entries.
    """
    client = client or FinamMarketData()
    calendar = calendar or MoexTradingCalendar()
    sync_now = now or datetime.now(timezone.utc)
    if sync_now.tzinfo is None:
        sync_now = sync_now.replace(tzinfo=timezone.utc)
    sync_now = sync_now.astimezone(timezone.utc)
    sync_now_iso = sync_now.isoformat()
    dedup = ledger.deduplicate_existing_signals()
    stale_signal_audit = ledger.quarantine_stale_pending_signals(sync_now)
    pending = ledger.pending_virtual_signals()
    result = {"provider": "Finam Trade API", "quotes": 0, "opened_virtual_trades": 0,
              "updated_open_trades": 0, "skipped_prepublication": 0,
              "skipped_outside_session": 0, "skipped_outside_session_updates": 0,
              "skipped_stale_quotes": 0, "skipped_stale_quote_updates": 0,
              "calendar_errors": [], "opened_virtual_trade_details": [],
              "rejected_pending_instruments": 0, "invalidated_open_trades": 0,
              "blocked_repeated_same_direction": 0,
              **stale_signal_audit,
              "closed_by_stop_loss": 0, "closed_by_take_profit": 0,
              "partially_closed_by_take_profit": 0,
              "closed_by_reverse_signal": 0, "closed_by_time_exit": 0,
              "management_candidates": 0, "management_snapshots_saved": 0,
              "management_data_unavailable": 0, "management_errors": [],
              "m1_fallback_attempts": 0, "m1_fallback_unavailable": 0,
              "updated_open_trades_from_m1_bars": 0, "m1_fallback_errors": [],
              "comparison_snapshots_saved": 0, "comparison_data_unavailable": 0,
              **dedup,
              "option_chains_checked": 0, "option_contracts_resolved": 0,
              "option_quotes": 0, "opened_option_trades": 0,
              "updated_option_trades": 0, "option_errors": [], "errors": []}
    calendar_failed_markets: set[str] = set()

    def session_is_open(timestamp: str, market: str) -> bool:
        if market in calendar_failed_markets:
            return False
        try:
            return calendar.is_open_at(timestamp, market)
        except Exception as exc:
            calendar_failed_markets.add(market)
            result["calendar_errors"].append({
                "market": market, "error": str(exc)[:300],
                "policy": "fail_closed_no_new_entries_or_marks",
            })
            return False

    def quote_is_fresh(quote: dict) -> bool:
        observed = _dt(quote["observed_at"])
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        age_seconds = (sync_now - observed.astimezone(timezone.utc)).total_seconds()
        return 0 <= age_seconds <= max_quote_age_seconds

    # Validate old queued symbols against Finam active instruments before requesting quotes.
    if hasattr(client, "resolve_symbol"):
        for item in pending:
            try:
                resolved = client.resolve_symbol(item["instrument"])
                if resolved != item["instrument"]:
                    ledger.normalize_pending_instrument(item["signal_id"], resolved)
            except LookupError as exc:
                if ledger.reject_pending_instrument(item["signal_id"], str(exc)):
                    result["rejected_pending_instruments"] += 1
        pending = ledger.pending_virtual_signals()
    # Validate already-open legacy trades too. Invalid records remain archived but
    # are removed from open tracking and all performance calculations.
    valid_open_instruments = set()
    for instrument in ledger.open_trade_instruments():
        try:
            if hasattr(client, "resolve_symbol"):
                client.resolve_symbol(instrument)
            valid_open_instruments.add(instrument)
        except LookupError as exc:
            result["invalidated_open_trades"] += ledger.invalidate_open_trades_for_instrument(
                instrument, str(exc))
    instruments = valid_open_instruments
    instruments.update(item["instrument"] for item in pending)
    quotes = {}
    for instrument in sorted(instruments):
        try:
            quotes[instrument] = client.latest_quote(instrument)
            result["quotes"] += 1
        except Exception as exc:
            result["errors"].append({"instrument": instrument, "error": str(exc)[:300]})
    for item in pending:
        quote = quotes.get(item["instrument"])
        if not quote:
            continue
        if _dt(quote["observed_at"]) < _dt(item["published_at"]):
            result["skipped_prepublication"] += 1
            continue
        market = market_for_instrument(item["instrument"])
        # The exchange must be open now, not merely at the historical quote timestamp.
        if not session_is_open(sync_now_iso, market):
            result["skipped_outside_session"] += 1
            continue
        if not quote_is_fresh(quote):
            result["skipped_stale_quotes"] += 1
            continue
        if not session_is_open(quote["observed_at"], market):
            result["skipped_outside_session"] += 1
            continue
        try:
            if ledger.open_virtual_trade(item["signal_id"], quote["observed_at"],
                                         quote["price"], quote["source"]):
                result["opened_virtual_trades"] += 1
                result["opened_virtual_trade_details"].append({
                    "signal_id": item["signal_id"],
                    "instrument": item["instrument"],
                    "direction": item["direction"],
                    "published_at": item["published_at"],
                    "quote_observed_at": quote["observed_at"],
                    "opened_at": quote["observed_at"],
                    "entry_price": quote["price"],
                    "price_source": quote["source"],
                    "market": market,
                    "session_validated_at_quote_timestamp": True,
                })
            elif (ledger.paper_tracking_exclusion_reason(item["signal_id"]) or "").startswith(
                "Repeated same-direction signal"
            ):
                result["blocked_repeated_same_direction"] += 1
        except Exception as exc:
            result["errors"].append({"signal_id": item["signal_id"], "error": str(exc)[:300]})
    management_bars_cache: dict[str, list[dict]] = {}
    m1_bars_cache: dict[str, list[dict]] = {}
    for instrument in ledger.open_trade_instruments():
        market = market_for_instrument(instrument)
        if not session_is_open(sync_now_iso, market):
            result["skipped_outside_session_updates"] += 1
            continue
        quote = quotes.get(instrument)
        used_m1_fallback = False
        if not quote or not quote_is_fresh(quote):
            result["m1_fallback_attempts"] += 1
            try:
                if hasattr(client, "historical_bars"):
                    if instrument not in m1_bars_cache:
                        m1_bars_cache[instrument] = client.historical_bars(
                            instrument, "TIME_FRAME_M1",
                            sync_now - timedelta(minutes=10), sync_now,
                        )
                    fallback_quote = _fresh_closed_m1_quote(
                        m1_bars_cache[instrument], sync_now, max_quote_age_seconds,
                    )
                    if fallback_quote:
                        quote = fallback_quote
                        used_m1_fallback = True
                    else:
                        result["m1_fallback_unavailable"] += 1
                else:
                    result["m1_fallback_unavailable"] += 1
            except Exception as exc:
                result["m1_fallback_unavailable"] += 1
                result["m1_fallback_errors"].append({
                    "instrument": instrument, "error": str(exc)[:300],
                })
        if not quote or not quote_is_fresh(quote):
            result["skipped_stale_quote_updates"] += 1
            continue
        if not session_is_open(quote["observed_at"], market):
            result["skipped_outside_session_updates"] += 1
            continue
        try:
            updated = ledger.mark_to_market(
                instrument, quote["observed_at"], quote["price"], quote["source"])
            result["updated_open_trades"] += updated
            if used_m1_fallback:
                result["updated_open_trades_from_m1_bars"] += updated
                # M1 closes improve the displayed mark, but do not trigger exits:
                # only a fresh live quote may drive SL/TP/reverse/time exit logic.
                continue

            # Shadow-only H1 management: it records recommendations but never
            # changes the existing virtual-trade stop/target or closes a trade.
            if hasattr(client, "historical_bars"):
                try:
                    if instrument not in management_bars_cache:
                        management_bars_cache[instrument] = client.historical_bars(
                            instrument, "TIME_FRAME_H1",
                            sync_now - timedelta(days=30), sync_now,
                        )
                    h1_bars = management_bars_cache[instrument]
                    for trade in ledger.open_trade_management_candidates(instrument):
                        result["management_candidates"] += 1
                        plan = ledger.get_agent_trade_plan(trade["signal_id"])
                        if not plan:
                            result["management_data_unavailable"] += 1
                            continue
                        state = ledger.get_trade_management_state(trade["signal_id"])
                        if not state:
                            stop = float(plan.get("stop") or 0)
                            targets = plan.get("targets") or []
                            if not ledger.initialize_trade_management(
                                trade["signal_id"], trade["direction"],
                                trade["entry_price"], stop,
                                [float(value) for value in targets],
                                sync_now_iso,
                            ):
                                result["management_data_unavailable"] += 1
                                continue
                            state = ledger.get_trade_management_state(trade["signal_id"])
                        management_plan = {
                            "available": True,
                            "direction": trade["direction"],
                            "entry": trade["entry_price"],
                            "initial_stop": state["initial_stop"],
                            "current_stop": state["current_stop"],
                            "targets": [
                                *state["targets"][:-1], state["current_target"]
                            ],
                        }
                        decision = evaluate_hourly_management(
                            management_plan, h1_bars, now=sync_now,
                        )
                        if ledger.record_trade_management_decision(
                            trade["signal_id"], sync_now_iso, decision,
                        ):
                            result["management_snapshots_saved"] += 1
                        comparison_plan = {
                            **plan,
                            "direction": trade["direction"],
                            "entry": trade["entry_price"],
                        }
                        comparison = simulate_exit_comparison(
                            comparison_plan, h1_bars, trade["opened_at"],
                            now=sync_now,
                        )
                        if ledger.save_trade_management_comparison(
                            trade["signal_id"], sync_now_iso, comparison,
                        ):
                            result["comparison_snapshots_saved"] += 1
                        else:
                            result["comparison_data_unavailable"] += 1

                except Exception as exc:
                    result["management_errors"].append({
                        "instrument": instrument, "error": str(exc)[:300],
                    })
            else:
                result["management_data_unavailable"] += 1

            exits = ledger.close_trades_on_levels(
                instrument, quote["observed_at"], quote["price"])
            result["closed_by_stop_loss"] += exits["stop_loss"]
            result["closed_by_take_profit"] += exits["take_profit"]
            result["partially_closed_by_take_profit"] += exits.get("partial_take_profit", 0)
            automatic_exits = ledger.close_trades_on_signal_or_timeout(
                instrument, quote["observed_at"], quote["price"])
            result["closed_by_reverse_signal"] += automatic_exits["reverse_signal"]
            result["closed_by_time_exit"] += automatic_exits["time_exit"]
        except Exception as exc:
            result["errors"].append({"instrument": instrument, "error": str(exc)[:300]})

    # Continue shadow replays after the actual virtual trade closes, until
    # both comparison methods have reached their own exit. This does not reopen
    # the virtual position or affect its recorded P&L.
    if hasattr(client, "historical_bars"):
        for instrument in ledger.closed_trade_comparison_instruments():
            market = market_for_instrument(instrument)
            if not session_is_open(sync_now_iso, market):
                continue
            try:
                if instrument not in management_bars_cache:
                    management_bars_cache[instrument] = client.historical_bars(
                        instrument, "TIME_FRAME_H1",
                        sync_now - timedelta(days=30), sync_now,
                    )
                h1_bars = management_bars_cache[instrument]
                for trade in ledger.closed_trade_comparison_candidates(instrument):
                    plan = {
                        **trade["plan"],
                        "direction": trade["direction"],
                        "entry": trade["entry_price"],
                    }
                    comparison = simulate_exit_comparison(
                        plan, h1_bars, trade["opened_at"], now=sync_now,
                    )
                    if ledger.save_trade_management_comparison(
                        trade["signal_id"], sync_now_iso, comparison,
                    ):
                        result["comparison_snapshots_saved"] += 1
                    else:
                        result["comparison_data_unavailable"] += 1
            except Exception as exc:
                result["management_errors"].append({
                    "instrument": instrument,
                    "phase": "continue_closed_trade_comparison",
                    "error": str(exc)[:300],
                })

    # Resolve and price options independently from the underlying.
    for idea in ledger.pending_option_ideas():
        try:
            option_symbol = idea.get("option_symbol")
            if not option_symbol:
                expiry = date.fromisoformat(idea["expiration_date"])
                chain = client.options_chain(
                    idea["underlying_symbol"],
                    expiration_date={"year": expiry.year, "month": expiry.month, "day": expiry.day},
                )
                result["option_chains_checked"] += 1
                contract = resolve_option_contract(chain, idea)
                if not contract:
                    continue
                option_symbol = contract["symbol"]
                ledger.resolve_option_idea(idea["signal_id"], option_symbol)
                result["option_contracts_resolved"] += 1
            quote = client.latest_quote(option_symbol)
            result["option_quotes"] += 1
            if _dt(quote["observed_at"]) < _dt(idea["published_at"]):
                continue
            if not session_is_open(sync_now_iso, "futures"):
                result["skipped_outside_session"] += 1
                continue
            if not quote_is_fresh(quote):
                result["skipped_stale_quotes"] += 1
                continue
            if not session_is_open(quote["observed_at"], "futures"):
                result["skipped_outside_session"] += 1
                continue
            if ledger.open_option_virtual_trade(
                idea["signal_id"], quote["observed_at"], quote["price"], quote["source"]
            ):
                result["opened_option_trades"] += 1
        except Exception as exc:
            result["option_errors"].append({
                "signal_id": idea["signal_id"], "error": str(exc)[:300]
            })

    # Mark option positions using their own premium, never the underlying price.
    open_options = ledger.db.execute(
        "SELECT DISTINCT option_symbol FROM option_virtual_trades WHERE status='open'"
    ).fetchall()
    for (option_symbol,) in open_options:
        try:
            quote = client.latest_quote(option_symbol)
            result["option_quotes"] += 1
            if not session_is_open(sync_now_iso, "futures"):
                result["skipped_outside_session_updates"] += 1
                continue
            if not quote_is_fresh(quote):
                result["skipped_stale_quote_updates"] += 1
                continue
            if not session_is_open(quote["observed_at"], "futures"):
                result["skipped_outside_session_updates"] += 1
                continue
            result["updated_option_trades"] += ledger.mark_option_to_market(
                option_symbol, quote["observed_at"], quote["price"]
            )
        except Exception as exc:
            result["option_errors"].append({
                "option_symbol": option_symbol, "error": str(exc)[:300]
            })
    return result
