"""Bounded read-only market-data adapter. No accounts/orders; no credentials in logs.
Official contract: FinamWeb/finam-trade-api marketdata_service.proto (QuoteResponse,
BarsResponse, Quote.bid_time/ask_time). Unknown fields/absent timestamps fail closed.
"""
from datetime import datetime,timedelta,timezone
import json, math, re, urllib.request, urllib.error, urllib.parse
from .screen import Bar

MSK=timezone(timedelta(hours=3))
SYMBOL_RE=re.compile(r'^[A-Z0-9]{2,12}@MISX$')

class DataError(RuntimeError): pass


def timestamp(s):
    if not isinstance(s,str): raise ValueError('timestamp missing')
    t=datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('timezone required')
    return t.astimezone(timezone.utc)


def number(obj):
    if not isinstance(obj,dict) or not isinstance(obj.get('value'),str): raise ValueError('invalid decimal wrapper')
    v=float(obj['value'])
    if not math.isfinite(v): raise ValueError('nonfinite value')
    return v


def parse_bars(response,symbol,previous_day,now):
    if response.get('symbol')!=symbol or not isinstance(response.get('bars'),list): raise ValueError('wrong bar response')
    out=[]; seen=set()
    for x in response['bars']:
        t=timestamp(x['timestamp']); day=t.astimezone(MSK).date().isoformat()
        if t>now: raise ValueError('future candle')
        if day>previous_day: continue  # never today's partial candle
        if day in seen: raise ValueError('duplicate D1 session')
        seen.add(day)
        out.append(Bar(day,*(number(x[k]) for k in ('open','high','low','close','volume'))))
    out.sort(key=lambda b:b.day)
    if not out or out[-1].day!=previous_day: raise ValueError('prior session missing: exchange-day mapping unverified')
    return out


def parse_quote(response,symbol,received,window_start,window_end):
    if response.get('symbol')!=symbol: raise ValueError('wrong quote response')
    q=response['quote']
    if q.get('symbol')!=symbol: raise ValueError('wrong quote instrument')
    if not window_start <= received < window_end: raise ValueError('missed observation window')
    ask,bid=number(q['ask']),number(q['bid'])
    sizes=(number(q['ask_size']),number(q['bid_size']))
    if not 0<bid<=ask or min(sizes)<=0 or (ask-bid)/bid>0.005: raise ValueError('invalid/thin/wide book')
    times=[timestamp(q[k]) for k in ('timestamp','ask_time','bid_time')]
    if any(t < window_start or not 0 <= (received-t).total_seconds() <= 30 for t in times): raise ValueError('stale or future quote/side timestamp')
    return {'symbol':symbol,'ask':ask,'bid':bid,'ask_size':sizes[0],'bid_size':sizes[1],
            'quote_time':times[0].isoformat(),'ask_time':times[1].isoformat(),'bid_time':times[2].isoformat(),'received_at':received.isoformat()}

class Finam:
    def __init__(self, secret, opener=None):
        if not secret:raise DataError('Finam market-data secret missing')
        self.secret=secret; self.token=None; self.opener=opener or urllib.request.build_opener(NoRedirect())
    def _json(self,path,body=None):
        if not path.startswith('/v1/'):raise ValueError('bad API path')
        headers={'Accept':'application/json'}
        if self.token: headers['Authorization']='Bearer '+self.token
        if body is not None: headers['Content-Type']='application/json'
        req=urllib.request.Request('https://api.finam.ru'+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with self.opener.open(req,timeout=8) as r:
                data=r.read(3_000_001)
            if len(data)>3_000_000: raise DataError('response too large')
            result=json.loads(data)
        except urllib.error.HTTPError as e: raise DataError('HTTP '+str(e.code)) from None
        except (urllib.error.URLError,TimeoutError,ValueError,OSError) as e: raise DataError(type(e).__name__) from None
        if not isinstance(result,dict):raise DataError('invalid response')
        return result
    def connect(self):
        r=self._json('/v1/sessions',{'secret':self.secret});token=r.get('token')
        if not isinstance(token,str) or not token:raise DataError('missing token')
        self.token=token
    def quota(self):
        r=self._json('/v1/usage'); items=r.get('quotas')
        if not isinstance(items,list):raise DataError('quota unavailable')
        quotas={}
        for q in items:
            name=q.get('name') if isinstance(q,dict) else None
            if not isinstance(name,str) or not name or name in quotas:
                raise DataError('invalid or duplicate quota')
            value=q.get('remaining')
            if isinstance(value,str) and re.fullmatch(r'[0-9]{1,20}',value):
                value=int(value)
            if type(value) is not int or value<0:
                raise DataError('invalid quota remaining')
            quotas[name]=value
        return quotas
    def bars(self,symbol,now):
        if not self.token or not SYMBOL_RE.fullmatch(symbol):raise DataError('invalid request')
        query=urllib.parse.urlencode({'timeframe':'TIME_FRAME_D','interval.start_time':(now-timedelta(days=260)).isoformat(),'interval.end_time':now.isoformat()})
        return self._json('/v1/instruments/'+symbol+'/bars?'+query)
    def quote(self,symbol):
        if not self.token or not SYMBOL_RE.fullmatch(symbol):raise DataError('invalid request')
        return self._json('/v1/instruments/'+symbol+'/quotes/latest')

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None
