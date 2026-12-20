"""Fixed forward paper cohort, reconstructed from completed bars, no persisted secrets."""

from datetime import datetime, timezone
from .study import load, report, MSK, H, LOTS
from .reversal import sample, extra
from .opening import opening

START = datetime(2026, 12, 21, tzinfo=MSK)
END = datetime(2027, 1, 6, tzinfo=MSK)


def observe(data, now):
    if not START <= now < END:
        print("Outside frozen observation window", START.date(), END.date())
        return
    if not all(data.get(s) and min(data[s]) < START for s in (*LOTS, "GAZPF")):
        raise ValueError("Missing warmup")
    rows = {**sample(data, set()), **opening(data, set())}
    for mode, cost in [
        ("fade", 12),
        ("short_GAZPF", 5),
        ("gap_up", 10),
        ("gap_short", 12),
        ("gap_down", 10),
        ("reclaim", 10),
        ("reject", 12),
    ]:
        cohort = [r for r in rows[mode] if r[0] >= START]
        print(mode, report(cohort, cost), report(cohort, cost * 2))
        for t, s, x, y in cohort:
            print(
                "simulated",
                mode,
                t.isoformat(),
                s,
                round(y - x - (x + y) * cost / 10000, 2),
            )
    t = now.astimezone(MSK).replace(minute=0, second=0, microsecond=0) - H
    if (
        t.weekday() < 5
        and 11 <= t.hour <= 14
        and all(t in data[s] for s in (*LOTS, "GAZPF"))
    ):
        print(
            "raw_watch_only",
            {
                m: s
                for m, s in extra(data, set(), t).items()
                if m in ("fade", "short_GAZPF")
            },
        )


if __name__ == "__main__":
    now = datetime.now(timezone.utc).replace(microsecond=0)
    observe(load(now, include_news=False)[0] if START <= now < END else {}, now)
