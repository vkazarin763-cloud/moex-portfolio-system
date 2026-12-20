"""One snapshot. Only completed H1 bars, immutable decisions and fills."""

from datetime import datetime, date, time, timezone
from pathlib import Path
import json, os, sys
from .study import load, LOTS, H, MSK
from .opening import opening_signals
from .reversal import extra

SYMBOLS = (*LOTS, "GAZPF")
# direction, commission, slippage, short surcharge in bp per side
RULES = {
    "gap_up": (1, 5, 5, 0),
    "gap_down": (1, 5, 5, 0),
    "reclaim": (1, 5, 5, 0),
    "reject": (-1, 5, 5, 2),
    "gap_short": (-1, 5, 5, 2),
    "fade": (-1, 5, 5, 2),
    "short_GAZPF": (-1, 2, 3, 0),
}
START = date(2026, 12, 21)
END = date(2027, 1, 5)


def session(day):
    return (
        START <= day <= END
        and day.weekday() < 5
        and day.isoformat() not in ("2026-12-31", "2027-01-01")
    )


def signals(data, t):
    # Explicitly truncate inputs before evaluating a delayed snapshot.
    past = {s: {k: v for k, v in a.items() if k <= t} for s, a in data.items()}
    out = {}
    if t.hour in (10, 11):
        choices = opening_signals(past, set(), t.replace(hour=10))
        if t.hour == 10:
            out = {m: s for m, s in choices.items() if m.startswith("gap")}
            if "gap_up" in out:
                out["gap_short"] = out["gap_up"]
        else:
            out = {m: s for m, s in choices.items() if m in ("reject", "reclaim")}
    if t.hour >= 11:
        out.update(
            {
                m: s
                for m, s in extra(past, set(), t).items()
                if m in ("fade", "short_GAZPF")
            }
        )
    return out


def advance(state, data, cut, received, replay=False):
    first = cut.replace(hour=10, minute=0, second=0, microsecond=0)
    checked = state.setdefault("checked", {})
    ledger = state.setdefault("signals", {})
    for i in range(5):
        t = first + i * H
        if t + H > cut:
            break
        stamp = t.isoformat()
        if stamp in checked:
            continue
        if any(t not in data.get(s, {}) for s in SYMBOLS):
            break
        now = datetime.now(MSK)
        seen = cut if replay else now
        checked[stamp] = now.isoformat()
        for m, s in signals(data, t).items():
            until = t + (4 if m in ("fade", "short_GAZPF") else 6) * H
            size = (
                100
                if s == "GAZPF"
                else int(12500 / (LOTS[s] * data[s][t][0])) * LOTS[s]
            )
            busy = any(
                r["mode"] == m
                and r["status"] in ("pending", "open", "closed")
                and datetime.fromisoformat(r["exit_at"]) > t + H
                for r in ledger.values()
            )
            status = (
                "overlap"
                if busy
                else "late" if seen >= t + 2 * H else "pending" if size else "size"
            )
            ledger[m + "-" + stamp] = dict(
                mode=m,
                symbol=s,
                side=RULES[m][0],
                units=size,
                signal_at=(t + H).isoformat(),
                observed_at=checked[stamp],
                source_received=received[s],
                entry_at=(t + 2 * H).isoformat(),
                exit_at=until.isoformat(),
                status=status,
            )
    for r in ledger.values():
        s = r["symbol"]
        for leg, expected in [("entry", "pending"), ("exit", "open")]:
            at = datetime.fromisoformat(r[leg + "_at"])
            if r["status"] != expected or at > cut or at - H not in data.get(s, {}):
                continue
            price = data[s][at - H][0]
            value = price * r["units"]
            if leg == "entry" and value > (40000 if s == "GAZPF" else 15000):
                r["status"] = "cap"
                break
            side, cost, slip, borrow = RULES[r["mode"]]
            r[leg] = dict(
                price=price,
                received=received[s],
                commission=value * cost / 10000,
                slippage=value * slip / 10000,
                surcharge=value * borrow / 10000,
            )
            if leg == "entry":
                r["status"] = "open"
            else:
                r["status"] = "closed"
                r["gross"] = side * r["units"] * (price - r["entry"]["price"])
                fees = sum(
                    r[k][field]
                    for k in ("entry", "exit")
                    for field in ("commission", "slippage", "surcharge")
                )
                r["net"] = round(r["gross"] - fees, 4)
                r["stress"] = round(r["gross"] - 2 * fees, 4)


