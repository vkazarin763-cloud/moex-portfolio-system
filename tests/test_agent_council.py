import json

from research.autonomous_agent.agent_council import evidence_summary, run_council


def _write(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_council_skips_missing_provider_secrets_without_network(tmp_path, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GIGACHAT_CREDENTIALS", raising=False)
    si, mix, sberf = (tmp_path / name for name in ("si.json", "mix.json", "sberf.json"))
    _write(si, {"ranking_at_highest_cost": []})
    _write(mix, {"results": []})
    _write(sberf, {"results": []})
    output = tmp_path / "council.json"

    report = run_council(str(si), str(mix), str(sberf), str(output))

    assert report["status"] == "unavailable"
    assert report["completed_agents"] == []
    assert len(report["errors_or_skips"]) == 5
    assert all(item["status"] == "no_provider_credentials" for item in report["errors_or_skips"])
    assert json.loads(output.read_text())["mode"] == "advisory_only_no_trading_actions"


def test_evidence_summary_uses_fixed_two_tick_seven_day_scenario():
    si = {"ranking_at_highest_cost": [{"hypothesis_id": "sma_slope_20"}]}
    mix = {"instrument": "MIX", "results": [
        {"strategy": "price_sma_50", "ticks_per_side": 2.0,
         "expiry_buffer_calendar_days": 7, "net_pnl_rub_per_contract": 123}]}
    sberf = {"instrument": "SBRF", "results": [
        {"strategy": "macd", "ticks_per_side": 1.0, "expiry_buffer_calendar_days": 7,
         "net_pnl_rub_per_contract": 999},
        {"strategy": "macd", "ticks_per_side": 2.0, "expiry_buffer_calendar_days": 7,
         "net_pnl_rub_per_contract": -5}]}
    result = evidence_summary(si, mix, sberf)
    assert result["capital_reference_rub"] == 50000
    assert result["cross_instrument"]["MIX"]["rows"][0]["net_pnl_rub_per_contract"] == 123
    assert result["cross_instrument"]["SBRF"]["rows"][0]["net_pnl_rub_per_contract"] == -5

def test_every_role_tries_groq_first_then_gigachat_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", "test-giga")
    calls = []

    def fail_groq(messages, key, model):
        calls.append("groq")
        raise RuntimeError("simulated Groq outage")

    def giga(messages, credentials, scope, model):
        calls.append("gigachat")
        return ("fallback answer", {"prompt_tokens": 10, "completion_tokens": 20})

    monkeypatch.setattr("research.autonomous_agent.agent_council.groq_call", fail_groq)
    monkeypatch.setattr("research.autonomous_agent.agent_council.giga_call", giga)
    si, mix, sberf = (tmp_path / name for name in ("si.json", "mix.json", "sberf.json"))
    _write(si, {"ranking_at_highest_cost": []})
    _write(mix, {"results": []})
    _write(sberf, {"results": []})

    report = run_council(str(si), str(mix), str(sberf), str(tmp_path / "out.json"))

    assert len(report["completed_agents"]) == 5
    assert all(agent["provider"] == "gigachat" and agent["fallback_used"]
               for agent in report["completed_agents"])
    assert calls == ["groq", "gigachat"] * 5

def test_evidence_summary_excludes_large_walk_forward_payloads():
    si = {
        "ranking_at_highest_cost": [{"hypothesis_id": "trend_20"}],
        "walk_forward_regime_evaluation": {
            "method": "rolling",
            "timeline": [{"day": i, "detail": "x" * 1000} for i in range(1000)],
            "matrix": [{"regime": "range", "values": list(range(1000))}],
        },
    }
    result = evidence_summary(si, {"results": []}, {"results": []})
    encoded = json.dumps(result, ensure_ascii=False)
    assert "timeline" not in encoded
    assert "matrix" not in encoded
    assert len(encoded) < 10000



def test_post_json_retries_rate_limit_and_honors_retry_after(monkeypatch):
    from types import SimpleNamespace
    from research.autonomous_agent import agent_council as council

    responses = [
        SimpleNamespace(status_code=429, headers={"Retry-After": "3"}, ok=False, text="slow down"),
        SimpleNamespace(status_code=200, headers={}, ok=True, text="", json=lambda: {"ok": True}),
    ]
    calls, delays = [], []
    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return responses.pop(0)
    monkeypatch.setattr(council.requests, "post", fake_post)
    monkeypatch.setattr(council.time, "sleep", delays.append)

    assert council.post_json("https://provider.test", {}, {}) == {"ok": True}
    assert len(calls) == 2
    assert delays == [3.0]


def test_groq_uses_low_reasoning_and_larger_output_budget(monkeypatch):
    from research.autonomous_agent import agent_council as council

    captured = {}
    def fake_post_json(url, headers, body):
        captured.update(body)
        return {"choices": [{"message": {"content": "Проверка завершена"}}], "usage": {}}
    monkeypatch.setattr(council, "post_json", fake_post_json)

    answer, _ = council.groq_call([], "not-a-real-key", "openai/gpt-oss-20b")

    assert answer == "Проверка завершена"
    assert captured["reasoning_effort"] == "low"
    assert captured["max_completion_tokens"] == 1400



def test_structured_agent_facts_require_exact_evidence_paths():
    from research.autonomous_agent.agent_council import validate_structured_output

    context = {"evidence": {"cross_instrument": {"MIX": {"rows": [
        {"strategy": "price_sma_50", "annualized_daily_sharpe": 0.308}
    ]}}}}
    raw = json.dumps({
        "facts": [
            {"claim": "Sharpe Price SMA 50", "evidence_path": "evidence.cross_instrument.MIX.rows.0.annualized_daily_sharpe", "value": 0.308},
            {"claim": "Все Sharpe MIX отрицательные", "evidence_path": "evidence.cross_instrument.MIX.rows.0.annualized_daily_sharpe", "value": -0.308},
            {"claim": "Нет такого поля", "evidence_path": "evidence.cross_instrument.MIX.rows.0.missing", "value": 1}
        ],
        "hypotheses": ["Возможно, режим рынка влияет на результат"],
        "unknowns": ["Историческая маржа"],
        "recommendations": ["Проверить отдельные периоды"]
    }, ensure_ascii=False)

    result = validate_structured_output(raw, context)

    assert result["format_status"] == "valid_json"
    assert len(result["validated_facts"]) == 1
    assert len(result["unsupported_facts"]) == 2
    assert result["unsupported_facts"][0]["reason"] == "value_mismatch"
    assert result["unsupported_facts"][1]["reason"] == "evidence_path_not_found"
    assert result["hypotheses"]


def test_structured_agent_output_rejects_non_json():
    from research.autonomous_agent.agent_council import validate_structured_output

    result = validate_structured_output("Свободный текст с неподтверждёнными цифрами 99%", {})

    assert result["format_status"] == "invalid_json"
    assert result["unsupported_facts"]
