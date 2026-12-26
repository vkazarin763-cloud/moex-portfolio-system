"""GCHE: historical issuer disclosures and illustrative 2027 business sensitivities."""
from datetime import date
from decimal import Decimal as D

SOURCES = {
 '9m26': {'url':'https://www.e-disclosure.ru/portal/event.aspx?EventId=JWyX1VWphUOrx7O5ugOm6g-B-B','published':'2026-11-17','period_end':'2026-09-30','kind':'issuer_consolidated_interim_results_release_not_full_cashflow_statement'},
 'fy25': {'url':'https://www.e-disclosure.ru/portal/event.aspx?EventId=JQhNfM91ekKz9eJVexSSrw-B-B','published':'2026-02-24','period_end':'2025-12-31','kind':'issuer_release_of_audited_consolidated_results'},
 'ifrs_fy25':{'url':'https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1912712','published':'2026-02-24','period_end':'2025-12-31','raw_sha256':'aa15d94a6cad8cbc1708aba5739464fefa59c4d664193f30ab81695d41d380b2','pdf_sha256':'86e4582e21bc4e1994a7ec5255100a15261bdddfc224e145eb5ca76e89b56517','kind':'pinned_consolidated_IFRS_archive'},
 'ifrs_h126':{'url':'https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1943033','published':'2026-08-26','period_end':'2026-06-30','raw_sha256':'0aca816ec0b0e9fd575c30e52b5228a8510fdbe5b106c4181dfede904f14c86d','pdf_sha256':'63674636432dec5b24b0ff0576bef5e9be8f7895e260b7def8456172f840c5b6','kind':'pinned_consolidated_IFRS_archive'}}
# Direct consolidated issuer release figures, adjusted metrics are NON-IFRS.
# Rounded capex commentary is deliberately distinct from exact cash purchases.
FY=dict(revenue=288739,adjusted_gross_profit=76507,adjusted_ebitda=56471,adjusted_fcf=7608,reported_group_profit=30045,cfo=31763,rounded_capex=24300)
M26=dict(revenue=224166,adjusted_gross_profit=68849,adjusted_ebitda=51174,adjusted_fcf=19827,reported_group_profit=28474,rounded_capex=16100,net_interest_expense=12292,net_debt=131054)
M25=dict(revenue=210727,adjusted_gross_profit=54611,adjusted_ebitda=39815,adjusted_fcf=5211,reported_group_profit=23662,rounded_capex=17500,net_interest_expense=15294,net_debt=142286)
IFRS_FY=dict(revenue=288739,cfo=31763,cash_purchases=24259,cash_interest_paid=21862,acquisitions=491,owner_profit=29926)
IFRS_H126=dict(revenue=141597,cfo=19820,cash_purchases=9218,cash_interest_paid=9265,acquisitions=16,owner_profit=14112)
IFRS_H125=dict(revenue=136859,cfo=7729,cash_purchases=10700,cash_interest_paid=10648,acquisitions=10,owner_profit=6893)
OPERATIONS={
 '2025_live_weight_production_thousand_tonnes':{'broilers':'1109','pigs':'336','turkey':'82'},
 '2025_harvest_thousand_tonnes':'1100','2025_soy_harvest_thousand_tonnes':'300',
 '9m26_reported_group_sales_thousand_tonnes':'993.9','9m26_total_sales_volume_yoy_pct':'-0.3','9m26_issuer_price_factor_pct':'2.5',
 '9m26_channel_changes_pct':{'retail_wholesale':{'volume':'1.1','revenue_per_tonne':'8.7'},'export':{'volume':'-10.1','realization_price':'-5.5'},'foodservice':{'volume':'-0.9','realization_price':'1.5'}},
 '9m26_transport_expense_yoy_pct':'10.4','9m26_sga_wage_expense_yoy_pct':'3.5'}
DRIVER_WEIGHTS={'feed_share_adjusted_cogs':D('.30'),'other_cogs_variable_share':D('.75'),'overhead_variable_share':D('.50')}
SCENARIOS={'downside':('-3','-2','20','8','8','250','5','1.5'),'base':('2','4','7','5','5','0','10','0.3'),'upside':('5','7','-5','3','3','-200','20','-0.5')}
DRIVER_KEYS=('sales_volume_change_pct','realization_price_mix_change_pct','feed_unit_cost_change_pct','other_cost_inflation_pct','overhead_inflation_pct','incremental_funding_rate_bps','capex_change_pct','incremental_working_capital_absorption_pct_revenue')
def roll(fy,new,old,keys):
    if not keys or any(k not in x for k in keys for x in (fy,new,old)):raise ValueError('incomplete comparable period set')
    return {k:D(fy[k])+D(new[k])-D(old[k]) for k in keys}
def history():
    sep=roll(FY,M26,M25,('revenue','adjusted_gross_profit','adjusted_ebitda','adjusted_fcf','reported_group_profit','rounded_capex'))
    jun=roll(IFRS_FY,IFRS_H126,IFRS_H125,tuple(IFRS_FY))
    jun['cfo_less_cash_purchases']=jun['cfo']-jun['cash_purchases']
    if not (0<sep['adjusted_ebitda']<sep['adjusted_gross_profit']<sep['revenue'] and sep['rounded_capex']>0 and M26['net_debt']>0 and min(jun['cash_purchases'],jun['cash_interest_paid'])>0):raise ValueError('expense/units/bridge plausibility')
    sep['adjusted_cogs']=sep['revenue']-sep['adjusted_gross_profit']
    # Residual reproduces EBITDA, NOT reported SG&A.
    sep['gross_profit_to_ebitda_cost_residual']=sep['adjusted_gross_profit']-sep['adjusted_ebitda']
    return sep,jun
