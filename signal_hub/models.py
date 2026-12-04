from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class Signal:
    signal_id: str
    source: str
    source_url: str
    author: str | None
    published_at: str | None
    collected_at: str
    instrument: str | None
    direction: str | None
    horizon: str | None
    timeframe: str | None
    entry_text: str | None
    entry_price: float | None
    stop_price: float | None
    target_prices: list[float]
    raw_text: str
    completeness: str
    parse_notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
