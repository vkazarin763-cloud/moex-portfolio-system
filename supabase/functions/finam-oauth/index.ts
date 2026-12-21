// Narrow, one-time OAuth bootstrap for Finam's public instrument MCP.
// No broker endpoints. No token, code, secret or raw upstream response is logged.
const BASE = "https://hbvyrznthzpstutcriuw.supabase.co";
const PREFIX = "/functions/v1/finam-oauth";
const CALLBACK = BASE + PREFIX + "/callback";
const MCP = "https://ai.finam.ru/mcp";
const TABLE = BASE + "/rest/v1/ls_finam_oauth_attempts";
const enc = new TextEncoder();
const dec = new TextDecoder();
const legacy = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") || "";
let named: Record<string,string> = {};
try { named = JSON.parse(Deno.env.get("SUPABASE_SECRET_KEYS") || "{}"); } catch { /* fail closed */ }
const keys = [legacy, ...Object.values(named)].filter(k=>typeof k==="string" && k.length>=20);
const serverKey = legacy || named.default || keys[0] || "";
const cookieName = "__Secure-finam_oauth";
const baseHeaders = {"Cache-Control":"no-store", "Referrer-Policy":"no-referrer",
                     "X-Content-Type-Options":"nosniff","Content-Type":"text/plain; charset=utf-8"};
const msg = (body:string,status=200,extra:Record<string,string>={}) =>
    new Response(body,{status,headers:{...baseHeaders,...extra}});
const json = (body:unknown,status=200) =>
    new Response(JSON.stringify(body),{status,headers:{...baseHeaders,"Content-Type":"application/json"}});
