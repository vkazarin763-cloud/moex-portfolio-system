from __future__ import annotations

import re
from datetime import date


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
        r"вход\s*[:=]|средняя цена|транш\w*|тейк[- ]?план", text)
    educational = re.search(
        r"что такое|как работает|калькулятор|обзор|обучен|разбор теори|"
        r"можно ли заработать|тестирование новой|личное мнение", text)
    explicit_recommendation = re.search(
        r"рекомендую|предлагаю (?:купить|продать|открыть)|идея (?:купить|продать)|"
        r"сигнал на (?:покупку|продажу)|точка входа|входить в позицию", text)
    if journal:
        content_class = "TRADE_JOURNAL"
    elif educational and not explicit_recommendation:
        content_class = "EDUCATIONAL"
    elif explicit_recommendation:
        content_class = "RECOMMENDATION_CANDIDATE"
    else:
        content_class = "COMMENTARY"

    unique, seen = [], set()
    for leg in legs:
        key = (leg.get("option_type"), float(leg.get("strike", 0)),
               leg.get("expiration_date"), leg.get("action"))
        if key not in seen:
            seen.add(key)
            unique.append(leg)
    return {
        "strategy_family": family,
        "content_class": content_class,
        "legs": unique,
        "is_actionable_candidate": (
            content_class == "RECOMMENDATION_CANDIDATE" and bool(unique)
            and all(leg.get("action") and leg.get("expiration_date") for leg in unique)
        ),
    }


MOEX_STOCKS = {
    "SBER", "GAZP", "LKOH", "ROSN", "NVTK", "GMKN", "YDEX", "VTBR",
    "TATN", "MGNT", "CHMF", "ALRS", "AFKS", "MOEX", "RUAL", "SIBN",
    "OZON", "POSI", "SNGSP", "SNGS", "NLMK", "MAGN", "MTSS", "AFLT",
    "FLOT", "PHOR", "PLZL", "ENPG", "TRNFP", "RTKM", "DOMRF", "CBOM",
    "BSPB", "RENI", "SVCB", "X5", "HEAD", "MDMG", "RAGR", "UGLD",
    "GLDRUB", "CNYRUB", "IRAO", "CNRU", "TRMK", "SOFL", "EUTR",
    "SBERP", "TATNP", "FIVE", "VKCO", "ASTR", "HHRU", "YAKG",
    "AQUA", "BELU", "KMAZ", "LSRG", "MVID", "PIKK", "RNFT",
    "SELG", "TGKA", "UPRO",
}
MOEX_FUTURES_ROOTS = {
    "NG": "NG", "BR": "BR", "SI": "SI", "RI": "RI", "MX": "MX",
    "SR": "SR", "SV": "SV", "CR": "CR", "CNY": "CNY", "GZ": "GZ",
    "EU": "EU", "ED": "ED", "GD": "GD", "SBRF": "SBRF", "GAZR": "GAZR",
    "LKOH": "LKOH", "ROSN": "ROSN", "TATN": "TATN", "MGNT": "MGNT",
}
FOREIGN_TICKERS = {
    "NVDA", "AAPL", "TSLA", "MSFT", "AMZN", "GOOGL", "META", "AMD",
    "COIN", "PLTR", "NASDAQ", "SPX", "SPY", "QQQ",
}


