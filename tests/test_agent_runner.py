import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from signal_hub.agents.core import AgentOpinion
from signal_hub.agents import runner


class ApprovingReviewer:
    usage_events = [{"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}]

    def review(self, candidate):
        return AgentOpinion("test_ai", "approve", 90, ("Тестовое подтверждение",))


class RunnerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = self.root / "signals.sqlite3"
        self.preview = self.root / "preview.json"
        self.output = self.root / "summary.json"
        now = datetime.now(timezone.utc)
        self.published_at = (now - timedelta(minutes=10)).isoformat()
        self.collected_at = (now - timedelta(minutes=5)).isoformat()
        self.quote_at = (now - timedelta(minutes=4)).isoformat()
        self.last_closed_h1_at = (now - timedelta(hours=1)).isoformat()
        db = sqlite3.connect(self.database)
        db.executescript("""
            CREATE TABLE signals (
                signal_id TEXT PRIMARY KEY, source TEXT NOT NULL,
                source_url TEXT NOT NULL, author TEXT, published_at TEXT,
                collected_at TEXT NOT NULL, instrument TEXT, direction TEXT,
                horizon TEXT, timeframe TEXT, entry_text TEXT, entry_price REAL,
                stop_price REAL, target_prices TEXT NOT NULL, raw_text TEXT NOT NULL,
                completeness TEXT NOT NULL, parse_notes TEXT NOT NULL,
                provider_id TEXT, content_fingerprint TEXT
            );
            CREATE TABLE signal_observations (
                canonical_signal_id TEXT NOT NULL, source TEXT NOT NULL,
                source_url TEXT NOT NULL, first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL, seen_count INTEGER NOT NULL DEFAULT 1,
                author TEXT, provider_id TEXT, content_fingerprint TEXT,
                PRIMARY KEY(canonical_signal_id, source, source_url)
            );
        """)
        db.execute("""INSERT INTO signals VALUES
            (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("a" * 64, "test-channel", "https://t.me/example/123", "author",
             self.published_at, self.collected_at,
             "SBER@MISX", "LONG", "intraday", "H1", "250", 250.0, 245.0,
             "[260.0]", "SBER LONG", "complete", "[]", "provider-test", "fp-test"))
        db.commit()
        db.close()
        self.plan = {
            "available": True, "entry": 250.0, "stop": 245.0,
            "targets": [257.5, 260.0, 265.0], "reward_risk": [1.5, 2.0, 3.0],
            "quote_at": self.quote_at,
            "last_closed_h1_at": self.last_closed_h1_at,
        }
        self.preview.write_text(json.dumps({"items": [{
            "signal_id": "a" * 64, "decision": "immediate", "score": 85,
            "instrument": "SBER@MISX", "direction": "LONG",
            "published_at": self.published_at,
            "technical_confirmation": {"h1_confirmed": True, "trend_confirmed": True},
            "trade_plan": self.plan
        }]}, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_secondary_candidate_is_reviewed_only_with_plan_and_within_12_hours(self):
        preview = json.loads(self.preview.read_text(encoding="utf-8"))
        item = preview["items"][0]
        item.update({"decision": "digest", "score": 55, "signal_age_hours": 3.1})
        self.preview.write_text(json.dumps(preview), encoding="utf-8")
        self.assertEqual(runner._review_tier(item), "secondary")
        item["signal_age_hours"] = 12.01
        self.assertIsNone(runner._review_tier(item))
        item["signal_age_hours"] = 3.1
        item["trade_plan"] = {"available": False}
        self.assertIsNone(runner._review_tier(item))

    def test_secondary_candidate_can_be_approved_at_55_only_with_all_existing_gates(self):
        preview = json.loads(self.preview.read_text(encoding="utf-8"))
        item = preview["items"][0]
        item.update({"decision": "digest", "score": 55, "signal_age_hours": 3.1,
                     "review_tier": "secondary"})
        self.preview.write_text(json.dumps(preview), encoding="utf-8")
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["approved"], 1)
        self.assertEqual(result["items"][0]["review_tier"], "secondary")
        self.assertEqual(len(result["items"][0]["opinions"]), 7)

    def test_equity_secondary_candidate_at_50_is_reviewed(self):
        preview = json.loads(self.preview.read_text(encoding="utf-8"))
        item = preview["items"][0]
        item.update({"decision": "digest", "score": 50, "signal_age_hours": 10.7,
                     "review_tier": "secondary"})
        self.preview.write_text(json.dumps(preview), encoding="utf-8")
        self.assertEqual(runner._review_tier(item), "secondary")
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["reviewed"], 1)
        self.assertEqual(result["approved"], 1)

    def test_secondary_candidate_below_55_is_not_approved(self):
        preview = json.loads(self.preview.read_text(encoding="utf-8"))
        preview["items"][0].update({"decision": "digest", "score": 54,
                                    "review_tier": "secondary"})
        self.preview.write_text(json.dumps(preview), encoding="utf-8")
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["approved"], 0)

    def test_approved_signal_is_reviewed_but_not_delivered_without_gateway(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["status"], "reviewed_no_gateway")
        self.assertEqual(result["approved"], 1)
        self.assertEqual(result["delivered"], 0)
        self.assertEqual(result["token_usage"]["run"]["groq"]["total_tokens"], 150)
        self.assertEqual(result["token_usage"]["today_moscow"]["groq"]["total_tokens"], 150)
        self.assertTrue(self.output.exists())

    def test_missing_ai_key_skips_review_and_never_delivers(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(runner, "GroqReviewer") as reviewer:
                result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["status"], "skipped_no_ai_provider")
        self.assertEqual(result["reviewed"], 0)
        self.assertEqual(result["delivered"], 0)
        self.assertEqual(result["token_usage"]["run_total"]["total_tokens"], 0)
        reviewer.assert_not_called()

    def test_gateway_credentials_alone_do_not_enable_delivery(self):
        env = {"GROQ_API_KEY": "test-key", "AGENT_GATEWAY_URL": "https://gateway.example",
               "AGENT_GATEWAY_SECRET": "test-secret"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                with patch.object(runner.urllib.request, "urlopen") as send:
                    result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["status"], "reviewed_no_gateway")
        self.assertEqual(result["approved"], 1)
        self.assertEqual(result["delivered"], 0)
        send.assert_not_called()

    def test_gateway_receives_only_agent_origin_after_approval(self):
        class FakeResponse:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return b'{"ok":true,"delivered":true,"duplicate":false}'

        captured = {}
        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            captured["secret"] = request.get_header("X-signal-ingest-secret")
            return FakeResponse()

        env = {"GROQ_API_KEY": "test-key", "AGENT_GATEWAY_URL": "https://gateway.example",
               "AGENT_GATEWAY_SECRET": "test-secret", "AGENT_DELIVERY_ENABLED": "true"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                with patch.object(runner.urllib.request, "urlopen", side_effect=fake_urlopen):
                    result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(captured["url"], "https://gateway.example/ingest/agent-signal")
        self.assertEqual(captured["payload"]["origin"], "ai_agents")
        self.assertEqual(captured["payload"]["direction"], "LONG")
        self.assertEqual(captured["secret"], "test-secret")

    def test_delivery_failure_keeps_actionable_error_in_summary(self):
        env = {"GROQ_API_KEY": "test-key", "AGENT_GATEWAY_URL": "https://gateway.example",
               "AGENT_GATEWAY_SECRET": "test-secret", "AGENT_DELIVERY_ENABLED": "true"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                with patch.object(runner, "_gateway_send",
                                  side_effect=RuntimeError("Gateway HTTP 403: invalid secret")):
                    result = runner.run(self.preview, self.database, self.output)
        self.assertEqual(result["approved"], 1)
        self.assertEqual(result["delivered"], 0)
        self.assertEqual(result["delivery_failures"], 1)
        self.assertEqual(result["delivery_errors"][0]["instrument"], "SBER@MISX")
        self.assertIn("HTTP 403", result["delivery_errors"][0]["message"])
        saved = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(saved["items"][0]["delivery_error"]["type"], "RuntimeError")
        self.assertIn("invalid secret", saved["items"][0]["delivery_error"]["message"])

    def test_distinct_publications_same_instrument_and_direction_are_both_reviewed(self):
        second_id = "b" * 64
        db = sqlite3.connect(self.database)
        db.execute("""INSERT INTO signals VALUES
            (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (second_id, "another-channel", "https://t.me/other/456", "other",
             (datetime.now(timezone.utc) - timedelta(minutes=9)).isoformat(),
             (datetime.now(timezone.utc) - timedelta(minutes=4)).isoformat(),
             "sber@misx", "LONG", "intraday", "H1", "251", 251.0, 246.0,
             "[261.0]", "SBER LONG duplicate", "complete", "[]", "provider-2", "fp-2"))
        db.commit()
        db.close()
        preview = json.loads(self.preview.read_text(encoding="utf-8"))
        preview["items"].append({
            "signal_id": second_id, "decision": "immediate", "score": 90,
            "instrument": "sber@misx", "direction": "LONG",
            "published_at": (datetime.now(timezone.utc) - timedelta(minutes=9)).isoformat(),
            "technical_confirmation": {"h1_confirmed": True, "trend_confirmed": True},
            "trade_plan": {**self.plan, "entry": 251.0}
        })
        self.preview.write_text(json.dumps(preview), encoding="utf-8")

        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=True):
            with patch.object(runner, "GroqReviewer", return_value=ApprovingReviewer()):
                result = runner.run(self.preview, self.database, self.output)

        self.assertEqual(result["shortlisted"], 2)
        self.assertEqual(result["unique_candidates"], 2)
        self.assertEqual(result["duplicate_candidates_collapsed"], 0)
        self.assertEqual(result["deduplication_groups"], [])
        self.assertEqual(result["reviewed"], 2)
        self.assertEqual(result["approved"], 2)
        self.assertEqual({item["signal_id"] for item in result["items"]},
                         {second_id, "a" * 64})


if __name__ == "__main__":
    unittest.main()
