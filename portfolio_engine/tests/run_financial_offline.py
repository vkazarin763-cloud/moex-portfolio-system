"""python -B -m portfolio_engine.tests.run_financial_offline"""
import sys
import unittest


def offline(event, args):
    if event in {"socket.connect","socket.getaddrinfo","socket.sendto"}:
        raise RuntimeError("offline")


if __name__ == "__main__":
    sys.addaudithook(offline)
    modules = ("linked_cycle archive_replay_queue quality_report risk_cost_report "
               "experimental_paper advisory_review groq_pacing positive_entry valuation_refresh paper benchmark_sync financial_provenance")
    tests = unittest.defaultTestLoader.loadTestsFromNames(
        ["portfolio_engine.tests.test_"+m for m in modules.split()])
    sys.exit(not unittest.TextTestRunner().run(tests).wasSuccessful())
