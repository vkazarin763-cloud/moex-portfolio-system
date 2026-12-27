"""Offline only. Never use a real API token or the recipient's private key."""
import base64
from contextlib import redirect_stdout,redirect_stderr
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch,MagicMock

import probe


class TestProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.key = cls.root/"temp.key"
        cls.cert = cls.root/"recipient.pem"
        subprocess.run(["/usr/bin/openssl","req","-x509","-newkey","rsa:2048","-nodes",
                        "-subj","/CN=offline","-keyout",cls.key,"-out",cls.cert],
                       env={},capture_output=True,check=True)

    def setUp(self):
        self.secret = "SYNTHETIC_SECRET"
        self.token = "SYNTHETIC_TOKEN"
        self.account = "TEST_555"
        self.ids = [self.account]
        self.status = 200
        self.fail = 1
        self.paths = []
        self.enterContext(patch.dict(os.environ,{"FINAM_API_SECRET":self.secret},clear=True))
        self.enterContext(patch.object(probe,"CERT",self.cert))
        self.enterContext(patch.object(probe,"PIN",hashlib.sha256(self.cert.read_bytes()).hexdigest()))
        self.enterContext(patch.object(probe,"utc",return_value="2026-12-28T01:00:00+00:00"))
        self.mock = self.enterContext(patch.object(probe,"HTTPSConnection",side_effect=self.connect))

    def connect(self,host,context,timeout):
        self.assertEqual(host,"api.finam.ru")
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
        conn = MagicMock()
        def call(method,path,body,headers):
            self.paths.append(path)
            n = len(self.paths)
            if n<=2:
                self.assertEqual(method,"POST")
                self.assertEqual(path,("/v1/sessions","/v1/sessions/details")[n-1])
                self.assertEqual(json.loads(body),({"secret":self.secret},{"token":self.token})[n-1])
                data = {"token":self.token} if n==1 else {"account_ids":self.ids}
            else:
                symbol = probe.SYMBOLS[n-3]
                self.assertEqual(method,"GET")
                self.assertEqual(path,f"/v1/assets/{symbol}/params?account_id={self.account}")
                self.assertEqual(headers["Authorization"],"Bearer "+self.token)
                data = dict(symbol=symbol,account_id=self.account,private=self.token,
                            shortable=dict(value="AVAILABLE",halted_days=0),trade_lot_size="10",
                            short_risk_rate=dict(value="2.1121"),
                            short_collateral=dict(units="3",nanos=100,currency_code="RUB"))
                if n==3:
                    data["is_tradable"] = False
            r = conn.getresponse.return_value.__enter__.return_value
            r.status = self.status if n==self.fail else 200
            r.read.return_value = json.dumps(data).encode()
        conn.request.side_effect = call
        return conn

    def invoke(self,code):
        out,err = StringIO(),StringIO()
        with redirect_stdout(out),redirect_stderr(err):
            result = probe.main()
        self.assertEqual(result,code)
        self.assertEqual(err.getvalue(),"")
        for word in (self.account,self.token,self.secret,"AVAILABLE","2.1121"):
            self.assertNotIn(word,out.getvalue())
        return out.getvalue().splitlines()

    def test_roundtrip(self):
        status,line = self.invoke(0)
        self.assertEqual(status,"SEALED")
        self.assertEqual(len(self.paths),8)
        def decrypt(blob):
            return subprocess.run(["/usr/bin/openssl","cms","-decrypt","-binary","-inform","DER",
                                   "-inkey",self.key,"-recip",self.cert],env={},input=blob,capture_output=True)
        der = base64.b64decode(line,validate=True)
        r = decrypt(der)
        self.assertEqual(r.returncode,0)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["account_id"],self.account)
        self.assertNotIn(self.token,r.stdout.decode())
        self.assertIs(doc["verified"],False)
        self.assertEqual(len(doc["rows"]),6)
        self.assertIs(doc["rows"][0]["is_tradable"],False)
        self.assertIsNone(doc["rows"][1]["is_tradable"])
        self.assertIsNone(doc["rows"][1]["as_of"])
        self.assertEqual(doc["rows"][0]["short_risk_rate"]["value"],"2.1121")
        self.assertNotEqual(decrypt(der[:-1]+bytes([der[-1]^1])).returncode,0)

    def test_http_stop(self):
        for self.fail,self.status,stage in [(1,401,"session"),(2,403,"details"),(4,429,"params"),(3,302,"params")]:
            self.paths.clear()
            os.environ["FINAM_API_SECRET"] = self.secret
            self.assertEqual(self.invoke(1),[f"STOP {stage} {self.status}"])
            self.assertEqual(len(self.paths),self.fail)

    def test_account_count(self):
        for self.ids in ([],["one","two"],["bad&extra=1"]):
            os.environ["FINAM_API_SECRET"] = self.secret
            self.paths.clear()
            self.assertEqual(self.invoke(1),["STOP details"])
            self.assertEqual(len(self.paths),2)

    def test_no_network_on_bad_pin(self):
        with patch.object(probe,"PIN","0"*64):
            self.assertEqual(self.invoke(1),["STOP setup"])
        self.mock.assert_not_called()

    def test_tls_failure(self):
        self.mock.side_effect = ssl.SSLError(self.secret)
        self.assertEqual(self.invoke(1),["STOP session"])

    def test_encrypt_failure(self):
        with patch.object(subprocess,"run",side_effect=RuntimeError(self.token)) as proc:
            self.assertEqual(self.invoke(1),["STOP encrypt"])
            self.assertEqual(proc.call_args.kwargs["env"],{})

    def test_isolated_cli_no_secret(self):
        result = subprocess.run(["/usr/bin/python3","-I","-S","-B",probe.__file__],
                                env={},capture_output=True)
        self.assertEqual((result.returncode,result.stdout,result.stderr),(1,b"STOP setup\n",b""))


if __name__=="__main__":
    unittest.main()
