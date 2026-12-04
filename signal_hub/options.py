from __future__ import annotations

import re
from datetime import date
from typing import Any

# Intentionally conservative: an option idea is tracked only when the text
# identifies underlying, CALL/PUT, strike, expiry and BUY/SELL action.
UNDERLYINGS = {
    "SBER", "GAZP", "LKOH", "ROSN", "NVTK", "GMKN", "YDEX", "IMOEX",
    "VTBR", "TATN", "MGNT", "CHMF", "ALRS", "AFKS", "MOEX",
}
MONTHS = {
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "май": 5, "июн": 6,
    "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
}


def parse_option_idea(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    upper = text.upper()
    option_type = None
    if re.search(r"\bCALL\b|\bКОЛЛ\b", upper):
        option_type = "CALL"
    if re.search(r"\bPUT\b|\bПУТ\b", upper):
        if option_type:
            return None
        option_type = "PUT"
    if not option_type:
        return None

    action = None
    if re.search(r"\bBUY\b|\bКУПИТЬ\b|\bПОКУПКА\b|\bЛОНГ\b", upper):
        action = "BUY"
    if re.search(r"\bSELL\b|\bПРОДАТЬ\b|\bПРОДАЖА\b|\bШОРТ\b", upper):
        if action:
            return None
        action = "SELL"
    if not action:
        return None

    underlying = None
    for ticker in sorted(UNDERLYINGS, key=len, reverse=True):
        if re.search(rf"(?<![A-ZА-ЯЁ0-9]){ticker}(?![A-ZА-ЯЁ0-9])", upper):
            underlying = ticker
            break
    if not underlying:
        return None

    strike_match = re.search(r"(?:STRIKE|СТРАЙК|\bK)\s*[:=]?\s*(\d{1,7}(?:[.,]\d+)?)", upper)
    if not strike_match:
        # Accept explicit strike after CALL/PUT or immediately before it.
        strike_match = re.search(r"(?:CALL|PUT|КОЛЛ|ПУТ)\s+(\d{1,7}(?:[.,]\d+)?)", upper)
    if not strike_match:
        strike_match = re.search(r"(\d{1,7}(?:[.,]\d+)?)\s*(?:CALL|PUT|КОЛЛ|ПУТ)", upper)
    if not strike_match:
        return None
    strike = float(strike_match.group(1).replace(",", "."))
    if strike <= 0:
        return None

    expiry = None
    iso = re.search(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", text)
    if iso:
        try:
            expiry = date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3))).isoformat()
        except ValueError:
            return None
    else:
        dmy = re.search(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b", text)
        if dmy:
            try:
                expiry = date(int(dmy.group(3)), int(dmy.group(2)), int(dmy.group(1))).isoformat()
            except ValueError:
                return None
    if not expiry:
        return None
    return {
        "underlying_symbol": f"{underlying}@MISX",
        "option_type": option_type,
        "strike": strike,
        "expiration_date": expiry,
        "action": action,
        "option_symbol": None,
        "resolution_status": "unresolved",
    }


def resolve_option_contract(chain: list[dict], idea: dict[str, Any]) -> dict | None:
    expiry = date.fromisoformat(idea["expiration_date"])
    matches = []
    for contract in chain:
        strike = contract.get("strike")
        if isinstance(strike, dict):
            strike = strike.get("value")
        expiration = contract.get("expiration_last_day") or contract.get("expiration_date") or {}
        if isinstance(expiration, str):
            exp_text = expiration[:10]
        elif isinstance(expiration, dict):
            try:
                exp_text = date(int(expiration["year"]), int(expiration["month"]),
                                int(expiration["day"])).isoformat()
            except (KeyError, TypeError, ValueError):
                continue
        else:
            continue
        try:
            same_strike = float(strike) == float(idea["strike"])
        except (TypeError, ValueError):
            same_strike = False
        if (str(contract.get("type", "")).upper() == idea["option_type"]
                and same_strike and exp_text == expiry.isoformat()
                and contract.get("symbol")):
            matches.append(contract)
    return matches[0] if len(matches) == 1 else None
