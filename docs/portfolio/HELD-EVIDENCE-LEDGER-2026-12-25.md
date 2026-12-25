# Integrated held-issuer evidence ledger

The read-only ledger consolidates the latest held-issuer coverage and optional primary, cash-bridge, grid, bank and OCR diagnostics from the same review date. It checks the archive snapshot and pinned PDF revision/issuer, preserves exact source references, units and period, reconciles annual/interim arithmetic where available, and fails closed on stale evidence, mismatched artifacts or any approval flag.

The historical pilot covers 41 issuers, 25 with primary numerical evidence (24 excluding a qualified review), 8 with a historical TTM bridge. They represent 87.3% of gross paper marked exposure; this is neither real capital nor verified fair value. One partial disclosure and 15 archive-period-only names need numerical reconciliation. The priority queue follows gross exposure rather than market predictions: UPRO (partial), PLZL, NMTP, FIXR, OZPH. The full queue and evidence remain in the output artifact.

The workflow does not modify any trade, approval, valuation model, or holdings. Missing/rejected optional modules are shown explicitly. A newer report blocks counting an older one as current. Bank/holding groups retain their distinct research routes.
