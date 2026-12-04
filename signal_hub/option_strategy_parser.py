from __future__ import annotations

import re


def analyze_option_strategy(title: str, raw_text: str, legs: list[dict] | None = None) -> dict:
    """Conservative classification of option articles; never invent trade instructions."""
    text = f"{title} {raw_text}".lower()
    legs = legs or []

    if re.search(r"календарн\w* спред|calendar spread", text):
        family = "CALENDAR_SPREAD"
    elif re.search(r"диагональн\w* спред|diagonal spread", text):
        family = "DIAGONAL_SPREAD"
    elif re.search(r"стрэддл|straddle", text):
        family = "STRADDLE"
    elif re.search(r"стрэнгл|strangle", text):
        family = "STRANGLE"
    elif re.search(r"бабочк\w*|butterfly", text):
        family = "BUTTERFLY"
    elif re.search(r"кондор|condor", text):
        family = "CONDOR"
    elif re.search(r"вертикальн\w* спред|vertical spread|бычь\w* спред|медвеж\w* спред", text):
        family = "VERTICAL_SPREAD"
    elif re.search(r"коллар|collar|покрыт\w* колл|covered call", text):
        family = "COLLAR_OR_COVERED_CALL"
    elif re.search(r"продаж\w* тет|short volatility|продаж\w* волатильност", text):
        family = "SHORT_VOLATILITY"
    elif len(legs) >= 2:
        family = "MULTI_LEG_UNCLASSIFIED"
    elif len(legs) == 1:
        family = "SINGLE_OPTION"
    else:
        family = "UNSPECIFIED"

    journal = re.search(
        r"моя позиц|текущая позиц|держу|закрыл\w*|открыл\w*|купил\w*|продал\w*|"
        r"вход\s*[:=]|средняя цена|транш\w*|тейк[- ]?план",
        text,
    )
    educational = re.search(
        r"что такое|как работает|калькулятор|обзор|обучен|разбор теори|"
        r"можно ли заработать|тестирование новой|личное мнение",
        text,
    )
    explicit_recommendation = re.search(
        r"рекомендую|предлагаю (?:купить|продать|открыть)|идея (?:купить|продать)|"
        r"сигнал на (?:покупку|продажу)|точка входа|входить в позицию",
        text,
    )

    if journal:
        content_class = "TRADE_JOURNAL"
    elif educational and not explicit_recommendation:
        content_class = "EDUCATIONAL"
    elif explicit_recommendation:
        content_class = "RECOMMENDATION_CANDIDATE"
    else:
        content_class = "COMMENTARY"

    # Repeated mentions of the same leg in a long trade diary are not separate legs.
    unique = []
    seen = set()
    for leg in legs:
        key = (leg.get("option_type"), float(leg.get("strike", 0)),
               leg.get("expiration_date"), leg.get("action"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(leg)

    return {
        "strategy_family": family,
        "content_class": content_class,
        "legs": unique,
        "is_actionable_candidate": (
            content_class == "RECOMMENDATION_CANDIDATE"
            and bool(unique)
            and all(leg.get("action") and leg.get("expiration_date") for leg in unique)
        ),
    }


MOEX_STOCKS = {
    "SBER", "GAZP", "LKOH", "ROSN", "NVTK", "GMKN", "YDEX", "VTBR",
    "TATN", "MGNT", "CHMF", "ALRS", "AFKS", "MOEX", "RUAL", "SIBN",
    "OZON", "POSI", "SNGSP", "SNGS", "NLMK", "MAGN", "MTSS", "AFLT",
    "FLOT", "PHOR", "PLZL", "ENPG", "TRNFP", "RTKM", "DOMRF", "CBOM",
    "BSPB", "RENI", "SVCB", "X5", "HEAD", "MDMG", "RAGR", "UGLD",
    "GLDRUB", "CNYRUB",
}
MOEX_FUTURES_ROOTS = {"NG", "BR", "SI", "RI", "MX", "SR", "SV", "CR", "CNY", "GZ"}
FOREIGN_TICKERS = {"NVDA", "AAPL", "TSLA", "MSFT", "AMZN", "GOOGL", "META", "AMD", "COIN", "PLTR", "NASDAQ", "SPX", "SPY", "QQQ"}


def extract_option_legs(raw_text: str) -> list[dict]:
    """Extract only explicit option type/strike mentions; action/expiry require explicit text."""
    text = raw_text.upper()
    expiry_match = re.search(
        r"(?:ЭКСПИРАЦ\w*|EXPIR\w*|СРОК\s+ИСПОЛНЕНИЯ)[^0-9]{0,24}"
        r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})"
        r"|(?:ЭКСПИРАЦ\w*|EXPIR\w*|СРОК\s+ИСПОЛНЕНИЯ)[^0-9]{0,24}"
        r"(\d{1,2})[./](\d{1,2})[./](20\d{2})",
        text,
    )
    expiry = None
    if expiry_match:
        if expiry_match.group(1):
            year, month, day = map(int, expiry_match.group(1, 2, 3))
        else:
            day, month, year = map(int, expiry_match.group(4, 5, 6))
        if 1 <= day <= 31 and 1 <= month <= 12:
            expiry = f"{year:04d}-{month:02d}-{day:02d}"

    legs = []
    pattern = re.compile(
        r"\b(CALL|PUT)\s*(\d{1,7}(?:[.,]\d+)?)"
        r"|\b(КОЛЛ|ПУТ)\s*(\d{1,7}(?:[.,]\d+)?)"
    )
    for match in pattern.finditer(text):
        option_type = match.group(1) or ("CALL" if match.group(3) == "КОЛЛ" else "PUT")
        strike_text = match.group(2) or match.group(4)
        context_start = max(0, match.start() - 42)
        context_end = min(len(text), match.end() + 24)
        context = text[context_start:context_end]
        action = None
        action_pattern = re.compile(r"\bBUY\b|\bSELL\b|КУПИТЬ|ПОКУПАЮ|КУПЛЮ|ПРОДАТЬ|ПРОДАЮ|ПРОДАМ")
        nearby_actions = list(action_pattern.finditer(context))
        if nearby_actions:
            closest = min(
                nearby_actions,
                key=lambda item: min(
                    abs(context_start + item.end() - match.start()),
                    abs(context_start + item.start() - match.end()),
                ),
            )
            action = "BUY" if closest.group(0) in {"BUY", "КУПИТЬ", "ПОКУПАЮ", "КУПЛЮ"} else "SELL"
        legs.append({
            "option_type": option_type,
            "strike": float(strike_text.replace(",", ".")),
            "action": action,
            "expiration_date": expiry,
            "resolution_status": "incomplete" if not (action and expiry) else "parsed",
        })
    return legs


def resolve_moex_underlying(raw_text: str) -> dict:
    """Return a whitelisted MOEX instrument or explicitly quarantine known foreign tickers."""
    text = raw_text.upper()
    futures = re.search(
        r"(?<![A-Z0-9])(" + "|".join(sorted(MOEX_FUTURES_ROOTS, key=len, reverse=True))
        + r")[FGHJKMNQUVXZ](20)?[0-9]{1,2}(?![A-Z0-9])",
        text,
    )
    if futures:
        return {"symbol": futures.group(1) + futures.group(0)[len(futures.group(1)):],
                "market": "MOEX_FORTS"}
    for ticker in sorted(MOEX_STOCKS, key=len, reverse=True):
        if re.search(rf"(?<![A-ZА-ЯЁ0-9])\$?{ticker}(?![A-ZА-ЯЁ0-9])", text):
            return {"symbol": ticker, "market": "MOEX_STOCKS"}
    for ticker in FOREIGN_TICKERS:
        if re.search(rf"(?<![A-Z0-9])\$?{ticker}(?![A-Z0-9])", text):
            return {"symbol": None, "market": "NON_MOEX"}
    return {"symbol": None, "market": "UNKNOWN"}
