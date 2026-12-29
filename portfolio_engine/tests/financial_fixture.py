"""Synthetic registry and reviewer used only by offline tests."""
from datetime import timedelta
from hashlib import sha256
from portfolio_engine.paper.financial_provenance import Receipt, ROUTES, digest

DOC = b"synthetic issuer document"
HASH = sha256(DOC).hexdigest()


def financial(t, issuer, isin, now, sector="industrial"):
    facts = {
        "industrial":dict(cfo=500,capex=100,fcf=400,net_income=200),
        "bank":dict(common_book=10000,shares=100,capital_payout_limit=.9,roe=.15,payout=.4,
                    terminal_roe=.13,growth=.04,cost_of_equity=.18),
        "holding":dict(segments={"one":200,"two":300},unallocated_debt=100,
                       unallocated_cash=20,unallocated_claims=10)
    }
    return dict(schema="financial/1",ticker=t,issuer=issuer,isin=isin,share_class="ordinary",
                sector=sector,industry="energy" if sector=="industrial" else sector,route=ROUTES[sector],perimeter="IFRS_GROUP_TTM",currency="RUB",
                scale=1,period=(now-timedelta(days=365)).isoformat(),
                as_of=(now-timedelta(days=1)).isoformat(),
                published_at=(now-timedelta(seconds=200)).isoformat(),
                known_at=(now-timedelta(seconds=100)).isoformat(),url="https://example.org",
                content_sha256=HASH,version="original",revision=0,facts=facts[sector])


def receipt(f, now, scenario=None):
    return Receipt(f["ticker"],f["issuer"],f["isin"],"ordinary",f["sector"],ROUTES[f["sector"]],
                   f["industry"],DOC,digest(f),now.isoformat(),(now+timedelta(days=1)).isoformat(),"8"*64,scenario)
