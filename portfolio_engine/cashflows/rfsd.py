"""RFSD (Bondarkov, Ledenev, Skougarevskiy, CC BY 4.0). RAS research only."""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import tempfile

import requests

from ..paper.market import checkpoint

REV = "d077893bb86d7d6b3634fd6a3ca131f20e27c964"
FILES = {
    2024: (545012309, "c1537cab18e957d77511de7ab924d17836d21f85383183175fd4d1753634ccd9"),
    2025: (533691331, "e26b5f7b1e3739c3c16ef80d9141d78e9020f77b4f642da43690db7dcc8de84a"),
}
FLAGS = "filed imputed simplified financial articulated outlier totals_adjustment".split()
CODES = {"2110":"revenue", "2400":"profit", "2200":"operating_profit", "1410":"long_term_borrowings",
         "1510":"short_term_borrowings", "4100":"operating_cash_flow", "4110":"operating_receipts",
         "4120":"operating_payments", "4221":"noncurrent_asset_payments", "4200":"investing_cash_flow",
         "4300":"financing_cash_flow", "4400":"net_cash_flow"}


def source(year):
    return f"https://huggingface.co/datasets/irlspbru/RFSD/resolve/{REV}/RFSD/year={year}/part-0.parquet"


def verify(path, year):
    size, digest = FILES[year]
    with path.open("rb") as stream:
        if path.stat().st_size != size or file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Unexpected RFSD content")


def cached(directory, year):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"rfsd-{year}-{REV}.parquet"
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            candidate = Path(tmp)/"source"
            with requests.get(source(year), params={"download":"true"}, stream=True, timeout=(10,60)) as r:
                r.raise_for_status()
                with candidate.open("wb") as out:
                    for part in r.iter_content(1024*1024):
                        if out.tell()+len(part) > FILES[year][0]:
                            raise ValueError("Oversized RFSD file")
                        out.write(part)
            verify(candidate, year)
            candidate.replace(path)
    else:
        verify(path, year)
    return path


def project(path, year, groups):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    columns = ["inn", *FLAGS, *("line_"+code for code in CODES)]
    inn = pa.array([g["issuer_key"].split(":")[1] for g in groups])
    table = pq.ParquetFile(path)
    if not set(columns) <= set(table.schema_arrow.names):
        raise ValueError("Changed RFSD schema")
    rows = {}
    for batch in table.iter_batches(columns=columns):
        for row in batch.filter(pc.is_in(batch.column("inn"), value_set=inn)).to_pylist():
            key = "INN:"+row.pop("inn")
            if key in rows:
                raise ValueError("Duplicate INN in single-year partition")
            rows[key] = {k:v for k,v in row.items() if v is not None}
    return dict(year=year, source=source(year), sha256=FILES[year][1],
                extracted_at=datetime.now(timezone.utc).isoformat(),
                dataset_rows=table.metadata.num_rows, rows=rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    groups = checkpoint()["identity"]["issuer_groups"]
    out = dict(research_only=True, trading_enabled=False, basis="RAS_legal_entity",
               attribution="RFSD, Bondarkov, Ledenev & Skougarevskiy, doi:10.1038/s41597-025-05150-1",
               license="https://creativecommons.org/licenses/by/4.0/",
               transformation="INN and column subset. Nulls omitted. No unit conversions.",
               unit="thousand RUB (dataset convention, original OKEI unavailable)",
               published_at=None, partitions=[])
    for year in FILES:
        part = project(cached(args.cache,year),year,groups)
        print(year, part["dataset_rows"], len(part["rows"]))
        out["partitions"].append(part)
    args.output.write_text(json.dumps(out,sort_keys=True,allow_nan=False,indent=1)+"\n")


if __name__ == "__main__":
    main()
