"""Local planning rehearsal. Never runs analysis or grants permission."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "artifact_privacy"))
import budget
import gate
import state

BRANCH = "refs/heads/research/portfolio-cron-planning-preflight-v1"
HOURS = (7, 11, 16, 21)


def capacity(root, config, pin, route, now):
    c = budget.policy(config, pin)
    gate.check(c["provider"] == "groq" and route.endswith(":analysis"))
    gate.check(c["known"] <= now < c["stop"])
    # Ceiling for one slot. No quota is reserved or made available by this check.
    with state.database(root, "ro") as db:
        db.execute("BEGIN")
        [(last,)] = db.execute("SELECT last FROM clock").fetchall()
        gate.check(0 <= last <= now)
        old = db.execute("SELECT stop,pin FROM windows WHERE provider='groq' ORDER BY start DESC LIMIT 1").fetchone()
        gate.check(not old or old[1] == pin or c["start"] >= old[0])
        gate.check(not db.execute("SELECT 1 FROM attempts WHERE pin=? AND outcome IN ('429','overrun')",
                                  (pin,)).fetchone())
        gate.check(budget.fits(db,c,pin,route,37500,now,attempts=15))


def probe(root, trust, pin, route, now):
    local = datetime.fromtimestamp(now, ZoneInfo("Europe/Moscow"))
    if local.hour not in HOURS or local.minute != 30:
        return "outside_slot"
    gate.check(root.is_absolute() and root.resolve()==root)
    state.safe(root, True)
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "overlap"
        marker = "preflight-" + local.strftime("%Y%m%d-%H%M")
        if os.path.lexists(root / marker):
            return "duplicate"
        raw, _, _ = state.restore(root/"store", trust, now)
        paper = gate.decode(gate.decode(raw)["files"]["experimental-paper.json"].encode())
        if not 0 <= now-gate.stamp(paper["observed_at"]) < 120:
            return "stale_checkpoint"
        config = root/"policy.json"
        state.safe(config)
        with config.open("rb") as src:
            policy = src.read(65537)
        gate.check(len(policy)<=65536)
        try:
            capacity(root/"quota",policy,pin,route,now)
        except Exception:
            return "budget_unavailable"
        # Empty local rehearsal marker only. Crash after creation consumes this rehearsal.
        os.close(os.open(marker,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600,dir_fd=fd))
        os.fsync(fd)
        return "trusted_inputs_unavailable"
    finally:
        os.close(fd)


def manual():
    if sys.argv[1:] != ["--manual"] or "GITHUB_ACTIONS" in os.environ:
        return "trigger_denied"
    ref = subprocess.check_output(["git","symbolic-ref","HEAD"], cwd=HERE,
                                  stderr=subprocess.DEVNULL,timeout=3).decode().strip()
    if ref != BRANCH:
        return "branch_denied"
    with os.fdopen(3,"rb") as src:
        data = src.read(8193)
    gate.check(len(data)<=8192)
    req = gate.decode(data)
    gate.check(set(req)=={"root","state","policy_pin","route"})
    return probe(Path(req["root"]),gate.canonical(req["state"]),req["policy_pin"],
                 req["route"],int(time.time()))


def main():
    try:
        reason = manual()
    except Exception:
        reason = "private_context_unavailable"
    print(json.dumps(dict(status="BLOCKED",reason=reason,analysis=False,draft=False,calls=0)))
    return 2


if __name__=="__main__":
    sys.exit(main())
