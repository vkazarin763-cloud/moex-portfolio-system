import unittest
from unittest.mock import patch

from signal_hub.sources import collect_page


ETPINVEST_HTML = """
<html><body>
<table class="data-table">
<thead><tr><th>Класс</th><th>Лонг</th><th>Шорт</th><th>Вне рынка</th></tr></thead>
<tbody><tr><td>Тренд</td><td>1</td><td>1</td><td>1</td></tr></tbody>
</table>
<table class="data-table">
<thead><tr><th>Стратегия</th><th>Позиция</th><th>Вход</th><th>Дней</th><th>Результат</th></tr></thead>
<tbody>
<tr><td><a href="/strategy/momentum/moex/">Momentum 1M</a></td><td>Лонг</td><td>03.12.2026</td><td>1</td><td>-1,30%</td></tr>
<tr><td><a href="/strategy/sma/moex/">SMA 10/30</a></td><td>Шорт</td><td>01.12.2026</td><td>3</td><td>-1,36%</td></tr>
<tr><td><a href="/strategy/rsi/moex/">RSI Reversal</a></td><td>Вне рынка</td><td>—</td><td>—</td><td>—</td></tr>
</tbody></table>
</body></html>
"""


class ETPInvestSourceTests(unittest.TestCase):
    def test_only_active_strategy_positions_are_extracted(self):
        class Response:
            text = ETPINVEST_HTML
            def raise_for_status(self):
                pass

        with patch("signal_hub.sources.requests.get", return_value=Response()):
            items = collect_page("etpinvest", "https://etpinvest.ru/quote/moex/signals/")

        self.assertEqual(len(items), 2)
        self.assertEqual([item["instrument"] for item in items], ["MOEX@MISX", "MOEX@MISX"])
        self.assertEqual([item["direction"] for item in items], ["LONG", "SHORT"])
        self.assertIn("Momentum 1M", items[0]["raw_text"])
        self.assertIn("SMA 10/30", items[1]["raw_text"])
        self.assertEqual(items[0]["published_at"], "2026-12-03T00:00:00+00:00")
        self.assertNotIn("RSI Reversal", " ".join(item["raw_text"] for item in items))

    def test_etpinvest_fails_closed_if_expected_strategy_table_is_missing(self):
        class Response:
            text = "<html><body><p>Signals unavailable</p></body></html>"
            def raise_for_status(self):
                pass

        with patch("signal_hub.sources.requests.get", return_value=Response()):
            items = collect_page("etpinvest", "https://etpinvest.ru/quote/moex/signals/")

        self.assertEqual(items, [])
