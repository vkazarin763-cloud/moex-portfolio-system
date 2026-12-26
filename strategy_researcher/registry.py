"""Bounded, versioned strategy hypotheses; no generated Python execution."""
from __future__ import annotations
from dataclasses import dataclass, asdict
import hashlib
import json
from datetime import datetime

FAMILIES = {'failed_breakout', 'expansion_breakout', 'gap_fade', 'gap_continuation', 'relative_strength', 'pullback', 'composite'}
FEATURES = frozenset({'return_bp','gap_bp','intraday_bp','close_high_bp','close_low_bp','low_low_bp','range_ratio_bp','volume_ratio_bp','close_location_bp','close_median_bp','daily_return_bp'})
MAX_BATCH = 12

@dataclass(frozen=True, order=True)
class Predicate:
    feature: str
    op: str
    threshold: int
    def __post_init__(self):
        if self.feature not in FEATURES or self.op not in ('gt','lt') or type(self.threshold) is not int or not -10000 <= self.threshold <= 30000:
            raise ValueError('unsupported predicate')

@dataclass(frozen=True)
class Hypothesis:
    family: str
    lookback: int
    threshold_bp: int
    hold_sessions: int
    rationale: str
    direction: str = 'LONG'
    timeframe: str = 'D1'
    conditions: tuple[Predicate,...] = ()
    rank_feature: str = ''
    rank_high: bool = True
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
        if type(self.rank_high) is not bool: raise ValueError('rank_high must be bool')
        if self.family == 'composite':
            if self.threshold_bp != 0 or self.rank_feature not in FEATURES or not isinstance(self.conditions,(tuple,list)) or not 2 <= len(self.conditions) <= 4:
                raise ValueError('composite requires 2–4 predicates and explicit ranking; unused threshold must be zero')
            conditions=tuple(sorted(x if isinstance(x,Predicate) else Predicate(**x) for x in self.conditions))
            if len(set(conditions)) != len(conditions): raise ValueError('duplicate predicate')
            for feat in FEATURES:
                below=[x.threshold for x in conditions if x.feature==feat and x.op=='lt']
                above=[x.threshold for x in conditions if x.feature==feat and x.op=='gt']
                if len(below)>1 or len(above)>1 or (below and above and max(above)>=min(below)):
                    raise ValueError('redundant or contradictory predicate')
            if len({x.feature for x in conditions})<2: raise ValueError('distinct features required')
            object.__setattr__(self,'conditions',conditions)
        elif self.conditions or self.rank_feature or self.rank_high is not True:
            raise ValueError('legacy family cannot contain unused fields')
    def rule_dict(self):
        rules=asdict(self)
        if self.family!='composite':
            # Preserve exact fingerprints of V1 frozen hypotheses.
            for key in ('conditions','rank_feature','rank_high'): rules.pop(key)
        return rules
    @property
    def id(self):
        rules = self.rule_dict(); rules.pop('rationale')
        return hashlib.sha256(json.dumps(rules, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def register(proposals, registered_at, existing=()):
    """Deduplicate rule-equivalent hypotheses even if names/rationales differ."""
    stamp = datetime.fromisoformat(registered_at.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('timezone required')
    if not isinstance(proposals,(list,tuple)) or len(proposals) > MAX_BATCH:
        raise ValueError('daily hypothesis budget exceeded')
    seen = set(existing)
    results = []
    for proposal in proposals:
        h = Hypothesis(**proposal)
        if h.id in seen:
            continue
        seen.add(h.id)
        results.append({'id': h.id, 'registered_at': stamp.isoformat(), 'rules': h.rule_dict(), 'status': 'UNTESTED', 'trade_enabled': False})
    return results
