"""Bounded access probe. No account data leaves this process."""
from decimal import Decimal
from http.client import HTTPSConnection
import json
import os
import re
import sys

ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
SYMBOL = re.compile(r"[A-Z0-9]{1,12}@MISX")


def check(ok):
    if not ok:
        raise ValueError("unknown")


def distinct(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs))
    return result


def request(path, *, session=None, bearer=None):
    auth = {"/v1/sessions": "secret", "/v1/sessions/details": "token"}
    headers = {"Accept": "application/json"}
    if path in auth:
        check(bearer is None and set(session) == {auth[path]})
        headers["Content-Type"] = "application/json"
        method, body = "POST", json.dumps(session).encode()
    else:
        check(session is None and bearer and
              re.fullmatch(r"/v1/accounts/[A-Za-z0-9_-]{1,64}(/orders)?", path))
        headers["Authorization"] = "Bearer " + bearer
        method, body = "GET", None
    conn = HTTPSConnection("api.finam.ru", timeout=15)
    try:
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        check(response.status == 200)
        raw = response.read(524289)
        check(len(raw) <= 524288)
        result = json.loads(raw, object_pairs_hook=distinct, parse_constant=lambda _: check(False))
        check(type(result) is dict)
        return result
    finally:
        conn.close()


# Restricted subset of allocation/finam_input.py (89339925). No planning proof.
def quantity(field):
    value = field["value"]
    check(re.fullmatch(r"[0-9]{1,16}(?:\.0{1,9})?", value))
    return int(Decimal(value))


def positions(book):
    check(not {"has_more","cursor","partial","next_page_token","next_cursor"} & book.keys())
    items = book["positions"]
    check(type(items) is list and len(items) < 100)
    seen = set()
    for p in items:
        key = p["symbol"]
        check(SYMBOL.fullmatch(key) and key not in seen)
        seen.add(key)
        quantity(p["quantity"])


def cash(book):
    items = book["cash"]
    check(type(items) is list and len(items) == 1)
    item, = items
    check(item["currency_code"] == "RUB" and re.fullmatch(r"[0-9]{1,16}", item["units"]))
    check(type(item["nanos"]) is int and 0 <= item["nanos"] < 10**9)
    # Deliberately never derive spendable money from this row or portfolio_mc.


def orders(data, account):
    check(set(data) == {"orders"})
    items = data["orders"]
    check(type(items) is list and len(items) < 100)
    seen = set()
    for event in items:
        key, order = event["order_id"], event["order"]
        check(isinstance(key, str) and key.strip() and key not in seen)
        seen.add(key)
        check(order["account_id"] == account and SYMBOL.fullmatch(order["symbol"]))
        check(not event.get("sltp_order") and not order.get("legs"))
        check(order["type"] == "ORDER_TYPE_LIMIT" and order["side"] in ("SIDE_BUY","SIDE_SELL"))
        total, done, left = (quantity(event[k+"_quantity"]) for k in ("initial","executed","remaining"))
        check(total == quantity(order["quantity"]) and total > 0)
        check({"ORDER_STATUS_NEW": done == 0 and left == total,
               "ORDER_STATUS_PARTIALLY_FILLED": 0 < done < total and left == total-done,
               "ORDER_STATUS_FILLED": done == total and left == 0,
               "ORDER_STATUS_CANCELED": done < total and left in (0,total-done)}.get(event["status"]))


def structural(fn, *args):
    try:
        fn(*args)
        return "PASS"
    except Exception:
        return "UNKNOWN"


def inspect(env, read):
    account = env["FINAM_ACCOUNT_ID"]
    check(ID.fullmatch(account))
    secret = env["FINAM_API_SECRET"]
    check(secret and secret.strip() == secret)
    token = read("/v1/sessions", session={"secret":secret})["token"]
    check(isinstance(token,str) and token.strip() and token.isprintable())
    details = read("/v1/sessions/details", session={"token":token})
    ids = details["account_ids"]
    check(type(ids) is list and all(ID.fullmatch(i) for i in ids))
    check(len(set(ids)) == len(ids) and account in ids)
    if "readonly" in details:
        check(details["readonly"] is True)
    path = "/v1/accounts/" + account
    book = read(path, bearer=token)
    check(book["account_id"] == account)
    page = read(path+"/orders", bearer=token)
    check(type(page.get("orders")) is list)
    check("account_id" not in page or page["account_id"] == account)
    return dict(access="PASS", readonly_attested="PASS" if details.get("readonly") is True else "UNKNOWN",
                position_shape=structural(positions,book), cash_shape=structural(cash,book),
                order_shape=structural(orders,page,account),
                owner_binding="UNKNOWN", holdings_complete="UNKNOWN", orders_complete="UNKNOWN",
                own_settled_available="UNKNOWN", planning="BLOCKED", draft=False)


def main(env, read):
    try:
        access = inspect(env, read)["access"]
    except Exception:
        access = "UNKNOWN"
    print(json.dumps(dict(access=access, planning="BLOCKED", draft=False)))
    return 0 if access == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main(os.environ, request))
