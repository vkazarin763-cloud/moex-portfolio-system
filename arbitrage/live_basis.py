"""Price-only live basis observations using the verified Dec 20 quote scales.

No quantities, estimated profits, or trading candidates are emitted. The
scales must be refreshed from asset specifications before production use.
"""
from dataclasses import dataclass
from decimal import Decimal
from arbitrage.pricing import Book, positive, integer

D = Decimal


@dataclass(frozen=True)
class Pair:
    name: str
    left: str
    right: str
    left_scale: Decimal
    right_scale: Decimal

    def __post_init__(self):
        if not self.name or not self.left or not self.right or self.left == self.right:
            raise ValueError("invalid pair")
        positive(self.left_scale, "left scale")
        positive(self.right_scale, "right scale")


PAIRS = (
    Pair("SBER/SBERF", "SBER@MISX", "SBERF@RTSX", D("1"), D("1")),
    Pair("GAZP/GAZPF", "GAZP@MISX", "GAZPF@RTSX", D("1"), D("1")),
    Pair("LKOH/LKH7", "LKOH@MISX", "LKH7@RTSX", D("1"), D(".1")),
    Pair("ROSN/RNH7", "ROSN@MISX", "RNH7@RTSX", D("1"), D(".01")),
    Pair("LKH7/LKM7", "LKH7@RTSX", "LKM7@RTSX", D(".1"), D(".1")),
    Pair("RNH7/RNM7", "RNH7@RTSX", "RNM7@RTSX", D(".01"), D(".01")),
)


def observe_basis(pair, books, *, now_ms, max_age_ms, max_skew_ms):
    """Report executable-side basis per underlying share, not P&L.

    Old resting prices are rejected by design until stronger book freshness
    guarantees are established. Raw depth is deliberately not used for sizing.
    """
    integer(now_ms, "now_ms", 1)
    integer(max_age_ms, "max_age_ms")
    integer(max_skew_ms, "max_skew_ms")
    left, right = books.get(pair.left), books.get(pair.right)
    if not isinstance(left, Book) or not isinstance(right, Book):
        return {"status": "missing_book"}
    if left.symbol != pair.left or right.symbol != pair.right:
        return {"status": "identity_mismatch"}
    if left.bid >= left.ask or right.bid >= right.ask:
        return {"status": "locked_or_crossed"}
    ages = [now_ms - b.timestamp_ms for b in (left, right)]
    skew = abs(left.timestamp_ms-right.timestamp_ms)
    if min(ages) < 0:
        status = "future_timestamp"
    elif max(ages) > max_age_ms:
        status = "stale"
    elif skew > max_skew_ms:
        status = "skew"
    else:
        status = "observed"
    out = {"status": status, "left_age_ms": ages[0], "right_age_ms": ages[1],
           "skew_ms": skew}
    if status != "observed":
        return out
    lb, la = left.bid*pair.left_scale, left.ask*pair.left_scale
    rb, ra = right.bid*pair.right_scale, right.ask*pair.right_scale
    out.update({"narrowing_basis_rub_per_share": str(rb-la),
                "widening_basis_rub_per_share": str(ra-lb),
                "mid_basis_rub_per_share": str((rb+ra-lb-la)/2)})
    return out
