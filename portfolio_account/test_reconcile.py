import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
import reconcile as r


class Check(unittest.TestCase):
    def setUp(self):
        self.env = dict(FINAM_ACCOUNT_ID="demo01",FINAM_API_SECRET="secret-canary")
        self.details = dict(account_ids=["demo01"],readonly=True)
        self.book = dict(account_id="demo01", cash=[dict(currency_code="RUB",units="10000",nanos=0)],
                         positions=[],portfolio_mc=dict(available_cash=dict(value="20000")))
        self.page = dict(orders=[])
        self.calls = []

    def mock(self,path,**kw):
        self.calls.append(path)
        return {"/v1/sessions":dict(token="jwt-canary"),"/v1/sessions/details":self.details,
                "/v1/accounts/demo01":self.book,"/v1/accounts/demo01/orders":self.page}[path]

    def run_probe(self,code=2):
        buf=io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(r.main(self.env,self.mock),code)
        self.assertEqual(json.loads(buf.getvalue()),dict(access="PASS" if not code else "UNKNOWN",
                                                        planning="BLOCKED",draft=False))

    def test_no_fallback(self):
        for value in ("",None,"../x"," demo01"):
            self.env["FINAM_ACCOUNT_ID"]=value
            self.run_probe()
        self.assertFalse(self.calls)

    def test_selection(self):
        for ids in (["demo01","demo01"],["different"],[],["demo01","a","a"]):
            self.details["account_ids"]=ids
            self.run_probe()
        self.assertEqual(len(self.calls),8)

    def test_response(self):
        self.book["account_id"]="different"
        self.run_probe()
        self.assertEqual(len(self.calls),3)

    def test_repeat_and_redaction(self):
        self.details["account_ids"].append("other")
        for _ in range(2):
            self.run_probe(0)
        self.assertEqual(len(self.calls),8)
        self.mock=lambda *a,**kw: (_ for _ in ()).throw(RuntimeError("secret-canary"))
        self.run_probe()

    def private(self):
        result=r.inspect(self.env,self.mock)
        for key in ("owner_binding","holdings_complete","orders_complete","own_settled_available"):
            self.assertEqual(result[key],"UNKNOWN")
        self.assertFalse(result["draft"])
        return result

    def test_missing(self):
        del self.details["readonly"]
        del self.book["positions"]
        out=self.private()
        self.assertEqual(out["position_shape"],"UNKNOWN")
        self.assertEqual(out["readonly_attested"],"UNKNOWN")
        self.assertEqual(out["order_shape"],"PASS")
        self.book["positions"]=[dict(symbol="TEST@MISX",quantity=dict(value="0.5"))]
        self.assertEqual(self.private()["position_shape"],"UNKNOWN")

    def test_cash(self):
        row=self.book["cash"][0]
        for items in ([],[row,row],[dict(row,currency_code="USD")],[dict(row,nanos=True)],
                      [dict(row,units="NaN")]):
            self.book["cash"]=items
            self.assertEqual(self.private()["cash_shape"],"UNKNOWN")

    def test_incomplete(self):
        for page in ({"orders":[],"has_more":True},{"orders":[],"extra":1},{"orders":[{}]*100}):
            self.page=page
            self.assertEqual(self.private()["order_shape"],"UNKNOWN")
        self.page={}
        self.run_probe()

    def test_partial(self):
        q=lambda n:dict(value=str(n))
        order=dict(account_id="demo01",symbol="TEST@MISX",type="ORDER_TYPE_LIMIT",side="SIDE_BUY",quantity=q(10))
        self.page["orders"]=[dict(order_id="x",order=order,status="ORDER_STATUS_PARTIALLY_FILLED",
                          initial_quantity=q(10),executed_quantity=q(3),remaining_quantity=q(7))]
        self.assertEqual(self.private()["order_shape"],"PASS")
        order["account_id"]="other"
        self.assertEqual(self.private()["order_shape"],"UNKNOWN")

    @patch.object(r,"HTTPSConnection")
    def test_transport(self,conn):
        response=conn.return_value.getresponse.return_value
        response.status=200
        response.read.return_value=b'{}'
        r.request("/v1/accounts/demo01/orders",bearer="mock")
        self.assertEqual(conn.return_value.request.call_args.args[0],"GET")
        for path in ("/v1/orders","/v1/accounts/demo01/orders/x","https://invalid"):
            with self.assertRaises(ValueError):
                r.request(path,bearer="mock")
        self.assertEqual(conn.call_count,1)
