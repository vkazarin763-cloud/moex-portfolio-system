"""Durable simulator journal and conservative risk checks.

No broker connection. Restarted non-flat simulations are read-only until a
future reconciliation adapter exists. A returned intent is not a broker fill.
"""
from dataclasses import asdict,dataclass
from decimal import Decimal as D
import json
import sqlite3

from arbitrage.execution_sim import Leg,PairLifecycle,posint


def nonnegative(x):
    if not isinstance(x,D) or not x.is_finite() or x<0:
        raise ValueError("nonnegative finite Decimal required")
    return x


@dataclass(frozen=True)
class RiskLimits:
    max_margin: D
    reserve_cash: D
    max_unhedged_ms: int
    max_batch_ms: int
    max_exposure_units: int

    def __post_init__(self):
        nonnegative(self.max_margin)
        nonnegative(self.reserve_cash)
        for k in ("max_unhedged_ms","max_batch_ms","max_exposure_units"):
            posint(getattr(self,k),k)


def entry_gate(limits,*,available_cash,margin_left,margin_right,
               snapshot_ms,now_ms,max_age_ms,inputs_verified,kill_switch):
    """Margin inputs are total worst-case cash requirements, not per-lot values."""
    if type(kill_switch) is not bool or type(inputs_verified) is not bool:
        raise ValueError("invalid flags")
    if kill_switch:
        return "kill_switch"
    if not inputs_verified:
        return "margin_unverified"
    for x in (available_cash,margin_left,margin_right):
        nonnegative(x)
    for x in (snapshot_ms,now_ms,max_age_ms):
        posint(x,"time")
    if not 0<=now_ms-snapshot_ms<=max_age_ms:
        return "margin_stale"
    margin=margin_left+margin_right
    if margin>limits.max_margin or margin+limits.reserve_cash>available_cash:
        return "insufficient_margin"
    return "simulation_allowed"


def monitor(limits,*,exposure_units,unhedged_since_ms,batch_since_ms,now_ms,kill_switch):
    """Advisory action only; cancelling orders does not mean flattening is safe."""
    if type(exposure_units) is not int or type(kill_switch) is not bool:
        raise ValueError("invalid exposure or switch")
    posint(now_ms,"now_ms")
    for t in (unhedged_since_ms,batch_since_ms):
        if t is not None and (type(t) is not int or not 0<t<=now_ms):
            raise ValueError("invalid clock")
    if exposure_units and unhedged_since_ms is None:
        return "reconcile_required"
    if kill_switch:
        return "stop_new_entries_and_reconcile"
    if abs(exposure_units)>limits.max_exposure_units:
        return "cancel_and_reconcile"
    if exposure_units and now_ms-unhedged_since_ms>=limits.max_unhedged_ms:
        return "cancel_and_reconcile"
    if batch_since_ms is not None and now_ms-batch_since_ms>=limits.max_batch_ms:
        return "cancel_and_reconcile"
    return "observe"


class Journal:
    """Single simulation per database; serialized append, deterministic replay.

    Mutations are committed before intents can be returned. A second opener
    invalidates the first writer. No automatic reissue after a crash.
    """
    ACTIONS={"start","event","abort","exit","recover","halt"}

    def __init__(self,path,position_id=None,left=None,right=None,bundles=None):
        self.db=sqlite3.connect(path,isolation_level=None,timeout=5)
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL, epoch INTEGER NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, action TEXT NOT NULL, args TEXT NOT NULL, error TEXT)")
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("SELECT body,epoch FROM config WHERE id=1").fetchone()
            if row is None:
                p=PairLifecycle(position_id,left,right,bundles)
                body=json.dumps(dict(position_id=position_id,left=asdict(left),right=asdict(right),bundles=bundles))
                self.db.execute("INSERT INTO config VALUES(1,?,1)",(body,))
                self.epoch=1
                self.blocked=False
            else:
                if any(x is not None for x in (position_id,left,right,bundles)):
                    raise ValueError("existing journal: reopen without configuration")
                self.epoch=row[1]+1
                self.db.execute("UPDATE config SET epoch=? WHERE id=1",(self.epoch,))
                p=self._replay()
                self.blocked=p.state not in ("idle","flat")
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            self.db.close()
            raise

    def _replay(self):
        body=json.loads(self.db.execute("SELECT body FROM config WHERE id=1").fetchone()[0])
        p=PairLifecycle(body["position_id"],Leg(**body["left"]),Leg(**body["right"]),body["bundles"])
        for action,args,error in self.db.execute("SELECT action,args,error FROM events ORDER BY seq"):
            if action not in self.ACTIONS:
                raise ValueError("unknown journal command")
            observed=None
            try:
                getattr(p,action)(*json.loads(args))
            except (ValueError,RuntimeError) as exc:
                observed=type(exc).__name__
            if observed!=error:
                raise ValueError("journal replay mismatch")
        return p

    def snapshot(self):
        self.db.execute("BEGIN")
        try:
            p=self._replay()
            epoch=self.db.execute("SELECT epoch FROM config WHERE id=1").fetchone()[0]
            result=dict(p.snapshot(),restart_blocked=self.blocked or epoch!=self.epoch)
            self.db.execute("COMMIT")
            return result
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def apply(self,action,*args):
        if action not in self.ACTIONS:
            raise ValueError("unsupported command")
        encoded=json.dumps(args,allow_nan=False)
        self.db.execute("BEGIN IMMEDIATE")
        failure=None
        try:
            epoch=self.db.execute("SELECT epoch FROM config WHERE id=1").fetchone()[0]
            if epoch!=self.epoch or self.blocked:
                raise RuntimeError("restart reconciliation required")
            p=self._replay()
            result=None
            try:
                result=getattr(p,action)(*args)
            except (ValueError,RuntimeError) as exc:
                failure=exc
            # Persist failed commands too: an invalid broker event may halt state.
            self.db.execute("INSERT INTO events(action,args,error) VALUES(?,?,?)",
                (action,encoded,type(failure).__name__ if failure else None))
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
        if failure is not None:
            raise failure
        return result

    def close(self):
        self.db.close()
