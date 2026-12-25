"""Bridge WebSocket frames to paper-only consumers; isolate invalid books."""

class BookBridge:
    def __init__(self, books, paper):
        self.books = books
        self.paper = paper
        self.quarantined = set()

    def reset(self):
        # A transport-wide gap invalidates every book, including quarantined ones.
        self.quarantined.clear()
        for symbol, probe in self.books.items():
            probe.reset()
            self.paper.reset_symbol(symbol)

    def frame(self, symbol, snapshot, rows, observed):
        probe = self.books[symbol]
        recovering = symbol in self.quarantined
        if recovering:
            # Discard any pending or open paper episode created while the book
            # was unavailable; never bridge an invalid book across recovery.
            self.paper.frame(symbol, observed, None, False, False)
            if not snapshot:
                probe.stats["quarantine_delta_ignored"] += 1
                return
        if probe.last_received is not None and observed-probe.last_received > 30:
            self.paper.frame(symbol, observed, None, False, False)
        result = probe.frame(rows, snapshot, observed)
        valid = probe.usable()
        self.paper.frame(symbol, observed, result, snapshot, valid)
        if not valid:
            if not recovering:
                probe.stats["quarantine_entered"] += 1
            self.quarantined.add(symbol)
            # Other symbols remain independent. Wait for a new valid snapshot
            # of this symbol rather than accepting unseeded deltas.
        elif recovering:
            self.quarantined.remove(symbol)
            probe.stats["quarantine_recovered"] += 1
