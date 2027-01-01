import json
from unittest import TestCase
from unittest.mock import MagicMock,patch
import news_quota as q


class Quota(TestCase):
    row=dict(name=q.NAMES[0],limit="200",remaining="199")

    def response(self,status,body):
        response=MagicMock()
        response.__enter__.return_value=response
        response.status=status
        response.read.return_value=json.dumps(body).encode()
        return response

    def test_transport(self):
        with patch.dict(q.os.environ,FINAM_API_SECRET="canary"),patch.object(q,"HTTPSConnection") as factory:
            conn=factory.return_value
            conn.getresponse.side_effect=[self.response(200,dict(token="dummy")),
                                          self.response(200,dict(quotas=[self.row]))]
            out=q.probe()
            self.assertEqual(out,dict(sessions=200,usage=200,news_limit=200,news_remaining=199,reset_present=False))
            self.assertEqual([x.args[:2] for x in conn.request.call_args_list],[("POST","/v1/sessions"),("GET","/v1/usage")])
            self.assertTrue(all(c.args==("api.finam.ru",) and c.kwargs["context"].check_hostname for c in factory.call_args_list))

    def test_stop(self):
        for code in (302,401,403,429):
            with patch.dict(q.os.environ,FINAM_API_SECRET="canary"),patch.object(q,"HTTPSConnection") as factory:
                conn=factory.return_value
                conn.getresponse.return_value=self.response(code,"canary")
                self.assertEqual(q.probe(),dict(sessions=code,usage=0))
                conn.request.assert_called_once()

    def test_shape(self):
        for rows in ([],[dict(self.row,name="MarketDataService.lastQuote")],[self.row,dict(self.row,name=q.NAMES[1])],
                     [dict(self.row,remaining=True)],[dict(self.row,remaining="201")],[dict(self.row,reset_time=None)]):
            with self.assertRaises(Exception):
                q.quota({"quotas":rows},q.datetime.now(q.timezone.utc))

    def test_unavailable(self):
        with patch.dict(q.os.environ,FINAM_API_SECRET="canary"),patch.object(q,"HTTPSConnection") as factory:
            factory.return_value.getresponse.side_effect=TimeoutError("canary")
            self.assertEqual(q.probe(),dict(sessions=0,usage=0))
