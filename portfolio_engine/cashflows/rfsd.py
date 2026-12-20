"""RFSD (Bondarkov, Ledenev, Skougarevskiy, CC BY 4.0). RAS research only."""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest
import json
import re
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


def source(year, revision=REV):
    return f"https://huggingface.co/datasets/irlspbru/RFSD/resolve/{revision}/RFSD/year={year}/part-0.parquet"


def verify(path, year, files=FILES):
    size, digest = files[year]
    with path.open("rb") as stream:
        if path.stat().st_size != size or file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Unexpected RFSD content")


def cached(directory, year, revision=REV, files=FILES):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"rfsd-{year}-{files[year][1]}.parquet"
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            candidate = Path(tmp)/"source"
            with requests.get(source(year,revision), params={"download":"true"}, stream=True, timeout=(10,60)) as r:
                r.raise_for_status()
                with candidate.open("wb") as out:
                    for part in r.iter_content(1024*1024):
                        if out.tell()+len(part) > files[year][0]:
                            raise ValueError("Oversized RFSD file")
                        out.write(part)
            verify(candidate, year, files)
            candidate.replace(path)
    else:
        verify(path, year, files)
    return path


def project(path, year, groups, revision=REV, files=FILES):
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
    return dict(year=year, source=source(year,revision), sha256=files[year][1],
                extracted_at=datetime.now(timezone.utc).isoformat(),
                dataset_rows=table.metadata.num_rows, rows=rows)


def discover(session):
    """Pin resolved repository revision before querying file metadata."""
    base = "https://huggingface.co/api/datasets/irlspbru/RFSD"
    def read(url):
        response = session.get(url,timeout=(8,25),allow_redirects=False)
        if response.status_code != 200 or len(response.content) > 2_000_000:
            raise ValueError("RFSD metadata unavailable")
        return response.json()

    metadata = read(base)
    rev = metadata["sha"]
    if not re.fullmatch("[0-9a-f]{40}",rev) or metadata["cardData"].get("license") != "cc-by-4.0":
        raise ValueError("Unknown RFSD revision or licensing")
    years = sorted({int(m[1]) for x in metadata["siblings"]
                    if (m:=re.fullmatch(r"RFSD/year=(20[0-9]{2})/part-0[.]parquet",x["rfilename"]))})
    if len(years)<2 or years[-1] >= datetime.now(timezone.utc).year or years[-1]-years[-2]!=1:
        raise ValueError("Annual RFSD scope changed")
    files = {}
    for year in years[-2:]:
        path = f"RFSD/year={year}"
        rows = read(f"{base}/tree/{rev}/{path}")
        if len(rows)!=1 or rows[0]["path"]!=path+"/part-0.parquet":
            raise ValueError("Unexpected partition layout")
        lfs = rows[0]["lfs"]
        if not (0 < lfs["size"] <= 800_000_000 and re.fullmatch("[a-f0-9]{64}",lfs["oid"])):
            raise ValueError("Unexpected partition metadata")
        files[year] = (lfs["size"],lfs["oid"])
    return rev,files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--latest", action="store_true",help="Stage the two most recent years, never promote")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new snapshot path")
    revision, files = REV, FILES
    if args.latest:
        with requests.Session() as session:
            revision,files = discover(session)
        print("RFSD revision", revision, "changed partitions", [y for y in files if FILES.get(y)!=files[y]])
    groups = checkpoint()["identity"]["issuer_groups"]
    out = dict(research_only=True, trading_enabled=False, basis="RAS_legal_entity",
               attribution="RFSD, Bondarkov, Ledenev & Skougarevskiy, doi:10.1038/s41597-025-05150-1",
               license="https://creativecommons.org/licenses/by/4.0/",
               transformation="INN and column subset. Nulls omitted. No unit conversions.",
               unit="thousand RUB (dataset convention, original OKEI unavailable)",
               published_at=None, partitions=[])
    for year in files:
        part = project(cached(args.cache,year,revision,files),year,groups,revision,files)
        print(year, part["dataset_rows"], len(part["rows"]))
        out["partitions"].append(part)
    raw = json.dumps(out,sort_keys=True,allow_nan=False,indent=1)+"\n"
    with args.output.open("x") as handle:
        handle.write(raw)


if __name__ == "__main__":
    main()
