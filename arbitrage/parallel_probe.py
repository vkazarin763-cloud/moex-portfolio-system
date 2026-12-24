"""Research only: isolated continuous workers, no publishing or orders."""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

GROUPS = (
    "SBER,GAZP,VTBR",
    "LKOH,T,ROSN,PLZL,YDEX",
    "SMLT,OZON,GMKN,VKCO,ALRS",
    "AFLT,TATN,MOEX,PHOR,X5",
)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--groups", type=int, choices=(2,4), default=2)
    args = parser.parse_args()
    if not 120 <= args.seconds <= 1200:
        parser.error("invalid research duration")
    args.root.mkdir(parents=True, exist_ok=False)
    workers = []
    deadline = time.monotonic() + args.seconds + 20
    try:
        for i, bases in enumerate(GROUPS[:args.groups], 1):
            root = args.root / ("group-" + str(i))
            env = dict(os.environ, ARBITRAGE_BASES=bases)
            proc = subprocess.Popen([sys.executable, "-m", "arbitrage.continuous",
                "--root", str(root), "--seconds", str(args.seconds)], env=env)
            workers.append(proc)
            time.sleep(2)
        while any(p.poll() is None for p in workers) and time.monotonic() < deadline:
            time.sleep(1)
    finally:
        for p in workers:
            if p.poll() is None:
                p.terminate()
        for p in workers:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
    codes = [p.returncode for p in workers]
    print("WORKER_EXIT_CODES", codes, flush=True)
    print("Research only: inspect individual reports; exit codes do not prove stream health.")
    return int(any(c != 0 for c in codes))

if __name__ == "__main__":
    raise SystemExit(main())
