"""Restart-safe forward quote-mark observation. Never routes broker orders.

One independent hypothetical ticket per strategy at a time; normalized one-share
returns are indicative, not a portfolio or executable fills. Entry/exit use actual
fresh asks/bids observed in the preregistered opening window. No missed fill repair.
"""
from datetime import datetime
import hashlib,json,math,sqlite3
from .ledger import Ledger,canonical,utc_stamp
from .registry import Hypothesis
from .finam import timestamp

MAX_ACTIVE=5
MODELED_FEE_BP=30

class Paper:
    def __init__(self,path):
        self.ledger=Ledger(path)
        with self.ledger.connection() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS forward_candidates(id TEXT PRIMARY KEY, first_seen TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(day TEXT PRIMARY KEY, claimed_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS observations(ticket TEXT NOT NULL, kind TEXT NOT NULL, hypothesis TEXT NOT NULL REFERENCES forward_candidates(id), symbol TEXT NOT NULL, day TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(ticket,kind));
            CREATE TRIGGER IF NOT EXISTS candidate_update BEFORE UPDATE ON forward_candidates BEGIN SELECT RAISE(ABORT,'immutable candidate'); END;
            CREATE TRIGGER IF NOT EXISTS candidate_delete BEFORE DELETE ON forward_candidates BEGIN SELECT RAISE(ABORT,'immutable candidate'); END;
            CREATE TRIGGER IF NOT EXISTS observation_update BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'immutable observation'); END;
            CREATE TRIGGER IF NOT EXISTS observation_delete BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT,'immutable observation'); END;
            ''')
    def claim(self,day,now):
        with self.ledger.connection() as c:
            return c.execute('INSERT OR IGNORE INTO sessions VALUES(?,?)',(day,utc_stamp(now))).rowcount==1
    def ingest_manifest(self,manifest,now):
        if manifest.get('schema')!=1 or manifest.get('trade_enabled') is not False or manifest.get('research_only') is not True: raise ValueError('invalid manifest')
        candidates=manifest.get('candidates')
        if not isinstance(candidates,list) or len(candidates)>MAX_ACTIVE:raise ValueError('candidate cap')
        prepared={}
        for r in candidates:
            if r.get('triage')!='FORWARD_DATA_COLLECTION_CANDIDATE' or r.get('verified_edge') is not False:raise ValueError('invalid candidate eligibility')
            h=Hypothesis(**r['rules']); proof=r['evidence_sha256']
            if r['id']!=h.id or not isinstance(proof,str) or len(proof)!=64 or any(c not in '0123456789abcdef' for c in proof):raise ValueError('bad candidate fingerprint')
            if timestamp(r['registered_at'])>now:raise ValueError('future registration')
            if h.id in prepared:raise ValueError('duplicate candidate')
            prepared[h.id]=r
        with self.ledger.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            for id,r in prepared.items():
                c.execute('INSERT OR IGNORE INTO forward_candidates VALUES(?,?,?)',(id,utc_stamp(now),canonical(r)))
                stored=c.execute('SELECT payload FROM forward_candidates WHERE id=?',(id,)).fetchone()[0]
                if stored!=canonical(r):raise ValueError('candidate revision not allowed; use a new version')
            c.commit()
        return list(prepared)
    def eligible(self,ids,prior_open):
        result={}
        with self.ledger.connection() as c:
            for id in ids:
                row=c.execute('SELECT first_seen,payload FROM forward_candidates WHERE id=?',(id,)).fetchone()
                if row and timestamp(row[0])<=prior_open:
                    r=json.loads(row[1]);
                    if timestamp(r['registered_at'])<=prior_open: result[id]=Hypothesis(**r['rules'])
        return result
    def active(self):
        with self.ledger.connection() as c:
            rows=c.execute("SELECT e.ticket,e.hypothesis,e.symbol,e.day,e.payload FROM observations e WHERE e.kind='ENTRY' AND NOT EXISTS(SELECT 1 FROM observations x WHERE x.ticket=e.ticket AND x.kind='EXIT') ORDER BY e.ticket").fetchall()
            return [{'ticket':a,'hypothesis':b,'symbol':s,'day':d,'payload':json.loads(p)} for a,b,s,d,p in rows]
    def enter(self,id,symbol,day,due,quote,decision_at,now,*,prior_open,window_start,window_end):
        if id not in self.eligible([id],prior_open):raise ValueError('not preregistered before prior session')
        if not window_start <= now < window_end or timestamp(quote['received_at'])<window_start:raise ValueError('missed entry window')
        self._validate_quote(quote,symbol,now,decision_at)
        if due<=day:raise ValueError('exit due after entry day')
        ticket=hashlib.sha256(canonical([id,day]).encode()).hexdigest()
        payload={'quote':quote,'due':due,'decision_at':utc_stamp(decision_at),'fee_bp_each_side':MODELED_FEE_BP,'indicative_only':True,'trade_enabled':False}
        with self.ledger.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            pending=c.execute("SELECT count(*) FROM observations e WHERE e.hypothesis=? AND e.kind='ENTRY' AND NOT EXISTS(SELECT 1 FROM observations x WHERE x.ticket=e.ticket AND x.kind='EXIT')",(id,)).fetchone()[0]
            total=c.execute("SELECT count(*) FROM observations e WHERE e.kind='ENTRY' AND NOT EXISTS(SELECT 1 FROM observations x WHERE x.ticket=e.ticket AND x.kind='EXIT')").fetchone()[0]
            if pending or total>=MAX_ACTIVE:return False
            inserted=c.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)',(ticket,'ENTRY',id,symbol,day,canonical(payload))).rowcount
            c.commit();return inserted==1
    @staticmethod
    def _validate_quote(q,symbol,now,decision_at=None):
        if q.get('symbol')!=symbol:raise ValueError('incorrect quote symbol')
        if not all(isinstance(q.get(k),(float,int)) and math.isfinite(q[k]) and q[k]>0 for k in ('ask','bid','ask_size','bid_size')) or q['bid']>q['ask']:raise ValueError('incorrect quote prices')
        receive=timestamp(q['received_at']);times=[timestamp(q[k]) for k in ('quote_time','ask_time','bid_time')]
        if not 0<=(now-receive).total_seconds()<=10 or any(not 0<=(receive-t).total_seconds()<=30 for t in times):raise ValueError('stale or future observation')
        if decision_at is not None and (receive<decision_at or min(times)<decision_at):raise ValueError('observed before decision')
    def close(self,t,day,quote,now,*,window_start,window_end):
        if not window_start <= now < window_end or timestamp(quote['received_at'])<window_start:raise ValueError('missed exit window')
        if day!=t['payload']['due']:raise ValueError('not due; no hindsight close')
        self._validate_quote(quote,t['symbol'],now)
        entry=t['payload']['quote']['ask'];fee=t['payload']['fee_bp_each_side']/10000
        result={'quote':quote,'gross_return':quote['bid']/entry-1,'net_return':quote['bid']*(1-fee)/(entry*(1+fee))-1,'indicative_only':True,'trade_enabled':False}
        with self.ledger.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT 1 FROM observations WHERE ticket=? AND kind='UNRESOLVED'",(t['ticket'],)).fetchone():raise ValueError('unresolved ticket may not later be backfilled')
            inserted=c.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)',(t['ticket'],'EXIT',t['hypothesis'],t['symbol'],day,canonical(result))).rowcount
            c.commit();return result if inserted else None
    def unresolved(self,t,day,reason):
        with self.ledger.connection() as c:
            c.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?)',(t['ticket'],'UNRESOLVED',t['hypothesis'],t['symbol'],day,canonical({'reason':reason,'trade_enabled':False})))
    def summary(self):
        with self.ledger.connection() as c:
            counts=dict(c.execute('SELECT kind,count(*) FROM observations GROUP BY kind').fetchall())
            results=[json.loads(r[0])['net_return'] for r in c.execute("SELECT payload FROM observations WHERE kind='EXIT'")]
            return {'counts':counts,'closed_quote_marks':len(results),'mean_net_return':sum(results)/len(results) if results else None,'active_or_unresolved':len(self.active()),'trade_enabled':False}
