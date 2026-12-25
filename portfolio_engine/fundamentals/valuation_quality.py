"""Offline, conditional RUB valuations. No verified or portfolio output."""
import argparse
import json
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
import re

from .manual_filing_report import DEFAULT_EVIDENCE, review, require_paper
from .valuation_engine import bank_value, fcff_equity, n
from .common_valuation_horizon import hypothetical_total_return, continuation

ISSUERS = {'MRKP': 'INN:5260200603', 'MRKU': 'INN:6671163413', 'SBER': 'INN:7707083893'}
COMMON = 'shares diluted_shares price ofz10y equity_spread'.split()
GRID = ('distribution_per_share tariff_revenue cash_opex operating_tax delta_wc capex debt excess_cash net_debt '
        'minorities other_claims nonoperating_assets debt_weight after_tax_debt_spread').split()
BANK = 'common_book normalized_roe payout capital_payout_limit'.split()
# Research stresses, never observations. No nominal terminal growth.
CASES = [('stress', D('.05'), D('.02')), ('cautious', D('.025'), D('.01')),
         ('flat', D(0), D(0))]


def fields(ticker):
    return COMMON + (BANK if ticker == 'SBER' else GRID)


def validate(ticker, packet, cutoff):
    """Reviewed ledger. Hashes identify sources, not proof of their contents."""
    require_paper(packet)
    period = date.fromisoformat(packet['period_end'])
    scope = packet['scope']
    flags = ['perimeter', 'ordinary_rights', 'period_bridge', 'independent_review']
    flags += (['roe_book_basis', 'terminal_full_payout_capacity'] if ticker == 'SBER'
              else ['tariff_order', 'capex_plan', 'lease_basis', 'sustainable_run_rate', 'stressed_distribution_capacity'])
    if (packet['as_of'] != cutoff.isoformat() or not 0 <= (cutoff-period).days <= 180
            or scope != [ISSUERS[ticker], 'IFRS', 'RUB', 'million', 'ordinary']
            or packet['ticker'] != ticker):
        raise ValueError('scope_or_date')
    for key in flags:
        if packet['confirmed'][key] is not True:
            raise ValueError(key)
    rows = packet['inputs']
    if set(rows) != set(fields(ticker)):
        raise ValueError('unexpected_or_missing_inputs')
    values = {}
    for key, row in rows.items():
        anchor = cutoff if key in COMMON or key.endswith('spread') or key == 'debt_weight' else period
        if (row['scope'] != scope or row['date'] != anchor.isoformat()
                or not anchor <= date.fromisoformat(row['published']) <= date.fromisoformat(row['seen']) <= cutoff
                or not re.fullmatch(r'https://[^\s]+', row['url'])
                or not re.fullmatch('[a-f0-9]{64}', row['sha256'])
                or not row['locator'].strip()):
            raise ValueError('source_or_period:' + key)
        values[key] = n(row['value'])
        if values[key] < 0 and key not in ('net_debt', 'delta_wc'):
            raise ValueError('negative:' + key)
    v = values
    if (min(v[k] for k in COMMON) <= 0 or v['shares'] != v['diluted_shares']
            or v['shares']*10**6 != (v['shares']*10**6).to_integral_value()):
        raise ValueError('common_basis_or_dilution')
    if ticker == 'SBER':
        if not 0 < v['payout'] <= v['capital_payout_limit'] <= 1:
            raise ValueError('capital_capacity')
    elif (v['net_debt'] != v['debt']-v['excess_cash'] or not 0 <= v['debt_weight'] < 1
          or bool(v['debt']) != bool(v['debt_weight']) or min(v['tariff_revenue'], v['capex']) <= 0):
        raise ValueError('grid_bridge')
    return v


