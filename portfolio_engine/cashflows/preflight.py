"""Stdlib only. No packages, PDF processing or downloads when the queue is empty."""
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys
from .tasks import pending_keys


def pending(data,now):
    for r in data["index"]:
        d=r.get("last_failed_check",r["source"])
        if now-datetime.fromisoformat(d["checked_at"])>=timedelta(days=14):
            return True
    return any(pending_keys(data["index"],data["progress"]))


if __name__=="__main__":
    print("work="+str(pending(json.loads(Path(sys.argv[1]).read_text()),datetime.now(timezone.utc))).lower())
