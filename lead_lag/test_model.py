import math, random, unittest
from .model import Book, Quotes, Trial, discover

L="GAZPF@RTSX"; F="GAZP@MISX"
def book(p,t=0):
    return Book(p*.99999,p*1.00001,t,t)

class LeadLagTests(unittest.TestCase):
    def test_partial_time_conflict_stale_and_future(self):
        q=Quotes()
        q.update(F,100,100,{"bid":99,"bid_time":100})
        self.assertEqual(q.snapshot(100),{})
        q.update(F,101,101,{"ask":100,"ask_time":101})
        self.assertIn(F,q.snapshot(101))
        q.update(F,102,102,{"ask":101,"ask_time":101}) # conflicting same-time
        self.assertNotIn(F,q.snapshot(102))
        q.update(F,103,103,{"ask":100,"ask_time":103})
        self.assertIn(F,q.snapshot(103))
        self.assertNotIn(F,q.snapshot(106)) # aged bid
        q.update(F,104,104,{"bid":99,"bid_time":105}) # future
        self.assertNotIn(F,q.snapshot(104))
    def test_discovers_synthetic_lag_only_from_calibration(self):
        r=random.Random(12)
        shocks=[r.choice((-1,1))*.008 for _ in range(90)]
        a=b=100
        trial=Trial(40)
        for i in range(80):
            a*=math.exp(shocks[i])
            if i: b*=math.exp(shocks[i-1])
            trial.append({L:book(a),F:book(b)})
        out=trial.summary()
        self.assertTrue(any(m["leader"]==L and m["follower"]==F and m["lag"]==1 for m in out["models"]))
        self.assertEqual(out["holdout_samples"],40)
        self.assertGreater(out["closed"],0)
        self.assertGreater(out["positive"],0)
        self.assertFalse(out["trading_enabled"])
    def test_gap_cancels_paper(self):
        t=Trial(1); t.append({F:book(100)})
        t.active[F]=dict(follower=F,leader=L,direction="LONG",due=3,entry=100,opened=0)
        t.append({})
        self.assertEqual(t.summary()["unresolved"],1)
        self.assertEqual(t.summary()["closed"],0)
    def test_no_model_constant_or_insufficient(self):
        self.assertEqual(discover([{F:book(100),L:book(100)}]*40),[])
        self.assertEqual(discover([{F:book(100),L:book(100)}]*4),[])
if __name__=="__main__": unittest.main()