def scenario(anchor,inputs,weights=DRIVER_WEIGHTS):
    if len(inputs)!=len(DRIVER_KEYS) or set(weights)!=set(DRIVER_WEIGHTS):raise ValueError('invalid driver shape')
    x=tuple(D(v) for v in inputs)
    if any(not v.is_finite() for v in x) or any(not v.is_finite() or not 0<=v<=1 for v in weights.values()):raise ValueError('nonfinite or invalid driver')
    v,p,f,c,o,rate,cap,wc=x
    if any(not -90<=n<=100 for n in (v,p,f,c,o,cap)) or abs(rate)>1000 or abs(wc)>20:raise ValueError('driver outside stress scope')
    v,p,f,c,o,cap,wc=(k/100 for k in (v,p,f,c,o,cap,wc))
    cost=anchor['adjusted_cogs']; residual=anchor['gross_profit_to_ebitda_cost_residual']
    feed_share=weights['feed_share_adjusted_cogs']; variable=weights['other_cogs_variable_share']; oh_variable=weights['overhead_variable_share']
    revenue=anchor['revenue']*(1+v)*(1+p)
    feed=cost*feed_share*(1+v)*(1+f)
    other=cost*(1-feed_share)*(1+variable*v)*(1+c)
    gross=revenue-feed-other
    overhead=residual*(1+oh_variable*v)*(1+o)
    ebitda=gross-overhead
    spend=anchor['rounded_capex']*(1+cap)
    # Constant net debt shock, not a debt-refinancing prediction. Only increments.
    funding_delta=D(M26['net_debt'])*rate/10000
    wc_delta=revenue*wc
    cash_proxy=anchor['adjusted_fcf']+(ebitda-anchor['adjusted_ebitda'])-(spend-anchor['rounded_capex'])-funding_delta-wc_delta
    return dict(assumptions=dict(zip(DRIVER_KEYS,x)),revenue=revenue,hypothetical_feed_cost=feed,hypothetical_other_cogs=other,adjusted_gross_profit_proxy=gross,ebitda_cost_residual_proxy=overhead,adjusted_ebitda_proxy=ebitda,adjusted_ebitda_margin_pct=100*ebitda/revenue,rounded_capex_proxy=spend,incremental_net_debt_rate_sensitivity=funding_delta,incremental_working_capital_absorption=wc_delta,adjusted_fcf_sensitivity_proxy=cash_proxy)
def serial(x):
    if isinstance(x,D):return str(x.quantize(D('0.001')))
    if isinstance(x,dict):return {k:serial(v) for k,v in x.items()}
    if isinstance(x,(tuple,list)):return [serial(v) for v in x]
    return x
def build(as_of:date):
    r=dict(ticker='GCHE',issuer='INN:7718560636',research_only=True,trading_enabled=False,approved=False,eligible=False,verified_fair_values=0,as_of=as_of.isoformat(),sources=SOURCES,forecast_period='2027-01-01/2027-12-31',anchor_scope='consolidated group, TTM ending 2026-09-30',currency='RUB',unit='million RUB except explicit tonnes, percentages and bps',limitations=[
        '2027 cases are illustrative sensitivities, not issuer guidance or forecasts',
        'September TTM uses FY2025+9M2026−9M2025; no assumed Q4 2026',
        '9M CFO not directly disclosed in releases; June IFRS TTM cash bridge has a separate cutoff',
        'Do not mix live-weight production or internal transfers with group reported sales; no segment revenue reconstructed',
        'Price/mix applied once to consolidated revenue; channel growth observations do not imply weights',
        'Feed share and cost variability are assumptions; own grain production mitigates but does not remove feed risk',
        'Adjusted EBITDA/FCF are issuer non-IFRS measures; model uses incremental cash sensitivity, not IFRS CFO, FCFF or distributable cash',
        'No full cash tax, financing, debt repayment, dividends, acquisitions or investment plan projection'])
    if not date(2026,12,26)<=as_of<=date(2026,12,31):raise ValueError('prospective vintage')
    if any(date.fromisoformat(s['published'])>as_of for s in SOURCES.values()):raise ValueError('future source')
    sep,jun=history()
    r.update(status='explicit_hypothesis_not_forecast',historical={'fy25_issuer_release':FY,'9m26_issuer_release':M26,'9m25_comparative_release':M25,'ttm_ending_2026_09_30_issuer_release':sep,'ttm_ending_2026_06_30_exact_IFRS':jun,'operations':OPERATIONS,'9m26_group_revenue_per_reported_sale_tonne_proxy_rub':D(M26['revenue'])*1000/D('993.9')},driver_weights=DRIVER_WEIGHTS,scenarios={k:scenario(sep,v) for k,v in SCENARIOS.items()},zero_shock_feed_cost_plus_1pct_sensitivity={'assumed_feed_share_20pct':sep['adjusted_cogs']*D('.2')/100,'assumed_feed_share_30pct':sep['adjusted_cogs']*D('.3')/100,'assumed_feed_share_40pct':sep['adjusted_cogs']*D('.4')/100,'unit':'RUB million EBITDA reduction, all else fixed'})
    return serial(r)
