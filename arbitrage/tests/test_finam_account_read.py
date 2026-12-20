import unittest
from unittest.mock import patch,MagicMock
from decimal import Decimal as D
from arbitrage.finam_account_read import parse_account,parse_orders,read_account


def account():
    return dict(account_id="TEST",positions=[dict(symbol="SBER@MISX",quantity={"value":"-10"})],
        cash=[dict(currency_code="RUB",units="1000",nanos=500000000)],
        portfolio_mc=dict(available_cash={"value":"2000"},initial_margin={"value":"200"}))


class AccountReadTests(unittest.TestCase):
    def test_account_schema(self):
        r=parse_account(account(),"TEST")
        self.assertEqual(r["rub_cash"],D("1000.5"))
        self.assertEqual(r["positions"]["SBER@MISX"],D(-10))
        self.assertFalse(r["margin_verified"])
        self.assertTrue(r["positions_may_include_working_orders"])

    def test_wrong_account(self):
        with self.assertRaises(ValueError):
            parse_account(account(),"OTHER")

    def test_conflicting_alias(self):
        a=account()
        a["accountId"]="OTHER"
        with self.assertRaises(ValueError):
            parse_account(a,"TEST")

    def test_nonfinite_margin(self):
        a=account()
        a["portfolio_mc"]["initial_margin"]={"value":"NaN"}
        with self.assertRaises(ValueError):
            parse_account(a,"TEST")

    def test_forts(self):
        a=account()
        del a["portfolio_mc"]
        a["portfolioForts"]={"moneyReserved":{"value":"123"}}
        self.assertEqual(parse_account(a,"TEST")["margin"]["money_reserved"],D(123))

    def test_order_schema(self):
        o={"order_id":"1","status":"ORDER_STATUS_PENDING_CANCEL","order":{"account_id":"TEST"}}
        self.assertEqual(parse_orders({"orders":[o]},"TEST"),{"1":"ORDER_STATUS_PENDING_CANCEL"})
        with self.assertRaises(ValueError):
            parse_orders({"orders":[o,o]},"TEST")

    def test_empty_orders(self):
        self.assertEqual(parse_orders({},"TEST"),{})

    def test_get_only(self):
        with patch("arbitrage.finam_account_read.build_opener") as build:
            response=MagicMock()
            response.__enter__.return_value.read.return_value=b'{}'
            build.return_value.open.return_value=response
            for orders in (False,True):
                read_account("TEST","token",orders)
                req=build.return_value.open.call_args.args[0]
                self.assertEqual(req.get_method(),"GET")
                self.assertTrue(req.full_url.endswith("/TEST"+("/orders" if orders else "")))
                self.assertIsNone(req.data)
            with self.assertRaises(ValueError):
                read_account("../orders","token")
