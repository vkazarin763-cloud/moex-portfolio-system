"""Reviewed TQBR windows. GitHub metadata reads only, no artifact bodies."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
import json
import os
import subprocess
import sys

REPO = 'vkazarin763-cloud/moex-portfolio-system'
MSK = ZoneInfo('Europe/Moscow')
MARK = 'calendar-no-ledger-v1'


REGULAR = {"2027-01-04","2027-01-05","2027-01-06","2027-01-08"}
EXTRA = {"2027-01-07","2027-01-09","2027-01-10"}
AGE = timedelta(hours=6)


def classify(clock):
    if clock.tzinfo is None:
        return 'UNKNOWN'
    local = clock.astimezone(MSK)
    day = local.date().isoformat()
    if '2026-12-31' <= day <= '2027-01-03':
        return 'CLOSED'
    if day not in REGULAR | EXTRA:
        return 'UNKNOWN'
    # Conservative start window; avoid auctions and allow 35 minutes plus slack.
    return 'OPEN' if time(10, 5) <= local.time() < time(18, 10) else 'OUTSIDE_WINDOW'


def api(path):
    return json.loads(subprocess.check_output(
        ['gh', 'api', 'repos/'+REPO+'/actions/'+path], timeout=15))


def page(obj, key):
    if obj['total_count'] != len(obj[key]):
        raise ValueError('incomplete metadata')
    return obj[key]


