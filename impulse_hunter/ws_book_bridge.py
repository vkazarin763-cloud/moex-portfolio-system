"""Bridge WebSocket frames to existing BookProbe and paper coordinator."""
class BookBridge:
    def __init__(self, books, paper):
        self.books = books
        self.paper = paper

    def reset(self):
        for symbol, probe in self.books.items():
            probe.reset()
            self.paper.reset_symbol(symbol)

    def frame(self, symbol, snapshot, rows, observed):
        probe = self.books[symbol]
        if probe.last_received is not None and observed-probe.last_received > 30:
            self.paper.frame(symbol, observed, None, False, False)
        result = probe.frame(rows, snapshot, observed)
        valid = probe.usable()
        self.paper.frame(symbol, observed, result, snapshot, valid)
        if not valid and not (snapshot and not rows):
            raise ValueError("book resync required")
