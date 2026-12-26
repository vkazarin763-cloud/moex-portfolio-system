"""Append-only research queue; standard library SQLite, no broker credentials."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from .registry import register, MAX_BATCH


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def utc_stamp(now):
    if now.tzinfo is None: raise ValueError('timezone required')
    return now.astimezone(timezone.utc).isoformat(timespec='microseconds')


class Ledger:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as c:
            c.executescript('''
                CREATE TABLE IF NOT EXISTS hypotheses(id TEXT PRIMARY KEY, registered_at TEXT NOT NULL, provenance TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS screens(id TEXT PRIMARY KEY, hypothesis_id TEXT NOT NULL REFERENCES hypotheses(id), recorded_at TEXT NOT NULL, archive_sha256 TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS hypotheses_update BEFORE UPDATE ON hypotheses BEGIN SELECT RAISE(ABORT,'immutable hypothesis'); END;
                CREATE TRIGGER IF NOT EXISTS hypotheses_delete BEFORE DELETE ON hypotheses BEGIN SELECT RAISE(ABORT,'immutable hypothesis'); END;
                CREATE TRIGGER IF NOT EXISTS screens_update BEFORE UPDATE ON screens BEGIN SELECT RAISE(ABORT,'immutable screen'); END;
                CREATE TRIGGER IF NOT EXISTS screens_delete BEFORE DELETE ON screens BEGIN SELECT RAISE(ABORT,'immutable screen'); END;
            ''')
    @contextmanager
    def connection(self):
        c=sqlite3.connect(self.path,timeout=5,isolation_level=None)
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA busy_timeout=5000')
        try: yield c
        finally: c.close()
    def propose(self,proposals,provenance,now=None):
        if not isinstance(provenance,str) or not 1<=len(provenance.strip())<=200: raise ValueError('provenance required')
        stamp=utc_stamp(now or datetime.now(timezone.utc))
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            existing=[r[0] for r in c.execute('SELECT id FROM hypotheses')]
            new=register(proposals,stamp,existing)
            count=c.execute('SELECT count(*) FROM hypotheses WHERE substr(registered_at,1,10)=?',(stamp[:10],)).fetchone()[0]
            if count+len(new)>MAX_BATCH: raise ValueError('daily registry budget exceeded')
            for r in new:
                c.execute('INSERT INTO hypotheses VALUES(?,?,?,?)',(r['id'],stamp,provenance,canonical(r)))
            c.commit()
            return [r['id'] for r in new]
    def record_screen(self,hypothesis_id,archive_sha256,payload,now=None):
        if len(archive_sha256)!=64 or any(c not in '0123456789abcdef' for c in archive_sha256): raise ValueError('invalid archive fingerprint')
        if payload.get('research_only') is not True or payload.get('trade_enabled') is not False or payload.get('eligible_for_paper') is not False: raise ValueError('historical results must not promote a strategy')
        body=canonical(payload); key=hashlib.sha256(canonical([hypothesis_id,archive_sha256,payload]).encode()).hexdigest()
        stamp=utc_stamp(now or datetime.now(timezone.utc))
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('INSERT OR IGNORE INTO screens VALUES(?,?,?,?,?)',(key,hypothesis_id,stamp,archive_sha256,body))
            c.commit()
        return key
    def summary(self):
        with self.connection() as c:
            return {'research_only':True,'trade_enabled':False,'hypotheses':c.execute('SELECT count(*) FROM hypotheses').fetchone()[0], 'screens':c.execute('SELECT count(*) FROM screens').fetchone()[0]}
