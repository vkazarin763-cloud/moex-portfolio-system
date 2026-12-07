import unittest

from signal_hub.horizons import classify_horizon
from signal_hub.parser import parse_signal


class HorizonClassificationTests(unittest.TestCase):
    def test_explicit_horizons_are_separated(self):
        cases = {
            "SBER LONG интрадей": "intraday",
            "SBER SHORT скальпинг": "intraday",
            "SBER LONG краткосрок": "short",
            "SBER SHORT на несколько дней": "short",
            "SBER LONG среднесрок": "medium",
            "SBER SHORT на неделю": "medium",
            "SBER LONG долгосрок": "long",
            "SBER SHORT на квартал": "long",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(classify_horizon(text), expected)
                self.assertEqual(parse_signal("test", "https://example.test", text).horizon, expected)

    def test_missing_or_ambiguous_horizon_stays_unknown(self):
        for text in ("SBER LONG", "SBER SHORT техническая картина интересная"):
            with self.subTest(text=text):
                self.assertIsNone(classify_horizon(text))
                self.assertIsNone(parse_signal("test", "https://example.test", text).horizon)


if __name__ == "__main__":
    unittest.main()
