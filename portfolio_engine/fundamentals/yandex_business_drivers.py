"""YDEX management-block scenario sensitivity, not IFRS forecast/valuation."""
from datetime import date
from decimal import Decimal as D

TICKER = 'YDEX'
VINTAGE = date(2026, 12, 26)
SOURCE = 'https://ir.yandex.ru/financial-releases?report=q3&year=2026'
GUIDANCE = 'https://ir.yandex.ru/press-releases?id=10-12-2026-01&year=2026'
# Units: billion RUB; reported 9M26 (external and inter-block turnover mixed).
BLOCKS = {k: tuple(map(D, v.split())) for k, v in {
    'search_ai': '404.7 183.9', 'city': '648.8 84.9',
    'personal': '202.3 5.2', 'b2b': '45.3 11.6',
    'autonomy': '0.4 -18.6', 'other_corporate': '10.0 -18.8',
}.items()}
# city subsegments: GTV, revenue, adjusted EBITDA; not additive to top level.
CITY = {k: tuple(map(D, v.split())) for k, v in {
    'ride': '1332.2 231.0 101.8', 'ecommerce': '897.5 371.2 -10.0',
    'delivery_o2o': '185.9 69.9 -7.0',
}.items()}
PERSONAL = {k: tuple(map(D, v.split())) for k, v in {
    'plus_entertainment': '106.9 6.7', 'fintech': '94.1 3.7', 'loyalty_other': '8.5 -5.3',
}.items()}
GROUP = {k: D(v) for k, v in {
    'revenue': '1169.6', 'adjusted_ebitda': '250.0',
    'ifrs_group_net_profit': '135.9', 'ifrs_operating_profit': '196.3',
    'reported_sum_block_revenue': '1311.5', 'block_revenue_elimination': '-141.9',
    'reported_sum_block_adjusted_ebitda': '248.0', 'block_ebitda_adjustment': '2.0',
    'city_revenue_elimination': '-23.4', 'personal_revenue_elimination': '-7.1',
    'cash_from_operations': '226.7', 'ppe_intangible_cash_purchases': '114.6',
    'lease_principal_paid': '16.1', 'fintech_customer_loan_change': '-60.4',
    'fintech_customer_deposit_and_other_liability_change': '160.6',
    'autor_u_disposal_profit': '25.7',
}.items()}

def validate(blocks=BLOCKS, city=CITY, personal=PERSONAL, group=GROUP):
    if set(blocks)!=set(BLOCKS) or set(city)!=set(CITY) or set(personal)!=set(PERSONAL):
        raise ValueError('missing or duplicate management block')
    if any(v[0]<=0 for v in blocks.values()): raise ValueError('block revenue sign')
    if any(v[0]<=0 or not 0<v[1]<=v[0] for v in city.values()):
        raise ValueError('GTV/revenue sign')
    def check(actual, target, tol):
        if abs(actual-target)>D(tol): raise ValueError('source reconciliation')
    check(sum(v[0] for v in blocks.values()),group['reported_sum_block_revenue'],'.35')
    check(sum(v[1] for v in blocks.values()),group['reported_sum_block_adjusted_ebitda'],'.35')
    check(group['reported_sum_block_revenue']+group['block_revenue_elimination'],group['revenue'],'.15')
    check(group['reported_sum_block_adjusted_ebitda']+group['block_ebitda_adjustment'],group['adjusted_ebitda'],'.15')
    check(sum(v[1] for v in city.values())+group['city_revenue_elimination'],blocks['city'][0],'.25')
    check(sum(v[2] for v in city.values()),blocks['city'][1],'.20')
    check(sum(v[0] for v in personal.values())+group['personal_revenue_elimination'],blocks['personal'][0],'.25')
    check(sum(v[1] for v in personal.values()),blocks['personal'][1],'.20')
    if not group['block_revenue_elimination']<0 or min(group['revenue'],group['adjusted_ebitda'],group['ppe_intangible_cash_purchases'],group['lease_principal_paid'])<=0:
        raise ValueError('group sign')
