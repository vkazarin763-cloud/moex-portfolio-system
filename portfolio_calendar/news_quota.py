"""Two fixed HTTPS operations. No automatic retry or redirects."""
from datetime import datetime, timezone
from http.client import HTTPSConnection
import json
import os
import re
import ssl

NAMES=("NewsService.getNewsHistory","NewsService.GetNewsHistory")


def unique(pairs):
    result=dict(pairs)
    if len(result)!=len(pairs):
        raise ValueError
    return result


def quota(data,now,names=NAMES):
    rows=data["quotas"]
    if type(rows)!=list or not all(isinstance(x,dict) and isinstance(x.get("name"),str) for x in rows):
        raise ValueError
    row,=[x for x in rows if x["name"] in names]
    values=[]
    for key in ("limit","remaining"):
        x=row[key]
        if type(x) not in (int,str) or not re.fullmatch("[0-9]{1,12}",str(x)):
            raise ValueError
        values.append(int(x))
    limit,left=values
    if not limit or left>limit:
        raise ValueError
    reset=None
    if "reset_time" in row:
        reset=datetime.fromisoformat(row["reset_time"].replace("Z","+00:00"))
        if reset<=now:
            raise ValueError
    return limit,left,reset


def probe():
    out={"sessions":0,"usage":0}
    try:
        secret=os.environ.pop("FINAM_API_SECRET")
        if not secret:
            return out
        ctx=ssl.create_default_context()
        for stage in ("sessions","usage"):
            conn=HTTPSConnection("api.finam.ru",timeout=10,context=ctx)
            try:
                if stage=="sessions":
                    conn.request("POST","/v1/sessions",json.dumps({"secret":secret}),
                                 {"Content-Type":"application/json"})
                else:
                    conn.request("GET","/v1/usage",headers={"Authorization":"Bearer "+token})
                with conn.getresponse() as response:
                    out[stage]=response.status
                    if response.status!=200:
                        return out
                    raw=response.read(262145)
                    if len(raw)>262144:
                        return out
                    data=json.loads(raw,object_pairs_hook=unique)
                    if stage=="sessions":
                        token=data["token"]
                        if not re.fullmatch("[a-zA-Z0-9._~-]{1,8192}",token):
                            return out
                    else:
                        limit,left,reset=quota(data,datetime.now(timezone.utc))
                        out.update(news_limit=limit,news_remaining=left,reset_present=reset is not None)
            finally:
                conn.close()
    except Exception:
        pass
    return out


if __name__=="__main__":
    result=probe()
    print("QUOTA_RESULT",json.dumps(result))
    raise SystemExit(0 if "news_limit" in result else 2)
