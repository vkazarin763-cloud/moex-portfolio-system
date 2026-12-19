"""Prepare one browser OAuth session via our secured Supabase function.
No tokens, client credentials, authorization URLs or cookie values are logged.
"""
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.parse import urlsplit, parse_qs

import requests

from portfolio_engine.data.finam_mcp_probe import rpc,discover_metadata,trusted_url

BASE="https://hbvyrznthzpstutcriuw.supabase.co"
EDGE=BASE+"/functions/v1/finam-oauth"
TABLE=BASE+"/rest/v1/ls_finam_oauth_attempts"

def run(report):
    secret=os.environ.get("SUPABASE_SERVICE_ROLE_KEY","").strip()
    cid=os.environ.get("FINAM_MCP_CLIENT_ID","").strip()
    client_secret=os.environ.get("FINAM_MCP_CLIENT_SECRET","").strip()
    session_id=os.environ.get("FINAM_OAUTH_SESSION_ID","")
    if os.environ.get("SUPABASE_URL","").rstrip("/")!=BASE or not all((secret,cid,client_secret)):
        raise ValueError("Missing server configuration")
    if not re.fullmatch(r"[a-f0-9-]{36}",session_id):
        raise ValueError("Invalid session ID")
    headers={"apikey":secret,"Accept":"application/json","Content-Type":"application/json"}
    if not secret.startswith("sb_secret_"):
        headers["Authorization"]="Bearer "+secret
    with requests.Session() as session:
        for route,status in (("/prepare",401),("/start?ticket=wrong",400),("/callback",400)):
            method="POST" if route=="/prepare" else "GET"
            res=session.request(method,EDGE+route,json={} if method=="POST" else None,
                                timeout=20,allow_redirects=False)
            if res.status_code!=status:
                raise RuntimeError("Public route did not fail closed")
        report["unauthorized_routes_denied"]=True
        initial=rpc(session,"initialize",{"protocolVersion":"2025-03-26","capabilities":{},
                                         "clientInfo":{"name":"moex-portfolio-research","version":"0.1"}})
        meta=discover_metadata(session,initial,{})
        if not meta or "authorization_code" not in meta.get("grant_types_supported",[]) or "S256" not in meta.get("code_challenge_methods_supported",[]) or "client_secret_post" not in meta.get("token_endpoint_auth_methods_supported",[]):
            raise ValueError("Required OAuth methods unavailable")
        payload={"client_id":cid,"client_secret":client_secret,
                 "authorization_endpoint":trusted_url(meta["authorization_endpoint"]),
                 "token_endpoint":trusted_url(meta["token_endpoint"]),
                 "auth_method":"client_secret_post"}
        def prepare(sid):
            res=session.post(EDGE+"/prepare",headers=headers,json={**payload,"id":sid},
                             timeout=30,allow_redirects=False)
            report["prepare_http"]=res.status_code
            if res.status_code!=200 or res.json().get("status")!="prepared":
                raise RuntimeError("Preparation rejected")
        ticket=secrets.token_hex(32)
        probe_id=None
        try:
            res=session.post(TABLE,headers={**headers,"Prefer":"return=representation"},
                             params={"select":"id"},json={"ticket_hash":sha256(ticket.encode()).hexdigest(),
                             "expires_at":(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()},
                             timeout=20,allow_redirects=False)
            if res.status_code not in (200,201):
                raise RuntimeError("Probe insert failed")
            probe_id=res.json()[0]["id"]
            prepare(probe_id)
            response=session.get(EDGE+"/start",params={"ticket":ticket},timeout=20,allow_redirects=False)
            location=response.headers.get("Location","")
            u=urlsplit(location)
            expected=urlsplit(payload["authorization_endpoint"])
            q=parse_qs(u.query)
            report["start_http"]=response.status_code
            report["browser_cookie_present"]="__Secure-finam_oauth=" in response.headers.get("Set-Cookie","")
            report["redirect_expected_provider"]=u.scheme=="https" and u.netloc==expected.netloc and u.path==expected.path
            report["redirect_correct_callback"]=q.get("redirect_uri")==[EDGE+"/callback"]
            report["pkce_present"]=q.get("code_challenge_method")==["S256"] and len(q.get("code_challenge",[""])[0])==43
            if not (response.status_code==302 and report["browser_cookie_present"] and report["redirect_expected_provider"]
                    and report["redirect_correct_callback"] and report["pkce_present"]):
                raise RuntimeError("Browser start smoke test failed")
            # This probe never follows the redirect or exchanges an OAuth code.
        finally:
            if probe_id:
                res=session.patch(TABLE,params={"id":"eq."+probe_id},headers=headers,
                    json={"phase":"failed","sealed":None,"state_hash":None,"browser_hash":None,"error_kind":"synthetic_start_probe"},
                    timeout=20,allow_redirects=False)
                if res.status_code not in (200,204):
                    raise RuntimeError("Probe cleanup failed")
        prepare(session_id)
        res=session.get(TABLE,params={"id":"eq."+session_id,"select":"id,phase,expires_at"},headers=headers,
                        timeout=20,allow_redirects=False)
        if res.status_code!=200 or len(res.json())!=1 or res.json()[0]["phase"]!="prepared":
            raise RuntimeError("Real session preparation not verified")
        report.update(status="prepared",session_id=session_id,expires_at=res.json()[0]["expires_at"])
        return report

if __name__=="__main__":
    report={"status":"not_prepared","token_exchange":False,"financial_database_writes":False}
    try:
        run(report)
    except Exception as exc:
        report.update(status="failed",error_type=type(exc).__name__)
    print("FINAM_MOBILE_PREPARE",json.dumps(report,ensure_ascii=False))
    if report["status"]!="prepared":
        raise SystemExit(1)
