"""Bounded single quote subscription; no account queries, orders or database."""
import argparse, json, os, time
from datetime import datetime, timezone
from math import isfinite
from .model import Quotes, Trial, SYMBOLS, STEP

def seconds(value):
    try:
        if value.seconds<=0: return None
        return value.seconds+value.nanos/1e9
    except (AttributeError,TypeError):
        return None

def number(value):
    try:
        n=float(value.value)
        return n if isfinite(n) else None
    except (AttributeError,TypeError,ValueError):
        return None

def run(duration):
    from finam_trade_api import FinamClient
    from finam_trade_api.market_data import SubscribeQuoteRequest
    secret=os.environ.get("FINAM_API_SECRET")
    if not secret: raise RuntimeError("missing_secret")
    quotes,trial=Quotes(),Trial()
    start=time.time()
    cut=(int(start//STEP)+1)*STEP
    end=start+duration
    messages=0
    terminal="completed"
    call=None
    try:
        with FinamClient(secret=secret) as client:
            if not client.get_token(): raise RuntimeError("authentication_unverified")
            call=client.market_data.SubscribeQuote(SubscribeQuoteRequest(symbols=SYMBOLS), timeout=max(.1,end-time.time()))
            try:
                for response in call:
                    received=time.time()
                    # Snapshot at exact past grid boundary before accepting this packet.
                    while cut<=received and cut<=end:
                        trial.append(quotes.snapshot(cut)); cut+=STEP
                    if received>=end: break
                    if response.HasField("error") and response.error.code:
                        terminal="provider_error"; break
                    for quote in response.quote:
                        s=seconds(quote.timestamp)
                        if s is None:
                            quotes.counts["missing_message_time"]+=1; continue
                        fields={k for k,_ in ((f.name,v) for f,v in quote.ListFields())}
                        d={k:number(getattr(quote,k)) for k in ("bid","ask") if k in fields}
                        d.update({k:seconds(getattr(quote,k)) for k in ("bid_time","ask_time") if k in fields})
                        quotes.update(quote.symbol,s,received,d)
                        messages+=1
            except Exception as exc:
                terminal=getattr(getattr(exc,"code",lambda:None)(),"name",type(exc).__name__)
                if terminal=="DEADLINE_EXCEEDED" and time.time()>=end-2: terminal="completed"
            finally:
                if call is not None: call.cancel()
    except Exception as exc:
        terminal=type(exc).__name__
    report=trial.summary()
    report.update(started_at=datetime.fromtimestamp(start,timezone.utc).isoformat(),
                  ended_at=datetime.now(timezone.utc).isoformat(),duration_seconds=duration,
                  quote_messages=messages,quote_quality=dict(quotes.counts),terminal=terminal,
                  symbols=SYMBOLS)
    return report

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true",help="explicitly enable read-only quote subscription")
    parser.add_argument("--seconds",type=int,choices=(120,1200),default=120)
    parser.add_argument("--output",default="lead-lag-report.json")
    args=parser.parse_args()
    if not args.live: parser.error("use --live explicitly; otherwise run offline unit tests")
    report=run(args.seconds)
    with open(args.output,"w",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k not in ("trades","open_at_end")},ensure_ascii=False,allow_nan=False))
    return 0 if report["terminal"]=="completed" and report["quote_messages"]>0 else 1

if __name__=="__main__":
    raise SystemExit(main())
