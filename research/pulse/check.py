"""Non-overlapping earlier window, fixed rules, no second news download."""

from datetime import datetime, timezone
from .study import load, report
from .reversal import sample

if __name__ == "__main__":
    cutoff = datetime(2026, 11, 22, 17, tzinfo=timezone.utc)
    data, _ = load(cutoff, include_news=False)
    if any(
        len(data.get(s, {})) < 100 for s in ("SBER", "GAZP", "SBERF", "GAZPF", "IMOEXF")
    ):
        raise ValueError("Insufficient independent history")
    for m, rows in sample(data, set()).items():
        if m.startswith("headline"):
            continue
        cost = 5 if m.endswith("F") else 12
        print("RESULT", m, report(rows, cost), report(rows, 2 * cost))
