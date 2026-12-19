import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from portfolio_engine.virtual_short_ledger import (
    ShortFeeModel, TradeState, open_short, close_short,
)


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


class VirtualShortLedgerTests(unittest.TestCase):
    def test_open_short_applies_sell_commission_and_lot_size(self):
        trade = open_short(instrument="SBER@MISX", opened_at=NOW,
                           entry_price=D("250"), lots=1, lot_size=10)
        self.assertEqual(trade.quantity, 10)
        self.assertEqual(trade.open_fee, D("7.0000"))

    def test_profitable_close_calculates_net_pnl(self):
        trade = open_short(instrument="SBER@MISX", opened_at=NOW,
                           entry_price=D("250"), lots=1, lot_size=10)
        closed = close_short(trade, closed_at=NOW + timedelta(days=2),
                              exit_price=D("230"))
        self.assertEqual(closed.state, TradeState.CLOSED)
        self.assertEqual(closed.gross_pnl, D("200"))
        self.assertEqual(closed.net_pnl, D("193.0000"))

    def test_loss_on_rising_price(self):
        trade = open_short(instrument="SBER@MISX", opened_at=NOW,
                           entry_price=D("250"), lots=1, lot_size=10)
        self.assertEqual(trade.mark_to_market(D("270")), D("-207.0000"))

    def test_double_close_rejected(self):
        trade = open_short(instrument="SBER@MISX", opened_at=NOW,
                           entry_price=D("250"), lots=1, lot_size=10)
        closed = close_short(trade, closed_at=NOW + timedelta(days=1),
                             exit_price=D("240"))
        with self.assertRaises(ValueError):
            close_short(closed, closed_at=NOW + timedelta(days=2), exit_price=D("230"))

    def test_negative_fee_rate_rejected(self):
        with self.assertRaises(ValueError):
            ShortFeeModel(open_sell_rate=D("-0.01"))


if __name__ == "__main__":
    unittest.main()
