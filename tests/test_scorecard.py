import tempfile
import unittest
from pathlib import Path
from copy import deepcopy

from portfolio_engine.fundamentals import forecast_scorecard as s


def cohort(base="101", naive="110", recent="112", count=12):
    pairs = []
    for year in range(2030,2030+count):
        row = dict(source="simulation",kind="future_period",base=base,low="80",high="120",
                   baselines=dict(seasonal=naive,recent=recent), registered=f"{year-1}-12-26T10:00:00Z",
                   target=s.market.target("TEST","output","group","kt",None,f"{year}-01-01",f"{year}-03-31"))
        pairs.append((row,s.measure(row,"100")))
    return pairs


class Gate(unittest.TestCase):
    def test_threshold(self):
        self.assertEqual(s.review([])["status"],"insufficient")
        self.assertEqual(s.review(cohort(count=11))["status"],"insufficient")
        self.assertEqual(s.review(cohort())["status"],"review_candidate")
        self.assertEqual(s.review(cohort(base="150"))["status"],"no_advantage")
        self.assertEqual(s.review(cohort(recent="101"))["status"],"no_advantage")

    def test_zero(self):
        r=s.review(cohort(naive="100"))
        self.assertIsNone(r["skill"]["seasonal"])
        self.assertEqual(r["status"],"no_advantage")

    def test_repeated(self):
        with self.assertRaises(ValueError):
            s.review(cohort()[:1]*12)

    def test_mixed(self):
        for key in ("scope","currency","unit","metric","ticker"):
            pairs=cohort()
            pairs[0][0]["target"][key]="OTHER"
            with self.assertRaises(ValueError):
                s.review(pairs)


class Intake(unittest.TestCase):
    def setUp(self):
        self.m=s.manifest()
        self.raw=("20.01.2027 ПАО Сбербанк по РПБУ за 12 месяцев 2026 года млрд руб "
                  "12М 2026 (без учета СПОД) декабрь 2026 (без учета СПОД) "
                  "Чистая прибыль 1 976,6 140,0 0%").encode()
        self.now=s.parse_clock("2027-01-21T15:00:00Z")
        target=next(r["target"] for r in self.m.values() if r["local"]=="december_nowcast")
        self.a=dict(pin=s.sb.PIN,target=target,first_release=True,same_basis=True,revision=0,
                    locator="synthetic row",published="2027-01-20T16:00:00Z",observed="2027-01-21T14:00:00Z",
                    url="https://www.e-disclosure.ru/portal/event.aspx?EventId=synthetic",
                    value="140",sha256=s.sha256(self.raw).hexdigest())

    def test_empty(self):
        r=s.summary(self.m,[])
        self.assertEqual((r["registered"],r["future"],r["nowcasts"],r["scored"]),(9,5,4,0))
        self.assertFalse(r["change_weights"] or r["trading"] or r["review_candidates"])

    def test_receipt(self):
        row=s.receipt(self.m,[],self.a,self.raw,self.now)
        self.assertEqual(row["score"]["absolute_error"],"1.2598")
        self.assertTrue(row["score"]["inside"])
        self.assertEqual(len(row["score"]["naive_errors"]),2)
        with self.assertRaises(ValueError):
            s.receipt(self.m,[row],self.a,self.raw,self.now)

    def test_replay(self):
        row=s.receipt(self.m,[],self.a,self.raw,self.now)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"documents").mkdir()
            (root/"documents"/self.a["sha256"]).write_bytes(self.raw)
            path=root/"receipts"/"000001.json"
            s.atomic_new(path,row)
            self.assertEqual(s.replay(root,self.m,self.now),[row])
            with self.assertRaises(ValueError):
                s.atomic_new(path,row)
            path.write_text(s.nv.canonical(dict(row,hash="tampered")))
            with self.assertRaises(ValueError):
                s.replay(root,self.m,self.now)

    def test_unknown_and_revised(self):
        for k,v in [("revision",1),("revision",False),("value",None),("value","141"),
                    ("same_basis",False),("first_release",False),("pin","bad"),("locator",""),
                    ("published","2026-12-20T00:00:00Z"),("observed","2027-01-22T00:00:00Z")]:
            with self.assertRaises(ValueError):
                s.receipt(self.m,[],dict(self.a,**{k:v}),self.raw,self.now)

    def test_historical(self):
        past=s.market.data()[0]["target"]
        with self.assertRaises(ValueError):
            s.receipt(self.m,[],dict(self.a,target=past),self.raw,self.now)

    def test_dimensions(self):
        for key in ("unit","scope","currency","end"):
            a=deepcopy(self.a)
            a["target"][key]="bad"
            with self.assertRaises(ValueError):
                s.receipt(self.m,[],a,self.raw,self.now)

    def test_linked_results(self):
        first=s.receipt(self.m,[],self.a,self.raw,self.now)
        t=next(r["target"] for r in self.m.values() if r["local"]=="FY_nowcast")
        annual=dict(self.a,target=t,value="1976.6")
        second=s.receipt(self.m,[first],annual,self.raw,self.now)
        r=s.summary(self.m,[first,second])
        self.assertEqual((r["unique_publications"],r["scored"],len(r["groups"])),(1,2,2))
        self.assertEqual(r["review_candidates"],0)
        with self.assertRaises(ValueError):
            s.receipt(self.m,[first],annual,self.raw,s.parse_clock("2027-01-21T14:30:00Z"))

    def test_primary_nvtk(self):
        html = ("новатэк предварительные производственные показатели за 12 месяцев 2026 года "
                "москва, 20 января 2027 года "+s.nv.TABLE+" "+s.nv.LABEL+" 695,0 673 3,3%").encode()
        target=next(r["target"] for r in self.m.values() if r["local"]=="FY2026_nowcast")
        actual=dict(self.a,pin=s.nv.PIN,target=target, value="695",
                    url="https://www.novatek.ru/ru/investors/events/?id_4=99999",
                    release_id="99999",sha256=s.sha256(html).hexdigest())
        out=s.receipt(self.m,[],actual,html,self.now)
        self.assertEqual(out["score"]["absolute_error"],"0.0717")
        self.assertEqual(out["score"]["naive_errors"]["seasonal"],"5.7")
        with self.assertRaises(ValueError):
            s.receipt(self.m,[],dict(actual,value="700"),html,self.now)

    def test_domrf(self):
        html="20.01.2027 ДОМ.РФ МСФО 2026 Чистая прибыль 117 000".encode()
        target=next(r["target"] for r in self.m.values() if r["source"]=="DOMRF")
        actual=dict(self.a,pin=s.market.DOM_PIN,target=target,value="117000",sha256=s.sha256(html).hexdigest())
        out=s.receipt(self.m,[],actual,html,self.now)
        self.assertEqual(out["score"]["absolute_error"],"490.5")
        self.assertEqual(out["score"]["naive_errors"],{"seasonal":"382"})

    def test_v2(self):
        row=next(r for r in self.m.values() if r["target"]["ticker"]=="YDEX")
        html=b"reviewed synthetic test document 2027 GTV 1300"
        actual=dict(self.a,target=row["target"],pin=s.v2.PIN,value="1300",
                    sha256=s.sha256(html).hexdigest(),url="https://ir.yandex.ru/synthetic",
                    published="2027-10-21T15:00:00Z",observed="2027-10-22T15:00:00Z")
        out=s.receipt(self.m,[],actual,html,s.parse_clock(actual["observed"]))
        self.assertEqual(out["score"]["naive_errors"],{"flat":"32.2"})
