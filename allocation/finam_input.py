"""Private diagnostic only. No auth, planner, delivery or dispatch from CLI."""
import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"artifact_privacy"))
import budget
import state
from gate import check, canonical, digest, decode

METHODS = ("GetAccount", "GetOrders", "Trades", "GetAssetParams", "LastQuote")
LIMIT = 3*1024*1024


def capture(*args, **kwargs):
    try:
        return _capture(*args, **kwargs)
    except Exception:
        pass
    raise ValueError("private capture blocked")


def clock():
    return datetime.now(timezone.utc)


def stamp(value):
    check(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", value))
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _capture(client, account, symbol, root, config, pin):
    """Private library boundary for a previously authorized client. No receipt issuance."""
    def reserve(method):
        return budget.reserve(root, config, pin, "finam", "trade-api", method,
                              secrets.token_hex(32), 0, 0)

    end = clock()
    start = end-timedelta(days=1)
    packet = dict(schema="finam-read/1", start=start.isoformat(), end=end.isoformat(), reads={})
    for method in METHODS:
        check(clock()-end < timedelta(seconds=10))
        data = client.reconciliation_get(method, account, symbol, start, end, reserve,
                         lambda key, result: budget.settle(root, key, result))
        packet["reads"][method] = dict(at=clock().isoformat(), body=decode(data))
    raw = canonical(packet)
    normalize(raw, account, symbol, clock())
    return raw


def number(field):
    value = field["value"]
    check(re.fullmatch(r"-?[0-9]{1,16}(?:\.[0-9]{1,9})?", value))
    return Decimal(value)


def shares(field):
    n = number(field)
    check(n == int(n) and n >= 0)
    return int(n)


def rows(body, key, issues):
    if not body:
        issues.add(key+"_missing")
        return ()
    check(set(body)=={key} and type(body[key]) is list and len(body[key])<=100)
    if len(body[key])==100:
        issues.add(key+"_at_cap")
    return body[key]


def unique(table, key):
    check(type(key) is str and 0 < len(key) <= 128 and key not in table)


def normalize(raw, account, symbol, now):
    check(re.fullmatch("[A-Za-z0-9_-]{1,64}", account))
    check(re.fullmatch("[A-Z0-9]{1,12}@MISX", symbol))
    packet = decode(raw)
    check(len(raw)<=LIMIT and packet["schema"]=="finam-read/1" and set(packet["reads"])==set(METHODS))
    start, end = stamp(packet["start"]), stamp(packet["end"])
    check(end-start==timedelta(days=1) and end<=now<end+timedelta(seconds=30))
    last = end
    bodies = []
    for method in METHODS:
        row = packet["reads"][method]
        at = stamp(row["at"])
        check(set(row)=={"at","body"} and type(row["body"]) is dict)
        check(not {"cursor","next_cursor","next_page_token","has_more","partial"} & row["body"].keys())
        check(last<=at<=now and at-end<=timedelta(seconds=10))
        last = at
        bodies.append(row["body"])
    book, orders, trades, params, market = bodies
    check(book["account_id"]==params["account_id"]==account)
    check(all(type(book[k]) is str and book[k].strip() for k in ("status","type")))
    check(type(book.get("cash",[])) is list)
    issues = set()
    cash = {}
    for item in book.get("cash",[]):
        code = item["currency_code"]
        check(re.fullmatch("[A-Z]{3}", code) and re.fullmatch("-?[0-9]{1,16}", item["units"]))
        units, nanos = int(item["units"]), item["nanos"]
        check(type(nanos) is int and abs(nanos)<10**9 and units*nanos>=0)
        cash.setdefault(code, []).append(Decimal(units)+Decimal(nanos)/10**9)
    if any(len(values)>1 for values in cash.values()):
        issues.add("cash_rows_ambiguous")
    if "RUB" not in cash:
        issues.add("rub_missing")
    for key in ("equity","unrealized_profit"):
        if key in book:
            number(book[key])
    margins = {}
    for key, names in (("portfolio_mc", ("available_cash","initial_margin","maintenance_margin")),
                       ("portfolio_forts", ("available_cash","money_reserved"))):
        if key in book:
            margins[key] = {name:number(book[key][name]) for name in names}
    reported = {}
    if "positions" not in book:
        issues.add("positions_missing")
    check(type(book.get("positions",[])) is list)
    for pos in book.get("positions",[]):
        k = pos["symbol"]
        unique(reported,k)
        check(re.fullmatch("[A-Z0-9]{1,12}@MISX",k))
        reported[k] = number(pos["quantity"])
        check(reported[k] == int(reported[k]))
        for name in ("maintenance_margin", "daily_pnl", "unrealized_pnl"):
            if name in pos:
                number(pos[name])
        for name in ("average_price","current_price"):
            if name in pos:
                check(number(pos[name])>0 and pos[name+"_currency"]=="RUB")
    check("tradeable" not in params or params["tradeable"] is True)
    check(params["symbol"]==market["symbol"]==symbol and params["is_tradable"] is True)
    check(re.fullmatch("[1-9][0-9]{0,8}", params["trade_lot_size"]))
    lot = int(params["trade_lot_size"])
    quote = market["quote"]
    check(quote["symbol"]==symbol and quote["is_data_snapshot"] is False)
    times = [stamp(quote[k]) for k in ("timestamp","bid_time","ask_time")]
    check(now-timedelta(seconds=30)<min(times) and max(times)<=last
          and max(times)-min(times)<=timedelta(seconds=5))
    check(0<number(quote["bid"])<number(quote["ask"]))
    check(min(number(quote[k]) for k in ("bid_size","ask_size"))>0)

    journal, seen = {}, set()
    for event in rows(orders,"orders",issues):
        key, o = event["order_id"], event["order"]
        unique(journal,key)
        check(not event.get("sltp_order") and not o.get("legs") and o["account_id"]==account)
        check(re.fullmatch("[A-Z0-9]{1,12}@MISX",o["symbol"]))
        if o["symbol"]!=symbol:
            issues.add("other_instrument_terms_unknown")
        check(o["type"]=="ORDER_TYPE_LIMIT" and number(o["limit_price"])>0)
        check(o["side"] in ("SIDE_BUY","SIDE_SELL"))
        total, done, left = (shares(event[k+"_quantity"]) for k in ("initial","executed","remaining"))
        check(total==shares(o["quantity"]) and total>0 and done<=total)
        if o["symbol"]==symbol:
            check(total%lot==done%lot==left%lot==0)
        status = event["status"]
        check({"ORDER_STATUS_NEW":done==0 and left==total,
               "ORDER_STATUS_PARTIALLY_FILLED":0<done<total and left==total-done,
               "ORDER_STATUS_FILLED":done==total and left==0,
               "ORDER_STATUS_CANCELED":done<total and left in (0,total-done)}.get(status))
        check(stamp(event["transact_at"])<=stamp(packet["reads"]["GetOrders"]["at"]))
        journal[key] = dict(symbol=o["symbol"],side=o["side"], status=status, executed=done, matched=0,
                            pending=0 if status=="ORDER_STATUS_CANCELED" else left,
                            limit=number(o["limit_price"]))
    for trade in rows(trades,"trades",issues):
        unique(seen, trade["trade_id"])
        seen.add(trade["trade_id"])
        check(trade["account_id"]==account and re.fullmatch("[A-Z0-9]{1,12}@MISX",trade["symbol"]))
        check(start<=stamp(trade["timestamp"])<end)
        check(trade["side"] in ("SIDE_BUY","SIDE_SELL"))
        check(trade["currency"]==trade["commission"]["currency"]=="RUB")
        price, size = number(trade["price"]), shares(trade["size"])
        check(price>0 and size>0 and number(trade["commission"]["value"])>=0)
        if trade["symbol"]==symbol:
            check(size%lot==0)
        else:
            issues.add("other_instrument_terms_unknown")
        key = trade["order_id"]
        check(type(key) is str and 0<len(key)<=128)
        if key not in journal:
            issues.add("trade_without_order")
            continue
        item = journal[key]
        check(item["symbol"]==trade["symbol"] and item["side"]==trade["side"])
        check(price<=item["limit"] if item["side"]=="SIDE_BUY" else price>=item["limit"])
        item["matched"] += size
        check(item["matched"]<=item["executed"])
    if any(x["executed"]>x["matched"] for x in journal.values()):
        issues.add("execution_window_incomplete")
    if "trades" not in trades:
        for item in journal.values():
            item["matched"] = None
    return dict(cash=cash, margins=margins, reported=reported, journal=journal, lot=lot,
                actual=None, settled_own_cash=None, issues=sorted(issues))


def report_metadata(packet, head, now):
    """Optional private GetReportInfo envelope. Never follow info.url."""
    if "report" not in head:
        check("report_info" not in packet)
        return False
    expected = head["report"]
    check(set(expected)=={"report_id","date_begin","date_end"})
    info = packet["report_info"]["info"]
    check(info["account_id"]==head["account"] and info["status"]=="SUCCESS")
    check(info["report_form"]=="REPORT_FORM_LONG")
    check(type(info["report_id"]) is str and info["report_id"] and
          info["report_id"]==expected["report_id"])
    dates = info["date_range"]
    check(all(dates[k]==expected[k] for k in ("date_begin","date_end")))
    start, stop = (date.fromisoformat(dates[k]) for k in ("date_begin","date_end"))
    check(0 <= (stop-start).days < 92 and stop<now.date())
    return True


def inspect(raw, trust, root, now):
    head = decode(trust)
    check(set(head)-{"report"}=={"seq","previous","sha256","account","symbol"})
    seq = head["seq"]
    check(type(seq) is int and seq>0 and head["sha256"]==digest(raw))
    result = normalize(raw, head["account"], head["symbol"], now)
    metadata = report_metadata(decode(raw),head,now)
    stream = digest(canonical([head["account"],head["symbol"]]))
    end = stamp(decode(raw)["end"]).timestamp()
    with state.database(root,"rw") as db:
        db.execute("BEGIN IMMEDIATE")
        check(db.execute("PRAGMA application_id").fetchone()==(9713,))
        prior = db.execute("SELECT seq,raw,aux,chain FROM revisions ORDER BY seq DESC LIMIT 1").fetchone()
        if prior:
            index, scope, at, chain = prior
            check(index+1==seq and scope==stream.encode() and float(at)<end and head["previous"]==chain)
        else:
            check(seq==1 and head["previous"]==state.ZERO)
        db.execute("INSERT INTO revisions VALUES(?,?,?,?,?)",
                   (seq,stream.encode(),str(end).encode(),digest(trust).encode(),digest(raw)))
        db.execute("COMMIT")
    journal = result["journal"].values()
    def count(predicate):
        if "orders_missing" in result["issues"]:
            return None
        return sum(predicate(x) for x in journal)

    return dict(status="BLOCKED", structure="checked", draft=False,
                report_metadata_matched=metadata, issues=result["issues"],
                cash_rows=sum(map(len,result["cash"].values())) or None,
                margin_sections=len(result["margins"]), currencies=len(result["cash"]) or None,
                reported_rows=None if "positions_missing" in result["issues"] else len(result["reported"]),
                selected_orders=count(lambda x:x["symbol"]==head["symbol"]),
                matched_orders=None if "trades_missing" in result["issues"] else
                    count(lambda x:x["executed"]>0 and x["matched"]==x["executed"]),
                pending_orders=count(lambda x:x["pending"]>0),
                partial_orders=count(lambda x:x["status"]=="ORDER_STATUS_PARTIALLY_FILLED"),
                cancelled_orders=count(lambda x:x["status"]=="ORDER_STATUS_CANCELED"),
                unknown=["report_contents","tariff","order_reserves","transfers","settled_own_cash","actual_positions","history_coverage","account_asof",
                         "depth_unit","session","currency_and_tick","settlement","cancellation_actor","account_status_semantics","provider_authenticity"])


def initialize(root):
    with state.database(root,"create") as db:
        db.execute("PRAGMA application_id=9713")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init",action="store_true")
    args = parser.parse_args()
    try:
        root = Path.cwd()/"finam-input-private"
        if args.init:
            initialize(root)
            return 0
        import os
        with os.fdopen(3,"rb") as receipt:
            trust = receipt.read(4097)
        check(len(trust)<=4096)
        print(json.dumps(inspect(sys.stdin.buffer.read(LIMIT+1),trust,root,clock())))
        return 2
    except Exception:
        print('{"status":"BLOCKED","structure":"invalid_or_untrusted","draft":false}')
        return 3


if __name__=="__main__":
    sys.exit(main())
