"""No-AI January cutover. Live delivery requires a separate approved workflow job."""
import base64
from datetime import datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path('portfolio_holiday').resolve()))
sys.path.insert(0,str(Path('pinned-alert/paper_alerts').resolve()))
import diagnostic as d
import source
import notify
from producer import require,stamp
from window import MSK,REGULAR,EXTRA,REPO


def route(now,mode,event,cron):
    local=now.astimezone(MSK)
    if local.date().isoformat() not in REGULAR|EXTRA:
        return "calendar_skip"
    if mode=="external-v1" and event=="workflow_dispatch":
        starts={(7,30):"morning",(11,30):"research",(16,30):"research",(21,30):"evening"}
    elif mode=="reserve-v1" and event=="schedule" and cron=="21 14 * * 1-5" and local.weekday()<5:
        # Retain a same-day recovery window for late GitHub scheduling.
        # External dispatch is excluded in this mode.
        return "evening" if (17,21)<=(local.hour,local.minute)<(22,0) else "off_slot"
    else:
        return "inactive_trigger"
    for (hour,minute),name in starts.items():
        start=local.replace(hour=hour,minute=minute,second=0,microsecond=0)
        if start<=local<=start+(5 if name=="research" else 30)*d.MIN:
            return name
    return "off_slot"


def restore():
    require(source.resolve("history")==d.PINS[0][0],"ledger changed")
    paper,journal=d.read(d.PINS[0],["experimental-paper.json","experimental-trade-journal.json"])
    notify.verify(paper,journal)
    return paper


def render(paper):
    book=paper["book"]
    pos=book["positions"]
    longs=sum(row["qty"]>0 for row in pos.values())
    equity=Decimal(str(book["equity"]))
    pnl=equity-Decimal(str(book["initial"]))
    at=stamp(paper["observed_at"]).astimezone(MSK)
    return (f"📊 MOEX PORTFOLIO | Виртуальный архив {at:%d.%m.%Y %H:%M} МСК\n"
            "Новой переоценки нет. Все оценки исторические.\n"
            f"Капитал {equity:.2f} ₽, модельный PnL {pnl:+.2f} ₽\n"
            f"Свободно по книге {Decimal(str(book.get('available_cash',book['cash']))):.2f} ₽\n"
            f"Позиции {longs} LONG / {len(pos)-longs} SHORT\n"
            f"Модельный заём {book['borrow']} ₽, макс. просадка {Decimal(str(book['max_drawdown']))*100:.2f}%\n"
            "Режим без AI. Решений и новых сделок нет. Реальная торговля отключена.")


def reserve(day):
    # GitHub create-only PUT, no sha for update. No message or account details.
    path=f"repos/{REPO}/contents/summary/{day}.txt"
    payload=dict(branch="state/portfolio-evening-v1",message="Claim paper summary "+day,
                 content=base64.b64encode(b"claimed\n").decode())
    data=subprocess.check_output(["gh","api","--method","PUT",path,"--input","-"],
                                 input=json.dumps(payload).encode(),stderr=subprocess.DEVNULL,timeout=15)
    content=json.loads(data)["content"]
    return content["path"]==f"summary/{day}.txt" and content["type"]=="file"


def output(line):
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        print(line,file=f)


def run(action,env,clock):
    now=clock()
    mode=env.get("ROUTER","")
    event=env.get("GITHUB_EVENT_NAME")
    cron=env.get("CRON")
    day=now.date().isoformat()
    status=route(now,mode,event,cron)
    if action in ("deliver","claim"):
        require(env["GITHUB_REPOSITORY"]==REPO and env["GITHUB_REF"]=="refs/heads/main"
                and env["GITHUB_RUN_ATTEMPT"]=="1" and env["GITHUB_JOB"]=="evening","context")
        path=Path(env["RUNNER_TEMP"])/"summary-private.json"
        if action=="deliver":
            data=json.loads(path.read_bytes())
            path.unlink()
            require(data["day"]==day and data["run"]==env["GITHUB_RUN_ID"]
                    and route(now,data["mode"],event,data["cron"])=="evening","late")
            result=notify.send(data["text"],env["TELEGRAM_BOT_TOKEN"],env["TELEGRAM_CHAT_ID"])
            print(result)
            return int(result!="delivered")
        require(status=="evening","slot")
        paper=restore()
        require(stamp(paper["observed_at"])<=now,"future archive")
        text=render(paper)
        after=clock()
        require(after.date()==now.date() and route(after,mode,event,cron)=="evening","late")
        require(reserve(day),"claimed")
        with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as dst:
            json.dump(dict(day=day,run=env["GITHUB_RUN_ID"],mode=mode,cron=cron,text=text),dst)
        output("claimed=yes")
        return 0
    require(action in ("slot","history"),"mode")
    report=dict(status=status,ledger="untouched",ai_calls=0,admissions=0,drafts=0,
                producer_refresh="disabled_unverified_finam_budget")
    if action=="history" or status in ("morning","research","evening"):
        paper=restore()
        require(stamp(paper["observed_at"])<=now,"future archive")
        report.update(restored_watch=len(paper["book"]["positions"]),asof=paper["observed_at"])
        if action=="history" or status=="evening":
            require(0<len(render(paper))<3800,"format")
            report["summary"]="archive_only"
            if action=="slot":
                output("evening=yes")
        if action=="history" or status in ("morning","research"):
            watch={}
            report["historical_only"]=d.evidence(watch)
            if status=="research" and action=="slot":
                end=clock()
                require(d.slot(end)==d.slot(now),"late")
                report.update(d.current(end,int(env["GITHUB_RUN_ID"]),watch))
                if env.get("PUBLIC_INDEX")=="v1":
                    import public_refresh
                    try:
                        report["supplement"]=public_refresh.receive(clock())
                    except Exception:
                        report["supplement"]={"status":"unavailable","news":"unavailable"}
    print(json.dumps(report,sort_keys=True))
    return 0


if __name__=="__main__":
    try:
        sys.exit(run(sys.argv[1],os.environ,lambda:datetime.now(MSK)))
    except Exception:
        raise SystemExit("Unavailable history, source or daily claim. No retry.")
