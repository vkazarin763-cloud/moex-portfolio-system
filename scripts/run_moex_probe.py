#!/usr/bin/env python3
"""Run the read-only MOEX probe and persist diagnostics for every failure."""
import json
import os
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

DIAG = Path("reports/moex_calendar_diagnostic.json")
DIAG.parent.mkdir(parents=True, exist_ok=True)
started = datetime.now(timezone.utc).isoformat()
state = {
    "status": "running",
    "started_at": started,
    "read_only": True,
    "execution_enabled": False,
    "live_trading": False,
}

def save():
    temporary = DIAG.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(DIAG)

def run_step(name, command, env=None):
    state["current_step"] = name
    state["last_command"] = command
    save()
    print(f"\n=== PROBE STEP: {name} ===", flush=True)
    result = subprocess.run(command, env=env, text=True, capture_output=True)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr, flush=True)
    if result.returncode:
        state.update({
            "status": "failed",
            "failed_step": name,
            "exit_code": result.returncode,
            "stdout_tail": result.stdout[-12000:],
            "stderr_tail": result.stderr[-12000:],
            "finished_at": datetime.now(timezone.utc).isoformat(),
        })
        save()
        raise SystemExit(result.returncode)
    state["completed_steps"] = state.get("completed_steps", []) + [name]
    state.pop("current_step", None)
    state.pop("last_command", None)
    save()

try:
    run_step("Install curl and OpenSSL", ["bash", "-lc", "sudo apt-get update && sudo apt-get install -y curl openssl"])
    ca_dir = Path("/tmp/moex-ca")
    ca_dir.mkdir(parents=True, exist_ok=True)
    root = ca_dir / "russian_trusted_root_ca_pem.crt"
    sub = ca_dir / "russian_trusted_sub_ca_pem.crt"
    run_step("Download official Russian NCA root certificate", [
        "curl", "--fail", "--show-error", "--location", "--proto", "=https", "--tlsv1.2",
        "https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt", "-o", str(root)
    ])
    run_step("Download official Russian NCA subordinate certificate", [
        "curl", "--fail", "--show-error", "--location", "--proto", "=https", "--tlsv1.2",
        "https://gu-st.ru/content/lending/russian_trusted_sub_ca_pem.crt", "-o", str(sub)
    ])
    run_step("Verify official NCA certificates", ["bash", "-lc",
        f"openssl x509 -in {root} -noout -checkend 0 && openssl x509 -in {sub} -noout -checkend 0"])
    bundle = ca_dir / "ca-bundle.pem"
    bundle.write_bytes(root.read_bytes().rstrip() + b"\n" + sub.read_bytes().rstrip() + b"\n")
    env = os.environ.copy()
    env["MOEX_CA_BUNDLE"] = str(bundle)

    run_step("Fetch official MOEX stock trading calendar", [sys.executable, "scripts/multi_timeframe_calendar.py"], env)
    run_step("Verify live MOEX ISS hourly access", [sys.executable, "scripts/multi_timeframe_tls_smoke.py"], env)
    run_step("Build bounded M1 universe", [sys.executable, "scripts/m1_dynamic_universe.py"], env)
    run_step("Probe hourly and daily history", [sys.executable, "scripts/multi_timeframe_data.py", "--max-instruments", "40", "--days", "365"], env)
    run_step("Audit exported candles and derive weekly/monthly bars", [sys.executable, "scripts/multi_timeframe_audit.py"], env)
    state.update({
        "status": "success",
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "execution_enabled": False,
        "live_trading": False,
    })
    save()
except SystemExit:
    raise
except Exception as exc:
    state.update({
        "status": "failed",
        "failed_step": state.get("current_step", "orchestrator"),
        "exception_type": type(exc).__name__,
        "error": str(exc),
        "traceback": traceback.format_exc()[-12000:],
        "finished_at": datetime.now(timezone.utc).isoformat(),
    })
    save()
    raise
