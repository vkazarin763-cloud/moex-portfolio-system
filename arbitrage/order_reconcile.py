"""Read-only reconciliation evidence, never authority to trade.

Finam OrderState schema: official proto commit 0570b88bed946d0f39246cd9a75c65e58de28bec.
Missing active-list entries and ambiguous statuses are not terminal evidence.
The caller must independently verify API quantity units and broker identity.
"""
from dataclasses import dataclass
from decimal import Decimal as D
import json
import time
from urllib.request import Request,build_opener
from urllib.parse import quote

from arbitrage.finam_account_read import ID,BASE,NoRedirect,field,decimal_field
from arbitrage.finam_probe import SYMBOL

ACTIVE={"ORDER_STATUS_NEW","ORDER_STATUS_PARTIALLY_FILLED","ORDER_STATUS_PENDING_CANCEL",
        "ORDER_STATUS_PENDING_NEW","ORDER_STATUS_FORWARDING","ORDER_STATUS_WAIT"}
FINAL={"ORDER_STATUS_FILLED":"filled","ORDER_STATUS_CANCELED":"cancelled",
       "ORDER_STATUS_REJECTED":"rejected","ORDER_STATUS_EXPIRED":"cancelled",
       "ORDER_STATUS_DENIED_BY_BROKER":"rejected","ORDER_STATUS_REJECTED_BY_EXCHANGE":"rejected"}


@dataclass(frozen=True)
class ExpectedOrder:
    account:str
    broker_id:str
    client_id:str
    symbol:str
    side:str
    lots:int
    api_units_per_lot:int
    prior_filled_lots:int=0

    def __post_init__(self):
        if not all(isinstance(x,str) and ID.fullmatch(x) for x in (self.account,self.broker_id)):
            raise ValueError("invalid broker identifiers")
        if not isinstance(self.client_id,str) or not 1<=len(self.client_id)<=20:
            raise ValueError("invalid client identifier")
        if not isinstance(self.symbol,str) or not SYMBOL.fullmatch(self.symbol) or self.side not in ("buy","sell"):
            raise ValueError("invalid instrument or side")
        if any(type(x) is not int or x<=0 for x in (self.lots,self.api_units_per_lot)):
            raise ValueError("invalid quantity")
        if type(self.prior_filled_lots) is not int or not 0<=self.prior_filled_lots<=self.lots:
            raise ValueError("invalid prior fill")


def read_order(expected,token):
    """GET specific order. Errors propagate; a 404 is not a cancellation."""
    if not isinstance(expected,ExpectedOrder) or not isinstance(token,str) or not token:
        raise ValueError("invalid request")
    path="/v1/accounts/"+quote(expected.account,safe="")+"/orders/"+quote(expected.broker_id,safe="")
    req=Request(BASE+path,method="GET",headers={"Authorization":"Bearer "+token})
    start=time.monotonic()
    with build_opener(NoRedirect()).open(req,timeout=15) as response:
        raw=response.read(5_000_001)
    if len(raw)>5_000_000:
        raise ValueError("response exceeds limit")
    body=json.loads(raw)
    if not isinstance(body,dict):
        raise ValueError("invalid response")
    return body,round((time.monotonic()-start)*1000)


def inspect(expected,payload,*,units_verified=False):
    """Convert explicit broker quantities into hypothetical lifecycle evidence."""
    def blocked(reason):
        return dict(status="reconcile_required",reason=reason,trade_enabled=False)
    if units_verified is not True:
        return blocked("quantity_units_unverified")
    if payload is None:
        return blocked("specific_order_not_confirmed")
    if not isinstance(payload,dict):
        return blocked("invalid_payload")
    try:
        if field(payload,"order_id","orderId")!=expected.broker_id:
            return blocked("broker_id_mismatch")
        body=payload["order"]
        if field(payload,"sltp_order","sltpOrder") is not None:
            return blocked("unsupported_conditional_order")
        if (field(body,"account_id","accountId")!=expected.account or
            field(body,"client_order_id","clientOrderId")!=expected.client_id or
            body["symbol"]!=expected.symbol or body["side"]!="SIDE_"+expected.side.upper()):
            return blocked("order_identity_mismatch")
        if body.get("type")!="ORDER_TYPE_LIMIT":
            return blocked("unsupported_order_type")
        initial=decimal_field(field(payload,"initial_quantity","initialQuantity"))
        filled=decimal_field(field(payload,"executed_quantity","executedQuantity"))
        remaining=decimal_field(field(payload,"remaining_quantity","remainingQuantity"))
        ordered=decimal_field(body["quantity"])
        unit=D(expected.api_units_per_lot)
        if initial!=ordered or initial!=expected.lots*unit or not 0<=filled<=initial or not 0<=remaining<=initial:
            return blocked("quantity_mismatch")
        if filled%unit or remaining%unit or filled<expected.prior_filled_lots*unit:
            return blocked("nonintegral_or_regressed_fill")
        status=payload["status"]
        if status in ACTIVE:
            if filled+remaining!=initial or filled==initial:
                return blocked("active_quantity_conflict")
            return dict(status="active",reason="await_terminal_evidence",filled_lots=int(filled/unit),
                trade_enabled=False)
        if status not in FINAL:
            return blocked("ambiguous_broker_status")
        final=FINAL[status]
        if remaining!=0 or (final=="filled")!=(filled==initial) or (final=="rejected" and filled!=0):
            return blocked("terminal_quantity_conflict")
        return dict(status="terminal_candidate",lifecycle_status=final,filled_lots=int(filled/unit),
            reason="requires_independent_reconciliation",trade_enabled=False)
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError):
        return blocked("invalid_or_missing_order_fields")


def assess(expected_orders,observations,active_order_ids,*,units_verified=False):
    """Assess a batch, do not mutate a journal or infer final account positions."""
    expected_orders=tuple(expected_orders)
    ids=[e.broker_id for e in expected_orders]
    if not ids or len(set(ids))!=len(ids) or len({e.account for e in expected_orders})!=1:
        raise ValueError("invalid expected batch")
    if len({e.client_id for e in expected_orders})!=len(ids):
        raise ValueError("duplicate client id")
    active=set(active_order_ids)
    unknown=active-set(ids)
    evidence=[inspect(e,observations.get(e.broker_id),units_verified=units_verified) for e in expected_orders]
    conflict=any(e.broker_id in active and x["status"]=="terminal_candidate" for e,x in zip(expected_orders,evidence))
    complete=not unknown and not conflict and all(x["status"]=="terminal_candidate" for x in evidence)
    return dict(status="terminal_evidence_only" if complete else "reconcile_required",
        evidence=evidence,unknown_active_orders=bool(unknown),active_list_conflict=conflict,
        account_positions_verified=False,atomic_snapshot=False,trade_enabled=False)
