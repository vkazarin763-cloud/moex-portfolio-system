from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from .models import Signal
from .horizons import classify_horizon

MOEX_STOCK_TICKERS = {
    "AFKS", "AFLT", "ALRS", "BSPB", "CBOM", "CHMF", "CNRU", "DOMRF",
    "ENPG", "FLOT", "GAZP", "GMKN", "HEAD", "IRAO", "LKOH", "MAGN",
    "MDMG", "MOEX", "MTSS", "NLMK", "NVTK", "OZON", "PHOR", "PLZL",
    "POSI", "RAGR", "RENI", "ROSN", "RTKM", "RUAL", "SBER", "SBERP",
    "SNGS", "SNGSP", "SVCB", "T", "TATN", "TATNP", "TRNFP", "UGLD",
    "VKCO", "VTBR", "X5", "YDEX", "ALROSA", "LUKOIL", "SBRF",
    "ASTR", "BELU", "BANE", "BANEP", "BSPBP", "CARM", "DATA", "DIAS",
    "MGNT", "MTLRP", "SGZH", "SVAV", "UNAC", "BAZA", "SOFL", "SOFLP",
    "EUTR", "FEES", "GEMC", "GLTR", "HYDR", "IVAT", "KMAZ", "LEAS",
    "LSNG", "LSNGP", "MAGE", "MAGEP", "MGTSP", "MSNG", "MSRS", "MSTT",
    "MVID", "NKHP", "NMTP", "NKNCP", "NKNC", "OGKB", "OKEY",
    "PIKK", "RASP", "RNFT", "ROLO", "SFIN", "SMLT", "SPBE", "TASB",
    "TASBP", "TRMK", "TTLK", "UWGN", "VSEH", "WUSH", "YAKG",
}
# Exchange-qualified stock symbols (for example, MOEX:SBER) must be
# resolved before scanning the exchange prefix as a possible ticker itself.
EXCHANGE_TICKER_RE = re.compile(
    r"(?<![A-ZА-ЯЁ0-9])(?:MOEX|MISX)[:/]([A-Z]{1,10}[0-9]{0,2})(?![A-ZА-ЯЁ0-9])",
    re.I,
)
# Numeric suffixes are needed for valid MOEX symbols such as X5.
TICKER_RE = re.compile(
    r"(?<![A-ZА-ЯЁ0-9])(?:\$|#|тикер\s*[:=]?\s*)?([A-Z]{1,10}[0-9]{0,2})(?:@([A-Z]{4}))?(?![A-ZА-ЯЁ0-9])",
    re.I,
)
TICKER_ALIASES = {"ALROSA": "ALRS", "LUKOIL": "LKOH", "SBRF": "SBER"}

