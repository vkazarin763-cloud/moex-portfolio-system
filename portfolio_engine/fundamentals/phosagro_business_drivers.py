"""PHOR driver sensitivity on exact disclosed group IFRS periods; no valuation/trading."""
from datetime import date
from decimal import Decimal as D
SOURCES = [
    dict(period='FY2025', published='2026-04-30', url='https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1925210', raw_sha256='707dde5ecc48cd5aa6c0e06c8c9ced40b165ceacfb67bfe800b27d5f0f662325', pdf_sha256='c5600649416af90606706c73d62b4f2741a68e42dbf7216f2b6ee501bfaa09e6', pages=[8,10,22], note='consolidated annual IFRS'),
    dict(period='9M2026 and 9M2025 comparative', published='2026-10-23', url='https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1948230', raw_sha256='bc3e906b574edc289d5a40e1913a0001a783c6fd9e094900def65ebc22e4aaf3', pdf_sha256='a1fcc0a6eb361889625ee06785c3044a75db243d4e383d9264e89746dd7a1c1b', pages=[3,4,5,7,12], note='IAS 34 interim review qualified for non-disclosure of segment information; acquisition cash flow also disclosed'),
    dict(period='FY2025 physical sales', url='https://ar2025.phosagro.ru/perfomance-review/operational-performance/', note='issuer report, sales table; retrieved 2026-12-26'),
    dict(period='FY2025 income review', url='https://ar2025.phosagro.ru/perfomance-review/financial-performance/', note='issuer financial review; retrieved 2026-12-26')]
# Columns: FY25, 9M26, 9M25 comparative. Million RUB; expense/purchase positive,
# working-capital and FX signed.
ROWS = dict(revenue=(573628,446061,441736), product_revenue=(547893,433835,421305), other_revenue=(25735,12226,20431), production_cogs=(324577,302528,241561), resale_cogs=(22682,10504,18121), sulfur=(41152,73751,29452), potash=(26461,20195,19172), gas=(22824,17822,16980), ammonia=(18895,13314,15139), admin_and_selling=(45288,38573,32215), other_taxes=(11856,9329,8863), other_net_expenses=(10489,11516,7030), operating_fx=(-23131,3459,-18626), operating_profit=(135605,77070,115320), depreciation=(40712,35108,30343), cfo_before_wc=(176519,112322,145782), receivables_wc=(-18961,-38352,13431), inventory_wc=(-8603,-4869,-2696), payables_wc=(1989,158,-6674), cfo_before_tax_interest=(150944,69259,149843), cash_tax=(34430,4936,22702), cash_interest=(23400,19733,18160), cfo=(93114,44590,108981), purchases=(67296,59442,47676), capitalized_interest=(9280,6018,7421), lease_principal=(1208,1205,875))
INPUTS=('sulfur','potash','gas','ammonia')
OVERHEAD=('admin_and_selling','other_taxes','other_net_expenses')
WC=('receivables_wc','inventory_wc','payables_wc')
P=D('9413.2'); N=D('2619.0') # 2025 physical sales, thousand tonnes.
PRODUCTS={'DAP_MAP':'4538.4','NPK':'3528.3','NPS':'683.1','APP':'162.0','MCP':'501.4','ammonium_nitrate':'688.7','urea':'1785.0','ammonium_sulfate':'145.3'}
FACTORS=('p_volume','n_volume','price','other','sulfur','potash','gas','ammonia','residual_cost','overheads','depreciation','wc_rate','cash_tax','cash_interest','purchases','capitalized_interest','lease_principal')
CASES={
 'downside':('-0.02','-0.03','-0.12','-0.02','0.20','0.10','0.10','0.08','0.07','0.06','0.08','0.13','-0.10','0.10','0.05','0.05','0.05'),
 'base':('0.02','0.01','0','0.03','-0.15','0.03','0.08','0.02','0.045','0.05','0.08','0.08','0.10','0','0.04','0','0.05'),
 'upside':('0.04','0.03','0.10','0.05','-0.30','-0.03','0.05','-0.04','0.03','0.04','0.08','0.04','0.25','-0.07','0.03','0','0.05')}
def fmt(v):
    return str(v.quantize(D('0.001')))
def vals(out):
    return {k:fmt(v) for k,v in out.items()}
def verify(h):
    signed={'operating_fx','receivables_wc','inventory_wc','payables_wc','operating_profit','cfo','cfo_before_tax_interest','cfo_before_wc'}
    if set(h)!=set(ROWS) or any(not v.is_finite() or (v<0 and k not in signed) for k,v in h.items()):
        raise ValueError('PHOR historical schema/signs')
    if h['revenue']<=0 or h['production_cogs']<=sum(h[k] for k in INPUTS):
        raise ValueError('PHOR revenue/cost coverage')
    if h['revenue']!=h['product_revenue']+h['other_revenue']:
        raise ValueError('PHOR revenue bridge')
    if h['operating_profit']!=h['revenue']-h['production_cogs']-h['resale_cogs']-sum(h[k] for k in OVERHEAD)+h['operating_fx']:
        raise ValueError('PHOR operating profit bridge')
    if h['cfo_before_tax_interest']!=h['cfo_before_wc']+sum(h[k] for k in WC) or h['cfo']!=h['cfo_before_tax_interest']-h['cash_tax']-h['cash_interest']:
        raise ValueError('PHOR disclosed CFO bridge')
def historical():
    periods=[{k:D(v[i]) for k,v in ROWS.items()} for i in range(3)]
    for h in periods: verify(h)
    ttm={k:periods[0][k]+periods[1][k]-periods[2][k] for k in ROWS}
    verify(ttm)
    if sum(map(D,list(PRODUCTS.values())[:5]))!=P or sum(map(D,list(PRODUCTS.values())[5:]))!=N:
        raise ValueError('PHOR volume mix reconciliation')
    return periods,ttm
