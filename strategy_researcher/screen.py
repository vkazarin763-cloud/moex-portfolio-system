"""Daily, long-only historical triage. All prices are hypothetical bar opens.

Data used in prior research are not untouched holdouts. No eligibility or
promotion is issued from this screen, even for apparently profitable rules.
"""
from dataclasses import dataclass
from datetime import date
import math
from statistics import median
from .registry import Hypothesis

@dataclass(frozen=True)
class Bar:
    day: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    def __post_init__(self):
        if date.fromisoformat(self.day).isoformat() != self.day:
            raise ValueError('invalid session')
        if (not all(math.isfinite(x) for x in (self.open, self.high, self.low, self.close, self.volume)) or
            min(self.open, self.close, self.low) <= 0 or self.high < max(self.open,self.close) or
            self.low > min(self.open,self.close) or self.volume <= 0):
            raise ValueError('invalid OHLCV')


def validate_panel(panel):
    if not panel or len(panel) > 200:
        raise ValueError('universe outside limits')
    dates = None
    for s, bars in panel.items():
        d = tuple(b.day for b in bars)
        if not d or len(d) > 5000 or sorted(set(d)) != list(d):
            raise ValueError('invalid or duplicate session sequence')
        if dates is None: dates = d
        elif dates != d: raise ValueError('unaligned sessions; no price forward fill')
    return dates


def score(h, bars, i):
    # All decisions use data through session i only. Entry at i+1 open.
    if i < h.lookback: return None
    b, prior = bars[i], bars[i-h.lookback:i]
    prev = prior[-1]; q = h.threshold_bp / 10000
    lo = min(x.low for x in prior); hi = max(x.high for x in prior)
    r = b.close/prior[0].close-1; gap = b.open/prev.close-1
    if h.family=='composite':
        med_range=median(x.high-x.low for x in prior)
        features={
            'return_bp':r*10000,'gap_bp':gap*10000,'intraday_bp':(b.close/b.open-1)*10000,
            'close_high_bp':(b.close/hi-1)*10000,'close_low_bp':(b.close/lo-1)*10000,
            'low_low_bp':(b.low/lo-1)*10000,'daily_return_bp':(b.close/prev.close-1)*10000,
            'close_median_bp':(b.close/median(x.close for x in prior)-1)*10000,
            'volume_ratio_bp':(b.volume/median(x.volume for x in prior)-1)*10000,
            'range_ratio_bp':((b.high-b.low)/med_range-1)*10000 if med_range else None,
            'close_location_bp':(b.close-b.low)/(b.high-b.low)*10000 if b.high>b.low else None,
        }
        for c in h.conditions:
            value=features[c.feature]
            if value is None or not (value>c.threshold if c.op=='gt' else value<c.threshold): return None
        rank=features[h.rank_feature]
        if rank is None:return None
        return rank if h.rank_high else -rank
    if h.family == 'failed_breakout' and b.low < lo*(1-q) and b.close > lo: return b.close/lo-1
    if h.family == 'expansion_breakout' and b.close > hi*(1+q) and b.high-b.low > median(x.high-x.low for x in prior): return b.close/hi-1
    if h.family == 'gap_fade' and gap < -q and b.close > b.open: return -gap
    if h.family == 'gap_continuation' and gap > q and b.close > b.open: return gap
    if h.family == 'relative_strength' and r > q: return r
    if h.family == 'pullback' and r > q and b.close < prev.close and b.close > median(x.close for x in prior): return r
    return None


def evaluate(h: Hypothesis, panel, start, end, cost_bp, max_positions=5):
    """Independent equal-sized cash sleeves; no pyramiding, no leverage.

    start/end are inclusive dates; each opened trade must exit in-period.
    Equity marked every open after charges; no hidden end-of-period positions.
    """
    dates=validate_panel(panel)
    if type(cost_bp) is not int or not 0 <= cost_bp <= 500: raise ValueError('invalid cost')
    if not 1 <= max_positions <= 10: raise ValueError('invalid sleeve count')
    indexes=[i for i,d in enumerate(dates) if start <= d <= end]
    if len(indexes)<2: raise ValueError('insufficient dates')
    first,last=indexes[0],indexes[-1]; fee=cost_bp/10000
    cash=1.0; holdings={}; trades=[]; equity=[]; peak=1.; dd=0.
    for i in indexes:
        for s,(units,basis,exit_i) in list(holdings.items()):
            if i==exit_i:
                proceeds=units*panel[s][i].open*(1-fee); cash+=proceeds
                trades.append({'symbol':s,'net':proceeds-basis,'exit':dates[i]}); del holdings[s]
        mark=cash+sum(u*panel[s][i].open for s,(u,_,__) in holdings.items())
        if i>first and i+h.hold_sessions<=last:
            candidates=[]
            for s,bars in panel.items():
                if s in holdings: continue
                v=score(h,bars,i-1)
                if v is not None: candidates.append((v,s))
            for _,s in sorted(candidates,key=lambda x:(-x[0],x[1]))[:max_positions-len(holdings)]:
                budget=min(cash,mark/max_positions)
                if budget<=0: break
                units=budget/(panel[s][i].open*(1+fee)); cash-=budget
                holdings[s]=(units,budget,i+h.hold_sessions)
        mark=cash+sum(u*panel[s][i].open for s,(u,_,__) in holdings.items())
        equity.append(mark); peak=max(peak,mark); dd=min(dd,mark/peak-1)
    if holdings: raise AssertionError('unclosed research position')
    days=(date.fromisoformat(dates[last])-date.fromisoformat(dates[first])).days
    return {'trade_count':len(trades),'instrument_count':len({t['symbol'] for t in trades}),
            'net_return':equity[-1]-1,'cagr':equity[-1]**(365.25/days)-1 if days>=180 else None,
            'max_drawdown':dd,'win_rate':sum(t['net']>0 for t in trades)/len(trades) if trades else None,
            'period_start':dates[first],'period_end':dates[last],'cost_bp_each_side':cost_bp,
            'research_only':True,'eligible_for_paper':False,'trade_enabled':False}
