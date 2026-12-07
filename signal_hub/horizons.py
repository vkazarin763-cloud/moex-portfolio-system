from __future__ import annotations

import re


HORIZON_LABELS = {
    "intraday": "Внутри дня",
    "short": "Краткосрок",
    "medium": "Среднесрок",
    "long": "Долгосрок",
}


def classify_horizon(text: str) -> str | None:
    """Return a horizon only when the author's wording supports one."""
    value = (text or "").lower().replace("ё", "е")

    if re.search(r"интрадей|внутридн|скальп|скальпинг|минутн\w*|в течение дня|до конца дня", value):
        return "intraday"

    if re.search(
        r"краткосроч|краткосрок|на ближайш(?:ий|ие) дни|"
        r"на 1\s*[-–—]\s*3 дня|на несколько дней|до 3 дней|"
        r"пару дней|один-два дня",
        value,
    ):
        return "short"

    if re.search(
        r"среднесроч|среднесрок|на неделю|на 2 недели|"
        r"на несколько недель|на 1\s*[-–—]\s*4 недели|"
        r"горизонт\s*(?:1\s*[-–—]\s*4\s*)?недел",
        value,
    ):
        return "medium"

    if re.search(
        r"долгосроч|долгосрок|инвестиц\w*|на месяц|на несколько месяцев|"
        r"на квартал|на год|годов\w* горизонт",
        value,
    ):
        return "long"

    return None
