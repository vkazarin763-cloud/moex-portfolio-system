from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

import requests
from dbfread import DBF


MOEX_SHARE_LIST_URLS = (
    "https://iss.moex.com/file/stock_boardsecid/SL.ZIP",
    "https://www.moex.com/file/stock_boardsecid/SL.ZIP",
)
SHARE_SECURITY_TYPES = {"1", "2"}


def load_nonqualified_share_tickers(
    session: requests.Session | None = None,
    timeout: int = 30,
) -> set[str]:
    """Return MOEX common/preferred shares explicitly marked as non-QI.

    The official daily MOEX DBF is authoritative for QInvestor. Unknown or
    missing flags are excluded. Any download/schema/parse failure raises so
    callers can fail closed rather than silently fall back to a hardcoded list.
    """
    http = session or requests.Session()
    errors = []
    payload = b""
    for url in MOEX_SHARE_LIST_URLS:
        try:
            response = http.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; moex-portfolio-system/1.0)"},
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.content
            break
        except requests.RequestException as exc:
            errors.append(f"{url}: {type(exc).__name__}: {str(exc)[:160]}")
    if not payload:
        raise RuntimeError("Unable to download official MOEX share list: " + " | ".join(errors))
    if not payload or not zipfile.is_zipfile(__import__("io").BytesIO(payload)):
        raise ValueError("MOEX securities listing is not a valid ZIP archive")

    with tempfile.TemporaryDirectory(prefix="moex-sl-") as directory:
        root = Path(directory)
        with zipfile.ZipFile(__import__("io").BytesIO(payload)) as archive:
            dbf_members = [
                name for name in archive.namelist()
                if name.lower().endswith(".dbf") and not name.startswith("__MACOSX/")
            ]
            if len(dbf_members) != 1:
                raise ValueError(
                    f"Expected exactly one DBF in MOEX archive, got {len(dbf_members)}"
                )
            member = dbf_members[0]
            target = root / Path(member).name
            target.write_bytes(archive.read(member))

        table = DBF(str(target), load=True, char_decode_errors="strict")
        fields = {name.upper() for name in table.field_names}
        required = {"SECURITYID", "SECTYPE", "QINVESTOR"}
        if not required.issubset(fields):
            raise ValueError(
                "MOEX DBF schema mismatch; missing fields: "
                + ", ".join(sorted(required - fields))
            )

        eligible: set[str] = set()
        for row in table:
            record = {str(key).upper(): value for key, value in row.items()}
            ticker = str(record.get("SECURITYID") or "").strip().upper()
            sec_type = str(record.get("SECTYPE") or "").strip().upper()
            q_investor = str(record.get("QINVESTOR") or "").strip().upper()
            if ticker and sec_type in SHARE_SECURITY_TYPES and q_investor == "N":
                eligible.add(ticker)
        if not eligible:
            raise ValueError("MOEX DBF produced no explicitly non-qualified shares")
        return eligible