# Growth and margin ratios, absolute losses; city GTV drivers.
CASES={
 'downside': {'search':('0','.40'), 'personal':('.10','-.01'), 'b2b':('.15','.20'), 'autonomy':('.20','24'), 'other':('.05','23'), 'city':{'ride':('.06','-.005','.06'),'ecommerce':('0','-.02','-.02'),'delivery_o2o':('.08','-.01','-.05')},'elimination_rate':'.115','ebitda_effect':'-1','cash_conversion':'.35','capex_rate':'.12','lease_rate':'.014'},
 'base': {'search':('.08','.45'), 'personal':('.25','.03'), 'b2b':('.28','.27'), 'autonomy':('.50','20'), 'other':('.10','19'), 'city':{'ride':('.12','0','.075'),'ecommerce':('.10','0','0'),'delivery_o2o':('.20','0','-.02')},'elimination_rate':'.108','ebitda_effect':'2','cash_conversion':'.50','capex_rate':'.11','lease_rate':'.014'},
 'upside': {'search':('.16','.48'), 'personal':('.40','.06'), 'b2b':('.40','.32'), 'autonomy':('1.0','17'), 'other':('.15','16'), 'city':{'ride':('.20','.005','.085'),'ecommerce':('.20','.01','.015'),'delivery_o2o':('.30','.01','0')},'elimination_rate':'.10','ebitda_effect':'3','cash_conversion':'.65','capex_rate':'.10','lease_rate':'.014'},
}
def scenario(case):
    out={}; city={}; assumption=CASES[case]
    for key, name in [('search','search_ai'),('personal','personal'),('b2b','b2b')]:
        growth,margin=map(D,assumption[key]); rev=BLOCKS[name][0]*(1+growth)
        out[name]=(rev, rev*margin)
    for key, name in [('autonomy','autonomy'),('other','other_corporate')]:
        growth,loss=map(D,assumption[key]); out[name]=(BLOCKS[name][0]*(1+growth),-loss)
    for key, (gtv,reven,ebitda) in CITY.items():
        grow,delta,margin=map(D,assumption['city'][key]); future_gtv=gtv*(1+grow); rate=reven/gtv+delta
        if not 0<=rate<=1: raise ValueError('city revenue/GTV ratio')
        city[key]=(future_gtv, future_gtv*rate, future_gtv*margin)
    city_gross=sum(v[1] for v in city.values())
    city_elimination=city_gross*GROUP['city_revenue_elimination']/sum(v[1] for v in CITY.values())
    out['city']=(city_gross+city_elimination,sum(v[2] for v in city.values()))
    gross=sum(v[0] for v in out.values()); elimination=-gross*D(assumption['elimination_rate']); revenue=gross+elimination
    adjustment=D(assumption['ebitda_effect']); ebitda=sum(v[1] for v in out.values())+adjustment
    if not 0<revenue<=gross or not 0<=D(assumption['cash_conversion'])<=1: raise ValueError('projected bounds')
    cash=ebitda*D(assumption['cash_conversion']); capex=revenue*D(assumption['capex_rate']); lease=revenue*D(assumption['lease_rate'])
    return {'status':'explicit_hypothesis_not_forecast','case':case,'horizon':'2027-01-01/2027-09-30','assumptions':assumption,'block_metrics':out,'city_details':city,'city_revenue_elimination':city_elimination,'gross_block_revenue':gross,'block_revenue_elimination':elimination,'revenue':revenue,'block_ebitda_adjustment':adjustment,'adjusted_ebitda':ebitda,'implied_adjusted_cost_proxy_not_ifrs_expense':revenue-ebitda,'conditional_cash_conversion_proxy_not_ifrs_cfo':cash,'cash_purchases_assumption':capex,'conditional_cash_less_purchases_proxy_not_fcff':cash-capex,'lease_principal_assumption':lease,'conditional_cash_less_purchases_and_lease_proxy':cash-capex-lease,'verified_forecast':False,'approved':False,'eligible':False}
def serial(obj):
    if isinstance(obj,D): return str(obj.quantize(D('.001')))
    if isinstance(obj,dict): return {k:serial(v) for k,v in obj.items()}
    if isinstance(obj,(list,tuple)): return [serial(v) for v in obj]
    return obj
def build(as_of:date):
    if not VINTAGE<=as_of<date(2027,1,1): raise ValueError('prospective vintage')
    validate()
    cash=GROUP['cash_from_operations']; purchases=GROUP['ppe_intangible_cash_purchases']; lease=GROUP['lease_principal_paid']
    net_two=GROUP['fintech_customer_loan_change']+GROUP['fintech_customer_deposit_and_other_liability_change']
    historical={'period':'2026-01-01/2026-09-30','status':'issuer_reported_unaudited_condensed','blocks':BLOCKS,'city_subsegments':CITY,'personal_subsegments':PERSONAL,'group':GROUP,'cash_less_purchases':cash-purchases,'cash_less_purchases_and_lease':cash-purchases-lease,'net_change_two_fintech_working_capital_lines':net_two,'cfo_less_two_fintech_lines_diagnostic_not_normalized':cash-net_two,'cash_less_purchases_excluding_two_fintech_lines':cash-net_two-purchases,'cash_less_purchases_and_lease_excluding_two_fintech_lines':cash-net_two-purchases-lease}
    scenarios=[scenario(c) for c in CASES]
    return serial({'ticker':TICKER,'research_only':True,'trading_enabled':False,'review_as_of':as_of.isoformat(),'vintage':VINTAGE.isoformat(),'units':'billion RUB unless explicitly ratio','source':[{'url':SOURCE,'published':'2026-10-29','period_end':'2026-09-30'},{'url':GUIDANCE,'published':'2026-12-10','status':'issuer_guidance_not_actual','fy2026_adj_ebitda_approx':'350','medium_term_capex_share_revenue':'0.10–0.12','revenue_guidance_not_reinstated':True}], 'historical':historical,'scenarios':scenarios,'status':'explicit_scenario_sensitivity','approved_valuations':0,'verified_forecasts':0,'limitations':['matched nine-month horizon, no seasonality extrapolation','block revenues include inter-block flows; city subsegments consolidated before group; rounding as printed','adjusted EBITDA is non-IFRS, excludes specific noncash and nonrecurring charges; not net profit or cash','operating cash includes fintech liability and customer-loan changes; excluding only two lines is a diagnostic, not normalized CFO','cash conversion assumed, not estimated from historical ratio; no terminal value, distributions, price, or valuation','model expires at vintage end; refresh after new filing']})
