"""Bounded, versioned strategy hypotheses; no generated Python execution."""
from __future__ import annotations
from dataclasses import dataclass, asdict
import hashlib
import json
from datetime import datetime

FAMILIES = {'failed_breakout', 'expansion_breakout', 'gap_fade', 'gap_continuation', 'relative_strength', 'pullback'}
MAX_BATCH = 12

@dataclass(frozen=True)
class Hypothesis:
    family: str
    lookback: int
    threshold_bp: int
    hold_sessions: int
    rationale: str
    direction: str = 'LONG'
    timeframe: str = 'D1'
    def __post_init__(self):
        if self.family not in FAMILIES or self.direction != 'LONG' or self.timeframe != 'D1':
            raise ValueError('unsupported research family, direction or timeframe')
        for n, low, high in [(self.lookback, 2, 120), (self.threshold_bp, 0, 1000), (self.hold_sessions, 1, 10)]:
            if type(n) is not int or not low <= n <= high:
                raise ValueError('parameter outside bounded research domain')
        if not isinstance(self.rationale, str) or not 10 <= len(self.rationale.strip()) <= 500:
            raise ValueError('rationale required')
        if self.family.startswith('gap_') and self.lookback != 2:
            raise ValueError('gap rules use exactly two sessions')
    @property
    def id(self):
        rules = asdict(self); rules.pop('rationale')
        return hashlib.sha256(json.dumps(rules, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def register(proposals, registered_at, existing=()):
    """Deduplicate rule-equivalent hypotheses even if names/rationales differ."""
    stamp = datetime.fromisoformat(registered_at.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('timezone required')
    if len(proposals) > MAX_BATCH:
        raise ValueError('daily hypothesis budget exceeded')
    seen = set(existing)
    results = []
    for proposal in proposals:
        h = Hypothesis(**proposal)
        if h.id in seen:
            continue
        seen.add(h.id)
        results.append({'id': h.id, 'registered_at': stamp.isoformat(), 'rules': asdict(h), 'status': 'UNTESTED', 'trade_enabled': False})
    return results