# Conservative Russian issuer-name aliases. Match whole words/phrases only;
# ambiguous generic words are intentionally omitted.
STOCK_NAME_ALIASES = {
    "SBER": ("сбербанк", "сбер"),
    "MGNT": ("магнит",),
    "MTLRP": ("мечел-преф", "мечел привилегированные", "мечел преф"),
    "SGZH": ("сегежа", "сегежа групп"),
    "SVAV": ("соллерс",),
    "UNAC": ("оак", "объединенная авиастроительная корпорация", "объединённая авиастроительная корпорация"),
    "BAZA": ("iбазис", "ибазис"),
    "SOFL": ("софтлайн",),
    "GAZP": ("газпром",),
    "LKOH": ("лукойл",),
    "ROSN": ("роснефть",),
    "NVTK": ("новатэк", "новатек"),
    "GMKN": ("норильский никель", "норникель"),
    "YDEX": ("яндекс",),
    "OZON": ("озон",),
    "T": ("т-технологии", "т-техно", "тинькофф"),
    "VTBR": ("втб",),
    "SNGS": ("сургутнефтегаз",),
    "TATN": ("татнефть",),
    "PLZL": ("полюс",),
    "CHMF": ("северсталь",),
    "NLMK": ("нлмк",),
    "MAGN": ("магнитогорский металлургический комбинат",),
    "MTSS": ("мтс",),
    "RTKM": ("ростелеком",),
    "FLOT": ("совкомфлот",),
    "ALRS": ("алроса",),
    "AFKS": ("афк система",),
    "AFLT": ("аэрофлот",),
    "MOEX": ("мосбиржа", "московская биржа"),
    "CBOM": ("мкб", "московский кредитный банк"),
    "BSPB": ("банк санкт-петербург", "банк санкт петербург"),
    "PHOR": ("фосагро",),
    "ENPG": ("эн плюс", "эн+ групп"),
    "RUAL": ("русал",),
    "X5": ("икс 5", "x5 group"),
    "HEAD": ("хедхантер",),
    "POSI": ("позитив", "positive technologies"),
    "MDMG": ("мать и дитя",),
    "PIKK": ("группа пик", "гк пик"),
    "SMLT": ("самолет", "самолёт"),
    "BELU": ("новабев", "белуга групп"),
    "BANE": ("башнефть",),
    "HYDR": ("русгидро",),
    "MVID": ("мвидео", "м-видео"),
    "KMAZ": ("камаз",),
    "NMTP": ("новороссийский морской торговый порт", "нмтп"),
    "TRMK": ("тмк",),
    "LSNG": ("ленэнерго",),
    "MSNG": ("мосэнерго",),
    "OGKB": ("огк-2", "огк 2"),
    "OKEY": ("окей",),
    "SVCB": ("совкомбанк",),
    "RAGR": ("русагро",),
    "RENI": ("ренессанс страхование",),
    "TASB": ("таттелеком",),
    "YAKG": ("якутская топливно-энергетическая компания",),
}
RESERVED = {
    "LONG", "SHORT", "BUY", "SELL", "ENTRY", "STOP", "TARGET", "TAKE",
    "PROFIT", "LOSS", "TP", "SL", "EMA", "SMA", "WMA", "VWAP", "RSI",
    "MACD", "ATR", "ADX", "OBV", "DMI", "CCI", "MFI", "ROC", "SAR",
    "BB", "BOLLINGER", "DONCHIAN", "STOCHASTIC", "ICHIMOKU", "FIBONACCI",
    "VOLUME", "VOL", "SIGNAL", "SIGNALS", "MARKET", "TREND", "BEST",
    "MIX", "ALL", "FOR", "GAS", "MMK",
}
# Recognized MOEX futures roots; dated contracts only.
MOEX_FUTURES_ROOTS = {"SI", "BR", "RI", "MX", "EU", "CNY", "NG", "GOLD", "SILV", "PLT", "PLD"}
MOEX_FUTURES_CODE_ROOTS = {
    "BR", "GZ", "YD", "RI", "RM", "MX", "MM", "SI", "EU", "ED", "CNY",
    "CR", "NG", "GL", "RTS", "MIX", "SPYF", "NASD", "GOLD", "SV",
    "SILV", "PT", "CC", "MN", "SR", "PLD", "PLT", "SBRF", "GAZR",
    "ROSN", "GMKN", "LKOH", "VTBR", "TATN", "MGNT", "YNDF", "IMOEX"
}
MOEX_FUTURES_MONTH_CODES = "FGHJKMNQUVXZ"
FUTURES_CODE_RE = re.compile(
    r"(?<![A-ZА-ЯЁ0-9])#?(" +
    "|".join(sorted(MOEX_FUTURES_CODE_ROOTS, key=len, reverse=True)) +
    r")([" + MOEX_FUTURES_MONTH_CODES + r"])([0-9])(?![A-ZА-ЯЁ0-9])", re.I
)
FUTURES_RE = re.compile(
    r"(?<![A-ZА-ЯЁ0-9])(?:ФЬЮЧЕРС\s+)?(" +
    "|".join(sorted(MOEX_FUTURES_ROOTS, key=len, reverse=True)) +
    r")[- ](\d{1,2})[./-](\d{2,4})(?!\d)", re.I
)
PRICE_RE = re.compile(r"(?:цель|тейк|tp|target|стоп|sl|вход|entry)?\s*[:=]?\s*(\d{1,6}(?:[.,]\d{1,4})?)", re.I)

TP_CUE_RE = re.compile(
    r"(?<![A-ZА-ЯЁ0-9])(?:TP\s*#?\s*[1-9]?|TARGET\s*#?\s*[1-9]?|"
    r"TAKE[\s-]*PROFIT|тейк(?:[\s-]*профит)?(?:\s*#?\s*[1-9])?|"
    r"цель(?:\s*#?\s*[1-9])?|цели)(?![A-ZА-ЯЁ0-9])",
    re.I,
)


def target_parse_status(raw_text: str, target_prices: list[float] | None) -> str:
    """Classify target evidence in collected text without guessing about images or omitted content."""
    if target_prices:
        return "recognized"
    if TP_CUE_RE.search(raw_text or ""):
        return "marker_unparsed"
    return "no_target_marker"


