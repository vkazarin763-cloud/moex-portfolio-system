"""REST-bracketed pair observations for research only.

No substitution of exchange row timestamps, no assumption of verified size.
Agreement of two broker interfaces is consistency evidence, not proof of
uncached exchange prices or simultaneous executable fills.
"""
from decimal import Decimal
from arbitrage.pricing import integer


def confirmed_basis(pair, before, after, rest, revisions_before, revisions_after,
                    intervals, source_ms, *, max_span_ms=2000):
    """Two concurrent REST requests bracketed by unchanged WS best fingerprints.

    Each argument is a two-element sequence in left/right order.
    Intervals are local request start/end epoch milliseconds.
    Revisions count every change of the WS top fingerprint, including reversals.
    """
    integer(max_span_ms, "max_span_ms", 1)
    if any(len(x) != 2 for x in (before,after,rest,revisions_before,
                                 revisions_after,intervals,source_ms)):
        raise ValueError("two legs required")
    if any(x is None for x in (*before,*after,*rest,*source_ms)):
        return {"status":"missing_book"}
    for start,end in intervals:
        integer(start,"request start",1)
        integer(end,"request end",1)
        if end < start:
            return {"status":"clock_error"}
    start = min(x[0] for x in intervals)
    end = max(x[1] for x in intervals)
    if end-start > max_span_ms:
        return {"status":"slow_rest"}
    if max(x[0] for x in intervals) > min(x[1] for x in intervals):
        return {"status":"nonoverlapping_requests"}
    if any(t > end or t <= 0 for t in source_ms):
        return {"status":"invalid_source_time"}
    if before != after or revisions_before != revisions_after:
        return {"status":"ws_top_changed"}
    if before != rest:
        return {"status":"rest_mismatch"}
    lb,la,rb,ra = before[0][0]*pair.left_scale,before[0][1]*pair.left_scale, before[1][0]*pair.right_scale,before[1][1]*pair.right_scale
    if not 0 < lb < la or not 0 < rb < ra:
        return {"status":"invalid_prices"}
    return {"status":"consistent_only", "pair":pair.name,
            "request_intervals_ms":intervals,"source_book_ms":source_ms,
            "observed_at_ms":end,"span_ms":end-start,
            "left_bid":str(lb),"left_ask":str(la),
            "right_bid":str(rb),"right_ask":str(ra),
            "narrowing_basis":str(rb-la),"widening_basis":str(ra-lb),
            "mid_basis":str((rb+ra-lb-la)/Decimal(2)),
            "quantity_verified":False,"exchange_freshness_verified":False}
