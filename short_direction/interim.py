"""Historical comparisons only. No input to eligibility or the trading book."""
from decimal import Decimal as D
from model import stamp,require,rules
from copy import deepcopy

OBSERVED="2027-01-02T03:42:01+00:00"
ANCHORS={"MSNG":["INN:7705035012","RU0008958863"],"PHOR":["INN:7736216869","RU000A0JRKT8"],"SELG":["INN:1402047184","RU000A0JPR50"],"PRMD":["INN:9702034818","RU000A108JF7"]}
# Both columns are extracted from ONE interim publication. Current, comparative.
MSNG=dict(url="https://www.mosenergo.ru/d/textpage/ce/206/fs_me_2609ru.pdf",
    sha256="bba6808bc046490d7bfebe75b33ae1831c259531048dbf2736a8082cd991f34e",
    release="https://www.mosenergo.ru/press/news/2026/11/813/",
    release_sha256="f182a232bc45e5a462ca90393649f7f8503302ce45a2fa66a73a526782a23c12",
    published="2026-11-02T13:31:00+03:00",signed="2026-10-30",
    end="2026-09-30",prior="2025-09-30",months=9,unit="million RUB",
    scope="consolidated IAS 34 unaudited",route="industrial",revision="prior_restated",
    revenue=[225224,193386],operating_profit=[3253,7147],cfo=[15952,18736],
    interest_paid=[373,224],other_interest_expense=[474,298],
    discount=[315,399],financial_expense=[789,697],
    original_prior_operating_profit=-16,policy_adjustment=7163,
    pages=dict(income=4,cash=5,policy=[9,10],interest=23))
# Separately supplied issuer observations. No independent retrieval here.
PARTIAL={
    "SELG":dict(url="https://seligdar.ru/upload/investors/results-and-reports/Seligdar_9M2026_IFRS_rus.pdf",
        upstream_sha256="78caf5e18be2f4acf27193cef312a302e6a8f9a8a1c3d780107ab7ae2d2c4c1b",
        review_date="2026-11-20",published=None,end="2026-09-30",months=9,unit="thousand RUB",
        operating_profit=[18700156,10142294],net_financial_expense=[14848837,6548976],
        cfo=[-10390866,None],interest_paid=[-17213625,None],interest_expense=None,
        reason="timeout_missing_comparatives_and_publication"),
    "PRMD":dict(url="https://promomed.pro/novosti/rezultaty-promomed-za-1-polugodie-2026-operezhayushchiy-rost-i-liderstvo-vyruchka-i-ebitda-76-podtverzhdenie-prognoza-na-2026-god/",
        release_day="2026-08-31",end="2026-06-30",months=6,unit="billion RUB",
        revenue=[22.8,13.0],cfo=[-1.8,-0.7],ebitda_margin_pct=[34,34],
        operational_only=dict(url="https://promomed.pro/novosti/promomed-anonsiruet-silnoe-zavershenie-goda-vyruchka-za-9-mes-113-prognoz-po-godovoy-vyruchke-uvelichen-do-70/",release_day="2026-11-23",
                              end="2026-09-30",revenue=40.6,yoy_pct=113),
        reason="timeouts_expired_half_year_operational_update_only"),
    "PHOR":dict(url="https://www.phosagro.ru/ori/phosagro/godovaya-i-promezhutochnaya-bukhgalterskaya-otchetnost-obshchestva/",
        index_sha256="b1b418cdfe0be2faeaf447cbeb21632a46ce7071b97c37d643612f3b397b20b0",
        reason="no_unambiguous_direct_interim_pdf")
}

def comparison(doc,cutoff):
    require(doc==MSNG)
    if stamp(cutoff)<stamp(OBSERVED) or stamp(cutoff)<stamp(doc["published"]):
        return None
    require(doc["original_prior_operating_profit"]+doc["policy_adjustment"]==doc["operating_profit"][1])
    for i in range(2):
        require(doc["discount"][i]+doc["other_interest_expense"][i]==doc["financial_expense"][i])
    result={}
    pairs=[("operating_profit","revenue",100),("cfo","revenue",100),
           ("operating_profit","other_interest_expense",1)]
    for (key,threshold),(a,b,scale) in zip(rules["industrial"],pairs,strict=True):
        new,old=[D(doc[a][i])*scale/doc[b][i] for i in range(2)]
        result[key]=dict(current=str(new),prior=str(old),delta=str(new-old),hit=new-old<=threshold)
    return dict(metrics=result,hits=sum(r["hit"] for r in result.values()),
                coverage_basis="operating profit / note 15 other interest expense",
                reason="restated_prior_not_original_reviewed",financial=None)

def attach_interim(rows,cutoff):
    if stamp(cutoff)<stamp(OBSERVED):
        return
    for row in rows:
        t=row["ticker"]
        if t not in ANCHORS:
            continue
        require([row["issuer_key"],row["isin"]]==ANCHORS[t])
        note=dict(observed_at=OBSERVED,source=deepcopy(MSNG if t=="MSNG" else PARTIAL[t]),
                  status="historical_only",financial=None,execution_allowed=False,paper_fill_allowed=False)
        if t=="MSNG":
            require(row.get("gics") not in (40,))
            note.update(comparison(note["source"],cutoff))
        row["interim_trace"]=note
