"""Read-only contract discovery; no subscriptions, orders or database writes."""
import json
import time
from datetime import datetime, timezone
from arbitrage.expanded_research import auth, catalog, discover, validated, request

def main():
    token, account = auth()
    now = datetime.now(timezone.utc)
    groups = discover(catalog(token), now.year, now.month)
    result = {}
    for base, group in groups.items():
        def fetch(symbol):
            return request("/v1/assets/" + symbol + "?account_id=" + account, token=token)[0]
        selected, pairs, units, rejected = validated(group, fetch, time.time_ns() // 1000000)
        result[base] = {"symbols": selected, "pairs": [p.name for p in pairs],
                        "rejected": rejected}
    print(json.dumps({"groups": result, "trade_enabled": False,
                      "eligibility_verified": False, "liquidity_verified": False,
                      "underlying_match": "catalog_name_heuristic"}))
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__}))
        raise SystemExit(1)
