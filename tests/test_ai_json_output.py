import unittest

from signal_hub.agents.json_output import parse_json_object


class ModelJsonOutputTests(unittest.TestCase):
    def test_parses_plain_json(self):
        self.assertEqual(
            parse_json_object('{"verdict":"approve","confidence":80}', "Test"),
            {"verdict": "approve", "confidence": 80},
        )

    def test_parses_markdown_fenced_json(self):
        result = parse_json_object(
            '```json\n{"verdict":"reject"}\n```', "Test"
        )
        self.assertEqual(result["verdict"], "reject")

    def test_parses_json_after_short_preamble(self):
        result = parse_json_object(
            'Результат проверки:\n{"verdict":"uncertain"}', "Test"
        )
        self.assertEqual(result["verdict"], "uncertain")

    def test_non_json_error_contains_safe_excerpt(self):
        with self.assertRaisesRegex(RuntimeError, "non-JSON output") as raised:
            parse_json_object("I cannot provide JSON", "GigaChat")
        self.assertIn("I cannot provide JSON", str(raised.exception))

    def test_rejects_non_object_json(self):
        with self.assertRaisesRegex(RuntimeError, "must be a JSON object"):
            parse_json_object('["approve"]', "Groq")


if __name__ == "__main__":
    unittest.main()
