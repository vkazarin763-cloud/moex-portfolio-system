# MOEX Lead–Lag Hunter v1
An isolated, forward-only, paper-only market research pilot. No order placement, account reads, database, Telegram, LLM or recurring schedule.

- Reuses the verified 10-stock universe from Impulse and two known perpetual futures from Arbitrage as possible leading instruments (futures not paper followers).
- One multiplexed Finam quote stream and one session; no separate order-book or news subscriptions. Never automatically reconnects.
- Record fresh two-sided quote samples every 15 seconds. Reject missing/conflicting/stale timestamp fields, crossed quotes, stale sides and out-of-order data. No forward-filling over missing intervals.
- First 40 samples (10 min) are calibration only. Candidate lag hypotheses at 15/30/60 seconds, requiring at least 24 observations, strong correlation and improvement over a same-bar baseline; select up to three distinct followers, freeze models.
- Remaining samples are prospective holdout. Virtual top-of-book entry/exit only, no overlapping positions per follower; estimated spread and 0.28% sell commission plus a 0.05% hurdle. Short observations only hypothetical (borrow eligibility, fees, depth and extra slippage unverified). Unresolved gaps do not count as closes. No claim of profitability from a single window.
- Local tests: `python -m unittest lead_lag.test_model -v`
- A market test has an explicit one-shot workflow guard, a 20-minute hard window, and is skipped outside 10:00–17:30 MSK on 24 December 2026. No scheduled triggers. The GitHub workflow starts offline on pushes; only the specific one-time launch commit message allows the live observation. Manual local use: `python -m lead_lag.observer --live --seconds 1200` with an existing authorized read-only market-data key (never put the secret in the repo).
- Report has coverage, terminal reason, discovery and holdout results; it never includes account data. Before adding oil/FX futures, confirm actual current Finam instrument IDs and sufficient stream quota.
