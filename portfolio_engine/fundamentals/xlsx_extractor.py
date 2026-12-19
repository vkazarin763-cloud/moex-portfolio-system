"""Conservative XLSX financial metric extraction with cell-level provenance."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re
from openpyxl import load_workbook

MAX_WORKBOOK_BYTES = 30 * 1024 * 1024
FINANCIAL_LINE_CODES = {1300, 1410, 1510, 1600, 2110, 2400, 4100}

ALIASES = {
    "revenue": ("выручка", "revenue", "доходы от реализации"),
    "net_income": ("чистая прибыль", "убыток за период", "net profit", "net income", "loss for the period"),
    "total_assets": ("итого активы", "всего активов", "total assets"),
    "equity": ("итого капитал", "капитал и резервы", "total equity", "total shareholders equity"),
    "total_debt": ("заемные средства", "заёмные средства", "долговые обязательства", "borrowings", "total debt"),
    "operating_cash_flow": ("денежный поток от операционной деятельности", "сальдо денежных потоков от текущих операций", "денежные потоки от текущих операций", "net cash from operating activities", "cash flows from operating activities"),
}

@dataclass(frozen=True)
class MetricCandidate:
    metric: str
    label: str
    value: Decimal
    sheet: str
    cell: str
    period_label: str | None
    unit_hint: str | None
    currency_hint: str | None

def _norm(value):
    return re.sub(r"\s+", " ", str(value or "").casefold().replace("ё", "е")).strip(" :;,. \t")

def _decimal(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            result = Decimal(str(value))
            return result if result.is_finite() else None
        except InvalidOperation:
            return None
    if isinstance(value, str):
        raw = value.strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
        if raw in {"", "-", "—", "–", "н/д", "n/a"}:
            return None
        if raw.startswith("(") and raw.endswith(")"):
            raw = "-" + raw[1:-1]
        if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw):
            return None
        try:
            return Decimal(raw)
        except InvalidOperation:
            return None
    return None

def _metric(label):
    for name, aliases in ALIASES.items():
        if label in aliases or any(label.startswith(a + " ") or label.endswith(" " + a) for a in aliases):
            return name
    return None

def _hints(text):
    unit = "billion" if "млрд" in text or "billion" in text else "million" if "млн" in text or "million" in text else "thousand" if "тыс" in text or "thousand" in text else None
    currency = "RUB" if "руб" in text or "rub" in text else "USD" if "доллар" in text or "usd" in text else None
    return unit, currency

def extract_xlsx_metrics(content: bytes, *, max_bytes: int = MAX_WORKBOOK_BYTES) -> tuple[MetricCandidate, ...]:
    if not isinstance(content, bytes) or not content:
        raise ValueError("workbook content must be non-empty bytes")
    if len(content) > max_bytes:
        raise ValueError("workbook exceeds configured size limit")
    if not content.startswith(b"PK"):
        raise ValueError("content is not an XLSX ZIP container")
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError("invalid or unsupported XLSX workbook") from exc
    output = []
    try:
        if len(workbook.sheetnames) > 100:
            raise ValueError("workbook has too many sheets")
        for sheet in workbook.worksheets:
            period_by_column = {}
            sheet_context_parts = [str(sheet.title)]
            for row_number, row in enumerate(sheet.iter_rows(max_row=20000, max_col=200), start=1):
                cells = list(row)
                if row_number <= 120:
                    sheet_context_parts.extend(
                        str(cell.value) for cell in cells
                        if isinstance(cell.value, str) and cell.value.strip()
                    )
                # Retain period headers for the whole sheet. Financial labels can
                # be dozens of rows below the year headings in issuer workbooks.
                row_has_metric_label = any(
                    _metric(_norm(cell.value)) is not None
                    or _norm(cell.value) in {"баланс", "баланс (актив)", "баланс актив"}
                    for cell in cells if isinstance(cell.value, str)
                )
                if not row_has_metric_label:
                    numeric_year_cells = [
                        cell for cell in cells
                        if isinstance(cell.value, int) and not isinstance(cell.value, bool)
                        and 1900 <= cell.value <= 2100
                    ]
                    if len(numeric_year_cells) >= 2:
                        for cell in numeric_year_cells:
                            period_by_column[cell.column] = str(cell.value)
                    for cell in cells:
                        if isinstance(cell.value, str):
                            period_match = re.search(
                                r"\b(?:19|20)\d{2}\b|\b[1-4]\s*(?:квартал|кв\.?|quarter)\b",
                                _norm(cell.value),
                            )
                            if period_match:
                                period_by_column[cell.column] = period_match.group(0)
                for index, cell in enumerate(cells):
                    if not isinstance(cell.value, str):
                        continue
                    label = _norm(cell.value)
                    metric = _metric(label)
                    value_start = index + 1
                    if (metric is None and label in {"баланс", "баланс (актив)", "баланс актив"}
                            and index + 1 < len(cells)
                            and str(cells[index + 1].value).strip() == "1600"):
                        metric = "total_assets"
                        value_start = index + 2
                    if metric is None:
                        continue
                    for candidate_index, candidate in enumerate(cells[value_start:]):
                        if candidate_index == 0:
                            raw_code = str(candidate.value).strip()
                            if raw_code.isdigit() and int(raw_code) in FINANCIAL_LINE_CODES:
                                continue
                        value = _decimal(candidate.value)
                        if value is None:
                            continue
                        period_label = period_by_column.get(candidate.column)
                        context = " ".join((_norm(" ".join(sheet_context_parts)), label, period_label or ""))
                        unit, currency = _hints(context)
                        output.append(MetricCandidate(
                            metric, label, value, sheet.title, candidate.coordinate,
                            period_label, unit, currency,
                        ))
    finally:
        workbook.close()
    return tuple(output)
