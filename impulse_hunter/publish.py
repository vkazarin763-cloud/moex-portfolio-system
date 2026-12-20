"""Publish only aggregate metrics and virtual transactions, never news or depth."""
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def collect(lines):
    summary = None
    trades = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("event") == "trade_end":
            trades.append(event)
        if event.get("event") == "observer_summary":
            summary = {k: event[k] for k in (
                "started_at", "ended_at", "quotes", "quote_stream", "news_stream",
                "order_books", "impulse_candidates", "volume_feature_coverage", "paper")}
    if summary is None:
        raise ValueError("incomplete")
    return dict(run_key=os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"],
                revision=os.environ["HUNTER_SHA"], summary=summary, trades=trades)


def save(record):
    import psycopg
    from psycopg.types.json import Jsonb
    with psycopg.connect(os.environ["SUPABASE_DB_URL"], sslmode="require",
                         prepare_threshold=None, connect_timeout=10) as conn:
        conn.execute("set local statement_timeout = '10s'")
        conn.execute("""insert into impulse_hunter.sessions(run_key,revision,summary,trades)
                     values (%s,%s,%s,%s) on conflict (run_key) do nothing""",
                     (record["run_key"], record["revision"], Jsonb(record["summary"]),
                      Jsonb(record["trades"])))
        row = conn.execute("""select revision,summary,trades from impulse_hunter.sessions
                              where run_key=%s""", (record["run_key"],)).fetchone()
        if row != (record["revision"], record["summary"], record["trades"]):
            raise ValueError("verification")


def message(record):
    s = record["summary"]
    data = s["paper"]["strategy"]
    fresh = sum(q.get("fresh_updates", 0) for q in s["quotes"].values())
    avg = data["mean_net_pct"]
    streams = [s["quote_stream"], s["news_stream"]] + [b["stream"] for b in s["order_books"].values()]
    degraded = any(x.get("fatal_errors") or x.get("retry_limit") for x in streams)
    lines = ["MOEX IMPULSE HUNTER · виртуально", s["started_at"][:19] + " UTC",
             f"Свежих обновлений {fresh}, сигналов цены {sum(s['impulse_candidates'].values())}",
             f"Входов {data['counts'].get('entered',0)}, закрыто {data['closed']}, без оценки {data['counts'].get('censored',0)}",
             "Среднее не измерено" if avg is None else f"Среднее после затрат {avg:+.3f}%"]
    if degraded or not fresh:
        lines.append("Покрытие ограничено, проверьте Actions")
    for x in record["trades"]:
        if "entry" in x:
            net = x["net_pct"]
            lines.append(f"{x['symbol']} {x['direction']} {x['reason']} " +
                         ("без оценки" if net is None else f"{net:+.3f}%"))
    return "\n".join(lines)[:3900]


def telegram(record):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("IMPULSE_TELEGRAM_CHAT_ID")
    if token and os.environ.get("HUNTER_SEND") != "approved":
        for attempt in range(3):
            try:
                with urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=10) as response:
                    if not json.load(response).get("ok"):
                        raise ValueError("telegram")
                print("Telegram getMe verified, delivery disabled, dedicated chat configured:", bool(chat))
                break
            except HTTPError as exc:
                print(f"::warning::Telegram getMe HTTP {exc.code}, delivery disabled")
                break
            except (URLError, TimeoutError) as exc:
                reason = type(getattr(exc, "reason", exc)).__name__
                if attempt == 2:
                    print(f"::warning::Telegram getMe unavailable ({reason}), delivery disabled")
                else:
                    time.sleep(2**attempt)
        return False
    if not token or not chat:
        print("::warning::Hunter Telegram missing " + ("dedicated chat" if token else "bot token"))
        return False
    body = json.dumps(dict(chat_id=chat, text=message(record))).encode()
    req = Request(f"https://api.telegram.org/bot{token}/sendMessage", body,
                  {"Content-Type": "application/json"})
    with urlopen(req, timeout=10) as response:
        if not json.load(response).get("ok"):
            raise ValueError("telegram")
    return True


def main(path):
    with Path(path).open() as lines:
        record = collect(lines)
    # Public repository artifacts contain aggregate counters only.
    public = {key: value for key, value in record.items() if key != "trades"}
    Path(path).with_name("hunter.json").write_text(json.dumps(public, allow_nan=False))
    failed = False
    for name, publish in [("Supabase", save), ("Telegram", telegram)]:
        try:
            if publish(record) is False:
                continue
            print(name, "verified")
        except Exception as exc:
            print("::error::", name, type(exc).__name__)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
