"""Read-only Finam AI MCP capability probe; never logs credentials or tokens."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

MCP = "https://ai.finam.ru/mcp"
HEADERS = {"Accept":"application/json, text/event-stream","Content-Type":"application/json"}
TIMEOUT = (10,25)


def trusted_url(url):
    p=urlsplit(url)
    if (p.scheme!="https" or not p.hostname
            or not (p.hostname=="finam.ru" or p.hostname.endswith(".finam.ru"))
            or p.username or p.password or p.port not in (None,443)
            or p.fragment or p.query):
        raise ValueError("Unapproved OAuth endpoint")
    return url


def metadata_url(issuer, kind):
    p=urlsplit(trusted_url(issuer))
    path=p.path.rstrip("/")
    if kind=="oauth-authorization-server":
        return urlunsplit((p.scheme,p.netloc,"/.well-known/oauth-authorization-server"+path,"",""))
    if kind=="openid-configuration":
        return issuer.rstrip("/")+"/.well-known/openid-configuration"
    raise ValueError("Unsupported discovery kind")


def get_metadata(session,url):
    try:
        response=session.get(trusted_url(url),headers={"Accept":"application/json"},
                             timeout=TIMEOUT,allow_redirects=False)
        if response.status_code==200:
            data=response.json()
            if isinstance(data,dict):
                return data
        return None
    except (requests.RequestException,ValueError):
        return None


def rpc(session,method,params=None,*,token=None,mcp_session=None,notification=False):
    headers=dict(HEADERS)
    if token: headers["Authorization"]="Bearer "+token
    if mcp_session: headers["Mcp-Session-Id"]=mcp_session
    payload={"jsonrpc":"2.0","method":method}
    if not notification: payload["id"]=1
    if params is not None: payload["params"]=params
    return session.post(MCP,headers=headers,json=payload,timeout=TIMEOUT,allow_redirects=False)


def rpc_result(response):
    if response.status_code!=200:
        raise RuntimeError(f"MCP HTTP {response.status_code}")
    content_type=response.headers.get("Content-Type","")
    if "text/event-stream" in content_type:
        data=[]
        for line in response.text.splitlines():
            if line.startswith("data:"):
                obj=json.loads(line[5:].strip())
                if obj.get("id")==1:
                    data.append(obj)
        if len(data)!=1:
            raise ValueError("Unexpected SSE response count")
        obj=data[0]
    else:
        obj=response.json()
    if obj.get("id")!=1 or "result" not in obj:
        raise ValueError("MCP result unavailable")
    return obj["result"]


def run():
    report={"endpoint":MCP,"client_id_present":bool(os.getenv("FINAM_MCP_CLIENT_ID","").strip()),
            "client_secret_present":bool(os.getenv("FINAM_MCP_CLIENT_SECRET","").strip()),
            "status":"discovery_only","tool_calls":0,"database_writes":False}
    with requests.Session() as session:
        try:
            init_params={"protocolVersion":"2025-03-26","capabilities":{},
                         "clientInfo":{"name":"moex-portfolio-research","version":"0.1"}}
            initial=rpc(session,"initialize",init_params)
            report["anonymous_initialize_http"]=initial.status_code
            challenge=initial.headers.get("WWW-Authenticate","")
            match=re.search(r'resource_metadata="([^"]+)"',challenge)
            candidates=([match.group(1)] if match else [])+[
                "https://ai.finam.ru/.well-known/oauth-protected-resource/mcp",
                "https://ai.finam.ru/.well-known/oauth-protected-resource"]
            resource=None
            for url in dict.fromkeys(candidates):
                resource=get_metadata(session,url)
                if resource and isinstance(resource.get("authorization_servers"),list):
                    break
            metadata=None
            if resource:
                report["resource_metadata_found"]=True
                if resource.get("resource") and resource["resource"].rstrip("/")!=MCP.rstrip("/"):
                    raise ValueError("Unexpected protected resource")
                for issuer in resource.get("authorization_servers",[])[:3]:
                    try:
                        for kind in ("oauth-authorization-server","openid-configuration"):
                            candidate=get_metadata(session,metadata_url(issuer,kind))
                            if candidate and candidate.get("issuer")==issuer:
                                metadata=candidate
                                break
                    except ValueError:
                        continue
                    if metadata: break
            if not metadata:
                # The service origin is official; no guessed token endpoint.
                for kind in ("oauth-authorization-server","openid-configuration"):
                    candidate=get_metadata(session,metadata_url("https://ai.finam.ru",kind))
                    if candidate and candidate.get("issuer","").rstrip("/")=="https://ai.finam.ru":
                        metadata=candidate
                        break
            if initial.status_code==200:
                token=None
                initialized=initial
            else:
                if not metadata:
                    report["status"]="oauth_metadata_unavailable"
                    return report
                grants=metadata.get("grant_types_supported",[])
                methods=metadata.get("token_endpoint_auth_methods_supported",["client_secret_basic"])
                report["grant_types_supported"]=[x for x in grants if isinstance(x,str) and re.fullmatch(r"[a-zA-Z0-9_:-]{1,80}",x)]
                report["token_auth_methods_supported"]=[x for x in methods if isinstance(x,str) and re.fullmatch(r"[a-zA-Z0-9_:-]{1,80}",x)]
                report["authorization_endpoint_present"]=bool(metadata.get("authorization_endpoint"))
                report["token_endpoint_present"]=bool(metadata.get("token_endpoint"))
                report["pkce_s256_supported"]="S256" in metadata.get("code_challenge_methods_supported",[])
                if not report["client_id_present"] or not report["client_secret_present"]:
                    report["status"]="credentials_missing"
                    return report
                if "client_credentials" not in grants:
                    report["status"]="interactive_oauth_required_or_grant_not_advertised"
                    return report
                endpoint=trusted_url(metadata["token_endpoint"])
                cid=os.environ["FINAM_MCP_CLIENT_ID"].strip()
                secret=os.environ["FINAM_MCP_CLIENT_SECRET"].strip()
                data={"grant_type":"client_credentials","resource":MCP}
                auth=None
                if "client_secret_basic" in methods: auth=(cid,secret)
                elif "client_secret_post" in methods: data.update(client_id=cid,client_secret=secret)
                else:
                    report["status"]="unsupported_token_auth_method"
                    return report
                token_response=session.post(endpoint,data=data,auth=auth,timeout=TIMEOUT,allow_redirects=False)
                report["token_http"]=token_response.status_code
                if token_response.status_code!=200:
                    try:
                        error=token_response.json().get("error","")
                        if error in {"invalid_client","invalid_grant","unauthorized_client","unsupported_grant_type","invalid_scope","invalid_target","invalid_request","access_denied"}:
                            report["oauth_error"]=error
                    except ValueError: pass
                    report["status"]="token_not_issued"
                    return report
                token=token_response.json().get("access_token")
                if not isinstance(token,str) or not token:
                    report["status"]="token_not_issued"
                    return report
                initialized=rpc(session,"initialize",init_params,token=token)
                report["authenticated_initialize_http"]=initialized.status_code
            rpc_result(initialized)
            sid=initialized.headers.get("Mcp-Session-Id")
            rpc(session,"notifications/initialized",token=token,mcp_session=sid,notification=True)
            tools=[]
            cursor=None
            for _ in range(5):
                result=rpc_result(rpc(session,"tools/list",{"cursor":cursor} if cursor else {},token=token,mcp_session=sid))
                for tool in result.get("tools",[]):
                    name=tool.get("name")
                    if isinstance(name,str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}",name):
                        tools.append(name)
                cursor=result.get("nextCursor")
                if not cursor: break
            report["tool_names"]=tools
            report["tool_list_truncated"]=bool(cursor)
            report["status"]="connected_tools_listed"
        except Exception as exc:
            # No exception bodies: upstream errors may contain secrets.
            report["status"]="probe_failed"
            report["error_type"]=type(exc).__name__
    return report


if __name__=="__main__":
    report=run()
    print("FINAM_MCP_PROBE",json.dumps(report,ensure_ascii=False))
    Path("finam_mcp_probe.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
