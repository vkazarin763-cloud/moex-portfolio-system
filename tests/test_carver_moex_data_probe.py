import unittest

from research.carver_moex.data_probe import probe_contract


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class Session:
    def __init__(self):
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        if url.endswith("/candleborders.json"):
            return Response({
                "candleborders": {
                    "columns": ["begin", "end"],
                    "data": [["2024-01-01", "2026-12-01"]],
                }
            })
        return Response({
            "securities": {
                "columns": ["SECID", "SHORTNAME"],
                "data": [["SiZ6", "Si futures"]],
            },
            "marketdata": {
                "columns": ["SECID", "OPENPOSITION"],
                "data": [["SiZ6", 1000]],
            },
        })


class MOEXDataProbeTests(unittest.TestCase):
    def test_reads_exact_contract_metadata_and_candle_borders(self):
        session = Session()
        result = probe_contract("SiZ6", session=session)

        self.assertEqual(result["ticker"], "SiZ6")
        self.assertEqual(result["source"], "MOEX ISS")
        self.assertEqual(
            result["raw_blocks"]["candleborders"]["data"],
            [["2024-01-01", "2026-12-01"]],
        )
        self.assertEqual(len(session.calls), 2)
        self.assertTrue(session.calls[0][0].endswith("/SiZ6.json"))
        self.assertTrue(session.calls[1][0].endswith("/SiZ6/candleborders.json"))

    def test_rejects_non_contract_or_malformed_ticker(self):
        with self.assertRaises(ValueError):
            probe_contract("Si Z6", session=Session())

    def test_rejects_unsupported_interval(self):
        with self.assertRaises(ValueError):
            probe_contract("SIZ6", interval=5, session=Session())


if __name__ == "__main__":
    unittest.main()
