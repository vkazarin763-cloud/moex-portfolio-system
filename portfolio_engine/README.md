# MOEX Long/Short Portfolio Engine

This package is the isolated long-horizon fundamental portfolio system in the main MOEX repository.

It is separate from the existing public signal collector, intraday scanner, Telegram signal channel and their virtual-trade statistics.

**Target behavior:** autonomously analyze MOEX shares, select long/short holdings, manage the portfolio and execute real Finam orders without per-trade confirmation.

**Phase one:** shares only, minimum tradable lot, dynamic portfolio size and cash allocation, 12+ month investment horizon. No futures or options.

Read [the architecture and rollout specification](../docs/PORTFOLIO_ENGINE_AUTONOMOUS_EXECUTION.md) before implementation.

No live orders are enabled by this scaffold. Finam execution must use the current verified API contract, persistent idempotency, broker reconciliation and automatic fail-closed safeguards.