def report(state):
    lines = [
        f'# MOEX · {state["day"]} · {state["kind"]} · {state["status"]}',
        f'Срез МСК {state["cut"]} · проверено часов сигналов {len(state.get("checked",{}))}/5',
        "",
        "|Стратегия|Сигналы|Поздно|Ожидают/открыты|Закрыты|Комиссии ₽|Скольжение ₽|Надбавка ₽|Итог ₽|×2 ₽|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m in RULES:
        rows = [r for r in state.get("signals", {}).values() if r["mode"] == m]
        done = [r for r in rows if r["status"] == "closed"]
        sums = [
            sum(r[k][f] for r in done for k in ("entry", "exit"))
            for f in ("commission", "slippage", "surcharge")
        ]
        sums.extend(sum(r[key] for r in done) for key in ("net", "stress"))
        lines.append(
            f'|{m}|{len(rows)}|{sum(r["status"]=="late" for r in rows)}|{sum(r["status"] in ("pending","open") for r in rows)}|{len(done)}|'
            + "|".join(f"{n:.2f}" for n in sums)
            + "|"
        )
    return (
        "\n".join(lines)
        + "\n\nТолько моделирование. Суммы по закрытым сделкам. При пропуске данных результаты неполны.\n"
    )


def main():
    now = datetime.now(MSK)
    replay = os.getenv("PULSE_TEST", "") in ("11", "12", "13", "14", "15", "18")
    cut = (
        datetime(2026, 12, 18, int(os.environ["PULSE_TEST"]), 15, tzinfo=MSK)
        if replay
        else now
    )
    day = cut.date()
    if not replay and not START <= day <= END:
        return
    kind = "TEST" if replay else "PAPER"
    path = Path("previous/state.json")
    state = (
        json.loads(path.read_text())
        if path.exists()
        else dict(
            day=str(day), kind=kind, rules=json.loads(json.dumps(RULES)), history=[]
        )
    )
    if (
        state["day"] != str(day)
        or state["kind"] != kind
        or state["rules"] != json.loads(json.dumps(RULES))
    ):
        raise ValueError("state mismatch")
    state.update(cut=cut.isoformat(), status="OFF")
    received = {}
    try:
        if replay or session(day):
            state["status"] = "ERROR"
            data, _ = load(
                cut.astimezone(timezone.utc), False, received=received, symbols=SYMBOLS
            )
            if any(len(data.get(s, {})) < 40 for s in SYMBOLS):
                raise ValueError("warmup")
            advance(state, data, cut, received, replay)
            missing = [
                s
                for s in SYMBOLS
                if any(
                    cut.replace(hour=h, minute=0, second=0, microsecond=0)
                    not in data[s]
                    for h in range(10, min(18, cut.hour))
                )
            ]
            state["missing"] = missing
            state["status"] = (
                "INCOMPLETE" if missing else "FINAL" if cut.hour >= 18 else "INTRADAY"
            )
    finally:
        state["history"].append(
            dict(
                run=os.getenv("GITHUB_RUN_ID"),
                cut=cut.isoformat(),
                received=received,
                status=state["status"],
            )
        )
        out = Path("snapshot")
        out.mkdir(exist_ok=True)
        (out / "state.json").write_text(json.dumps(state, indent=2))
        (out / "daily.md").write_text(report(state))
    if state["status"] == "INCOMPLETE":
        sys.exit("Missing hourly bars")


if __name__ == "__main__":
    main()
