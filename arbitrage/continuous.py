"""Paper-only continuous capture supervisor. Explicit session duration required."""
import argparse
import json
import os
import time
import uuid
import signal
from pathlib import Path
from datetime import datetime, timezone

from arbitrage.forward import capture
from arbitrage.streaming_paper import StreamingModel


def atomic_json(path, value):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as f:
        json.dump(value, f, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def recover(root):
    """Finalize interrupted captures without inventing fills or resuming stale signals."""
    for folder in sorted(root.glob("vps-stream-*")):
        forward = folder / "forward"
        if (folder / ".ready").exists():
            continue
        final = forward / "report.json"
        if final.exists():
            report = json.loads(final.read_text())
        else:
            checkpoint = forward / "checkpoint.json"
            if not checkpoint.exists():
                continue
            saved = json.loads(checkpoint.read_text())
            if saved.get("version") != 1:
                raise ValueError("unknown checkpoint version")
            report = saved["report"]
            report["status"] = "interrupted"
            for model in report["models"].values():
                for ticket in model["tickets"]:
                    if ticket["state"] == "unresolved" and ticket["reason"] == "window_end":
                        ticket["reason"] = "process_interrupted"
        if report.get("trade_enabled") is not False or report.get("run") != folder.name:
            raise ValueError("invalid recovery report")
        if not final.exists():
            atomic_json(final, report)
        (folder / ".ready").touch()


def run(root, seconds, *, depth_research=False):
    import fcntl
    with (root / ".continuous.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        recover(root)
        run_locked(root, seconds, depth_research=depth_research)


def run_locked(root, seconds, *, depth_research=False):
    deadline = time.monotonic() + seconds
    delay = 2
    while time.monotonic() < deadline:
        if os.statvfs(root).f_bavail * os.statvfs(root).f_frsize < 1024**3:
            raise RuntimeError("low disk space")
        run_id = "vps-stream-" + uuid.uuid4().hex
        folder = root / run_id
        folder.mkdir()
        forward = folder / "forward"
        forward.mkdir()
        report = dict(run=run_id, started=datetime.now(timezone.utc).isoformat(),
                      trade_enabled=False, eligibility_verified=False,
                      depth_verified=False, executable=0, status="error",
                      mode="indicative_only", carry_included=False,
                      partial_execution_verified=False)
        models = {}
        depth_study = None
        count = 0
        checkpoint = time.monotonic()

        def ready(metadata):
            nonlocal depth_study
            models.update({name: StreamingModel(units)
                           for name, units in metadata["units"].items()})
            if depth_research:
                from arbitrage.depth_research import ParallelDepthStudy
                depth_study = ParallelDepthStudy(metadata)
            snapshot()

        def snapshot():
            report.update(models={name: model.result() for name, model in models.items()},
                          strict_rows=count)
            if depth_study is not None:
                report["depth_research"] = depth_study.result()
            atomic_json(forward / "checkpoint.json", dict(
                version=1, report=report,
                model_state={name: model.checkpoint() for name, model in models.items()},
                saved_at=datetime.now(timezone.utc).isoformat(),
                resumable=False))
            tickets = [ticket for model in models.values()
                       for ticket in model.tickets]
            atomic_json(root / "live-status.json", dict(
                version=1, run=run_id, saved_at=datetime.now(timezone.utc).isoformat(),
                phase="finalizing" if report["status"] != "error" else "checkpoint",
                trade_enabled=False, strict_rows=count,
                closed=sum(t["state"] == "closed" for t in tickets),
                unresolved=sum(t["state"] != "closed" for t in tickets),
                active=sum(m.position is not None and not m.halted for m in models.values()),
                models={name: dict(model.stats) for name, model in models.items()},
                **({"depth_research": depth_study.result()} if depth_study is not None else {})))

        def observation(row):
            nonlocal count, checkpoint
            count += 1
            if row["pair"] in models:
                models[row["pair"]].feed(row)
                if depth_study is not None:
                    depth_study.feed(row)
            if time.monotonic() - checkpoint >= 60:
                disk = os.statvfs(root)
                if disk.f_bavail * disk.f_frsize < 1024**3:
                    raise RuntimeError("low disk space")
                snapshot()
                checkpoint = time.monotonic()

        try:
            rc = capture(forward, report, max(1, int(deadline-time.monotonic())),
                         on_ready=ready, on_observation=observation, idle_timeout=30)
            report["status"] = "degraded" if rc else "ok"
        except SystemExit:
            report["status"] = "interrupted"
            raise
        except (OSError, TimeoutError) as exc:
            report["error"] = type(exc).__name__
        except Exception as exc:
            from websockets.exceptions import ConnectionClosed
            if not isinstance(exc, ConnectionClosed):
                snapshot()
                raise
            report["error"] = type(exc).__name__
        finally:
            for model in models.values():
                if model.position and not model.halted:
                    model.position["reason"] = "session_end_or_disconnect"
            snapshot()
            atomic_json(forward / "report.json", report)
            (folder / ".ready").touch()
        print("CAPTURE END", run_id, report["status"], count, flush=True)
        if count:
            delay = 2
        remaining = deadline-time.monotonic()
        if remaining > 0:
            time.sleep(min(delay, remaining))
            delay = min(delay*2, 60)


def stop_handler(signum, frame):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop_handler)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--depth-research", action="store_true", help="separate unverified paper hypotheses; never affect primary journal")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 86400:
        parser.error("invalid session duration")
    args.root.mkdir(parents=True, exist_ok=True)
    run(args.root, args.seconds, depth_research=args.depth_research)


if __name__ == "__main__":
    main()
