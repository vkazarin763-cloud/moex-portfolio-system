# Secondary reference for NVTK observation (not a second hypothesis)

The 26 December network check found MOEX ISS unavailable via GitHub CI (TLS
verification), and another normal HTTPS client returned HTTP 503. A permitted
read-only FinamTrade query found NVTK@MISX and MCFTR@RTSX. The index snapshot was
from the previous business day in that connectivity check; neither quote was
used as an entry observation.

The secondary method is registered separately before the dates of the primary
experiment. Collect the two contemporaneous public market quote references
using the FinamTrade read-only quote API between 19:00 and 19:20 Moscow time
on 28 December 2026 and 28 January 2027, preferably at 19:05.
Require is_delayed=false, same-session timestamps, both ages ≤15 minutes,
pair skew ≤15 minutes, and stock bid-ask spread ≤0.5%. Reject missing data.
Save the selected public quote fields and canonical SHA in a dedicated
snapshot; do not capture after the interval. Use ask at entry and bid on
exit as hypothetical reference marks, not executions. The 50 bp NAV sleeve is
the same hypothetical observation as the original primary method and must not
be counted twice. The original source and registration remain unchanged.

    python -m portfolio_engine.paper.finam_forward_observation capture --date YYYY-MM-DD --quotes input.json --output entry_or_exit.json

Input is the connector's public quote payload; no account or portfolio data.
Actual observed_at is taken from the local clock while the command runs.

    python -m portfolio_engine.paper.finam_forward_observation compare --entry entry.json --exit exit.json --review review.json --document raw_document --output comparison.json

Complete the independently reviewed corporate-action evidence for the entire
interval first. Include confirmed gross dividends and explicit no-split
confirmation; otherwise no comparison. Model fee 4 bp on both sides; a separate
stress case uses 0 bp buy and 28 bp sale, illustrative rather than verified
tariff. Index is gross total return, no portfolio/market orders.
