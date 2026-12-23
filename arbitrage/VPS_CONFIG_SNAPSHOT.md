# VPS configuration snapshot, 2026-12-23
Archive of deployed configuration. Calendar is provisional and not independently verified. Do not deploy blindly. Credentials are excluded.

## /opt/moex/bin/arbitrage-session.sh
```bash
#!/bin/bash
set -euo pipefail

export FINAM_SECRET="$FINAM_API_SECRET"
export TZ=Europe/Moscow

SCHEDULE=$(python3 /opt/moex/bin/arbitrage-calendar.py)

if [ "$SCHEDULE" = "CLOSED" ]; then
    echo "MARKET CLOSED"
    exit 0
fi

read -r OPEN_TIME CLOSE_TIME <<< "$SCHEDULE"

NOW=$(date +%s)
START=$(date -d "today $OPEN_TIME" +%s)
END=$(date -d "today $CLOSE_TIME" +%s)

if [ "$NOW" -lt "$START" ] || [ "$NOW" -ge "$END" ]; then
    echo "OUTSIDE OBSERVATION HOURS"
    exit 0
fi

SECONDS_LEFT=$((END - NOW))

echo "SESSION REMAINING: $SECONDS_LEFT seconds"

exec /opt/moex/arbitrage/.venv/bin/python \
    -m arbitrage.continuous \
    --root /opt/moex/runtime/arbitrage-stream \
    --seconds "$SECONDS_LEFT"
```
## /opt/moex/bin/arbitrage-calendar.py
```python
from datetime import date
import sys

d = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date.today()

closed = {
    "2026-12-31",
    "2027-01-01", "2027-01-02", "2027-01-03",
    "2027-02-06",
    "2027-03-20", "2027-03-21",
    "2027-04-17", "2027-04-18",
    "2027-05-01", "2027-05-02",
    "2027-05-08", "2027-05-09",
    "2027-06-19", "2027-06-20",
    "2027-07-17", "2027-07-18",
    "2027-08-07", "2027-08-08",
    "2027-09-11", "2027-09-12",
    "2027-10-09", "2027-10-10",
    "2027-12-04", "2027-12-05",
    "2027-12-31"
}

special = {
    "2027-01-07", "2027-02-23",
    "2027-03-08", "2027-11-04"
}

day = d.isoformat()

if not date(2026, 12, 23) <= d <= date(2027, 12, 31):
    print("CLOSED")
elif day in closed:
    print("CLOSED")
elif day == "2027-02-20":
    print("06:50 23:50")
elif day in special:
    print("09:50 23:50")
elif d.weekday() >= 5:
    print("09:50 19:00")
else:
    print("06:50 23:50")
```
## /opt/moex/bin/arbitrage-stream-store.py
```python
import os
import json
import psycopg
from pathlib import Path
from arbitrage.forward_store import save

report = json.loads(Path("forward/report.json").read_text())

if report.get("trade_enabled") is not False:
    raise RuntimeError("Paper-only guard")

with psycopg.connect(
    os.environ["SUPABASE_DB_URL"],
    connect_timeout=10,
    autocommit=True,
    prepare_threshold=None
) as db:

    existing = db.execute(
        "SELECT report FROM moex_arb.windows WHERE run=%s",
        (report["run"],)
    ).fetchone()

    if existing is not None:
        if existing[0] != report:
            raise RuntimeError("Report conflict")

        expected = sum(
            len(m.get("tickets", []))
            for m in report["models"].values()
        )

        actual = db.execute(
            "SELECT count(*) FROM moex_arb.paper WHERE run=%s",
            (report["run"],)
        ).fetchone()[0]

        if actual != expected:
            raise RuntimeError("Ticket count mismatch")

        print("ALREADY DELIVERED AND VERIFIED", flush=True)
    else:
        with db.transaction():
            save(db, report)
        print("NEW REPORT DELIVERED", flush=True)
```
## /opt/moex/bin/arbitrage-stream-publish.sh
```bash
#!/bin/bash
set -euo pipefail
umask 027

BASE=/opt/moex/runtime/arbitrage-stream
PY=/opt/moex/arbitrage/.venv/bin/python

export PYTHONPATH=/opt/moex/arbitrage-stream
export PYTHONUNBUFFERED=1
export PGOPTIONS="-c statement_timeout=10000 -c lock_timeout=5000"

exec 9>"$BASE/.publish.lock"
flock -n 9 || exit 0

shopt -s nullglob
FAILED=0

for REPORT in "$BASE"/vps-stream-*/forward/report.json; do
    DIR=$(dirname "$(dirname "$REPORT")")
    [ -f "$DIR/.ready" ] || continue
    [ -f "$DIR/.published" ] && continue

    echo "PUBLISH: $(basename "$DIR")"

    if (cd "$DIR" && timeout -k 5 45 "$PY" /opt/moex/bin/arbitrage-stream-store.py); then
        touch "$DIR/.published"
        echo "DELIVERY OK"
    else
        echo "DELIVERY DEFERRED"
        FAILED=1
    fi
done

exit "$FAILED"
```
## /etc/systemd/system/moex-arbitrage-stream.service
```ini
[Unit]
Description=MOEX Arbitrage Continuous Paper Observer
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=moex
Group=moex
WorkingDirectory=/opt/moex/arbitrage-stream
EnvironmentFile=/etc/moex/impulse.env
Environment=PYTHONUNBUFFERED=1
ExecStart=/bin/bash -c 'export FINAM_SECRET="$FINAM_API_SECRET"; exec /opt/moex/arbitrage/.venv/bin/python -m arbitrage.continuous --root /opt/moex/runtime/arbitrage-stream --seconds 600'
Restart=no
NoNewPrivileges=true
UMask=0027
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
```
## /etc/systemd/system/moex-arbitrage-stream.service.d/session.conf
```ini
[Service]
ExecStart=
ExecStart=/opt/moex/bin/arbitrage-session.sh
Restart=on-failure
RestartSec=30
```
## /etc/systemd/system/moex-arbitrage-stream.timer
```ini
[Unit]
Description=MOEX Arbitrage Trading Session Scheduler

[Timer]
OnCalendar=*-*-* *:00/5:00 Europe/Moscow
OnBootSec=60s
AccuracySec=1s
Persistent=true
Unit=moex-arbitrage-stream.service

[Install]
WantedBy=timers.target
```
## /etc/systemd/system/moex-arbitrage-live.service
```ini
[Unit]
Description=MOEX Arbitrage Live Status Publisher
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=moex
Group=moex
WorkingDirectory=/opt/moex/arbitrage-stream
EnvironmentFile=/etc/moex/impulse.env
ExecStart=/opt/moex/arbitrage/.venv/bin/python -m arbitrage.live_publish --root /opt/moex/runtime/arbitrage-stream
TimeoutStartSec=45
NoNewPrivileges=true
UMask=0027
```
## /etc/systemd/system/moex-arbitrage-live.timer
```ini
[Unit]
Description=Publish MOEX Arbitrage Status Every Minute

[Timer]
OnBootSec=60s
OnUnitInactiveSec=60s
AccuracySec=5s

[Install]
WantedBy=timers.target
```
## /etc/systemd/system/moex-arbitrage-stream-publish.service
```ini
[Unit]
Description=MOEX Arbitrage Stream Final Reports Publisher
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=moex
Group=moex
EnvironmentFile=/etc/moex/impulse.env
ExecStart=/opt/moex/bin/arbitrage-stream-publish.sh
TimeoutStartSec=300
NoNewPrivileges=true
UMask=0027
```
## /etc/systemd/system/moex-arbitrage-stream-publish.timer
```ini
[Unit]
Description=Publish Arbitrage Final Reports Every Two Minutes

[Timer]
OnBootSec=120s
OnUnitInactiveSec=120s
AccuracySec=5s

[Install]
WantedBy=timers.target
```
