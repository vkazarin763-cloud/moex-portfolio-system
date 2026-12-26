"""Bounded observation diagnostics; no market orders, tokens, or raw payloads."""
from collections import Counter, defaultdict
from copy import deepcopy
from threading import RLock

class LiveHealth:
    def __init__(self):
        self.lock = RLock()
        self.quotes = defaultdict(Counter)
        self.books = defaultdict(Counter)
        self.last_quote = {}
        self.last_book = {}
        self.book_reset_at = None
        self.resets = 0
        self.stream = {}
        self.stream_stamp = None

    def quote(self, symbol, observed, age, snapshot):
        with self.lock:
            c = self.quotes[symbol]
            c["seen"] += 1
            c["snapshots" if snapshot else "updates"] += 1
            c["missing_timestamp" if age is None else "future" if age < 0 else "stale" if age > 30 else "fresh"] += 1
            self.last_quote[symbol] = observed

    def book(self, symbol, observed, usable):
        with self.lock:
            c = self.books[symbol]
            c["seen"] += 1
            c["reconstruction_usable" if usable else "reconstruction_unusable"] += 1
            if usable:
                self.last_book[symbol] = observed

    def book_reset(self):
        with self.lock:
            self.resets += 1
            self.last_book.clear()

    def transport(self, stats, observed):
        with self.lock:
            # Only known non-sensitive hard-coded fields and sanitized error type counters.
            self.stream = {k: deepcopy(stats[k]) for k in ("connections", "frames", "quotes", "errors", "error_types", "quote_rejections", "close_codes") if k in stats}
            self.stream_stamp = observed

    def snapshot(self, now, transport, detector, symbols):
        with self.lock:
            return dict(version=1, book_transport=transport, book_resets=self.resets,
                        stream_counters=deepcopy(self.stream),
                        stream_counters_age_seconds=now-self.stream_stamp if self.stream_stamp is not None else None,
                        symbols={s: dict(quote_counts=dict(self.quotes.get(s, {})),
                                         last_quote_receive_age_seconds=now-self.last_quote[s] if s in self.last_quote else None,
                                         book_counts=dict(self.books.get(s, {})),
                                         last_usable_book_receive_age_seconds=now-self.last_book[s] if s in self.last_book else None,
                                         detector=detector.get(s, {})) for s in symbols},
                        limitations="Counters describe reception and detector gating, not order execution; book usable means reconstruction only; gRPC book counters are not tracked.")
