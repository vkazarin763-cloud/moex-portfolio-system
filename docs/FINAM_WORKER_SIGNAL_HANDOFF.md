# Finam manual-execution Worker signal handoff

The signal hub can optionally forward already-approved stock/futures notifications to the separate Finam manual-execution Worker for an additional Telegram preview card.

## Configuration

Add the GitHub Actions repository secret `FINAM_WORKER_SIGNAL_SECRET` to this repository. It must match the dedicated Cloudflare Worker secret `SIGNAL_INGEST_SECRET`.

The endpoint is configured in the two notification workflows:

`https://moex-finam-manual-execution.vkazarin763.workers.dev/ingest/external-signal`

Do not reuse any Telegram or Finam credential. Do not put the shared secret in source code or workflow YAML.

If the secret is absent, forwarding is skipped. Existing signal collection and Telegram notifications continue unchanged.

## Delivery behavior

- Only signals already sent by the signal hub's Telegram notifier are eligible.
- Only LONG/SHORT MOEX stocks (`@MISX`, `@RTSX`, `@RUSX`) and dated futures (`@FORTS`) are forwarded; option ideas are excluded.
- Signal IDs are used for sender-side delivery state and Worker-side idempotency. When a source post has no publication time, collection time is used for freshness checks.
- Failed deliveries are retried on a later notifier run.
- Payload contains source identity, timestamp, instrument, direction, horizon/timeframe and source-provided entry/stop/target metadata plus filter score/decision.
- The Worker validates freshness and schema, then sends a preview card to its allowlisted Telegram chat.

This is a preview-only handoff. It does not create an order, access the Finam account, request a live quote, or submit/cancel/replace any broker order. It does not change virtual-trade accounting or the existing signal decision rules.

Implementation note: the handoff is attempted only after the original signal notification is marked sent; delivery failures are recorded and retried on subsequent notifier runs.
