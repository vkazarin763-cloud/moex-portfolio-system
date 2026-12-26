"""Conservative triage of already-seen historical data; never evidence of live edge."""
from datetime import date
from .screen import validate_panel


def controls(panel,start,end,cost_bp):
    dates=validate_panel(panel); window=[i for i,d in enumerate(dates) if start<=d<=end]
    if len(window)<2: raise ValueError('insufficient dates')
    a,b=window[0],window[-1]; fee=cost_bp/10000
    gross=sum(bars[b].open/bars[a].open for bars in panel.values())/len(panel)
    net=gross*(1-fee)/(1+fee)-1
    years=(date.fromisoformat(dates[b])-date.fromisoformat(dates[a])).days/365.25
    return {'cash_return':0.,'equal_weight_buy_hold_return':net,'annual_hurdle_scenarios':{str(x):(1+x/100)**years-1 for x in (10,15,20)},'benchmark_note':'price-only panel control, synthetic hurdle rates (not historical OFZ or deposit rates)'}


def verdict(results,benchmark):
    """Fixed in advance, not optimized from results. Positive archive screen only
    permits more data collection; no trading or claim of true OOS."""
    m=results['full'][1]; stress=results['full'][2]; reasons=[]
    if m['trade_count']<60 or m['instrument_count']<8: reasons.append('insufficient_breadth')
    if m['cagr'] is None or m['cagr']<0.15: reasons.append('below_15pct_research_hurdle')
    if m['net_return']<=benchmark['equal_weight_buy_hold_return']: reasons.append('not_above_price_panel_control')
    if m['max_drawdown'] < -0.30: reasons.append('drawdown_over_30pct')
    if stress['net_return']<=0: reasons.append('fails_cost_stress')
    years=[v[1]['net_return'] for k,v in results.items() if k!='full']
    if sum(x>0 for x in years)<3: reasons.append('unstable_calendar_slices')
    return {'status':'REJECTED_HISTORICAL' if reasons else 'FORWARD_DATA_COLLECTION_CANDIDATE', 'reasons':reasons,
            'eligible_for_trade':False,'verified_edge':False,'requires_unseen_observation':True}
