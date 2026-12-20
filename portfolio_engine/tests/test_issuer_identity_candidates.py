import unittest
from portfolio_engine.data.issuer_identity_candidates import reconcile, discover

def share(t, isin):
    return {"secid":t,"isin":isin,"boardid":"TQBR","listlevel":1}
def entry(t, isin, inn="7707083893", eid=484):
    return {"secid":t,"isin":isin,"emitent_inn":inn,"emitent_id":eid,"emitent_title":"Example","primary_boardid":"TQBR"}
class IdentityTests(unittest.TestCase):
    def test_share_classes_grouped(self):
        rows,groups=reconcile([share("A","X"),share("AP","Y")],[entry("A","X"),entry("AP","Y")])
        self.assertEqual(len(groups),1)
        self.assertEqual(groups[0]["tickers"],["A","AP"])
    def test_no_fuzzy_or_missing_isin(self):
        rows,groups=reconcile([share("A","X"),share("AP",None)],[entry("A","Y"),entry("AP",None)])
        self.assertEqual(groups,[])
        self.assertTrue(all(r["reason"]=="missing_exact_match" for r in rows))
    def test_conflicting_identifiers(self):
        rows,groups=reconcile([share("A","X"),share("AP","Y")],[entry("A","X"),entry("AP","Y",eid=485)])
        self.assertEqual(groups,[])
        self.assertTrue(all(r["reason"]=="conflicting_issuer_identifiers" for r in rows))
    def test_ambiguous_directory(self):
        rows,groups=reconcile([share("A","X")],[entry("A","X"),entry("A","X",eid=485)])
        self.assertEqual(groups,[])
        self.assertEqual(rows[0]["reason"],"ambiguous_exact_match")
    def test_invalid_inn(self):
        rows,groups=reconcile([share("A","X")],[entry("A","X",inn="7707083894")])
        self.assertEqual(groups,[])
    def test_repeated_page_detected(self):
        class Client:
            def _get(self,path,params):
                return {"securities":{"columns":["secid","isin"],"data":[["A","X"]]}}
        rows,complete,reason=discover(Client())
        self.assertFalse(complete)
        self.assertEqual(reason,"repeated_page")
if __name__=="__main__":
    unittest.main()
