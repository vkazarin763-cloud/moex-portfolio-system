# X5 first-release intake (research only)

The future FY2026 result is **not known**. The forecast is frozen at the original V2 commitment. This path is deliberately conservative, not a fully autonomous first-release oracle.

1. `python3 -m portfolio_engine.fundamentals.x5_actuals_pipeline discover candidates.json` fetches the issuer calendar (HTTPS only, bounded, no redirects). Its candidate list is non-exhaustive; an empty list or a failed fetch does not prove no release exists.
2. `python3 -m portfolio_engine.fundamentals.x5_actuals_pipeline capture capture --url URL` captures the exact issuer document and calendar; verify the dated original publication, chronological completeness, whether it's the first compatible release, FY2026 and FY2025, and the total consolidated revenue before IFRS 16 (not retail sales). The parser recognizes explicit table headings and columns; unknown layouts are rejected. No automatic first-release attestation.
3. Build review JSON following the keys of `fixture_packet()` but with synthetic=false, exact source and calendar hashes, real published/observed times, evidence lines and an explanation of the independent first-release/basis review. Attach the sources. The FY25 denominator must be 4,642,034 million RUB. Never use a later restated value or a headline alone.
4. `python3 -m portfolio_engine.fundamentals.x5_actuals_pipeline score result.json --review review.json --journal journal` refetches official sources and rejects changed hashes, date/scope/unit/column mismatch, ambiguous or non-total revenue lines, and overwrite. If the site/layout changes, stop and investigate; don't guess. The journal must be private or public-source-only, no holdings. First journal entries cannot be overwritten.
5. `python3 -m portfolio_engine.fundamentals.research_overview overview.json --journal journal` reads the saved first release.
6. `python3 -m portfolio_engine.fundamentals.x5_actuals_pipeline fixture fixture.json` uses temporary isolated synthetic journal and then deletes it; only its clearly tagged synthetic score report survives. No actual or trading decision is generated.

The FY26 source cannot be validated until it is published. Candidate calendar discovery may be incomplete, and independent verification of the first release and exact table is required. This does not change model weights, portfolios, brokers, schedules, or main.
