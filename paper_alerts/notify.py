"""Post-processed virtual fills only. No broker, strategy or artifact code imports."""
import base64
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal as D
from hashlib import sha256
from http.client import HTTPSConnection
from io import BytesIO
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import time
from urllib.parse import urlencode
from zipfile import ZipFile

REPO = "vkazarin763-cloud/moex-portfolio-system"
STATE = "state/portfolio-paper-telegram-v1"
CURSOR = "contents/paper_alerts/cursor.json"
BASE = "90678bace86c0d782b877a267307e1af769824ec00b04fcab8018ffebcfb887f"
ZIP_HASH = "802df73221b30bb20bc64912a23fb45db8125ab1270298ac808e521b89a1b433"
FILES = ("experimental-paper.json","experimental-trade-journal.json")


def require(ok):
    if not ok:
        raise ValueError("blocked")


def unique(pairs):
    require(len(dict(pairs))==len(pairs))
    return dict(pairs)


def decode(data):
    return json.loads(data,object_pairs_hook=unique,parse_constant=lambda _:require(False))


def digest(rows):
    return sha256(json.dumps(rows,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def stamp(value):
    dt = datetime.fromisoformat(value)
    require(dt.tzinfo is not None)
    return dt


def number(x):
    require(isinstance(x,str) and len(x)<=50)
    v = D(x)
    require(v.is_finite() and abs(v)<10**14 and v.as_tuple().exponent>=-40)
    return v


def unpack(blob,expected):
    require(len(blob)<=8_000_000 and sha256(blob).hexdigest()==expected)
    with ZipFile(BytesIO(blob)) as z:
        require(len(z.infolist())<=128 and len(set(z.namelist()))==len(z.namelist()))
        for m in z.infolist():
            require(not m.filename.startswith("/") and ".." not in m.filename.split("/") and
                    "\\" not in m.filename and not m.flag_bits & 1)
        for name in FILES:
            require(0<z.getinfo(name).file_size<=4_000_000)
        return tuple(decode(z.read(name)) for name in FILES)


def verify(paper,journal):
    for doc in (paper,journal):
        require(doc["research_only"] is True and doc["trading_enabled"] is False)
    require(paper["status"]=="indicative_paper_pilot" and paper["persistent"] is True)
    observed = stamp(paper["observed_at"])
    fills = paper["book"]["fills"]
    require(isinstance(fills,list) and len(fills)<=5000)
    seen,opened,events = set(),{},[]
    previous = None
    closed = journal["closed_trades"]
    by_exit = {x["exit_id"]:x for x in closed}
    require(len(by_exit)==len(closed))
    total = D(0)
    for i,f in enumerate(fills):
        t,q = f["ticker"],f["qty"]
        require(re.fullmatch("[A-Z0-9]{1,12}",t) and type(q) is int and 0<abs(q)<=10**12)
        require(f["indicative"] is True and f["execution_allowed"] is False)
        at = stamp(f["at"])
        require(stamp(f["quote"])<=at<=observed and (previous is None or previous<=at))
        previous = at
        key = "|".join(("experimental-paper",f["quote"],t,"BUY" if q>0 else "SELL",str(abs(q))))
        require(f["id"]==sha256(key.encode()).hexdigest() and f["id"] not in seen)
        seen.add(f["id"])
        price,fee = number(f["price"]),number(f["fee"])
        require(price>0 and fee>=0 and isinstance(f["reason"],str) and f["reason"].strip())
        action = f.get("action","open" if i<41 else None)
        if action=="open":
            require(t not in opened)
            opened[t] = f
            entry = f
            trade = None
        else:
            require(action=="close")
            entry = opened.pop(t)
            trade = by_exit.pop(f["id"])
            require(entry["qty"]==-q and trade["entry_id"]==entry["id"] and trade["ticker"]==t
                    and trade["qty"]==abs(q) and trade["entry_price"]==entry["price"]
                    and trade["exit_price"]==f["price"] and trade["opened_at"]==entry["at"]
                    and trade["closed_at"]==f["at"] and trade["entry_reason"]==entry["reason"]
                    and trade["exit_reason"]==f["reason"])
            gross = (price-number(entry["price"]))*entry["qty"]
            fees = number(entry["fee"])+fee
            borrow = number(f["borrow_cost"])
            net = gross-fees-borrow
            require(borrow>=0 and number(trade["gross_pnl"])==gross and number(trade["fees"])==fees
                    and number(trade["borrow_cost"])==borrow and number(trade["net_pnl"])==net
                    and number(trade["return_pct"])==net/(number(entry["price"])*abs(q))*100)
            total += net
        direction = "LONG" if entry["qty"]>0 else "SHORT"
        require(f.get("direction",direction if i<41 else None)==direction)
        require(not trade or trade["direction"]==direction)
        events.append((f,direction,trade))
    positions = paper["book"]["positions"]
    active = journal["open_positions"]
    require(not by_exit and number(journal["closed_net_pnl"])==total and set(positions)==set(opened))
    require(len(active)==len(opened) and {a["ticker"] for a in active}==set(opened))
    for a in active:
        t = a["ticker"]
        e = opened[t]
        require(a["qty"]==abs(e["qty"]) and positions[t]["qty"]==e["qty"]
                and a["direction"]==("LONG" if e["qty"]>0 else "SHORT")
                and a["entry_price"]==e["price"] and a["opened_at"]==e["at"]
                and a["entry_reason"]==e["reason"])
    return events


def render(event):
    f,side,trade = event
    reason = " ".join(f["reason"].split())
    reason = reason[:219]+"…" if len(reason)>220 else reason
    action = "Закрытие" if trade else "Открытие"
    text = f"Виртуальная сделка · {action} {side} · {f['ticker']} · {abs(f['qty'])} шт."
    if trade:
        text += (f"\nВход {trade['entry_price']} ₽ → выход {trade['exit_price']} ₽"
                 f"\nЧистый P&L {trade['net_pnl']} ₽ · комиссии {trade['fees']} ₽"
                 f" · модельный заём {trade['borrow_cost']} ₽")
    else:
        text += f"\nВход {f['price']} ₽ · комиссия {f['fee']} ₽"
    return text+"\nПричина — "+reason


def delta(paper,journal,cursor,run,attempt,cutoff,now):
    fills = paper["book"]["fills"]
    require(len(fills)>=41 and digest(fills[:41])==BASE)
    events = verify(paper,journal)
    n = cursor["count"]
    require(type(n) is int and n>=41)
    if run<cursor["run"] or (run==cursor["run"] and attempt<cursor["attempt"]):
        return [],None
    require(n<=len(fills) and digest(fills[:n])==cursor["prefix"])
    if (run,attempt)==(cursor["run"],cursor["attempt"]):
        require(n==len(fills))
        return [],None
    require(0<=(now-stamp(paper["observed_at"])).total_seconds()<=7200)
    if n==len(fills):
        return [],None
    messages = []
    eligible = 0
    for event in events[n:]:
        at = stamp(event[0]["at"])
        if at<=cutoff or (now-at).total_seconds()>86400:
            continue
        text = render(event)
        require(len(text.encode("utf-16-le"))<=7600)
        eligible += 1
        if messages and len((messages[-1]+"\n\n"+text).encode("utf-16-le"))<=7600:
            messages[-1] += "\n\n"+text
        else:
            messages.append(text)
    require(len(messages)<=24)
    return messages,dict(count=len(fills),prefix=digest(fills),run=run,attempt=attempt,
                         skipped=len(fills)-n-eligible,eligible=eligible,
                         status="ambiguous" if messages else "silent",messages=len(messages))


def dry(path):
    paper,journal = unpack(Path(path).read_bytes(),ZIP_HASH)
    events = verify(paper,journal)
    require(len(events)==41 and digest(paper["book"]["fills"])==BASE)
    baseline = decode(Path(__file__).with_name("cursor.json").read_bytes())
    observed = stamp(paper["observed_at"])
    messages,change = delta(paper,journal,baseline,89,1,observed,observed)
    require(not messages and change is None)
    return dict(status="baseline",open=len(events),closed=len(journal["closed_trades"]),send=len(messages))


def api(path,body=None,archive=False):
    cmd = ["gh","api","repos/"+REPO+"/"+path]
    if body is not None:
        cmd += ["--method","PUT","--input","-"]
    r = subprocess.run(cmd,input=json.dumps(body).encode() if body is not None else None,
                       capture_output=True,timeout=30,check=True)
    return r.stdout if archive else decode(r.stdout)


def trusted(event,now):
    require(event["action"]=="completed" and event["repository"]["full_name"]==REPO)
    run = event["workflow_run"]
    rid = run["id"]
    require(type(rid) is int and rid>0)
    live = api(f"actions/runs/{rid}")
    for r in (run,live):
        require(r["name"]=="Portfolio readiness" and r["workflow_id"]==461639256
                and r["path"]==".github/workflows/portfolio-readiness.yml"
                and r["head_branch"]=="main" and r["head_repository"]["full_name"]==REPO
                and r["repository"]["full_name"]==REPO and r["status"]=="completed"
                and r["event"] in ("schedule","workflow_dispatch","push") and r["conclusion"]=="success")
    require(all(run[k]==live[k] for k in ("id","run_attempt","run_number","head_sha","event")))
    start,end = stamp(live["run_started_at"]),stamp(live["updated_at"])
    require(start<=end<=now and (now-end).total_seconds()<=7200)
    listing = api(f"actions/runs/{rid}/artifacts?per_page=100")
    require(listing["total_count"]==len(listing["artifacts"]))
    matches = [x for x in listing["artifacts"] if x["name"]=="linked-readiness"]
    require(len(matches)==1)
    a = matches[0]
    ref = a["workflow_run"]
    require(ref["id"]==rid and ref["head_sha"]==run["head_sha"] and ref["head_branch"]=="main"
            and ref["repository_id"]==ref["head_repository_id"]==1477661963
            and a["expired"] is False and 0<a["size_in_bytes"]<=8_000_000
            and type(a["id"]) is int and start<=stamp(a["created_at"])<=end
            and re.fullmatch("sha256:[a-f0-9]{64}",a["digest"]))
    blob = api(f"actions/artifacts/{a['id']}/zip",archive=True)
    require(len(blob)==a["size_in_bytes"])
    paper,journal = unpack(blob,a["digest"][7:])
    require(start<=stamp(paper["observed_at"])<=end)
    return paper,journal,live


def commit(cursor,sha):
    # Contents API compare-and-swap. A conflict or a lost response never authorizes a send.
    result = api(CURSOR,dict(branch=STATE,sha=sha,message="Virtual alert "+cursor["status"],
                 content=base64.b64encode(json.dumps(cursor,sort_keys=True).encode()).decode()))
    new = result["content"]["sha"]
    require(re.fullmatch("[0-9a-f]{40}",new) and new!=sha)
    return new


def claim(folder):
    now = datetime.now(timezone.utc)
    paper,journal,r = trusted(decode(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes()),now)
    state = api(CURSOR+"?ref="+STATE)
    cursor = decode(base64.b64decode(state["content"]))
    listener = api("actions/workflows/portfolio-paper-telegram.yml")
    require(listener["path"]==".github/workflows/portfolio-paper-telegram.yml" and listener["state"]=="active")
    cutoff = stamp(listener["created_at"])
    messages,new = delta(paper,journal,cursor,r["run_number"],r["run_attempt"],cutoff,now)
    if new:
        sha = commit(new,state["sha"])
        if messages:
            (folder/"claim").write_text(json.dumps(dict(sha=sha,state=new)))
            (folder/"outbox").write_text(json.dumps(messages))
            with open(os.environ["GITHUB_OUTPUT"],"a") as out:
                print("claimed=yes",file=out)
    return dict(status="claimed" if messages else "silent",messages=len(messages),skipped=new["skipped"] if new else 0)


def send(text,token,chat):
    try:
        require(re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",token) and re.fullmatch(r"-?[0-9]+",chat))
        require(0<len(text.encode("utf-16-le"))<=7600)
        body = urlencode(dict(chat_id=chat,text=text,disable_web_page_preview="true")).encode()
        conn = HTTPSConnection("api.telegram.org",timeout=6,context=ssl.create_default_context())
        try:
            conn.request("POST","/bot"+token+"/sendMessage",body=body,
                         headers={"Content-Type":"application/x-www-form-urlencoded"})
            with conn.getresponse() as response:
                payload = decode(response.read(65536))
                if (response.status==200 and payload.get("ok") is True
                        and type(payload["result"]["message_id"]) is int
                        and str(payload["result"]["chat"]["id"])==chat):
                    return "delivered"
                if 400<=response.status<500 and payload.get("ok") is False:
                    return "failed"
        finally:
            conn.close()
    except Exception:
        pass
    return "ambiguous"


def deliver(folder):
    os.environ.pop("SSLKEYLOGFILE",None)
    token = os.environ.pop("TELEGRAM_BOT_TOKEN")
    chat = os.environ.pop("TELEGRAM_CHAT_ID")
    require(re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",token) and re.fullmatch(r"-?[0-9]+",chat))
    # Single local consumer, even if this step is invoked twice on one worker.
    path = folder/"outbox"
    messages = decode(path.read_bytes())
    require(1<=len(messages)<=24)
    path.unlink()
    results = []
    for message in messages:
        if results:
            time.sleep(1.1)
        results.append(send(message,token,chat))
        if results[-1]!="delivered":
            break
    results.extend(["unsent"]*(len(messages)-len(results)))
    (folder/"receipt").write_text(json.dumps(results))
    return dict(status="attempted",counts=Counter(results))


def finalize(folder):
    claim_data = decode((folder/"claim").read_bytes())
    state = claim_data["state"]
    results = decode((folder/"receipt").read_bytes())
    require(len(results)==state["messages"] and set(results)<={"delivered","ambiguous","failed","unsent"})
    state.update(status=next((s for s in results if s!="delivered"),"delivered"),results=results)
    commit(state,claim_data["sha"])
    return dict(status=state["status"],counts=Counter(results))


if __name__=="__main__":
    os.umask(0o077)
    try:
        command,arg = sys.argv[1:]
        if command=="dry":
            report = dry(arg)
        else:
            job = {"claim":claim,"deliver":deliver,"finalize":finalize}[command]
            require(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_REF")=="refs/heads/main"
                    and os.environ.get("GITHUB_EVENT_NAME")=="workflow_run")
            report = job(Path(arg))
        print(json.dumps(report))
        raise SystemExit(int(report["status"] in ("failed","ambiguous","unsent")))
    except Exception:
        print('{"status":"blocked"}')
        raise SystemExit(1)
