"""Read-only history and metadata gate for liquid non-crypto MOEX perpetual futures.

This stage deliberately does not backtest until point value, tick value, funding,
and fee basis are independently validated for each instrument.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from research.carver_moex.history_audit import fetch_daily_candles, audit_candles

BASE = "https://iss.moex.com/iss"
# A small, non-crypto shortlist based on MOEX's published derivatives-market
# turnover/trade-count snapshot dated 2026-12-14. Excludes low-activity RGBIF
# and all crypto-linked contracts. These are perpetuals, so no expiry stitching.
CANDIDATES = [
    {"secid": "IMOEXF", "family": "MOEX index perpetual", "snapshot_volume_contracts": 1338985, "snapshot_trades": 51626, "snapshot_open_interest": 2069852},
    {"secid": "CNYRUBF", "family": "CNY/RUB perpetual", "snapshot_volume_contracts": 3145137, "snapshot_trades": 41694, "snapshot_open_interest": 15243218},
    {"secid": "USDRUBF", "family": "USD/RUB perpetual", "snapshot_volume_contracts": 233874, "snapshot_trades": 25579, "snapshot_open_interest": 940160},
]
FROM_DATE = "2023-01-01"


def _block_rows(payload: dict, block_name: str) -> list[dict]:
    block = payload.get(block_name, {})
    cols = block.get("columns", [])
    return [dict(zip(cols, row)) for row in block.get("data", [])]


def _get_json(session: requests.Session, url: str, *, attempts: int = 5) -> dict:
    last_error = None
    for attempt in range(attempts):
        try:
            response = session.get(url, params={"iss.meta": "off"}, timeout=(15, 60))
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                break
            delay = 3 * (2 ** attempt)
            print(
                f"MOEX metadata request failed ({attempt + 1}/{attempts}); "
                f"retrying in {delay}s: {exc}",
                flush=True,
            )
            time.sleep(delay)
    raise RuntimeError(f"MOEX metadata request failed after {attempts} attempts: {last_error}")


def fetch_metadata(secid: str, session: requests.Session) -> dict:
    # Preserve the exact SECID; keep both instrument description and live
    # market-data fields so contract metadata can be checked before P/L math.
    instrument = _get_json(session, f"{BASE}/securities/{secid}.json")
    market = _get_json(
        session,
        f"{BASE}/engines/futures/markets/forts/securities/{secid}.json",
    )
    return {
        "instrument_description": _block_rows(instrument, "description"),
        "instrument_boards": _block_rows(instrument, "boards"),
        "market_security": _block_rows(market, "securities"),
        "marketdata": _block_rows(market, "marketdata"),
    }


def main() -> int:
    session = requests.Session()
    results = []
    raw_bars = {}
    raw_metadata = {}
    for item in CANDIDATES:
        secid = item["secid"]
        metadata = fetch_metadata(secid, session)
        raw_metadata[secid] = metadata
        candles = fetch_daily_candles(
            secid, FROM_DATE, datetime.now(timezone.utc).date().isoformat(),
            session=session,
        )
        raw_bars[secid] = candles
        quality = audit_candles(secid, candles)
        results.append({
            **item,
            "history_quality": quality,
            "metadata": metadata,
            "backtest_gate": "pending_contract_tick_value_fee_and_funding_validation",
        })
        print(
            f"{secid}: {quality['rows_received']} bars "
            f"{quality['first_candle']}..{quality['last_candle']}; "
            f"zero_volume={quality['zero_volume_rows']}; "
            f"invalid_ohlc={quality['invalid_ohlc_rows']}",
            flush=True,
        )
        time.sleep(1)

    report = {
        "schema_version": 1,
        "status": "data_and_metadata_gate_only",
        "source": "MOEX ISS",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "from": FROM_DATE,
        "candidates": results,
        "selection_policy": {
            "universe": "three non-crypto perpetual futures with high MOEX-reported turnover and trade counts",
            "snapshot_date": "2026-12-14",
            "excluded": ["crypto-linked futures", "low-activity candidates", "expiry-dated contracts requiring separate roll audits"],
        },
        "limitations": [
            "Turnover/trade counts are a dated MOEX market snapshot, not a permanent liquidity ranking.",
            "Daily OHLCV does not establish executable spread, slippage, or funding payments.",
            "No strategy P/L is calculated in this stage.",
            "A candidate is not backtest-eligible until contract point value, tick size/value, fee basis, and funding treatment are validated from official MOEX specifications.",
            "Perpetual contracts do not require quarterly expiry stitching, but may have funding or other carrying costs.",
        ],
    }
    Path("carver-moex-perpetual-universe-audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    Path("carver-moex-perpetual-raw.json").write_text(
        json.dumps({"daily_bars": raw_bars, "metadata": raw_metadata},
                   ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
