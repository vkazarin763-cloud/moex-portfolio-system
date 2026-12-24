"""Read-only transport experiment. No trading, publishing or strategy callbacks."""
import argparse
import asyncio
import json
import os
import time
from collections import Counter
from impulse_hunter.ws_transport import observe

async def run(groups, token, seconds, quotes=False):
    deadline = time.monotonic() + seconds
    async def worker(index, symbols):
        await asyncio.sleep(index * 3)
        frames = Counter()
        snapshots = Counter()
        quote_counts = Counter()
        resets = 0
        last = {}
        max_gap = {}
        ready = set()
        before_snapshot = Counter()
        started = time.monotonic()
        def frame(symbol, snapshot, rows, observed):
            now = time.monotonic()
            max_gap[symbol] = max(max_gap.get(symbol, 0), now-last.get(symbol, started))
            last[symbol] = now
            frames[symbol] += 1
            if not snapshot and symbol not in ready:
                before_snapshot[symbol] += 1
            if snapshot:
                snapshots[symbol] += 1
                ready.add(symbol)
        def reset():
            nonlocal resets
            resets += 1
            ready.clear()
        def quote(raw, observed):
            symbol = raw.get('symbol')
            if symbol not in symbols:
                raise ValueError('unexpected quote symbol')
            quote_counts[symbol] += 1
        stats = await observe(symbols, token, max(1, deadline-time.monotonic()), frame, reset,
                              on_quote=quote if quotes else None)
        return dict(group=index+1, symbols=symbols, frames=dict(frames),
                    snapshots=dict(snapshots), resets=resets, transport=stats,
                    max_receive_gap_s={s: round(max(max_gap.get(s,0), time.monotonic()-last.get(s,started)),3) for s in symbols},
                    delta_before_snapshot=dict(before_snapshot), quote_messages=dict(quote_counts))
    return await asyncio.gather(*(worker(i,g) for i,g in enumerate(groups)))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--symbols", required=True)
    parser.add_argument("--quotes", action="store_true")
    args = parser.parse_args()
    symbols = list(dict.fromkeys(s.strip() for s in args.symbols.split(",") if s.strip()))
    if not 120 <= args.seconds <= 600 or not 1 <= len(symbols) <= 50:
        parser.error("invalid research scope")
    from finam_trade_api import FinamClient
    token = FinamClient(os.environ["FINAM_API_SECRET"]).get_token()
    groups = [symbols[i:i+10] for i in range(0,len(symbols),10)]
    result = asyncio.run(run(groups, token, args.seconds, args.quotes))
    print(json.dumps(dict(trade_enabled=False, research_only=True, groups=result)))
    return int(any(set(g["symbols"]) != set(g["snapshots"]) or (args.quotes and set(g["symbols"]) != set(g["quote_messages"])) or g["delta_before_snapshot"] or g["transport"]["errors"] for g in result))

if __name__ == "__main__":
    raise SystemExit(main())