def _price(text: str, labels: str) -> float | None:
    match = re.search(labels + r"\s*[:=]?\s*(\d{1,6}(?:[.,]\d{1,4})?)", text, re.I)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", "."))
    except ValueError:
        return None


def _dedup_text(text: str) -> str:
    value = text.lower()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"@[a-z0-9_]+", " ", value)
    value = re.sub(r"(?:👍|🔥|❤|❤️|👏|💬)\s*\d+", " ", value)
    value = re.sub(r"\b\d+\s*(?:views?|просмотр(?:а|ов)?)\b", " ", value)
    value = re.sub(r"\s+\d{1,2}:\d{2}\s*$", " ", value)
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())

def parse_signal(source: str, source_url: str, raw_text: str,
                 published_at: str | None = None, author: str | None = None) -> Signal:
    text = raw_text.strip()
    upper = text.upper()
    notes: list[str] = []
    direction = None
    if re.search(
        r"\bLONG\b|\bBUY\b|\bПОКУП(?:КА|АТЬ|АЮ|АЕМ|АЕТ|АЮТ|АЙТЕ|АЛ|АЛИ)\b|"
        r"\bЛОНГ\b|\bКУПИТЬ\b|\bВХОД\s+В\s+ЛОНГ\b|"
        r"\bОТКРЫ(?:ТЬ|ВАЕМ|ВАЮ)\s+ЛОНГ\b|\bНА\s+РОСТ\b|\bНА\s+ПОВЫШЕНИЕ\b",
        upper,
    ):
        direction = "LONG"
    if re.search(
        r"\bSHORT\b|\bSELL\b|\bШОРТ\b|"
        r"\bПРОДАЖА\b|\bПРОДАВАТЬ\b|\bПРОДАЮ\b|"
        r"\bПРОДАЕМ\b|\bПРОДАЁМ\b|\bПРОДАЕТ\b|"
        r"\bПРОДАЮТ\b|\bПРОДАЙТЕ\b|\bПРОДАТЬ\b|"
        r"\bВХОД\s+В\s+ШОРТ\b|\bОТКРЫ(?:ТЬ|ВАЕМ|ВАЮ)\s+ШОРТ\b|"
        r"\bНА\s+СНИЖЕНИЕ\b|\bНА\s+ПОНИЖЕНИЕ\b",
        upper,
    ):
        if direction is None:
            direction = "SHORT"
        else:
            notes.append("Both LONG and SHORT markers found; direction requires review")

    # Parse a dated MOEX futures contract before stock ticker detection.
    futures_code_match = FUTURES_CODE_RE.search(upper)
    futures_match = FUTURES_RE.search(upper)
    instrument = None
    if futures_match:
        root = futures_match.group(1).upper()
        month = int(futures_match.group(2))
        year = futures_match.group(3)[-2:]
        if 1 <= month <= 12:
            instrument = f"{root}-{month}.{year}@FORTS"
            notes.append("MOEX futures contract; quote must be validated against Finam active instruments")
        else:
            notes.append("Futures contract has an invalid expiry month")
    if futures_code_match and instrument is None:
        instrument = f"{futures_code_match.group(1).upper()}{futures_code_match.group(2).upper()}{futures_code_match.group(3)}@FORTS"
        notes.append("MOEX futures contract code; quote must be validated against Finam active instruments")
    # Resolve known Russian issuer names before generic Latin ticker scanning.
    normalized_text = re.sub(r"ё", "е", text.lower())
    if instrument is None:
        alias_matches = []
        for symbol, aliases in STOCK_NAME_ALIASES.items():
            for alias in aliases:
                normalized_alias = alias.replace("ё", "е")
                if re.search(r"(?<![а-яa-z0-9])" + re.escape(normalized_alias) +
                             r"(?![а-яa-z0-9])", normalized_text, re.I):
                    alias_matches.append((len(normalized_alias), symbol))
        # Prefer the most specific phrase. If multiple different issuers are
        # named in one post, do not guess which one the direction refers to.
        matched_symbols = {symbol for _, symbol in alias_matches}
        if len(matched_symbols) == 1:
            instrument = f"{next(iter(matched_symbols))}@MISX"
        elif len(matched_symbols) > 1:
            notes.append("Multiple MOEX issuer names found; instrument requires review")
    ticker_match = None
    exchange_match = EXCHANGE_TICKER_RE.search(upper)
    if exchange_match:
        if exchange_match.group(1).upper() in MOEX_STOCK_TICKERS:
            ticker_match = exchange_match
            # The exchange prefix is context, not a MIC suffix.
            ticker_is_exchange_qualified = True
        else:
            # Do not reinterpret an unknown MOEX: symbol as the MOEX ticker.
            ticker_is_exchange_qualified = False
    else:
        ticker_is_exchange_qualified = False
    for match in (() if exchange_match else TICKER_RE.finditer(upper)):
        ticker, mic = match.group(1).upper(), match.group(2)
        if ticker in RESERVED:
            continue
        # A hashtag, dollar sign or "ticker:" label alone is not proof that
        # an uppercase word is a MOEX instrument. Accept known MOEX shares,
        # or an explicitly exchange-qualified MOEX symbol only.
        if mic in {"MISX", "RTSX", "RUSX"} or ticker in MOEX_STOCK_TICKERS:
            ticker_match = match
            break
    if ticker_match and instrument is None:
        selected_ticker = ticker_match.group(1).upper()
        if selected_ticker == "MOEX":
            # MOEX is both an index ticker and the exchange name. If the same
            # post explicitly names component shares, do not mislabel those
            # stock ideas as an IMOEX/MOEX index signal.
            component_tickers = {
                match.group(1).upper()
                for match in TICKER_RE.finditer(upper)
                if match.group(1).upper() in MOEX_STOCK_TICKERS
                and match.group(1).upper() != "MOEX"
            }
            if component_tickers:
                ticker_match = None
                notes.append(
                    "MOEX index ticker appears alongside component stock tickers "
                    f"({', '.join(sorted(component_tickers))}); instrument requires review"
                )
    if ticker_match and instrument is None:
        ticker = ticker_match.group(1).upper()
        mic = None if ticker_is_exchange_qualified else ticker_match.group(2)
        if mic in (None, "MISX"):
            ticker = TICKER_ALIASES.get(ticker, ticker)
        instrument = f"{ticker}@{mic or 'MISX'}"
    if instrument is None:
        notes.append("Instrument not recognized")

    horizon = classify_horizon(text)
    if horizon is None:
        notes.append("Horizon not specified")

    entry = _price(text, r"(?:вход|entry)")
    stop = _price(text, r"(?:стоп|stop|sl)")
    targets = []
    # Consume optional numbering for Russian and English TP labels, including
    # "тейк 1: 265" and "TP #1 — 265"; never treat the index as a price.
    target_pattern = (
        r"(?<![\w])(?:тейк(?:[-\s]?профит)?(?:\s*#?\s*[1-9])?|"
        r"take[\s-]?profit(?:\s*#?\s*[1-9])?|"
        r"(?:tp|target|цель)\s*#?\s*[1-9]?|цели)"
        r"\s*(?:[:=—-]\s*|\s+(?:на\s+)?)"
        r"(\d{1,6}(?:[.,]\d{1,4})?)"
    )
    for match in re.finditer(target_pattern, text, re.I):
        try:
            value = float(match.group(1).replace(",", "."))
            if value > 0 and value not in targets:
                targets.append(value)
        except ValueError:
            pass

    if direction is None:
        notes.append("Direction not recognized; retained as an unclassified idea")
    if entry is None:
        notes.append("Entry price/condition not specified")
    if stop is None:
        notes.append("Stop not specified")
    if not targets:
        notes.append("Target not specified")

    completeness = "complete" if instrument and direction and horizon and (entry is not None or re.search(r"выше|ниже|пробой|закреп", text, re.I)) else "incomplete"
    # Copies collected by different public providers within the same 10-minute
    # publication window share an ID; later repeated calls remain distinct.
    if published_at:
        try:
            published_dt = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
            minute_bucket = (published_dt.minute // 10) * 10
            publication_bucket = published_dt.replace(minute=minute_bucket, second=0, microsecond=0).isoformat()
        except ValueError:
            publication_bucket = published_at[:16]
    else:
        publication_bucket = "undated"
    canonical = f"{publication_bucket}|{_dedup_text(text)}"
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
    return Signal(
        signal_id=digest, source=source, source_url=source_url, author=author,
        published_at=published_at, collected_at=datetime.now(timezone.utc).isoformat(),
        instrument=instrument, direction=direction, horizon=horizon, timeframe=None,
        entry_text=None, entry_price=entry, stop_price=stop, target_prices=targets,
        raw_text=text, completeness=completeness, parse_notes=notes,
    )
