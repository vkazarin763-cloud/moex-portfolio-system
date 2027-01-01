"""Historical audit only. No direct source refresh."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import producer as p
from public_refresh import clocks
from window import api,MSK

run=53124088767
aid=18395258505
digest="sha256:dd859a9047dc42ddf9bac6dedf0f8ffdeb416a72915676609291b43655d5c56c"
r=api(f"runs/{run}")
a=p.artifact(r,api(f"runs/{run}/artifacts?per_page=100"))
p.require(a["id"]==aid and a["digest"]==digest,"archive")
_,packet=p.unpack(p.github(f"actions/artifacts/{aid}/zip"),digest)
seen=p.stamp(packet["observed_at"])
p.select(dict(total_count=1,workflow_runs=[r]),p.stamp(r["updated_at"]))
p.validate(packet,seen,*p.reference())
dates=[x["effective_date"] for x in packet["sources"]["macro"]["rows"]]
print("Historical only",run,aid,len(packet["rows"]),len(clocks(packet)),
      "oldest MSK",min(p.oldest(r,packet),*clocks(packet)).astimezone(MSK).isoformat(),
      "observed MSK",seen.astimezone(MSK).isoformat(),"macro dates",min(dates),max(dates))
