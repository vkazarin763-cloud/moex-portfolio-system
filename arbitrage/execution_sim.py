"""Pure simulator of two-leg order lifecycle. No broker, network or live orders.

Each intent describes a hypothetical limit order in integer lots.
A terminal status must mean final cumulative fill, not a cancel request.
Unknown or inconsistent events halt the simulator for reconciliation.
"""
from dataclasses import dataclass
from math import lcm

TERMINAL=frozenset(("filled","cancelled","rejected"))
ACTIVE=frozenset(("pending","working","partial"))
STATUSES=TERMINAL|ACTIVE


def posint(value,name):
    if type(value) is not int or value<=0:
        raise ValueError(name)
    return value


@dataclass(frozen=True)
class Leg:
    symbol:str
    side:str
    units_per_lot:int

    def __post_init__(self):
        if not isinstance(self.symbol,str) or not self.symbol or self.side not in ("buy","sell"):
            raise ValueError("invalid leg")
        posint(self.units_per_lot,"units_per_lot")


@dataclass(frozen=True)
class Intent:
    client_id:str
    symbol:str
    side:str
    lots:int
    purpose:str


@dataclass(frozen=True)
class OrderState:
    intent:Intent
    status:str="pending"
    filled:int=0


class PairLifecycle:
    """One position, one writer, cumulative fill events; no persistent state yet."""
    def __init__(self,position_id,left,right,bundles,*,max_recovery_rounds=2):
        if not isinstance(position_id,str) or not position_id or left.symbol==right.symbol or left.side==right.side:
            raise ValueError("invalid pair")
        posint(bundles,"bundles")
        posint(max_recovery_rounds,"max_recovery_rounds")
        self.position_id=position_id
        self.legs=(left,right)
        self.units=lcm(left.units_per_lot,right.units_per_lot)*bundles
        self.targets={leg.symbol:self.units//leg.units_per_lot*(1 if leg.side=="buy" else -1)
                      for leg in self.legs}
        self.positions={leg.symbol:0 for leg in self.legs}
        self.orders={}
        self.batch=()
        self.state="idle"
        self.recovery_rounds=0
        self.max_recovery_rounds=max_recovery_rounds
        self.generation=0
        self.halt_reason=None

    def _plan(self,quantities,purpose):
        if any(self.orders[k].status not in TERMINAL for k in self.batch):
            raise RuntimeError("previous batch not final")
        self.generation+=1
        intents=[]
        for i,leg in enumerate(self.legs):
            signed=quantities.get(leg.symbol,0)
            if signed:
                intent=Intent(f"{self.position_id}:{self.generation}:{i}",leg.symbol,
                    "buy" if signed>0 else "sell",abs(signed),purpose)
                self.orders[intent.client_id]=OrderState(intent)
                intents.append(intent)
        self.batch=tuple(i.client_id for i in intents)
        return tuple(intents)

    def start(self):
        if self.state!="idle":
            raise RuntimeError("already started")
        intents=self._plan(self.targets,"entry")
        self.state="entering"
        return intents

    def halt(self,reason):
        self.state="reconcile_required"
        self.halt_reason=reason

    def event(self,client_id,status,cumulative):
        if self.state=="reconcile_required":
            raise RuntimeError("reconciliation required")
        if client_id not in self.orders:
            self.halt("unknown_order")
            raise ValueError("unknown order")
        old=self.orders[client_id]
        qty=old.intent.lots
        if status not in STATUSES or type(cumulative) is not int or not old.filled<=cumulative<=qty:
            self.halt("invalid_cumulative_fill")
            raise ValueError("invalid cumulative fill")
        if status==old.status and cumulative==old.filled:
            return
        if old.status in TERMINAL:
            self.halt("terminal_order_changed")
            raise ValueError("terminal order changed")
        if ((status=="filled")!=(cumulative==qty) or
            (status in ("pending","working","rejected") and cumulative!=0) or
            (status=="partial" and not 0<cumulative<qty) or
            (status=="pending" and old.status!="pending")):
            self.halt("invalid_order_status")
            raise ValueError("invalid order status")
        delta=cumulative-old.filled
        self.positions[old.intent.symbol]+=delta*(1 if old.intent.side=="buy" else -1)
        self.orders[client_id]=OrderState(old.intent,status,cumulative)
        self._advance()

    def _advance(self):
        if any(self.orders[k].status not in TERMINAL for k in self.batch):
            return
        if self.state=="entering" and self.positions==self.targets:
            self.state="hedged"
        elif not any(self.positions.values()):
            self.state="flat"
        elif self.state in ("entering","aborting","exiting","recovering"):
            self.state="recovery_required"
        else:
            self.halt("unexpected_state")

    def abort(self):
        """Return cancel intents only; never assume cancellation is confirmed."""
        if self.state not in ("entering","aborting","exiting","recovering"):
            raise RuntimeError("no active batch")
        if self.state=="entering":
            self.state="aborting"
        return tuple(k for k in self.batch if self.orders[k].status not in TERMINAL)

    def exit(self):
        if self.state!="hedged":
            raise RuntimeError("not hedged")
        intents=self._plan({s:-n for s,n in self.positions.items()},"exit")
        self.state="exiting"
        return intents

    def recover(self):
        """Only after all previous orders are confirmed terminal. Flatten both legs."""
        if self.state!="recovery_required":
            raise RuntimeError("not ready to recover")
        if self.recovery_rounds>=self.max_recovery_rounds:
            self.halt("recovery_limit")
            return ()
        self.recovery_rounds+=1
        intents=self._plan({s:-n for s,n in self.positions.items()},"recovery")
        self.state="recovering"
        return intents

    def exposure_units(self):
        return sum(self.positions[l.symbol]*l.units_per_lot for l in self.legs)

    def snapshot(self):
        return dict(position_id=self.position_id,state=self.state,
            positions=dict(self.positions),net_underlying_units=self.exposure_units(),
            recovery_rounds=self.recovery_rounds,halt_reason=self.halt_reason,
            active_order_ids=[k for k in self.batch if self.orders[k].status not in TERMINAL],
            trade_enabled=False)
