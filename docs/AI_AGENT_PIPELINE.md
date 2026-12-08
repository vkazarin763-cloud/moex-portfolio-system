# MOEX AI-agent signal pipeline

## Current behavior

The hourly public-signal collection workflow first runs the existing deterministic filter and H1/D1 confirmation. The agent runner then considers only items marked `immediate` with a score of at least 70/100. It reviews at most five candidates per run by default (configurable from 1 to 10 with `AGENT_MAX_REVIEWS_PER_RUN`).

The review has five roles:

1. Source verifier — checks instrument format, source URL, original text and publication time.
2. Technical analyst — evaluates the existing closed-candle H1/D1 confirmation.
3. Independent-source analyst — counts distinct providers while using the ledger's copy-aware provider identity logic.
4. Risk critic — checks LONG/SHORT stop and target direction and rejects invalid/non-finite levels.
5. Groq reviewer — makes one compact JSON-only assessment of the candidate's actual source text and evidence.

A candidate is approved only if the source verifier and risk critic pass, Groq returns approve with confidence >=70, the deterministic filter score is >=70, and either technical confirmation or independent-source corroboration passes. Missing facts are not invented. If Groq is unavailable or unconfigured, the run fails closed and sends nothing.

## Delivery is opt-in

Reviewing and delivery are separate. A signal is sent to the isolated Cloudflare endpoint only when all three settings are present:

- GitHub Actions secret `AGENT_GATEWAY_URL` — Worker base URL.
- GitHub Actions secret `AGENT_GATEWAY_SECRET` — must match the Worker's `SIGNAL_INGEST_SECRET`.
- GitHub Actions repository variable `AGENT_DELIVERY_ENABLED` — must be exactly `true`.

The delivery switch is intentionally absent/false by default. Having a URL and secret alone does not enable sending. Do not set it to true until the gateway Worker PR is merged and deployed and the separate Telegram destination has been verified.

Other configuration:

- GitHub Actions secret `GROQ_API_KEY` — required for AI review.
- GitHub Actions variable `GROQ_MODEL` — optional; defaults to `llama-3.3-70b-versatile`.
- GitHub Actions variable `AGENT_MAX_REVIEWS_PER_RUN` — optional; defaults to 5 and is capped at 10.
- Cloudflare Worker secrets/variables: `BOT_TOKEN`, `ALLOWED_CHAT_IDS`, and `SIGNAL_INGEST_SECRET`.

Never put secret values in tracked files or workflow logs. The runner reports only whether settings are present, never their values.

## Safety boundaries

- This is signal review and notification only. It has no broker connector, order API, or live execution path.
- The ordinary signal Telegram workflow is kept separate.
- The Worker is only a delivery gateway; AI analysis runs in GitHub Actions.
- Cloudflare deployment and GitHub PR merges are separate operator-approved rollout steps.
- The agent review artifact `agent-review-summary.json` records decisions, reasons and role opinions for audit.