def scenario(ticker, v, haircut, shock):
    rf = v['ofz10y'] + shock
    ke = rf + v['equity_spread']
    shares = v['shares']
    if ticker == 'SBER':
        roe = v['normalized_roe'] * (1-haircut)
        dividends, _, terminal, value, _ = bank_value(
            v['common_book']/shares, roe, v['payout'], roe, 0, ke)
        cash = dividends[0]
        exit_value = continuation(value, cash, ke)
        detail = dict(roe=roe, terminal_pv_per_share=terminal)
    else:
        kd = rf + v['after_tax_debt_spread']
        wacc = ke*(1-v['debt_weight']) + kd*v['debt_weight']
        fcff = (v['tariff_revenue']*(1-haircut) - v['cash_opex'] - v['operating_tax']
                - v['delta_wc'] - v['capex']*(1+haircut))
        bridge = fcff_equity([fcff], wacc, unit='million RUB', terminal_next=fcff, growth=0,
                             debt=v['debt'], excess_cash=v['excess_cash'],
                             minorities=v['minorities'], other_senior_claims=v['other_claims'],
                             nonoperating_assets=v['nonoperating_assets'])
        value = bridge['equity_residual']/shares
        # Flat enterprise and bridge. Do not equate FCFF with dividends.
        exit_value = value
        cash = v['distribution_per_share']
        if cash * shares > fcff - kd * v['debt']:
            raise ValueError('unfunded_distribution')
        detail = dict(wacc=wacc, fcff_million=fcff, terminal_ev_pv_million=bridge['terminal_pv'])
    if value <= 0 or not 0 < ke < 1:
        raise ValueError('nonpositive_equity_or_invalid_rate')
    gross = hypothetical_total_return(v['price'], exit_value, cash)
    return dict(ofz=rf, cost_of_equity=ke, value_rub=value, gross_1y_if_converges=gross,
                gap=value/v['price']-1, **detail)


def assess(ticker, packet, cutoff):
    result = dict(ticker=ticker, model='bank_ri' if ticker == 'SBER' else 'grid_fcff',
                  eligible=False, approved=False, valuation_verified=False, scenarios=[])
    if packet is None:
        return dict(result, blockers=['missing_reviewed_packet'], required_inputs=fields(ticker))
    try:
        v = validate(ticker, packet, cutoff)
        rows = []
        for name, haircut, shock in CASES:
            row = scenario(ticker, v, haircut, shock)
            up = scenario(ticker, v, haircut, shock+D('.01'))
            rows.append(dict(name=name, haircut=haircut, value_plus_100bp=up['value_rub'], **row))
        return dict(result, scenarios=rows, status='conditional_only', blockers=[],
                    gross_range_1y_if_converges=[min(r['gross_1y_if_converges'] for r in rows),
                                                max(r['gross_1y_if_converges'] for r in rows)],
                    range_rub=[min(r['value_rub'] for r in rows), max(r['value_rub'] for r in rows)])
    except (KeyError, ValueError, TypeError, ArithmeticError, AttributeError) as exc:
        return dict(result, blockers=[str(exc) or type(exc).__name__])


def report(raw, cutoff, packets):
    # No positions needed. Provisional evidence can never populate a scenario.
    empty = dict(research_only=True, trading_enabled=False, book={'positions': {}})
    archive = review(json.loads(raw), json.loads(DEFAULT_EVIDENCE.read_bytes()), empty, cutoff)
    if archive['invalid_review_rows'] or archive['manually_checked_reports'] != 6:
        raise ValueError('manual_evidence_mismatch')
    items = {i['ticker']: i for i in archive['reviewed_issuers']}
    if set(items) != {'MRKP', 'MRKU'} or set(packets) - ISSUERS.keys():
        raise ValueError('unexpected_universe')
    rows = []
    for ticker in ISSUERS:
        row = assess(ticker, packets.get(ticker), cutoff)
        if ticker in items:
            item = items[ticker]
            if item['issuer'] != ISSUERS[ticker] or len(item['documents']) != 3:
                raise ValueError('issuer')
            ttm = item['provisional_ttm']
            row['archive_ttm_thousand_rub'] = ttm
            row['archive_gaps'] = ttm['limitations']
        elif ticker == 'SBER':
            bank = json.loads(DEFAULT_EVIDENCE.with_name('sber_conditional_equity_evidence_2026_12_20.json').read_bytes())
            if date.fromisoformat(bank['review_date']) <= cutoff:
                row['archive_gaps'] = [bank['actual'][k] for k in ('source_status', 'roe_definition_limitation')]
        rows.append(row)
    return dict(research_only=True, trading_enabled=False, as_of=cutoff.isoformat(),
                state_sha256=sha256(raw).hexdigest(), archive_counts=archive['archive_counts'], rows=rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--as-of', type=date.fromisoformat, required=True)
    parser.add_argument('--packets', type=Path)
    args = parser.parse_args()
    raw = args.packets.read_bytes() if args.packets else None
    data = report(args.state.read_bytes(), args.as_of, json.loads(raw) if raw else {})
    data['packets_sha256'] = sha256(raw).hexdigest() if raw else None
    print(json.dumps(data, default=str, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
