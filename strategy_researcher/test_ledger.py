import tempfile,unittest,sqlite3
from datetime import datetime,timezone
from pathlib import Path
from dataclasses import asdict
from .registry import Hypothesis
from .ledger import Ledger

class LedgerTests(unittest.TestCase):
    def test_persistence_and_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'state.db'; ledger=Ledger(path)
            h=asdict(Hypothesis('relative_strength',20,100,2,'A momentum hypothesis'))
            ids=ledger.propose([h],'codex-json'); self.assertEqual(len(ids),1)
            self.assertEqual(Ledger(path).propose([h],'other source'),[])
            with ledger.connection() as c:
                with self.assertRaises(sqlite3.IntegrityError): c.execute('DELETE FROM hypotheses')
            payload={'research_only':True,'trade_enabled':False,'eligible_for_paper':False,'net':-0.01}
            one=ledger.record_screen(ids[0],'a'*64,payload); two=ledger.record_screen(ids[0],'a'*64,payload)
            self.assertEqual(one,two); self.assertEqual(ledger.summary()['screens'],1)
            with self.assertRaises(ValueError): ledger.record_screen(ids[0],'a'*64,dict(payload,trade_enabled=True))
            with self.assertRaises(sqlite3.IntegrityError): ledger.record_screen('not-known','a'*64,payload)
    def test_budget_across_restarts(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'state.db'; now=datetime(2026,12,26,tzinfo=timezone.utc)
            def h(i): return asdict(Hypothesis('relative_strength',20,i,2,'A momentum hypothesis'))
            Ledger(path).propose([h(i) for i in range(12)],'local',now)
            with self.assertRaises(ValueError): Ledger(path).propose([h(12)],'local',now)
            self.assertEqual(Ledger(path).summary()['hypotheses'],12)
