"""Check whether Finam OAuth recognizes the proposed mobile callback.

No callback server is deployed. No consent or token exchange is performed.
Do not log response bodies, redirect URLs, state, PKCE verifier or client ID.
An anonymous redirect to sign-in is inconclusive, not callback approval.
"""
import json
import os
import secrets
from urllib.parse import parse_qs, urlsplit

import requests

from portfolio_engine.data.finam_mcp_probe import (
    rpc, discover_metadata, make_authorization_request,
)

CALLBACK="https://hbvyrznthzpstutcriuw.supabase.co/functions/v1/finam-oauth/callback"
KNOWN_ERRORS={"invalid_request","invalid_client","unauthorized_client","invalid_redirect_uri",
              "redirect_uri_mismatch","unsupported_response_type","invalid_scope","invalid_target",
              "access_denied","server_error","temporarily_unavailable","login_required","consent_required","interaction_required","invalid_resource","invalid_client_id"}

def classify(response):
    location=response.headers.get("Location","")
    parsed=urlsplit(location)
    params=parse_qs(parsed.query,keep_blank_values=True)
    errors=params.get("error",[])
    text=response.text[:32768].casefold()
    # Do not publish arbitrary upstream content. Look for explicit mismatch.
    mismatch=any(x in text for x in ("invalid_redirect_uri","redirect_uri_mismatch",
                "redirect uri mismatch","invalid redirect uri","redirect_uri is not registered",
                "invalid redirect_uri","redirect uri is not allowed",
                "недопустимый redirect_uri","неверный redirect_uri"))
    result={"http":response.status_code,"redirect_present":bool(location),
            "redirect_exact_callback":bool(location and parsed.scheme=="https" and parsed.netloc=="hbvyrznthzpstutcriuw.supabase.co" and parsed.path==urlsplit(CALLBACK).path),
            "code_parameter_present":"code" in params,"state_parameter_present":"state" in params,
            "error_parameter_present":"error" in params,"error_description_present":"error_description" in params,
            "fragment_present":bool(parsed.fragment)}
    if errors and errors[0] in KNOWN_ERRORS:
        result["oauth_error"]=errors[0]
    if mismatch or result.get("oauth_error") in ("invalid_redirect_uri","redirect_uri_mismatch"):
        result["status"]="callback_rejected"
    elif response.status_code in (301,302,303,307,308):
        if parsed.scheme=="https" and parsed.hostname=="hbvyrznthzpstutcriuw.supabase.co":
            result["status"]="redirect_to_candidate_callback_without_login"
        else:
            result["status"]="redirect_before_consent_unconfirmed"
    elif response.status_code==200:
        result["status"]="authorization_page_returned_unconfirmed"
    else:
        result["status"]="authorization_request_failed_or_unconfirmed"
    return result

def run():
    report={"callback":CALLBACK,"deployed":False,"token_exchange":False,"database_writes":False}
    cid=os.getenv("FINAM_MCP_CLIENT_ID","").strip()
    if not cid:
        return {**report,"status":"client_id_missing"}
    try:
        with requests.Session() as session:
            initial=rpc(session,"initialize",{"protocolVersion":"2025-03-26","capabilities":{},
                "clientInfo":{"name":"moex-portfolio-research","version":"0.1"}})
            metadata=discover_metadata(session,initial,{})
            if not metadata or "authorization_code" not in metadata.get("grant_types_supported",[]):
                return {**report,"status":"authorization_metadata_unavailable"}
            if "S256" not in metadata.get("code_challenge_methods_supported",[]):
                return {**report,"status":"pkce_unavailable"}
            verifier=secrets.token_urlsafe(64)
            state=secrets.token_urlsafe(32)
            request_url=make_authorization_request(metadata["authorization_endpoint"],cid,CALLBACK,verifier,state)
            response=session.get(request_url,timeout=(10,25),allow_redirects=False)
            return {**report,**classify(response)}
    except Exception as exc:
        return {**report,"status":"preflight_failed","error_type":type(exc).__name__}

if __name__=="__main__":
    print("FINAM_CALLBACK_PREFLIGHT",json.dumps(run(),ensure_ascii=False))
