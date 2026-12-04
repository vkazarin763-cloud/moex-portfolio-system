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
