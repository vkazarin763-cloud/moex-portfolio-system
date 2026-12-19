"""Hash-bound reviewed evidence, not automated extraction or ranking."""
from hashlib import sha256

REVIEWS = {
    "YDEX": {
        "url":"https://yastatic.net/s3/ir-docs/prospectus/financials/YANDEX_IFRS_REPORT_FY2025.pdf",
        "digest":"c71f47bd010cb2b67d8d7aea4c118405792ffc45ff343fcad978884fe3fdedd5",
        "status":"reviewed_ifrs_sector_model_required",
        "reporting_basis":"IFRS",
        "published":"2026-03-20",
        "publication_url":"https://yandex.e-disclosure.ru/portal/files.aspx?id=39059&type=4",
        "inn":"3900019850","isin":"RU000A10T7T19",
        "identity_url":"https://www.moex.com/ru/stocks/ydex",
        "pages":[3,7,8,10],
        "metrics":{
            2025:{"revenue":1441098,"net_income":79579,"total_assets":1368342,"equity":351216,"total_debt":269672,"operating_cash_flow":282330},
            2024:{"revenue":1094560,"net_income":11468,"total_assets":1098688,"equity":293797,"total_debt":260057,"operating_cash_flow":203185},
        },
        "financial_services_liabilities":{2025:267470,2024:108056},
        "debt_definition":"current plus noncurrent debt obligations, excluding leases and separate financial-services liabilities",
        "audit":"unmodified IFRS opinion",
        "ranking_excluded_reason":"material financial-services business; cash flows include customer deposits and lending",
    },
    "PLZL": {
        "url":"https://sustainability.polyus.com/upload/iblock/d6b/godovoy_obzor_pao_polyus_za_2025_god.pdf",
        "digest":"7d6a1cdfc6df9465dadd5f1c617d01d834dd8cddb494b2c93b960ce34add0a61",
        "status":"reviewed_disclosed_non_ifrs",
        "reporting_basis":"disclosed_consolidated_non_ifrs",
        "published":"2026-07-24",
        "pages":[109,110,112,113],
        "metrics":{
            2025:{"revenue":712773,"net_income":314142,"total_assets":1250409,"equity":271919,"total_debt":788271,"operating_cash_flow":443933},
            2024:{"revenue":694768,"net_income":305538,"total_assets":1151895,"equity":127015,"total_debt":879750,"operating_cash_flow":323734},
        },
        "debt_definition":"current and noncurrent loans and borrowings",
        "ranking_excluded_reason":"Note 2 states disclosed statements do not replace full IFRS",
    },
}

def reviewed_record(snapshot):
    meta=REVIEWS[snapshot.ticker]
    if snapshot.source["url"]!=meta["url"] or sha256(snapshot.content).hexdigest()!=meta["digest"]:
        raise ValueError("Reviewed source URL or content digest changed")
    return {**meta,"extraction_method":"reviewed_source_values_bound_to_downloaded_revision",
            "currency":"RUB","unit":"million","eligible_for_scoring":False}
