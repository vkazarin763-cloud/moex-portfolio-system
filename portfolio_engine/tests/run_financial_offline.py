"""python -B -m portfolio_engine.tests.run_financial_offline"""
import sys
import unittest


def offline(event, args):
    if event in {"socket.connect","socket.getaddrinfo","socket.sendto"}:
        raise RuntimeError("offline")


if __name__ == "__main__":
    sys.addaudithook(offline)
    modules = "paper paper_news_window benchmark_sync financial_provenance"
    tests = unittest.defaultTestLoader.loadTestsFromNames(
        ["portfolio_engine.tests.test_"+m for m in modules.split()])
    sys.exit(not unittest.TextTestRunner().run(tests).wasSuccessful())
