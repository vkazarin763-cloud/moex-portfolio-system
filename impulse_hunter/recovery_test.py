"""Offline tests of the exact stream retry loop."""
import time
from unittest.mock import patch
from observer import observe_stream, BookResyncNeeded

class Call:
    def __init__(self, cancellable=True):
        self.cancelled = False
        self.cancellable = cancellable
    def __iter__(self):
        return iter([object()])
    def cancel(self):
        self.cancelled = self.cancellable
        return self.cancelled
    def done(self):
        return False

def run(cancellable, recover):
    calls, resets = [], []
    def rpc(request, timeout):
        call = Call(cancellable)
        calls.append(call)
        return call
    def handle(response, observed):
        if recover and len(calls) == 2:
            raise RuntimeError("intentional test stop")
        raise BookResyncNeeded()
    with patch("observer.time.sleep"), patch("observer.emit"):
        stats = observe_stream("test", rpc, lambda: None, handle,
                               time.monotonic()+60, lambda: resets.append(True))
    return calls, resets, stats

def self_test():
    calls, resets, stats = run(True, True)
    assert len(calls) == 2 and calls[0].cancelled
    assert stats["resync_requests"] == 1 and len(resets) == 2
    calls, resets, stats = run(False, False)
    assert len(calls) == 1 and stats["fatal_errors"] == 1
    calls, resets, stats = run(True, False)
    assert len(calls) == 3 and all(c.cancelled for c in calls)
    assert stats["retry_limit"] == 1 and stats["resync_requests"] == 3
    print("bounded book recovery self-test OK")

if __name__ == "__main__":
    self_test()