const hex = (b:Uint8Array) => Array.from(b,x=>x.toString(16).padStart(2,"0")).join("");
const b64 = (b:Uint8Array) => btoa(String.fromCharCode(...b));
const from64 = (s:string) => Uint8Array.from(atob(s),x=>x.charCodeAt(0));
const random = (n=32) => hex(crypto.getRandomValues(new Uint8Array(n)));
async function digest(s:string) { return hex(new Uint8Array(await crypto.subtle.digest("SHA-256",enc.encode(s)))); }
async function equal(a:string,b:string) {
  const x=await digest(a),y=await digest(b); let diff=0;
  for(let i=0;i<x.length;i++) diff|=x.charCodeAt(i)^y.charCodeAt(i);
  return diff===0;
}
async function admin(req:Request) {
  const supplied=req.headers.get("apikey") || (req.headers.get("authorization") || "").replace(/^Bearer /i,"");
  if(!supplied || supplied.length>4096) return false;
  for(const key of keys) if(await equal(supplied,key)) return true;
  return false;
}
async function aesKey() {
  if(!serverKey) throw Error("missing_server_key");
  const material=await crypto.subtle.importKey("raw",enc.encode(serverKey),"HKDF",false,["deriveKey"]);
  return await crypto.subtle.deriveKey({name:"HKDF",hash:"SHA-256",
    salt:enc.encode("moex-portfolio/finam-oauth/v1/hbvyrznthzpstutcriuw"),
    info:enc.encode("encrypted-oauth-payload")},material,{name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
}
async function seal(id:string,stage:string,value:unknown) {
  const iv=crypto.getRandomValues(new Uint8Array(12));
  const result=await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:enc.encode(id+"|"+stage)},
    await aesKey(),enc.encode(JSON.stringify(value)));
  return b64(iv)+"."+b64(new Uint8Array(result));
}
async function unseal(id:string,stage:string,value:string) {
  const [iv,ct]=value.split(".");
  const result=await crypto.subtle.decrypt({name:"AES-GCM",iv:from64(iv),additionalData:enc.encode(id+"|"+stage)},
    await aesKey(),from64(ct));
  return JSON.parse(dec.decode(result));
}
function trusted(url:string) {
  const p=new URL(url);
  if(p.protocol!=="https:" || !(p.hostname==="finam.ru" || p.hostname.endsWith(".finam.ru")) ||
     p.username || p.password || p.port || p.search || p.hash) throw Error("untrusted_endpoint");
  return p;
}
async function db(method:string,filters:Record<string,string>,body?:unknown) {
  if(!serverKey) throw Error("missing_server_key");
  const headers:Record<string,string>={apikey:serverKey,"Content-Type":"application/json","Accept":"application/json"};
  if(!serverKey.startsWith("sb_secret_")) headers.Authorization="Bearer "+serverKey;
  if(method==="PATCH") headers.Prefer="return=representation";
  const url=TABLE+"?"+new URLSearchParams(filters);
  const response=await fetch(url,{method,headers,body:body===undefined?undefined:JSON.stringify(body),
    redirect:"error",signal:AbortSignal.timeout(10000)});
  if(!response.ok) throw Error("database_request_failed");
  return await response.json() as any[];
}
const live = () => "gt."+new Date().toISOString();
const filters = (id:string,phase:string) => ({id:"eq."+id,phase:"eq."+phase,expires_at:live()});
async function setPhase(id:string,from:string,body:Record<string,unknown>,checkExpiry=true) {
  const f:Record<string,string>={id:"eq."+id,phase:"eq."+from};
  if(checkExpiry) f.expires_at=live();
  return await db("PATCH",f,{...body,updated_at:new Date().toISOString()});
}
function cookie(req:Request) {
  const values=(req.headers.get("cookie")||"").split(";").map(s=>s.trim()).filter(s=>s.startsWith(cookieName+"="));
  return values.length===1 ? values[0].slice(cookieName.length+1) : "";
}
const clearCookie=cookieName+"=; Path="+PREFIX+"; Secure; HttpOnly; SameSite=Lax; Max-Age=0";
const validHex=(s:string)=>/^[a-f0-9]{64}$/.test(s);
const validId=(s:string)=>/^[a-f0-9-]{36}$/.test(s);
function textField(v:unknown,max=2048):string {
  if(typeof v!=="string" || !v || v.length>max || /[\u0000-\u001f]/.test(v)) throw Error("invalid_field");
  return v;
}
async function prepare(req:Request) {
  if(!(await admin(req))) return msg("Unauthorized",401);
  const raw=await req.text();
  if(raw.length>16000) return msg("Bad request",400);
  const data=JSON.parse(raw);
  const id=textField(data.id,36);
  if(!validId(id)) return msg("Bad request",400);
  const cid=textField(data.client_id), secret=textField(data.client_secret);
  const authEndpoint=trusted(textField(data.authorization_endpoint)).href;
  const tokenEndpoint=trusted(textField(data.token_endpoint)).href;
  if(data.auth_method!=="client_secret_post") return msg("Unsupported token auth",400);
  const verifier=random(48);
  const state=random();
  const challenge=b64(new Uint8Array(await crypto.subtle.digest("SHA-256",enc.encode(verifier))))
    .replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
  const payload={cid,secret,authEndpoint,tokenEndpoint,verifier,state,challenge};
  const encrypted=await seal(id,"pending",payload);
  const changed=await setPhase(id,"created",{phase:"prepared",sealed:encrypted,state_hash:await digest(state)});
  if(changed.length!==1) return msg("Session unavailable",409);
  return json({status:"prepared"});
}
async function start(url:URL) {
  const ticket=url.searchParams.get("ticket")||"";
  if(!validHex(ticket)) return msg("Invalid or expired link.",400);
  const rows=await db("GET",{ticket_hash:"eq."+await digest(ticket),phase:"eq.prepared",expires_at:live(),select:"id,sealed",limit:"2"});
  if(rows.length!==1) return msg("Invalid or expired link.",400);
  const row=rows[0];
  const pending=await unseal(row.id,"pending",row.sealed);
  const redirect=trusted(pending.authEndpoint);
  redirect.search=new URLSearchParams({response_type:"code",client_id:pending.cid,redirect_uri:CALLBACK,
    state:pending.state,code_challenge:pending.challenge,code_challenge_method:"S256",resource:MCP}).toString();
  const browser=random();
  const changed=await setPhase(row.id,"prepared",{phase:"started",browser_hash:await digest(browser)});
  if(changed.length!==1) return msg("Invalid or expired link.",400);
  return msg("",302,{Location:redirect.href,"Set-Cookie":cookieName+"="+browser+"; Path="+PREFIX+"; Secure; HttpOnly; SameSite=Lax; Max-Age=600"});
}
async function rpc(method:string,params:unknown,token:string,sid?:string,protocol?:string,notification=false) {
  const headers:Record<string,string>={Authorization:"Bearer "+token,
    "Content-Type":"application/json",Accept:"application/json, text/event-stream"};
  if(sid) headers["Mcp-Session-Id"]=sid;
  if(protocol) headers["MCP-Protocol-Version"]=protocol;
  const payload:Record<string,unknown>={jsonrpc:"2.0",method};
  if(!notification) payload.id=1;
  if(params!==undefined) payload.params=params;
  const response=await fetch(MCP,{method:"POST",headers,body:JSON.stringify(payload),redirect:"error",signal:AbortSignal.timeout(20000)});
  if(notification) { if(!response.ok) throw Error("notification_failed"); return {}; }
  if(response.status!==200) throw Error("mcp_http_failure");
  const raw=await response.text();
  if(raw.length>1500000) throw Error("mcp_response_too_large");
  const messages=(response.headers.get("content-type")||"").includes("text/event-stream")
    ? raw.split(/\r?\n/).filter(s=>s.startsWith("data:")).map(s=>JSON.parse(s.slice(5).trim())).filter(o=>o.id===1)
    : [JSON.parse(raw)];
  if(messages.length!==1 || messages[0].id!==1 || !messages[0].result) throw Error("mcp_invalid_result");
  return {result:messages[0].result,sid:response.headers.get("Mcp-Session-Id")||undefined};
}
async function listTools(token:string) {
  const init=await rpc("initialize",{protocolVersion:"2025-03-26",capabilities:{},
    clientInfo:{name:"moex-portfolio-research",version:"0.1"}},token);
  const protocol=init.result.protocolVersion;
  if(!["2025-03-26","2025-06-18","2025-11-25","2024-11-05"].includes(protocol)) throw Error("unsupported_protocol");
  await rpc("notifications/initialized",undefined,token,init.sid,protocol,true);
  let cursor:string|undefined;
  const names=new Set<string>();
  for(let i=0;i<5;i++){
    const answer=await rpc("tools/list",cursor?{cursor}:{},token,init.sid,protocol);
    if(!Array.isArray(answer.result.tools)) throw Error("tools_list_invalid");
    for(const t of answer.result.tools) if(typeof t.name==="string" && /^[A-Za-z0-9_.:-]{1,120}$/.test(t.name)) names.add(t.name);
    cursor=answer.result.nextCursor;
    if(!cursor) break;
  }
  return [...names].sort();
}
async function callback(req:Request,url:URL) {
  const state=url.searchParams.get("state")||"", browser=cookie(req);
  if(!validHex(state)||!validHex(browser)||url.searchParams.getAll("state").length!==1)
    return msg("Invalid authorization session. Do not copy this address.",400,{"Set-Cookie":clearCookie});
  const rows=await db("GET",{state_hash:"eq."+await digest(state),browser_hash:"eq."+await digest(browser),
    phase:"eq.started",expires_at:live(),select:"id,sealed",limit:"2"});
  if(rows.length!==1) return msg("Invalid or expired authorization session.",400,{"Set-Cookie":clearCookie});
  const row=rows[0];
  const pending=await unseal(row.id,"pending",row.sealed);
  if(!(await equal(state,pending.state))) return msg("Invalid authorization session.",400);
  // Claim exactly once before any token exchange; remove temporary secrets from the database.
  const claimed=await setPhase(row.id,"started",{phase:"exchanging",sealed:null,browser_hash:null,state_hash:null});
  if(claimed.length!==1) return msg("Authorization session already used.",409,{"Set-Cookie":clearCookie});
  const code=url.searchParams.get("code")||"";
  try{
    if(url.searchParams.has("error")||!code||code.length>8192||url.searchParams.getAll("code").length!==1) throw Error("consent_failed");
    const tokenResponse=await fetch(trusted(pending.tokenEndpoint),{method:"POST",redirect:"error",signal:AbortSignal.timeout(25000),
      headers:{"Content-Type":"application/x-www-form-urlencoded","Accept":"application/json"},
      body:new URLSearchParams({grant_type:"authorization_code",code,redirect_uri:CALLBACK,code_verifier:pending.verifier,
        resource:MCP,client_id:pending.cid,client_secret:pending.secret})});
    if(tokenResponse.status!==200) throw Error("token_exchange_failed");
    const tokens=await tokenResponse.json();
    const access=textField(tokens.access_token,16000);
    if(tokens.token_type && String(tokens.token_type).toLowerCase()!=="bearer") throw Error("unsupported_token_type");
    const refresh=typeof tokens.refresh_token==="string"&&tokens.refresh_token.length<=16000?tokens.refresh_token:null;
    const encrypted=await seal(row.id,"tokens",{access_token:access,refresh_token:refresh,
      obtained_at:new Date().toISOString(),expires_in:typeof tokens.expires_in==="number"?tokens.expires_in:null,
      client_id:pending.cid,token_endpoint:pending.tokenEndpoint});
    let names:string[]=[];
    let errorKind:string|null=null;
    try{names=await listTools(access);}catch{errorKind="mcp_list_unconfirmed";}
    const saved=await setPhase(row.id,"exchanging",{phase:refresh?"authorized":"authorized_no_refresh",
      sealed:encrypted,tool_names:names,error_kind:errorKind},false);
    if(saved.length!==1) throw Error("token_storage_failed");
    return msg(refresh?"Авторизация завершена. Закрой эту страницу и вернись в ChatGPT.":
      "Вход выполнен, но токен обновления не получен. Вернись в ChatGPT.",200,{"Set-Cookie":clearCookie});
  }catch(e){
    // Only fixed classifications, never provider bodies or arbitrary error text.
    const safe=["consent_failed","token_exchange_failed","unsupported_token_type","token_storage_failed"];
    const kind=e instanceof Error&&safe.includes(e.message)?e.message:"authorization_failed";
    try{await setPhase(row.id,"exchanging",{phase:"failed",sealed:null,error_kind:kind},false);}catch{/* no secret logs */}
    return msg("Авторизация не завершена. Вернись в ChatGPT.",400,{"Set-Cookie":clearCookie});
  }
}
async function researchSchema(req:Request) {
  if(!(await admin(req))) return msg("Unauthorized",401);
  const rows=await db("GET",{id:"eq.2d2f2e16-ca60-4278-931b-63df8a6f470f",phase:"eq.authorized",select:"id,sealed",limit:"1"});
  if(rows.length!==1) return msg("Authorization unavailable",409);
  const tokens=await unseal(rows[0].id,"tokens",rows[0].sealed);
  const token=textField(tokens.access_token,16000);
  const init=await rpc("initialize",{protocolVersion:"2025-03-26",capabilities:{},clientInfo:{name:"moex-portfolio-research",version:"0.1"}},token);
  const protocol=init.result.protocolVersion;
  await rpc("notifications/initialized",undefined,token,init.sid,protocol,true);
  const allowed=new Set(["search_securities","get_security_metrics","get_fundamental_overview","list_metric_history_dates","list_screener_metrics","get_dividend_history","get_my_news"]);
  const schemas=[];
  let cursor;
  for(let i=0;i<5;i++){
    const answer=await rpc("tools/list",cursor?{cursor}:{},token,init.sid,protocol);
    for(const t of answer.result.tools) if(allowed.has(t.name)) schemas.push({name:t.name,inputSchema:t.inputSchema});
    cursor=answer.result.nextCursor;
    if(!cursor) break;
  }
  if(new URL(req.url).pathname.endsWith('/research-news')) {
    const a=await rpc('tools/call',{name:'get_my_news',arguments:{limit:10}},token,init.sid,protocol);
    return json({result:a.result});
  }
  if(new URL(req.url).pathname.endsWith('/research-overview')) {
    const raw=await req.text();
    if(raw.length>1024) return msg("Bad request",400);
    const input=JSON.parse(raw);
    const ids=input.identifiers;
    if(!Array.isArray(ids)||ids.length<1||ids.length>3||new Set(ids).size!==ids.length||ids.some(x=>typeof x!=="string"||!/^[A-Z0-9]{1,16}$/.test(x))) return msg("Bad request",400);
    if(!schemas.some(s=>s.name==="get_fundamental_overview")) return msg("Overview unavailable",503);
    const results=[];
    for(const identifier of ids) {
      try {
        const a=await rpc("tools/call",{name:"get_fundamental_overview",arguments:{identifier:"MOEX:"+identifier}},token,init.sid,protocol);
        results.push({identifier,result:a.result});
      } catch { results.push({identifier,error:"provider_call_failed"}); }
    }
    return json({results});
  }
  if(new URL(req.url).pathname.endsWith('/research-batch')) {
    const raw=await req.text();
    if(raw.length>2048) return msg("Bad request",400);
    const input=JSON.parse(raw);
    const ids=input.identifiers, date=input.as_of_date;
    if(!Array.isArray(ids)||ids.length<1||ids.length>10||new Set(ids).size!==ids.length||ids.some(x=>typeof x!=="string"||!/^[A-Z0-9]{1,16}$/.test(x))||typeof date!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(date)) return msg("Bad request",400);
    const results=[];
    for(const identifier of ids) {
      try {
        const a=await rpc('tools/call',{name:'get_security_metrics',arguments:{identifier:'MOEX:'+identifier,as_of_date:date,metrics:['currency','revenue','net_income','total_assets','equity','net_debt','cfo','fcf','ebitda','roe','roa','evebitda']}},token,init.sid,protocol);
        results.push({identifier,date,result:a.result});
      } catch { results.push({identifier,date,error:'provider_call_failed'}); }
    }
    return json({results});
  }
  if(new URL(req.url).pathname.endsWith('/research-pilot')) {
    const results=[];
    for(const identifier of ['PHOR','YDEX']) for(const date of ['2024-12-30','2025-12-30','2026-06-30']) {
      try { const a=await rpc('tools/call',{name:'get_security_metrics',arguments:{identifier:'MOEX:'+identifier,as_of_date:date,metrics:['currency','revenue','net_income','total_assets','equity','net_debt','cfo','fcf','ebitda','roe','roa','evebitda']}},token,init.sid,protocol); results.push({identifier,date,result:a.result}); } catch { results.push({identifier,date,error:'provider_call_failed'}); }
    }
    return json({results});
  }
  if(new URL(req.url).pathname.endsWith('/research-catalog')) {
    const results=[];
    for(const [name,args] of [['list_metric_history_dates',{start_date:'2024-07-01'}],['list_screener_metrics',{search:'revenue'}],['list_screener_metrics',{search:'net_income'}],['list_screener_metrics',{search:'ebitda'}],['list_screener_metrics',{search:'fcf'}]] as [string,Record<string,string>][]) {
      const a=await rpc('tools/call',{name,arguments:args},token,init.sid,protocol);
      results.push({name,args,result:a.result});
    }
    return json({results});
  }
  return json({schemas});
}

