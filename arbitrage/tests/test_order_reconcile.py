import unittest
from unittest.mock import patch,MagicMock
from arbitrage.order_reconcile import ExpectedOrder,inspect,assess,read_order


def expected():
    return ExpectedOrder("TEST","ORD1","client1","SBER@MISX","buy",10,10,2)


def payload(status="ORDER_STATUS_FILLED",filled="100",remaining="0"):
    return dict(order_id="ORD1",status=status,order=dict(account_id="TEST",
        client_order_id="client1",symbol="SBER@MISX",side="SIDE_BUY",
        type="ORDER_TYPE_LIMIT",quantity={"value":"100"}),
        initial_quantity={"value":"100"},executed_quantity={"value":filled},
        remaining_quantity={"value":remaining})


class ReconcileTests(unittest.TestCase):
    def test_explicit_fill(self):
        r=inspect(expected(),payload(),units_verified=True)
        self.assertEqual((r["status"],r["filled_lots"]),("terminal_candidate",10))
        self.assertFalse(r["trade_enabled"])

    def test_unknown_units(self):
        self.assertEqual(inspect(expected(),payload())["reason"],"quantity_units_unverified")

    def test_absence_never_cancelled(self):
        r=assess([expected()],{},[],units_verified=True)
        self.assertEqual(r["status"],"reconcile_required")

    def test_pending_cancel_active(self):
        p=payload("ORDER_STATUS_PENDING_CANCEL","30","70")
        self.assertEqual(inspect(expected(),p,units_verified=True)["status"],"active")

    def test_partial_cancel(self):
        p=payload("ORDER_STATUS_CANCELED","30","0")
        r=inspect(expected(),p,units_verified=True)
        self.assertEqual((r["lifecycle_status"],r["filled_lots"]),("cancelled",3))

    def test_ambiguous_status(self):
        p=payload("ORDER_STATUS_FAILED","30","0")
        self.assertEqual(inspect(expected(),p,units_verified=True)["reason"],"ambiguous_broker_status")

    def test_regression_and_fractional_lot(self):
        for filled in ("10","25"):
            p=payload("ORDER_STATUS_CANCELED",filled,"0")
            self.assertEqual(inspect(expected(),p,units_verified=True)["reason"],"nonintegral_or_regressed_fill")

    def test_identity_conflict(self):
        p=payload()
        p["order"]["client_order_id"]="other"
        self.assertEqual(inspect(expected(),p,units_verified=True)["reason"],"order_identity_mismatch")

    def test_missing_cumulative_quantity(self):
        p=payload()
        del p["executed_quantity"]
        self.assertEqual(inspect(expected(),p,units_verified=True)["status"],"reconcile_required")

    def test_active_list_conflict(self):
        r=assess([expected()],{"ORD1":payload()},["ORD1"],units_verified=True)
        self.assertTrue(r["active_list_conflict"])
        self.assertEqual(r["status"],"reconcile_required")

    def test_unknown_active_order(self):
        r=assess([expected()],{"ORD1":payload()},["OTHER"],units_verified=True)
        self.assertTrue(r["unknown_active_orders"])
        self.assertEqual(r["status"],"reconcile_required")

    def test_terminal_batch_not_trade_permission(self):
        r=assess([expected()],{"ORD1":payload()},[],units_verified=True)
        self.assertEqual(r["status"],"terminal_evidence_only")
        self.assertFalse(r["account_positions_verified"])
        self.assertFalse(r["trade_enabled"])

    def test_specific_order_get_only(self):
        with patch("arbitrage.order_reconcile.build_opener") as build:
            response=MagicMock()
            response.__enter__.return_value.read.return_value=b'{}'
            build.return_value.open.return_value=response
            read_order(expected(),"token")
            req=build.return_value.open.call_args.args[0]
            self.assertEqual(req.get_method(),"GET")
            self.assertTrue(req.full_url.endswith("/TEST/orders/ORD1"))
            self.assertIsNone(req.data)
