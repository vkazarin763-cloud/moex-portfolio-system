import unittest

from signal_hub.parser import parse_signal


class MOEXEDFuturesTests(unittest.TestCase):
    def test_ed_eur_usd_futures_contract_code_is_recognized(self):
        item = parse_signal("telegram", "https://t.me/ed_moex/1", "#EDZ6 SHORT интрадей")
        self.assertEqual(item.instrument, "EDZ6@FORTS")
        self.assertEqual(item.direction, "SHORT")
        self.assertEqual(item.horizon, "intraday")
