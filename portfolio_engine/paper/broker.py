"""Fixed read-only Finam endpoints. No account IDs or responses in logs."""
from datetime import datetime, timezone
import os
from urllib.parse import quote

from ..execution.finam_readonly import FinamReadOnlyClient, _decimal
from .market import checkpoint, fresh


def probe(ticker="SBER"):
    client = FinamReadOnlyClient.from_env()
    session = client.authenticate()
    symbol = ticker+"@MISX"
    if ticker not in {i["secid"] for i in checkpoint()["identity"]["instruments"]}:
        raise ValueError("outside universe")
    report = dict(authenticated=True, readonly=session.readonly, account_checked=False, asset_checked=False)
    try:
        response = client._request("GET", f"/v1/instruments/{symbol}/quotes/latest",
                              token=session.access_token)
        if response["symbol"] != symbol:
            raise ValueError("quote identity")
        row = response["quote"]
        value = _decimal(row["last"])
        if value is None or not value.is_finite() or value <= 0 or row.get("symbol",symbol) != symbol:
            raise ValueError("invalid quote")
        report.update(ticker=ticker, last=str(value), timestamp=row["timestamp"],
                      fresh=fresh(row["timestamp"], datetime.now(timezone.utc)))
    except Exception as exc:
        report["quote_error"] = type(exc).__name__
    selected = os.getenv("PORTFOLIO_READONLY_ACCOUNT")
    if selected and selected in session.account_ids and session.readonly:
        try:
            snapshot = client.get_account(selected)
            report["account_checked"] = snapshot.equity is not None
            asset = client._request("GET", f"/v1/assets/{quote(symbol,safe='')}?account_id={quote(selected,safe='')}",
                                    token=session.access_token)
            report["asset_checked"] = (asset.get("ticker") == ticker and asset.get("mic") == "MISX"
                                       and bool(asset.get("lot_size")) and asset.get("isin") == next(
                                           i["isin"] for i in checkpoint()["identity"]["instruments"]
                                           if i["secid"] == ticker))
        except Exception as exc:
            report["account_error"] = type(exc).__name__
    return report


if __name__ == "__main__":
    try:
        print("PAPER BROKER", probe())
    except Exception as exc:
        print("PAPER BROKER unavailable", type(exc).__name__)
        raise SystemExit(1)


def reconcile(snapshot, expected, cash_rub, tolerance="0.01"):
    """Read-only discrepancy report for a separate account, in shares and RUB."""
    from decimal import Decimal
    if len(snapshot.cash) != 1 or snapshot.cash[0][0] not in ("SUR", "RUB"):
        raise ValueError("ambiguous cash basis")
    actual = {}
    for position in snapshot.positions:
        if not position.symbol.endswith("@MISX") or position.symbol in actual:
            raise ValueError("ambiguous position")
        actual[position.symbol] = position.quantity
    expected = {t+"@MISX":p["qty"] for t,p in expected.items()}
    changed = sorted(t for t in actual.keys() | expected.keys()
                     if actual.get(t,0) != expected.get(t,0))
    return dict(cash_mismatch=abs(snapshot.cash[0][1]-Decimal(cash_rub)) > Decimal(tolerance),
                position_mismatches=changed)
