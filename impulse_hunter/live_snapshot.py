
"""Atomic paper-only live status."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def save_snapshot(root, run_id, paper, phase="running", *, diagnostics=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)

    data = {
        "version": 1,
        "bot_id": "impulse-vps",
        "run_id": run_id,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "phase": phase,
        **paper.snapshot()
    }

    if diagnostics is not None:
        data["diagnostics"] = diagnostics

    assert data["trade_enabled"] is False

    target = root / "live-status.json"
    temporary = root / "live-status.tmp"

    with temporary.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())

    os.replace(temporary, target)
    return data
