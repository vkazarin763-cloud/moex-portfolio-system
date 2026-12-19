from portfolio_engine.data.moex_iss import MoexISSClient


class _Response:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "securities": {
                "columns": [
                    "SECID", "SHORTNAME", "ISIN", "REGNUMBER", "EMITENT_ID",
                    "BOARDID", "MARKET", "ENGINE", "LOTSIZE",
                    "CURRENCYID", "LISTLEVEL",
                ],
                "data": [[
                    "SBER", "Сбербанк", "RU0009029540", "1-03-01481-B",
                    1481, "TQBR", "shares", "stock", 10, "RUB", 1,
                ]],
            }
        }


class _Session:
    def __init__(self):
        self.url = None
        self.params = None

    def get(self, url, *, params, timeout):
        self.url = url
        self.params = params
        return _Response()


def test_share_discovery_uses_market_table_with_listing_level():
    session = _Session()
    client = MoexISSClient(session=session)

    shares = client.search_shares(limit=50)

    assert len(shares) == 1
    assert shares[0].secid == "SBER"
    assert shares[0].listing_level == 1
    assert shares[0].primary_boardid == "TQBR"
    assert session.url.endswith("/engines/stock/markets/shares/securities.json")
    assert session.params["primary_board"] == 1
    assert "group_by" not in session.params
    assert session.params["iss.only"] == "securities"
