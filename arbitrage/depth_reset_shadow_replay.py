"""Research-only replay of live archived strict rows, in two explicitly unverified hypotheses.

No market calls, orders, DB writes, service changes, or filling across a rejected
pair epoch. Contract-depth conversion is an assumption, not verified evidence.
"""
import hashlib
import sys
from math import lcm

from collections import Counter
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path


from arbitrage.streaming_paper import StreamingModel
from arbitrage._baseline_2ac1a74 import StreamingModel as Original
from arbitrage.intraday_research import quotes


class ContractHypothesis(StreamingModel):
    def __init__(self, units, sizes, *, retain_reference=False):
        super().__init__(units)
        if type(units) is not int or units < 1 or len(sizes) != 2 or any(
                type(x) is not int or x < 1 or units % x for x in sizes):
            raise ValueError("invalid matched exposure")
        self.sizes = tuple(sizes)
        self.retain_reference = retain_reference
        self.last_raw_epoch = None
        self.last_raw_t = None

    def feed(self, row):
        if self.halted:
            return
        t, _ = quotes(row, "strict_source_filter")
        epoch, depth = row["epoch"], row["depth"]
        if (len(epoch) != 3 or any(type(x) is not int or x < 0 for x in epoch)
                or len(depth) != 4 or any(type(x) is not int or x < 0 for x in depth)):
            raise ValueError("invalid depth or epoch")
        if self.last_raw_t is not None and t <= self.last_raw_t:
            raise ValueError("nonmonotonic raw observation")
        # A modeled open position or pending fill cannot survive ANY raw epoch
        # discontinuity. Only the prior reference history is allowed to survive
        # a pair-only epoch change under the second research hypothesis.
        if (self.retain_reference and self.last_raw_epoch is not None
                and epoch[0] != self.last_raw_epoch[0]
                and epoch[1:] == self.last_raw_epoch[1:]
                and self.last is not None and 0 < t-self.last <= 5000):
            self.stats["pair_epoch_break"] += 1
            if self.pending is not None:
                self.stats["pending_cancelled_at_epoch"] += 1
            if self.position is not None:
                self.position["reason"] = "pair_epoch_break"
                self.stats["position_unresolved_at_epoch"] += 1
                self.halted = True
            self.position = self.pending = None
        self.last_raw_epoch = list(epoch)
        self.last_raw_t = t
        transformed = dict(row)
        transformed["depth"] = [q * s for q, s in zip(
            depth, [self.sizes[0]]*2 + [self.sizes[1]]*2)]
        if self.retain_reference:
            transformed["epoch"] = [0, epoch[1], epoch[2]]
        super().feed(transformed)

    def summarized(self):
        closed = [x for x in self.tickets if x["state"] == "closed"]
        unresolved = [x for x in self.tickets if x["state"] != "closed"]
        stress = [x["net_after_orphan_stress"] for x in closed]
        return dict(counts=dict(self.stats), closed=len(closed),
                    unresolved=len(unresolved), unresolved_reasons=dict(Counter(
                        x["reason"] for x in unresolved)), halted=self.halted,
                    positive_closed=sum(v > 0 for v in stress),
                    model_net_after_orphan_stress_rub=str(sum(stress, Decimal(0))) if stress else None)


# Mirror from 09214f732babf5315a877db76dc1bb5de9e2f2fc, with unresolved halt.
RUN = "vps-stream-0e0e58763e0d471898dff285c293d41d"
ROWS = 136222
# finalizing snapshot, 2026-12-30 20:50:08 UTC, not a final file digest
EXPECTED = {
    "GZH7/GZM7": (12506,7029),
    "SRH7/SRM7": (7881,4744),
    "GAZPF/GZH7": (8355,4925),
    "GAZPF/GZM7": (6710,4077),
    "SBERF/SRH7": (4777,2963),
    "SBERF/SRM7": (4065,2576),
}


class Mismatch(ValueError):
    pass


def checked_int(x):
    return x if type(x) is int and 0<=x<=10**9 else None



def stress(ticket, fee, slip, carry):
    """Additional RUB per contract per side, RUB per underlying for carry."""
    if ticket["state"] != "closed" or any(type(x) is not Decimal or not x.is_finite()
            or x < 0 for x in (fee, slip, carry)):
        raise ValueError("missing scenario")
    return (ticket["net_after_orphan_stress"] - 2*sum(ticket["contracts"])*(fee+slip)
            - ticket["units"]*carry)