def metrics(h):
    return dict(**h, gross_profit=h['revenue']-h['production_cogs']-h['resale_cogs'], ex_operating_fx_profit=h['operating_profit']-h['operating_fx'], wc_delta=sum(h[k] for k in WC), cfo_less_purchases=h['cfo']-h['purchases'], cfo_less_purchases_capitalized_interest_lease=h['cfo']-h['purchases']-h['capitalized_interest']-h['lease_principal'])
def model(h, assumptions):
    verify(h)
    a=dict(zip(FACTORS,map(D,assumptions)))
    if len(assumptions)!=len(FACTORS) or any(not x.is_finite() or not -D('.9')<x<D('1') for x in a.values()) or a['wc_rate']<0:
        raise ValueError('PHOR scenario assumptions')
    v=(P*(1+a['p_volume'])+N*(1+a['n_volume']))/(P+N)
    prod_rev=h['product_revenue']*v*(1+a['price']);other_rev=h['other_revenue']*(1+a['other']);rev=prod_rev+other_rev
    costs={k:h[k]*v*(1+a[k]) for k in INPUTS}
    residual=h['production_cogs']-sum(h[k] for k in INPUTS)
    residual_cost=residual*(D('.5')+D('.5')*v)*(1+a['residual_cost'])
    prod_cogs=sum(costs.values())+residual_cost
    resale=h['resale_cogs']*(1+a['other'])
    overhead=sum(h[k] for k in OVERHEAD)*(1+a['overheads'])
    ebit=rev-prod_cogs-resale-overhead
    ebit0=h['operating_profit']-h['operating_fx']
    dep=h['depreciation']*(1+a['depreciation'])
    prewc=h['cfo_before_wc']+(ebit-ebit0)+(dep-h['depreciation'])
    wc=rev*a['wc_rate']; tax=h['cash_tax']*(1+a['cash_tax']); interest=h['cash_interest']*(1+a['cash_interest'])
    cfo=prewc-wc-tax-interest
    purchase=h['purchases']*(1+a['purchases']); cap_interest=h['capitalized_interest']*(1+a['capitalized_interest']); lease=h['lease_principal']*(1+a['lease_principal'])
    out=dict(revenue=rev, product_revenue=prod_rev, other_revenue=other_rev, production_cogs=prod_cogs, residual_production_cogs=residual_cost, resale_cogs=resale, gross_profit=rev-prod_cogs-resale, other_operating_expenses=overhead, ex_operating_fx_profit=ebit, depreciation=dep, proxy_cfo_before_wc=prewc, wc_outflow_assumed=wc, cash_tax=tax, cash_interest=interest, proxy_cfo=cfo, purchases=purchase, capitalized_interest=cap_interest, lease_principal=lease, proxy_cfo_less_purchases=cfo-purchase, proxy_cfo_less_purchases_capitalized_interest_lease=cfo-purchase-cap_interest-lease, **costs)
    return dict(status='explicit_hypothesis_not_forecast', assumptions=vals(a), assumptions_units='fractional change vs TTM except wc_rate (fraction of scenario revenue)', reference_weighted_volume_factor=fmt(v), metrics_million_rub=vals(out))
def build(as_of):
    if not date(2026,12,26)<=as_of<date(2027,1,1):
        raise ValueError('PHOR outside fixed prospective scenario vintage')
    periods,h=historical()
    return dict(ticker='PHOR', research_only=True, trading_enabled=False, approved_valuation=False, fair_value=None, as_of=as_of.isoformat(), forecast_horizon='FY2027 illustrative sensitivity to 12M to 2026-09-30 anchor; not 2026 FY forecast', units='million RUB, volumes explicitly thousand tonnes', sources=SOURCES, historical=dict(periods={k:vals(metrics(v)) for k,v in zip(('FY2025','9M2026','9M2025_comparative'),periods)}, reported_arithmetic_TTM=vals(metrics(h)), physical_FY2025=dict(phosphate_feed='9413.2', nitrogen='2619.0', total='12032.2', product_mix_thousand_t=PRODUCTS, phosphate_weight_pct=fmt(100*P/(P+N)), combined_revenue_to_volume_proxy_thousand_rub_per_t=fmt(periods[0]['product_revenue']/(P+N)), realized_price_verified=False)), scenarios={k:model(h,a) for k,a in CASES.items()}, limitations=['9M26 review qualified for absent IFRS segment data; 2026 consolidated segment volumes and individual realized prices not independently verified. FY2025 product mix weights are static scenario sensitivity proxies, not current mix or forecasts.', 'FY2025 combined fertilizer revenue divided by volume is only a scope-sensitive proxy, not realized selling price or a pure DAP price. No individual product revenue allocation or USD/RUB conversion.', 'TTM = FY25 + 9M26 - same-report 9M25 comparative; arithmetic reported group perimeter, not audited TTM or confirmed organic perimeter (acquisition cash flow noted).', 'Input costs scaled by reference weighted volume and explicit unit-cost assumptions. Residual production COGS assumed 50% volume-sensitive, remaining operating expenses by overhead factor; no extra duplicate COGS or VAT.', 'Cash bridge conditional, preserves historical residual vs normalized operating earnings; depreciation already embedded in expenses and added back once. Actual CFO already deducts cash tax and financial expenses; capitalized interest and lease principal separately deducted after purchases.', 'CFO less purchase rows (and separate expanded proxy) neither issuer FCF nor FCFF/FCFE; no price target, verified prospective return, organic growth claim or actual trade.'])
