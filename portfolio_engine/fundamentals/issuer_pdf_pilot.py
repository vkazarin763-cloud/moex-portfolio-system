"""Read-only, issuer-specific PDF pilot; no quotes, broker or database access.

The PDF is the integrated annual report's original IFRS section, published
on the issuer site. Both annual columns become available at the same report
availability date. Review values are acceptance checks, never fallback data.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import json
import re
from zoneinfo import ZoneInfo

import requests

from portfolio_engine.fundamentals.quality_scoring import score_fundamental_quality
from portfolio_engine.fundamentals.statements import FinancialStatement

SOURCE = "https://ar2025.phosagro.ru/pdf-cutted/ru/ar/additional-information/consolidated-financial-statements/page.pdf"
IDENTITY = "https://www.moex.com/ru/listing/securities-cards.aspx?code=RU000A0JRKT8"
PUBLICATION_EVIDENCE = "https://www.e-disclosure.ru/portal/files.aspx?id=573&type=2"
PUBLISHED_AT = datetime(2026, 7, 6, 23, 59, 59, tzinfo=ZoneInfo("Europe/Moscow"))
MAX_BYTES = 35 * 1024 * 1024
# Independently reviewed from the issuer's 2025 IFRS financial tables.
# Values are in RUB million. Total debt is loans and bonds, excluding leases.
REVIEWED = {
    2025: {"revenue": 573628, "net_income": 114243, "total_assets": 663888,
           "equity": 239793, "total_debt": 328777, "operating_cash_flow": 93114},
    2024: {"revenue": 507689, "net_income": 84469, "total_assets": 592470,
           "equity": 164722, "total_debt": 331623, "operating_cash_flow": 92717},
}
NUMBER = re.compile(r"(?<![\w,])(?:\(?-?\d{1,3}(?:,\d{3})+\)?|\(?-?\d+\)?)(?![\w,])")


def _number(token: str) -> int:
    return int(token.replace(",", "").replace("(", "-").replace(")", ""))


def _values(row: str) -> list[int]:
    return [_number(match.group()) for match in NUMBER.finditer(row)]


def _find(rows: list[str], label: str, *, count: int = 1) -> list[list[int]]:
    pattern = re.compile(r"^" + re.escape(label) + r"(?:\s|$)", re.I)
    results = []
    for row in rows:
        if pattern.match(row.strip()):
            # Exact row labels; do not select "Итого капитала и обязательств",
            # cash before tax, or other similarly named accounting lines.
            suffix = pattern.sub("", row.strip(), count=1).strip()
            if suffix and re.match(r"[\d(–\-]", suffix):
                values = _values(suffix)
                if len(values) >= 2:
                    results.append(values)
    if len(results) != count:
        raise ValueError(f"Expected {count} numeric rows for {label!r}, found {len(results)}")
    return results


def extract_metrics(balance: list[str], cashflow: list[str], revenue: list[str],
                    equity_movement: list[str]) -> dict[int, dict[str, int]]:
    assets = _find(balance, "Итого активов")[0][-2:]
    equity = _find(balance, "Итого капитала")[0][-2:]
    debt_rows = _find(balance, "Кредиты и облигации", count=2)
    debt = [sum(row[-2+i] for row in debt_rows) for i in range(2)]
    cash = _find(cashflow, "Денежные средства от операционной деятельности")[0][-2:]
    rev = _find(revenue, "Выручка")[0][-2:]
    # The spread navigation marker overlaps the 2024 profit row in the PDF.
    # Strip only that known layout marker, not arbitrary row prefixes.
    equity_movement = [re.sub(r"^06\s+(?=Прибыль за отчетный год\s)", "", row) for row in equity_movement]
    profit_rows = _find(equity_movement, "Прибыль за отчетный год", count=2)
    # Equity movement table is chronological: 2024 profit, then 2025 profit.
    profit = [profit_rows[1][-1], profit_rows[0][-1]]
    metrics = {year: dict(zip(
        ("revenue", "net_income", "total_assets", "equity", "total_debt",
         "operating_cash_flow"),
        (rev[i], profit[i], assets[i], equity[i], debt[i], cash[i]),
    )) for i, year in enumerate((2025, 2024))}
    if metrics != REVIEWED:
        raise ValueError("Extracted IFRS values differ from independently reviewed figures")
    return metrics


def _rows(page, half: str, *, rotated_clockwise: bool = False) -> list[str]:
    """Group words into rows in a landscape or rotated table."""
    import pymupdf
    rect = page.rect
    mid = (rect.x0 + rect.x1) / 2
    clip = pymupdf.Rect(rect.x0, rect.y0, mid, rect.y1) if half == "left" else (
        pymupdf.Rect(mid, rect.y0, rect.x1, rect.y1)
    )
    # The equity-movement table is printed sideways, with text running
    # downward and logical rows progressing from right to left.
    across = (lambda w: -(w[0] + w[2]) / 2) if rotated_clockwise else (
        lambda w: (w[1] + w[3]) / 2
    )
    along = (lambda w: w[1]) if rotated_clockwise else (lambda w: w[0])
    words = sorted(page.get_text("words", clip=clip), key=lambda w: (across(w), along(w)))
    groups: list[tuple[float, list]] = []
    for word in words:
        position = across(word)
        if not groups or abs(position - groups[-1][0]) > 2.5:
            groups.append((position, [word]))
        else:
            groups[-1][1].append(word)
    return [" ".join(w[4] for w in sorted(words, key=along))
            for _, words in groups]


def parse_pdf(content: bytes) -> dict[int, dict[str, int]]:
    import pymupdf
    with pymupdf.open(stream=content, filetype="pdf") as doc:
        if len(doc) != 22:
            raise ValueError("Unexpected report layout/page count; manual review required")
        audit = doc[0].get_text().casefold()
        if "фосагро" not in audit or "2025" not in audit or "мнение с оговоркой" not in audit:
            raise ValueError("Issuer, reporting year or expected audit qualification not found")
        balance = _rows(doc[3], "left")
        cashflow = _rows(doc[3], "right")
        # Note 5 is on the right half of spread 10; equity movement is on
        # spread 5, left half. Search both halves with strict row counts.
        revenue = _rows(doc[9], "left") + _rows(doc[9], "right")
        equity_movement = _rows(doc[4], "left", rotated_clockwise=True)
        return extract_metrics(balance, cashflow, revenue, equity_movement)


def fetch_pdf() -> tuple[bytes, datetime]:
    with requests.get(SOURCE, timeout=(15, 60), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise RuntimeError(f"Official PDF returned HTTP {response.status_code}")
        data = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("Issuer PDF exceeds size limit")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Issuer returned a non-PDF response")
    return bytes(data), datetime.now(timezone.utc)


def main(snapshot=None) -> None:
    if snapshot is None:
        content, retrieved_at = fetch_pdf()
    else:
        if snapshot.ticker != "PHOR" or snapshot.source["url"] != SOURCE:
            raise ValueError("PHOR snapshot source mismatch")
        content, retrieved_at = snapshot.content, snapshot.retrieved_at
    Path("phor_2025_original.pdf").write_bytes(content)
    metrics = parse_pdf(content)
    digest = sha256(content).hexdigest()
    statements = tuple(
        FinancialStatement(
            issuer_id="7736216869", instrument="PHOR", statement_type="IFRS",
            period_start=datetime(year, 1, 1, tzinfo=timezone.utc),
            period_end=datetime(year + 1, 1, 1, tzinfo=timezone.utc),
            published_at=PUBLISHED_AT, retrieved_at=retrieved_at,
            currency="RUB", unit="million",
            metrics={k: Decimal(v) for k, v in values.items()},
            source_url=SOURCE, source_hash=digest,
        )
        for year, values in sorted(metrics.items())
    )
    score = score_fundamental_quality("PHOR", statements, decision_at=retrieved_at)
    if score.status != "scored" or score.score != Decimal("78.79"):
        raise ValueError("Unexpected quality score; manual review required")
    report = {
        "instrument": "PHOR", "isin": "RU000A0JRKT8", "issuer_inn": "7736216869",
        "identity_evidence": IDENTITY, "source_url": SOURCE,
        "publication_evidence": PUBLICATION_EVIDENCE,
        "published_at_conservative": PUBLISHED_AT.isoformat(),
        "retrieved_at": retrieved_at.isoformat(), "source_sha256": digest,
        "audit": "qualified: IFRS 8 segment information not disclosed",
        "total_debt_definition": "short-term and long-term loans and bonds; excludes leases",
        "currency": "RUB", "unit": "million", "metrics": metrics,
        "quality": asdict(score), "real_orders_enabled": False, "persist": False,
    }
    output = json.dumps(report, indent=2, ensure_ascii=False, default=str)
    Path("phor_2025_pilot.json").write_text(output, encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
