import unittest
from types import SimpleNamespace
from portfolio_engine.data.finam_callback_preflight import classify

class CallbackPreflightTests(unittest.TestCase):
    def test_explicit_mismatch(self):
        r=SimpleNamespace(status_code=400,headers={},text="invalid_redirect_uri")
        self.assertEqual(classify(r)["status"],"callback_rejected")
    def test_login_redirect_does_not_confirm_callback(self):
        r=SimpleNamespace(status_code=302,headers={"Location":"https://ai.finam.ru/login?state=sensitive"},text="")
        result=classify(r)
        self.assertEqual(result["status"],"redirect_before_consent_unconfirmed")
        self.assertNotIn("sensitive",str(result))
