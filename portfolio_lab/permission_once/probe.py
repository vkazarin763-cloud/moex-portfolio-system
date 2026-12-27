"""Single read-only run. No local results, no user-supplied URLs."""
import base64
from datetime import datetime, timezone
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
from urllib.parse import urlencode

CERT = Path(__file__).with_name("recipient.pem")
PIN = "8c0eaddaa0251f47cb5b39e2b6425b6597b9383ff4a41bd0aba1dbd27d2e46a7"
SYMBOLS = tuple(k+"@MISX" for k in ("MRKV","MSNG","PHOR","SELG","SVAV","UWGN"))


def utc():
    return datetime.now(timezone.utc).isoformat()


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


class HttpStop(Exception):
    pass


def request(stage, credential, symbol=None, account=None):
    headers = {"Accept":"application/json"}
    if stage in ("session","details"):
        path = "/v1/sessions" + ("/details" if stage=="details" else "")
        headers["Content-Type"] = "application/json"
        body = json.dumps({"secret" if stage=="session" else "token":credential}).encode()
    elif stage=="params" and symbol in SYMBOLS and account:
        path = "/v1/assets/"+symbol+"/params?"+urlencode({"account_id":account})
        headers["Authorization"] = "Bearer "+credential
        body = None
    else:
        raise ValueError
    conn = HTTPSConnection("api.finam.ru",context=ssl.create_default_context(),timeout=6)
    try:
        conn.request("GET" if body is None else "POST",path,body=body,headers=headers)
        with conn.getresponse() as response:
            if response.status!=200:
                raise HttpStop(response.status)
            raw = response.read(65537)
            if len(raw)>65536:
                raise ValueError
            return json.loads(raw,object_pairs_hook=unique)
    finally:
        conn.close()


def select(row,symbol,account):
    if row.get("symbol")!=symbol or row.get("account_id")!=account:
        raise ValueError
    def fields(name,*keys):
        item = row.get(name)
        if item is None:
            return None
        return {k:item.get(k) for k in keys}
    tradable = row.get("is_tradable")
    if tradable is not None and type(tradable) is not bool:
        raise ValueError
    out = dict(symbol=symbol,received_at=utc(),as_of=row.get("as_of"),
               shortable=fields("shortable","value","halted_days"),
               short_risk_rate=fields("short_risk_rate","value"),
               is_tradable=tradable,trade_lot_size=row.get("trade_lot_size"))
    for name in ("short_collateral","short_initial_margin"):
        out[name] = fields(name,"currency_code","units","nanos")
    for item in out.values():
        for value in item.values() if isinstance(item,dict) else [item]:
            if value is not None and (type(value) not in (str,int,bool) or len(str(value))>80):
                raise ValueError
    return out


def main():
    stage = "setup"
    try:
        os.environ.pop("SSLKEYLOGFILE",None)
        secret = os.environ.pop("FINAM_API_SECRET")
        if not secret or hashlib.sha256(CERT.read_bytes()).hexdigest()!=PIN:
            raise ValueError
        if not "2026-12-27T17:22:50" <= utc() < "2026-12-29T17:22:50":
            raise ValueError
        stage = "session"
        token = request(stage,secret)["token"]
        if not re.fullmatch(r"[A-Za-z0-9._~-]{1,8192}",token):
            raise ValueError
        stage = "details"
        ids = request(stage,token)["account_ids"]
        if not isinstance(ids,list) or len(ids)!=1 or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}",ids[0]):
            raise ValueError
        account = ids[0]
        stage = "params"
        rows = [select(request(stage,token,s,account),s,account) for s in SYMBOLS]
        stage = "encrypt"
        raw = json.dumps(dict(account_id=account,as_of=utc(),rows=rows,verified=False),
                         allow_nan=False,separators=(",",":")).encode()
        if len(raw)>4096 or secret.encode() in raw or token.encode() in raw:
            raise ValueError
        result = subprocess.run(["/usr/bin/openssl","cms","-encrypt","-aes-256-gcm","-binary",
                                 "-outform","DER",str(CERT)],env={},input=raw.ljust(4096),
                                capture_output=True,check=True,timeout=8)
        if not result.stdout.startswith(b"0") or len(result.stdout)<=4096:
            raise ValueError
        print("SEALED\n"+base64.b64encode(result.stdout).decode("ascii"))
        return 0
    except HttpStop as error:
        status = error.args[0]
        print("STOP",stage,status if type(status) is int and 100<=status<=599 else 0)
    except Exception:
        print("STOP",stage)
    return 1


if __name__=="__main__":
    raise SystemExit(main())
