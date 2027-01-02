from unittest import TestCase
from unittest.mock import patch,Mock
import market_slot as m

class Market(TestCase):
    def setUp(self):
        self.now=m.p.stamp("2027-01-04T11:30:01+03:00")
        self.ids={"TEST"+str(i):"RU000000000"+str(i) for i in range(7)}
        self.rows=[dict(name=n[0],limit="200",remaining="27") for n in m.METHODS]
        self.age=self.now
        self.lot="10"
        self.calls=[]

    def send(self,path,token,secret):
        self.calls.append(path)
        if path=="/v1/sessions":
            return dict(token="dummy")
        if path=="/v1/usage":
            return dict(quotas=self.rows)
        t=path.split("/")[3].split("%")[0]
        symbol=t+"@MISX"
        if "/params?" in path:
            return dict(symbol=symbol,account_id="private-test",longable=dict(value="AVAILABLE",halted_days=0),
                        trade_lot_size=self.lot,is_tradable=True)
        if "assets/" in path:
            return dict(ticker=t,mic="MISX",type="EQUITIES",isin=self.ids[t],board="TQBR",
                        quote_currency="RUB",lot_size=dict(value="10"))
        at=self.age.isoformat()
        return dict(symbol=symbol,quote=dict(symbol=symbol,is_data_snapshot=False,timestamp=at,
                    bid_time=at,ask_time=at,bid=dict(value="100"),ask=dict(value="100.2"),
                    bid_size=dict(value="2"),ask_size=dict(value="3")))

    def run_mock(self,claim=None):
        with patch.object(m,"source",return_value=(self.ids,1)),patch.object(m.p,"newest",return_value=1), \
             patch.object(m,"claim",side_effect=claim),patch.object(m.time,"sleep"), \
             patch.dict(m.os.environ,FINAM_ACCOUNT_ID="private-test",FINAM_API_SECRET="test"):
            return m.execute("jan4-read-only",lambda:self.now,self.send)

    def test_calendar_before_source(self):
        with patch.object(m,"source") as src:
            for day in (2,3,5):
                self.assertEqual(m.execute("jan4-read-only",lambda:self.now.replace(day=day),self.send)["calls"],0)
            src.assert_not_called()
        self.assertFalse(self.calls)

    def test_expired_before_auth(self):
        with patch.object(m,"history",return_value=({},[],{})),patch.object(m.p,"verified",return_value=(self.now,{}, {},None,{})), \
             patch.object(m.p,"oldest",return_value=self.now-321*m.d.MIN):
            self.assertEqual(m.execute("jan4-read-only",lambda:self.now,self.send)["reason"],"history_or_source")
        self.assertFalse(self.calls)

    def test_23(self):
        out=self.run_mock()
        self.assertEqual((out["calls"],out["quotes"],out["admissions"]),(23,7,0))
        self.assertEqual(m.units(2,10),20)
        self.assertNotIn("private-test",str(out))
        self.assertEqual(len(set(self.calls)),23)

    def test_missing(self):
        self.rows.pop()
        self.assertEqual(self.run_mock()["calls"],2)

    def test_duplicate_quota(self):
        self.rows.append(self.rows[0])
        self.assertEqual(self.run_mock()["calls"],2)

    def test_low(self):
        self.rows[1]["remaining"]="26"
        self.assertEqual(self.run_mock()["calls"],2)

    def test_duplicate(self):
        self.assertEqual(self.run_mock(FileExistsError())["calls"],0)

    def test_lot(self):
        self.lot="1"
        self.assertEqual(self.run_mock()["calls"],4)

    def test_stale(self):
        self.age-=3*m.d.MIN
        self.assertEqual(self.run_mock()["calls"],17)

    def test_stop(self):
        self.send=Mock(side_effect=[dict(token="dummy"),dict(quotas=self.rows),ValueError("429")])
        self.assertEqual(self.run_mock()["calls"],3)

    def test_forbidden(self):
        with self.assertRaises(ValueError):
            m.wire("/v1/accounts/private-test/orders","dummy",None)

    def test_listing_delta(self):
        import json
        from pathlib import Path
        cp=json.loads(Path("pinned/portfolio_engine/data/public_research_checkpoint_2026_12_20.json").read_bytes())
        items=cp["identity"]["instruments"]
        sample=[i["secid"] for i in items if i["boardid"]=="TQBR"][:8]
        watch={(str(j),t):"diagnostic_analysis" for j,t in enumerate(sample[:7])}
        listing=dict(added=[],removed=[sample[-1]],changed_identity_or_listing=[],
                     shares=len(items)-1,unchanged=len(items)-1,universe_requires_reconciliation=True)
        packet=dict(rows=[dict(issuer_key=k,tickers=[t]) for k,t in watch],
                    sources=dict(news=dict(coverage={t:{} for t in sample}),listing=listing))
        self.assertEqual(len(m.mapping(packet,watch)),7)
        listing["removed"]=[sample[0]]
        with self.assertRaises(ValueError):
            m.mapping(packet,watch)
