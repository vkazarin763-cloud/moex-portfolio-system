from datetime import datetime, timezone

from signal_hub.tpulse_profiles import (
    MOSCOW,
    _has_profile_trade_evidence,
    _normalize_profile_date,
)


def test_news_mention_with_direction_and_company_is_not_a_trade_candidate():
    assert not _has_profile_trade_evidence(
        "Политические новости: Газпром сегодня в фокусе. LONG по рынку.",
        "GAZP@MISX",
        "LONG",
    )


def test_explicit_ticker_and_direction_matched_opening_action_is_candidate():
    assert _has_profile_trade_evidence(
        "Покупаю $SBER, открываю LONG. Вход 250, стоп 245.",
        "SBER@MISX",
        "LONG",
    )
    assert _has_profile_trade_evidence(
        "Открываю SHORT $NVTK. Вход 1010, стоп 1030.",
        "NVTK@MISX",
        "SHORT",
    )


def test_wrong_ticker_direction_or_negated_action_is_rejected():
    assert not _has_profile_trade_evidence(
        "Покупаю $SBER, открываю LONG.",
        "GAZP@MISX",
        "LONG",
    )
    assert not _has_profile_trade_evidence(
        "Открываю SHORT $NVTK.",
        "NVTK@MISX",
        "LONG",
    )
    assert not _has_profile_trade_evidence(
        "Не покупаю $SBER, LONG.",
        "SBER@MISX",
        "LONG",
    )


def test_relative_profile_date_is_normalized_using_moscow_timezone():
    now = datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)
    assert _normalize_profile_date("вчера в 21:15", now) == (
        "2026-12-07T18:15:00+00:00"
    )


def test_explicit_russian_month_date_and_time_is_normalized():
    now = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)
    assert _normalize_profile_date("5 декабря в 0:21", now) == (
        "2026-12-04T21:21:00+00:00"
    )


def test_ambiguous_date_without_time_is_left_undated():
    now = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)
    assert _normalize_profile_date("5 декабря", now) is None
    assert _normalize_profile_date("недавно", now) is None
