from __future__ import annotations

from .finam_marketdata import FinamMarketData
from .ledger import Ledger
from .ledger import _dt
from .options import resolve_option_contract
from .trade_management import evaluate_hourly_management
from .trade_comparison import simulate_exit_comparison
from .market_hours import MoexTradingCalendar, market_for_instrument
from datetime import date, datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from time import perf_counter


def sync_finam_prices(ledger: Ledger, client: FinamMarketData | None = None,
                      calendar: MoexTradingCalendar | None = None,
                      now: datetime | None = None,
                      max_quote_age_seconds: int = 300,
                      max_historical_requests_per_sync: int = 3) -> dict:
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
              "comparison_snapshots_saved": 0, "comparison_data_unavailable": 0,
              **dedup,
              "option_chains_checked": 0, "option_contracts_resolved": 0,
              "option_quotes": 0, "opened_option_trades": 0,
              "historical_requests": 0, "management_deferred": 0,
              "comparison_deferred": 0,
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
    timing_started = perf_counter()
    # Fetch each distinct instrument once, with bounded concurrency. This avoids
    # serial 20-second waits while keeping request volume fixed at one per symbol.
    def fetch_quote(instrument: str):
        try:
            return instrument, client.latest_quote(instrument), None
        except Exception as exc:
            return instrument, None, exc

    if instruments:
        with ThreadPoolExecutor(max_workers=min(4, len(instruments))) as pool:
            futures = [pool.submit(fetch_quote, instrument)
                       for instrument in sorted(instruments)]
            for future in as_completed(futures):
                instrument, quote, error = future.result()
                if error is not None:
                    result["errors"].append({
                        "instrument": instrument, "error": str(error)[:300]
                    })
                elif quote is not None:
                    quotes[instrument] = quote
                    result["quotes"] += 1
    result["timings_seconds"] = {
        "quote_fetch": round(perf_counter() - timing_started, 3),
        "historical_fetch": 0.0,
    }

    historical_requests_used = 0

    def get_management_bars(instrument: str):
        nonlocal historical_requests_used
        if instrument in management_bars_cache:
            return management_bars_cache[instrument]
        if historical_requests_used >= max(0, int(max_historical_requests_per_sync)):
            return None
        historical_requests_used += 1
        result["historical_requests"] += 1
        bars = client.historical_bars(
            instrument, "TIME_FRAME_H1",
            sync_now - timedelta(days=30), sync_now,
        )
        management_bars_cache[instrument] = bars
        return bars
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
    # Pre-fetch the same bounded set of H1 histories concurrently. This is
    # read-only and keeps the existing per-sync request cap unchanged.
    if isinstance(client, FinamMarketData) and client.token:
        historical_candidates = []
        for instrument in ledger.open_trade_instruments():
            if ledger.open_trade_management_candidates(instrument):
                historical_candidates.append(instrument)
        for instrument in ledger.closed_trade_comparison_instruments():
            if ledger.closed_trade_comparison_candidates(instrument):
                historical_candidates.append(instrument)
        selected = list(dict.fromkeys(historical_candidates))[
            :max(0, int(max_historical_requests_per_sync))
        ]
        historical_started = perf_counter()

        def fetch_management_history(instrument: str):
            worker_client = FinamMarketData(secret=client.secret)
            worker_client.token = client.token
            worker_client._assets_by_ticker = client._assets_by_ticker
            worker_client._assets_metadata = client._assets_metadata
            return worker_client.historical_bars(
                instrument, "TIME_FRAME_H1",
                sync_now - timedelta(days=30), sync_now,
            )

        if selected:
            historical_requests_used += len(selected)
            result["historical_requests"] += len(selected)
            with ThreadPoolExecutor(max_workers=min(3, len(selected))) as pool:
                futures = {
                    pool.submit(fetch_management_history, instrument): instrument
                    for instrument in selected
                }
                for future in as_completed(futures):
                    instrument = futures[future]
                    try:
                        management_bars_cache[instrument] = future.result()
                    except Exception as exc:
                        management_bars_cache[instrument] = None
                        result["management_errors"].append({
                            "instrument": instrument,
                            "phase": "prefetch_historical_bars",
                            "error": str(exc)[:300],
                        })
        result["timings_seconds"]["historical_fetch"] = round(
            perf_counter() - historical_started, 3
        )

    for instrument in ledger.open_trade_instruments():
        quote = quotes.get(instrument)
        if not quote:
            continue
        market = market_for_instrument(instrument)
        if not session_is_open(sync_now_iso, market):
            result["skipped_outside_session_updates"] += 1
            continue
        if not quote_is_fresh(quote):
            result["skipped_stale_quote_updates"] += 1
            continue
        if not session_is_open(quote["observed_at"], market):
            result["skipped_outside_session_updates"] += 1
            continue
        try:
            result["updated_open_trades"] += ledger.mark_to_market(
                instrument, quote["observed_at"], quote["price"], quote["source"])

            # Shadow-only H1 management: it records recommendations but never
            # changes the existing virtual-trade stop/target or closes a trade.
            if hasattr(client, "historical_bars"):
                try:
                    management_candidates = ledger.open_trade_management_candidates(instrument)
                    # Mark-to-market and level exits do not depend on H1 history.
                    # Only fetch bars when at least one open trade needs shadow management.
                    h1_bars = get_management_bars(instrument) if management_candidates else None
                    if management_candidates and h1_bars is None:
                        result["management_deferred"] += len(management_candidates)
                    for trade in management_candidates if h1_bars is not None else []:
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
                comparison_candidates = ledger.closed_trade_comparison_candidates(instrument)
                h1_bars = get_management_bars(instrument) if comparison_candidates else None
                if comparison_candidates and h1_bars is None:
                    result["comparison_deferred"] += len(comparison_candidates)
                    continue
                if h1_bars is None:
                    continue
                for trade in comparison_candidates:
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
