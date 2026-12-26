# Observation-only V2 sidecar

This isolated branch inherits pinned public research commit
`b6a403e01726f2913c81d1166b6d921d1f23cd82`. It does **not** change
`main`, execution, portfolio weights, broker settings, VPS, or schedules.

Run from the branch checkout (no network or account credentials):

    python3 -m portfolio_engine.fundamentals.research_overview overview.json
    python3 -m portfolio_engine.fundamentals.v2_shadow_observation overview.json > shadow.json

The input report must be byte-semantically equivalent (canonical JSON digest)
to a recomputation from the frozen research manifest and pinned expectations.
A fabricated source timestamp, score, candidate/order, or change of trading
mode fails with exit 2 and no JSON output. The report stays unchanged.
For optional local journal replay, pass matching `--journal` and
`--expected-head` to **both** commands, and use an externally saved expected
head. This validates the replay and document hashes, not the truth of manually
entered facts or their publication time. It does not score a future event.

## Contract for future integration

`schema=portfolio.v2.shadow-observation/1` is a diagnostic only, never a
signal or order input. Output deliberately omits target magnitudes, positions,
target weights, orders and recommendations. It includes:

* provenance: pinned source commit, report digest, manifest/old journal
  anchors, expectation timestamp and age, oldest registration age.
* coverage: count registered/pending/scored, independently matched consensus,
  expectation events and review candidates.
* status: observation_only or stale_context (seven calendar days since
  oldest frozen context, a diagnostic threshold, not a financial rule).
* source_access: historical CI reference only; live retrieval age is null,
  source freshness false; known manual review limitations remain visible.
* market_observation: separate preregistration status and horizon, no
  market P&L or fills imported.
* reasons: stale context, unmet evidence/pending data/forecast validation.

A recently generated JSON is NOT necessarily fresh source evidence. A
live-refresh report is intentionally rejected by this adapter rather than
trusting its self-asserted retrieval metadata. Actual source validation
requires a separately reviewed acquisition and scoring process. Nothing
changes allocation even if future coverage improves.

The current main diagnostic workflow
[`portfolio-filing-ocr.yml`](https://github.com/vkazarin763-cloud/moex-portfolio-system/blob/5b606221bfe4fd5ea691109b804967b3271a3bfc/.github/workflows/portfolio-filing-ocr.yml)
checks out a V1 research commit and runs read-only macro diagnostics. It remains
untouched. To later test V2 alongside it, use a separate exact-pinned checkout
and a distinct report artifact (do not mix with held-positions/production
telemetry or credentials). The caller can display the allowlisted status and
coverage fields; on failure it should show unavailable, not zero counts.
The sidecar has no dependency on the active portfolio or on its credentials.
Additional research modules require their own validated provenance contracts
before adaptation; no assumption is made about their future interfaces.

CI on this research branch runs the CLI end-to-end, verifies the source report
hash, runs regression tests, and publishes **only** the public diagnostic
`shadow.json`. It does not upload portfolio data or a live source journal.
