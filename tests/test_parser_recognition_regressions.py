import unittest

from signal_hub.parser import parse_signal


class ParserRecognitionRegressionTests(unittest.TestCase):
    def test_numeric_suffix_moex_ticker_x5_is_recognized(self):
        self.assertEqual(parse_signal("telegram", "u", "$X5 LONG").instrument, "X5@MISX")
        self.assertEqual(parse_signal("telegram", "u", "#X5 SHORT").instrument, "X5@MISX")

    def test_exchange_qualified_tickers_resolve_symbol_not_exchange_prefix(self):
        self.assertEqual(parse_signal("tradingview", "u", "MOEX:SBER LONG").instrument, "SBER@MISX")
        self.assertEqual(parse_signal("tradingview", "u", "MISX:X5 SHORT").instrument, "X5@MISX")

    def test_russian_purchase_inflections_are_recognized(self):
        for phrase in ("Покупаем SBER", "Покупаю SBER", "Покупать SBER",
                       "Вход в лонг SBER", "Открываем лонг SBER"):
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_signal("telegram", "u", phrase).direction, "LONG")

    def test_russian_sell_inflections_are_recognized(self):
        for phrase in ("Продаём SBER", "Продаем SBER", "Продаю SBER",
                       "Продавать SBER", "Вход в шорт SBER", "Открываем шорт SBER"):
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_signal("telegram", "u", phrase).direction, "SHORT")

    def test_ordinary_words_and_non_moex_symbols_remain_unresolved(self):
        self.assertIsNone(parse_signal("tradingview", "u", "$AI LONG").instrument)
        self.assertIsNone(parse_signal("tradingview", "u", "MOEX:UNKNOWN LONG").instrument)
