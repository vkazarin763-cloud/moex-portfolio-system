import asyncio
import json
import unittest
from unittest.mock import patch
from impulse_hunter.ws_transport import observe
from impulse_hunter.test_ws_book_adapter import book, envelope

class Socket:
    def __init__(self):
        self.messages=iter([json.dumps({"type":"EVENT","event_info":{"event":"HANDSHAKE_SUCCESS"}}),envelope([book()])])
        self.sent=[]
    async def __aenter__(self): return self
    async def __aexit__(self,*args): return False
    async def send(self,value): self.sent.append(json.loads(value))
    async def recv(self):
        try: return next(self.messages)
        except StopIteration: raise ConnectionError("simulated disconnect")

class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_and_reconnect(self):
        sockets=[]
        events=[]
        def connect(*args,**kwargs):
            s=Socket()
            sockets.append(s)
            return s
        def frame(*args):
            events.append("frame")
            if events.count("frame")==2:
                raise asyncio.CancelledError()
        async def fast_sleep(seconds): pass
        with patch("impulse_hunter.ws_transport.asyncio.sleep",fast_sleep):
            with self.assertRaises(asyncio.CancelledError):
                await observe(["SBER@MISX"],"fake",5,frame,lambda:events.append("reset"),connector=connect)
        self.assertEqual(len(sockets),2)
        self.assertEqual(events,["reset","frame","reset","reset","frame","reset"])
        self.assertTrue(all(s.sent[0]["data"]["symbol"]=="SBER@MISX" for s in sockets))
    async def test_invalid_parameters(self):
        with self.assertRaises(ValueError):
            await observe([], "fake", 1, lambda *a:None, lambda:None, connector=lambda *a:None)
