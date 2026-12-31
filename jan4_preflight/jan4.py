"""Offline diagnostics only. UTC integer seconds; no provider or book imports."""
import fcntl
import json
import os
import stat
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")
REPO = "vkazarin763-cloud/moex-portfolio-system"
PATH = ".github/workflows/portfolio-research-scheduled.yml"
ENGINE = "2517c64d4ad7d39108fbd0fb1d4f8367d4750c6e"
PRODUCER = "5b0d2eb970f4778ab4bac7a4254bd91bbb13c707"


class Blocked(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def integer(n):
    return type(n) is int and n > 0


def recent(t, known, now, limit):
    return integer(t) and integer(known) and t <= known <= now and now-t <= limit


def session(now, calendar):
    day = datetime.fromtimestamp(now, MSK).date().isoformat()
    if "2026-12-31" <= day <= "2027-01-03":
        return "CLOSED"
    if not isinstance(calendar,dict) or calendar.get("day") != day or calendar.get("board") != "TQBR":
        return "UNKNOWN"
    start, end = calendar.get("start"), calendar.get("end")
    if not (integer(start) and integer(end) and start < end <= now+86400 and
            all(datetime.fromtimestamp(t, MSK).date().isoformat() == day for t in (start,end)) and
            recent(calendar.get("source_at"), calendar.get("known_at"), now, 86400)):
        return "UNKNOWN"
    if calendar.get("segment") != "continuous":
        return "UNKNOWN"
    return "OPEN" if start <= now < end else "OUTSIDE_SEGMENT"


def latest(data, now):
    # Complete snapshot of one workflow on main, never filtered by success.
    runs = data["runs"]
    require(data["complete"] is True and isinstance(runs, list) and runs, "run_gap")
    seen = set()
    for r in runs:
        require(r["repository"] == r["head_repository"] == REPO and
                r["path"] == PATH and r["head_branch"] == "main" and
                r["event"] in ("schedule","workflow_dispatch","push") and
                integer(r["id"]) and integer(r["run_number"]) and integer(r["run_attempt"]) and
                integer(r["created_at"]) and r["created_at"] <= now, "run_identity")
        require(r["run_number"] not in seen, "ambiguous_run")
        seen.add(r["run_number"])
    require(len({r["id"] for r in runs}) == len(runs), "ambiguous_run")
    r = max(runs, key=lambda row: row["run_number"])
    require(r["created_at"] == max(x["created_at"] for x in runs), "run_order")
    require(r["status"] == "completed" and r["conclusion"] == "success", "latest_not_success")
    require(r["run_attempt"] == 1 and r["producer_pin"] == PRODUCER, "attempt_or_pin")
    items = [a for a in r["artifacts"] if a["name"] == "current-market-cycle"]
    require(len(items) == 1, "artifact_count")
    a = items[0]
    require(a["run_id"] == r["id"] and integer(a["id"]) and a["expired"] is False and
            a["digest"] == "sha256:" + data["download_sha256"] and
            len(data["download_sha256"]) == 64 and
            all(c in "0123456789abcdef" for c in data["download_sha256"]), "artifact_identity")
    require(data["engine_pin"] == ENGINE and data["payload_complete"] is True and
            r["created_at"] <= data["source_at"] <= a["created_at"] <= r["updated_at"] and
            all(integer(x) for x in (a["created_at"],r["updated_at"])) and
            recent(data["source_at"],r["updated_at"],now,21600), "stale_or_partial")
    return r["id"]


def inspect(data, now, calendar=None, account_pin=None):
    # calendar and account_pin must come from outside the candidate packet.
    result = dict(status="BLOCKED", calls=0, analysis=False, draft=False,
                  paper=False, summary_sent=False, market=session(now, calendar),
                  report="UNKNOWN")
    report = data.get("report")
    if isinstance(report, dict) and report.get("complete") is True and recent(
            report.get("published"),report.get("known"),now,366*86400):
        result["report"] = "AVAILABLE_FOR_REVIEW"
    if result["market"] != "OPEN":
        return dict(result, reason=result["market"])
    try:
        latest(data["producer"], now)
        q = data["quote"]
        require(q["board"] == "TQBR" and q["type"] == "EQUITIES" and
                q["currency"] == "RUB" and q["identity_match"] is True and
                isinstance(data["ticker"],str) and data["ticker"].isascii() and data["ticker"].isalnum() and
                q["symbol"] == data["ticker"]+"@MISX" and
                q["tradable"] is True and q["nonqual"] is True, "identity_or_access")
        require(all(integer(q[k]) for k in ("bid","ask","lot","tick","bid_units","ask_units"))
                and q["bid"] < q["ask"] and min(q["bid_units"],q["ask_units"]) >= q["lot"]
                and all(q[k] % q["tick"] == 0 for k in ("bid","ask"))
                and all(recent(q[k],q["known"],now,30) and q[k] >= calendar["start"]
                        for k in ("bid_at","ask_at"))
                and abs(q["bid_at"]-q["ask_at"]) <= 2, "quote")
        n = data["news"]
        require(n["symbol"] == q["symbol"] and n["complete"] is True and
                n["status"] == "clear" and recent(n["end"],n["known"],now,300)
                and integer(n["start"]) and n["start"] <= now-3*86400, "news")
        a = data["account"]
        require(isinstance(account_pin,str) and account_pin.strip() and
                account_pin == a["id"] and recent(a["asof"],a["known"],now,60), "account")
        require(isinstance(a.get("positions"),list) and a.get("complete") is True,
                "positions_unknown")
        return dict(result,reason="independent_evidence_and_budget_required")
    except Blocked as exc:
        return dict(result,reason=str(exc))
    except (KeyError,TypeError,AttributeError):
        return dict(result,reason="missing_input")


def claim(root, now, kind, day):
    # Rehearsal only. Adapted from planning/check.py at f241af0.
    local = datetime.fromtimestamp(now, MSK)
    if day != local.date().isoformat() or kind not in ("analysis","summary"):
        return "invalid"
    if kind == "summary" and local.strftime("%H:%M") != "21:30":
        return "outside_slot"
    if not os.path.isabs(root) or os.path.realpath(root) != str(root):
        return "unsafe"
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
            return "unsafe"
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "overlap"
        try:
            os.close(os.open("jan4-rehearsal-"+day+"-"+kind,
                             os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600,dir_fd=fd))
        except FileExistsError:
            return "duplicate"
        os.fsync(fd)
        return "claimed_offline"
    finally:
        os.close(fd)


def rehearsal(data, now, calendar, account_pin, root, kind):
    result = inspect(data, now, calendar, account_pin)
    if result["reason"] == "independent_evidence_and_budget_required":
        result["marker"] = claim(root, now, kind, calendar["day"])
    return result


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate")
    return obj


def read(stream):
    raw = stream.read(262145)
    require(len(raw) <= 262144, "size")
    return json.loads(raw, object_pairs_hook=unique)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--inspect"]:
            with os.fdopen(3,"rb") as source:
                calendar = read(source)
            result = inspect(read(sys.stdin.buffer),int(time.time()),calendar)
        else:
            result = inspect({},int(time.time()))
    except Exception:
        result = dict(status="BLOCKED",reason="invalid_input",calls=0,draft=False)
    print(json.dumps(result))
    sys.exit(2)
