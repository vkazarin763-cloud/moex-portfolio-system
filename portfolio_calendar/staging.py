"""Metadata proof only. Never use a staging run as a source."""
import os
import time
from window import api, inspect, page, skip_jobs

run=int(os.environ["GITHUB_RUN_ID"])
attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
info=api(f"runs/{run}")
if (info["head_branch"]!="research/portfolio-jan4-source-handoff-v1" or info["path"]!=".github/workflows/portfolio-source-staging.yml"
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