async function refreshResearch(req:Request) {
  if(!(await admin(req))) return msg("Unauthorized",401);
  const raw=await req.text();
  if(raw.length>16000) return msg("Bad request",400);
  const input=JSON.parse(raw);
  const secret=textField(input.client_secret);
  const id="2d2f2e16-ca60-4278-931b-63df8a6f470f";
  const rows=await db("GET",{id:"eq."+id,phase:"eq.authorized",select:"id,sealed,updated_at",limit:"1"});
  if(rows.length!==1) return msg("Authorization unavailable",409);
  const row=rows[0], old=await unseal(id,"tokens",row.sealed);
  if(!(await equal(textField(input.client_id),textField(old.client_id)))) return msg("Client mismatch",400);
  const endpoint=trusted(textField(old.token_endpoint));
  const refresh=textField(old.refresh_token,16000);
  const expiry=Date.parse(old.obtained_at)+Number(old.expires_in)*1000;
  if(input.force!==true && typeof old.expires_in==="number" && Number.isFinite(expiry) && expiry>Date.now()+120000)
    return json({status:"still_valid"});
  const claim=await db("PATCH",{id:"eq."+id,phase:"eq.authorized",updated_at:"eq."+row.updated_at},{phase:"exchanging",updated_at:new Date().toISOString(),error_kind:"refresh_in_progress"});
  if(claim.length!==1) return msg("Refresh already claimed",409);
  try {
    const response=await fetch(endpoint,{method:"POST",redirect:"error",signal:AbortSignal.timeout(25000),headers:{"Content-Type":"application/x-www-form-urlencoded","Accept":"application/json"},body:new URLSearchParams({grant_type:"refresh_token",refresh_token:refresh,client_id:old.client_id,client_secret:secret,resource:MCP})});
    if(response.status!==200) throw Error("refresh_rejected");
    const t=await response.json();
    const access=textField(t.access_token,16000);
    if(t.token_type && String(t.token_type).toLowerCase()!=="bearer") throw Error("invalid_token_type");
    const next=await seal(id,"tokens",{...old,access_token:access,refresh_token:t.refresh_token===undefined?refresh:textField(t.refresh_token,16000),obtained_at:new Date().toISOString(),expires_in:typeof t.expires_in==="number"&&t.expires_in>0?t.expires_in:null});
    const saved=await setPhase(id,"exchanging",{phase:"authorized",sealed:next,error_kind:null},false);
    if(saved.length!==1) throw Error("refresh_storage_failed");
    return json({status:"refreshed"});
  } catch {
    // Do not retry an ambiguous rotation or erase the previous encrypted token.
    try { await setPhase(id,"exchanging",{error_kind:"refresh_outcome_unconfirmed"},false); } catch {}
    return json({status:"refresh_outcome_unconfirmed"},502);
  }
}

Deno.serve(async(req:Request)=>{
  try{
    const url=new URL(req.url);
    if(req.method==="POST"&&(url.pathname.endsWith("/finam-oauth/research-schema")||url.pathname.endsWith("/finam-oauth/research-pilot")||url.pathname.endsWith("/finam-oauth/research-catalog")||url.pathname.endsWith("/finam-oauth/research-batch")||url.pathname.endsWith("/finam-oauth/research-news")||url.pathname.endsWith("/finam-oauth/research-overview"))) return await researchSchema(req);
    if(req.method==="POST"&&url.pathname.endsWith("/finam-oauth/refresh-research")) return await refreshResearch(req);
    if(req.method==="POST"&&url.pathname.endsWith("/finam-oauth/prepare")) return await prepare(req);
    if(req.method==="GET"&&url.pathname.endsWith("/finam-oauth/start")) return await start(url);
    if(req.method==="GET"&&url.pathname.endsWith("/finam-oauth/callback")) return await callback(req,url);
    return msg("Not found",404);
  }catch{return msg("Request could not be completed.",500);}
});
