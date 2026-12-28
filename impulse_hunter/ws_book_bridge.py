"""Bridge WebSocket frames to paper-only consumers; isolate invalid books."""

class BookBridge:
    def __init__(self, books, paper):
        self.books = books
        self.paper = paper
        self.quarantined = set()
        self.causes = {}

    def reset(self):
        # A transport-wide gap invalidates every book, including quarantined ones.
        self.quarantined.clear()
        self.causes.clear()
        for symbol, probe in self.books.items():
            probe.reset()
            self.paper.reset_symbol(symbol)

    def frame(self, symbol, snapshot, rows, observed):
        probe = self.books[symbol]
        recovering = symbol in self.quarantined
        if recovering:
            # Discard any pending or open paper episode created while the book
            # was unavailable; never bridge an invalid book across recovery.
            self.paper.frame(symbol, observed, None, False, False, "waiting_" + self.causes[symbol])
            if not snapshot:
                probe.stats["quarantine_delta_ignored"] += 1
                return
        if probe.last_received is not None and observed-probe.last_received > 30:
            self.paper.frame(symbol, observed, None, False, False, "receive_gap")
        keys = ("invalid_frames", "empty_snapshots", "invalid_snapshot", "unseeded_updates",
                "delta_time_rejected", "delta_capacity_rejected", "delta_ambiguous_or_inconsistent",
                "hypotheses_disagree")
        before = [probe.stats[k] for k in keys]
        result = probe.frame(rows, snapshot, observed)
        valid = probe.usable()
        if valid:
            self.paper.frame(symbol, observed, result, snapshot, valid)
        else:
            cause = next((k for k,n in zip(keys,before) if probe.stats[k]>n), "one_sided_or_crossed")
            self.causes[symbol] = cause
            probe.stats["invalid_book_" + cause] += 1
            self.paper.frame(symbol, observed, result, snapshot, valid, cause)
        if not valid:
            if not recovering:
                probe.stats["quarantine_entered"] += 1
            self.quarantined.add(symbol)
            # Other symbols remain independent. Wait for a new valid snapshot
            # of this symbol rather than accepting unseeded deltas.
        elif recovering:
            self.causes.pop(symbol)
            self.quarantined.remove(symbol)
            probe.stats["quarantine_recovered"] += 1