def extract_option_legs(raw_text: str) -> list[dict]:
    """Extract explicit option legs; actions carry forward only within a sentence."""
    text = raw_text.upper()
    expiry_pattern = re.compile(
        r"(?:ЭКСПИРАЦ\w*|EXPIR\w*|СРОК\s+ИСПОЛНЕНИЯ)[^0-9]{0,24}"
        r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})"
        r"|(?:ЭКСПИРАЦ\w*|EXPIR\w*|СРОК\s+ИСПОЛНЕНИЯ)[^0-9]{0,24}"
        r"(\d{1,2})[./](\d{1,2})[./](20\d{2})")
    expiries = []
    for expiry_match in expiry_pattern.finditer(text):
        try:
            if expiry_match.group(1):
                year, month, day = map(int, expiry_match.group(1, 2, 3))
            else:
                day, month, year = map(int, expiry_match.group(4, 5, 6))
            expiry_date = date(year, month, day).isoformat()
            expiries.append((expiry_match.start(), expiry_match.end(), expiry_date))
        except ValueError:
            continue
    # A single explicit expiry can apply to a listed multi-leg strategy. If an
    # article mentions several expiries (e.g. calendar spreads), bind each leg
    # only to a nearby explicit expiry statement; never reuse the first date.
    expiry = expiries[0][2] if len(expiries) == 1 else None

    pattern = re.compile(
        r"\b(CALL|PUT)\s*(\d{1,7}(?:[.,]\d+)?)(?!\s*(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|JUL(?:Y)?|AUG(?:UST)?|SEP(?:TEMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?|ЯНВАР\w*|ФЕВРАЛ\w*|МАРТ\w*|АПРЕЛ\w*|МА\w*|ИЮН\w*|ИЮЛ\w*|АВГУСТ\w*|СЕНТЯБР\w*|ОКТЯБР\w*|НОЯБР\w*|ДЕК\w*))"
        r"|\b(КОЛЛ|ПУТ)\s*(\d{1,7}(?:[.,]\d+)?)(?!\s*(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|JUL(?:Y)?|AUG(?:UST)?|SEP(?:TEMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?|ЯНВАР\w*|ФЕВРАЛ\w*|МАРТ\w*|АПРЕЛ\w*|МА\w*|ИЮН\w*|ИЮЛ\w*|АВГУСТ\w*|СЕНТЯБР\w*|ОКТЯБР\w*|НОЯБР\w*|ДЕК\w*))")
    action_pattern = re.compile(
        r"\bBUY\b|\bSELL\b|КУПИТЬ|ПОКУПАЮ|КУПЛЮ|ПРОДАТЬ|ПРОДАЮ|ПРОДАМ")
    matches = list(pattern.finditer(text))
    legs, clause_start, active_action = [], 0, None
    for match in matches:
        # Sentence/paragraph boundaries reset inherited action.
        boundaries = [text.rfind(mark, clause_start, match.start())
                      for mark in (".", ";", "!", "?", "\n")]
        boundary = max(boundaries)
        if boundary >= clause_start:
            clause_start, active_action = boundary + 1, None
        actions = list(action_pattern.finditer(text, clause_start, match.start()))
        if actions:
            token = actions[-1].group(0)
            active_action = (
                "BUY" if token in {"BUY", "КУПИТЬ", "ПОКУПАЮ", "КУПЛЮ"} else "SELL")
        option_type = match.group(1) or ("CALL" if match.group(3) == "КОЛЛ" else "PUT")
        strike_text = match.group(2) or match.group(4)
        leg_expiry = expiry
        if len(expiries) > 1:
            nearby = [(abs(start - match.start()), value)
                      for start, end, value in expiries
                      if min(abs(start - match.start()), abs(end - match.end())) <= 120]
            if nearby:
                leg_expiry = min(nearby, key=lambda item: item[0])[1]
        legs.append({
            "option_type": option_type,
            "strike": float(strike_text.replace(",", ".")),
            "action": active_action,
            "expiration_date": leg_expiry,
            "resolution_status": "incomplete" if not (active_action and leg_expiry) else "parsed",
        })
    return legs


def resolve_moex_underlying(raw_text: str) -> dict:
    """Resolve whitelisted MOEX stocks/FORTS contracts; quarantine known foreign tickers."""
    text = raw_text.upper()
    roots = sorted(MOEX_FUTURES_ROOTS, key=len, reverse=True)
    futures = re.search(
        r"(?<![A-Z0-9])(" + "|".join(roots)
        + r")[FGHJKMNQUVXZ](20)?[0-9]{1,2}(?![A-Z0-9])", text)
    if futures:
        return {"symbol": futures.group(0), "market": "MOEX_FORTS"}

    aliases = {"СИ": "SI", "РИ": "RI", "МХ": "MX", "БР": "BR", "ГАЗ": "NG"}
    for alias, root in aliases.items():
        match = re.search(
            rf"(?<![А-ЯЁA-Z0-9]){alias}\s*([FGHJKMNQUVXZ](?:20)?[0-9]{{1,2}})(?![А-ЯЁA-Z0-9])",
            text)
        if match:
            return {"symbol": root + match.group(1).replace(" ", ""), "market": "MOEX_FORTS"}

    for ticker in sorted(MOEX_STOCKS, key=len, reverse=True):
        if re.search(rf"(?<![A-ZА-ЯЁ0-9])\$?{ticker}(?![A-ZА-ЯЁ0-9])", text):
            return {"symbol": ticker, "market": "MOEX_STOCKS"}
    for ticker in FOREIGN_TICKERS:
        if re.search(rf"(?<![A-Z0-9])\$?{ticker}(?![A-Z0-9])", text):
            return {"symbol": None, "market": "NON_MOEX"}
    return {"symbol": None, "market": "UNKNOWN"}
