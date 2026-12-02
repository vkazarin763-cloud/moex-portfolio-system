#!/usr/bin/env python3
"""Read current MOEX ISS instrument reference data needed by M4 paper mode.

Read-only: retrieves exchange lot sizes from the instrument's actual trading
board. Missing or invalid lot sizes are fatal; the system never assumes 1.
"""
from __future__ import annotations

import json
import ssl
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any, Callable

BASE = "https://iss.moex.com/iss"
UA = "moex-portfolio-system-m4-reference/0.1"


class ReferenceDataError(RuntimeError):
    pass


def get_json(path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    query = {"iss.meta": "off"}
    if params:
        query.update(params)
    url = f"{BASE}{path}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(
            request, timeout=25, context=ssl.create_default_context()
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise ReferenceDataError(f"MOEX ISS request failed: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReferenceDataError("MOEX ISS returned a non-object response")
    return payload


def table_rows(payload: dict[str, Any], block: str) -> list[dict[str, Any]]:
    table = payload.get(block)
    if not isinstance(table, dict):
        raise ReferenceDataError(f"Missing ISS table: {block}")
    columns, data = table.get("columns"), table.get("data")
    if not isinstance(columns, list) or not isinstance(data, list):
        raise ReferenceDataError(f"Invalid ISS table shape: {block}")
    return [dict(zip(columns, row)) for row in data if isinstance(row, list)]


def load_lot_sizes(
    universe: list[dict[str, Any]],
    fetch_json: Callable[..., dict[str, Any]] = get_json,
) -> dict[str, dict[str, Any]]:
    """Return exact current LOTSIZE by symbol, grouped by each instrument board."""
    groups: dict[tuple[str, str, str], set[str]] = {}
    for item in universe:
        symbol = str(item.get("symbol", "")).strip()
        engine = str(item.get("engine", "")).strip()
        market = str(item.get("market", "")).strip()
        board = str(item.get("board", "")).strip()
        if not all((symbol, engine, market, board)):
            raise ReferenceDataError(f"Incomplete MOEX board identity: {item!r}")
        groups.setdefault((engine, market, board), set()).add(symbol)

    result: dict[str, dict[str, Any]] = {}
    for (engine, market, board), requested in sorted(groups.items()):
        path = f"/engines/{engine}/markets/{market}/boards/{board}/securities.json"
        payload = fetch_json(path, {
            "securities.columns": "SECID,LOTSIZE,BOARDID",
            "securities.limit": "5000",
        })
        rows = table_rows(payload, "securities")
        found: dict[str, dict[str, Any]] = {}
        for row in rows:
            symbol = str(row.get("SECID", "")).strip()
            if symbol not in requested:
                continue
            try:
                raw_lot = row.get("LOTSIZE")
                lot = int(raw_lot)
                if str(raw_lot).strip() != str(lot) or lot < 1:
                    raise ValueError("not a positive integer")
            except (TypeError, ValueError) as exc:
                raise ReferenceDataError(
                    f"Invalid/missing LOTSIZE for {symbol} on {board}: {row.get('LOTSIZE')!r}"
                ) from exc
            if symbol in found:
                raise ReferenceDataError(f"Duplicate reference row for {symbol} on {board}")
            result[symbol] = {
                "symbol": symbol,
                "engine": engine,
                "market": market,
                "board": board,
                "lot_size": lot,
                "source": "MOEX ISS securities.LOTSIZE",
            }
            found[symbol] = result[symbol]
        missing = sorted(requested - set(found))
        if missing:
            raise ReferenceDataError(
                f"MOEX ISS has no lot-size row for {', '.join(missing)} on {board}"
            )
    return result


def build_reference_report(universe: list[dict[str, Any]]) -> dict[str, Any]:
    reference = load_lot_sizes(universe)
    return {
        "as_of_date": date.today().isoformat(),
        "source": BASE,
        "read_only": True,
        "execution_enabled": False,
        "instrument_count": len(reference),
        "instruments": reference,
        "policy": "No default lot size. Every paper position requires a current positive integer LOTSIZE from its actual MOEX trading board.",
    }


def main() -> int:
    source = Path("reports/m1_universe.json")
    if not source.exists():
        raise ReferenceDataError("reports/m1_universe.json is missing; run M1 first")
    report = json.loads(source.read_text(encoding="utf-8"))
    eligible = [
        item for item in report.get("eligible", [])
        if item.get("category") == "share"
    ]
    if not eligible:
        raise ReferenceDataError("M1 report contains no eligible shares")
    output = build_reference_report(eligible)
    out = Path("reports")
    out.mkdir(exist_ok=True)
    (out / "m4_instrument_reference.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({
        "as_of_date": output["as_of_date"],
        "instrument_count": output["instrument_count"],
        "symbols": sorted(output["instruments"]),
        "result": "PASS",
        "execution_enabled": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ReferenceDataError as exc:
        raise SystemExit(f"RESULT: FAIL — {exc}")