def replay(folder):
    report = folder / "report.json"
    stream = folder / "strict.jsonl"
    if (report.is_symlink() or stream.is_symlink() or not report.is_file() or not stream.is_file()
            or report.stat().st_size > 4_000_000 or stream.stat().st_size > 256*1024**2):
        raise ValueError("archive bounds")
    buf = report.read_bytes()
    r = json.loads(buf)
    if (r["run"] != RUN or r["trade_enabled"] is not False
            or set(r["units"]) != set(EXPECTED) or r["depth_verified"] is not False):
        raise ValueError("different capture")
    diff = {}
    if checked_int(r["strict_rows"]) != ROWS:
        diff["strict_rows"] = checked_int(r["strict_rows"])
    if set(r["models"]) != set(EXPECTED):
        diff["model_set_changed"] = True
    for name,(n,resets) in EXPECTED.items():
        model = r["models"].get(name,{})
        counts = model.get("counts",{})
        actual = [checked_int(counts.get(k)) for k in ("samples","thin","reset")]
        if actual != [n,n,resets] or model.get("tickets") != []:
            diff[name] = dict(samples_thin_reset=actual,zero_tickets=model.get("tickets")==[])
    if diff:
        raise Mismatch(json.dumps(diff,sort_keys=True))
    models = {}
    seen = {}
    spot = Counter()
    quality = {k:Counter() for k in EXPECTED}
    for name in EXPECTED:
        symbols = [x+"@RTSX" for x in name.split("/")]
        sizes = [r["sizes"][s] for s in symbols]
        units = r["units"][name]
        if r["pairs"][name] != symbols or units != lcm(*sizes):
            raise ValueError("unmatched pair")
        models[name] = [Original(units),StreamingModel(units),ContractHypothesis(units,sizes),
                        ContractHypothesis(units,sizes,retain_reference=True)]
    digest = hashlib.sha256()
    count = 0
    first = last = None
    initial = stream.stat()
    with stream.open("rb") as f:
        for line in iter(lambda:f.readline(8193),b""):
            count += 1
            if len(line)>8192 or not line.endswith(b"\n") or count>ROWS:
                raise ValueError("partial or oversized")
            digest.update(line)
            row = json.loads(line)
            t,_ = quotes(row,"strict_source_filter")
            if last is not None and t < last:
                raise ValueError("clock")
            first,last = first or t,t
            name = row["pair"]
            if name not in EXPECTED and name not in ("SBER/spot-perp","GAZP/spot-perp"):
                raise ValueError("identity")
            if t <= seen.get(name,0):
                raise Mismatch("duplicate or regressing pair clock: "+name)
            seen[name] = t
            if name in ("SBER/spot-perp","GAZP/spot-perp"):
                if r["pairs"][name] != [name.split("/")[0]+"@MISX",name.split("/")[0]+"F@RTSX"]:
                    raise ValueError("spot identity")
                spot[name] += 1
                continue
            base = models[name][0]
            flags = quality[name]
            if base.last is not None:
                if t-base.last > 5000:
                    flags["gap"] += 1
                elif base.epoch[1:] != row["epoch"][1:]:
                    flags["book_reset"] += 1
                elif base.epoch[0] != row["epoch"][0]:
                    flags["pair_reset"] += 1
            ready = (len(base.history)>=10 and t-base.last<=5000 and base.epoch==row["epoch"])
            for m in models[name]:
                m.feed(row)
                if m is base and m.last == t:
                    flags["warm" if ready else "warming"] += 1
                if len(m.tickets)>500:
                    raise ValueError("ticket cap")
    if count != r["strict_rows"] or stream.stat().st_mtime_ns != initial.st_mtime_ns or stream.stat().st_size != initial.st_size or report.read_bytes()!=buf:
        raise ValueError("capture changed")
    out = {}
    for name,(base,strict,contracts,reference) in models.items():
        samples,resets = EXPECTED[name]
        if (base.stats["samples"]!=samples or base.stats["thin"]!=samples
                or base.stats["reset"]!=resets or base.tickets
                or dict(base.stats)!=r["models"][name]["counts"]):
            raise Mismatch(json.dumps({name:[base.stats[k] for k in ("samples","thin","reset")]}))
        out[name] = dict(reset_priority_gap_book_pair=dict(quality[name]),original=dict(base.stats), strict=dict(strict.stats), contracts=contracts.summarized(),
                         reference=reference.summarized())
        for key,m in (("contracts",contracts),("reference",reference)):
            values = []
            for ticket in m.tickets:
                if ticket["state"]=="closed":
                    values.append(stress(dict(ticket,contracts=[m.units//s for s in m.sizes]),
                                         Decimal(1),Decimal(1),Decimal(".01")))
            out[name][key]["additional_stress_rub"] = str(sum(values)) if values else None
    return dict(run=RUN,spot_rows=dict(spot),first_ms=first,last_ms=last,rows=count,report_sha256=hashlib.sha256(buf).hexdigest(),
                stream_sha256=digest.hexdigest(),pairs=out,executable=0,trade_enabled=False,
                quantity_verified=False,expiry_verified=False,carry_verified=False)


if __name__=="__main__":
    try:
        print(json.dumps(replay(Path(sys.argv[1])),sort_keys=True))
    except Mismatch as exc:
        raise SystemExit("BLOCKED: counters or clock differ: "+str(exc))
    except Exception:
        raise SystemExit("BLOCKED: missing, inconsistent or incomplete capture")
