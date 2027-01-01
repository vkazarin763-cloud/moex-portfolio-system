"""Metadata proof only. Never use a staging run as a source."""
import os
import time
from window import api, inspect, page, skip_jobs

run=int(os.environ["GITHUB_RUN_ID"])
attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
info=api(f"runs/{run}")
if ((info["head_branch"],info["path"]) not in {
        ("research/portfolio-jan4-source-handoff-v1",".github/workflows/portfolio-source-staging.yml"),
        ("research/portfolio-jan4-dispatch-handoff-v1",".github/workflows/portfolio-handoff-offline.yml")}
        or info["event"]!="push" or info["head_sha"]!=os.environ["GITHUB_SHA"]):
    raise ValueError("wrong staging run")
for _ in range(5):
    jobs=page(api(f"runs/{run}/attempts/{attempt}/jobs?per_page=100"),"jobs")
    if skip_jobs(jobs)==(True,True):
        break
    time.sleep(3)
else:
    raise ValueError("skip not visible")
print("calendar_gate marker confirmed; linked skipped")
try:
    inspect(run)
except ValueError as e:
    if str(e)!="untrusted source":
        raise
else:
    raise ValueError("staging admitted")
for source,ocr in [(52931813121,False),(52932842549,True)]:
    if inspect(source,ocr)!=source:
        raise ValueError("old archive unavailable")
    print(source,"main success; one unexpired named artifact")

from producer import github, unpack, reference, validate, stamp, require

archives = [(18230373360,"23593b932e9cfffdca90488c6978649ecdb020441646f0b6fb61214ba295ab20"),
            (18274734841,"0f372b66fd92c8e5304e128fb9e0ed8484915a8c86c838b62d8e2fdf25b072d8")]
pins,groups=reference()
for aid,digest in archives:
    raw=github(f"actions/artifacts/{aid}/zip")
    _,packet=unpack(raw,"sha256:"+digest)
    print("historical ZIP matched",aid)
    if aid==18230373360:
        require(packet["status"]=="partial","expected partial")
    else:
        at=stamp("2026-12-30T20:46:02.008801Z")
        require(validate(packet,at,pins,groups)==at and len(packet["rows"])==217,"retry")
        print("historical ZIP limited coverage validated",len(packet["rows"]))

from producer import newest, datetime, timezone, PATH, BLOB
import json
require(json.loads(github("contents/"+PATH+"?ref=main"))["sha"]==BLOB,"producer drift")
try:
    newest(datetime.now(timezone.utc))
except ValueError as exc:
    if str(exc) not in ("expired run","latest","run time","artifact count","artifact"):
        raise
    print("metadata diagnostic blocked:",str(exc))
else:
    print("metadata only; not a validated payload")
