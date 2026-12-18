"""Exercise real Requests serialization against in-memory HTTP responses only."""
import io
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch, PropertyMock

import requests
from urllib3.connection import HTTPSConnection

import market_scanner_2 as scanner


class PairTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"market_scanner_2.py"
            path.write_bytes(Path(scanner.__file__).read_text(encoding="utf8").encode())
            proposal = Path(__file__).with_name("disabled-session.patch")
            subprocess.run(["git","apply","--whitespace=error","-"],cwd=tmp,check=True,env=os.environ.copy(),
                           input=proposal.read_text(encoding="utf8").encode())
            cls.proposed = types.ModuleType("offline_scanner")
            exec(compile(path.read_bytes(),path.name,"exec"),vars(cls.proposed))

    def replay(self, kind, fault=None):
        opened, sent, results = [],[],[]

        class TimeoutBody(io.BytesIO):
            def readline(self,*args):
                raise socket.timeout("fixture")

        class Wire:
            def __init__(self):
                opened.append(self)
                self.count = 0

            def settimeout(self,*args):
                pass

            def close(self):
                pass

            def sendall(self,data):
                sent.append(data)

            def makefile(self,*args,**kwargs):
                self.count += 1
                if len(sent)==2:
                    if fault=="drop" or (fault=="stale" and self.count>1):
                        return io.BytesIO(b"")
                    if fault=="timeout":
                        return TimeoutBody()
                    if fault=="redirect":
                        return io.BytesIO(b"HTTP/1.1 302 Found\r\nLocation: https://other.invalid/target\r\n"
                                          b"Content-Length: 0\r\n\r\n")
                status = b"429 Too Many Requests" if fault=="limit" and len(sent)==2 else b"200 OK"
                connection = b"close" if fault=="close" else b"keep-alive"
                return io.BytesIO(b"HTTP/1.1 "+status+b"\r\nContent-Length: 2\r\nConnection: "+connection+
                                  b"\r\nSet-Cookie: fixture=sample; Path=/\r\n\r\n[]")

        def connect(conn):
            conn.sock = Wire()
            conn.is_verified = True

        init = requests.Session.__init__
        def isolated(session):
            init(session)
            session.trust_env = False

        module = scanner if kind=="original" else self.proposed
        with (patch.object(module,"DEXSCREENER_BASE","https://example.invalid"),
              patch.object(requests.Session,"__init__",isolated),
              patch.object(HTTPSConnection,"connect",connect),
              patch.object(HTTPSConnection,"is_connected",PropertyMock(return_value=True)),
              patch.object(socket,"getaddrinfo",side_effect=AssertionError),
              patch.object(socket.socket,"connect",side_effect=AssertionError),
              requests.Session() as session):
            options = {"pair_session":session} if kind=="serial" else {}
            for mint in ("one","two","three"):
                try:
                    results.append(module.get_token_pairs(mint,**options))
                except requests.RequestException as exc:
                    results.append(type(exc).__name__)
                self.assertFalse(session.cookies)
        self.assertFalse(any(b"\r\nCookie:" in raw for raw in sent))
        return sent, results, len(opened)

    def test_same_serial_requests_without_cookie_carryover(self):
        for fault,expected in ((None,1),("close",3),("drop",2),("timeout",2),("limit",1)):
            with self.subTest(fault=fault):
                old = self.replay("original",fault)
                self.assertEqual(self.replay("default",fault),old)
                sent,results,count = self.replay("serial",fault)
                self.assertEqual((sent,results),old[:2])
                self.assertEqual((len(sent),old[2],count),(3,3,expected))
                self.assertEqual(results[::2],[[],[]])
                self.assertEqual(results[1],{"drop":"ConnectionError","timeout":"ReadTimeout",
                                              "limit":"HTTPError"}.get(fault,[]))

    def test_reused_connection_can_fail_without_retry(self):
        old = self.replay("original","stale")
        sent,results,count = self.replay("serial","stale")
        self.assertEqual(sent,old[0])
        self.assertEqual(old[1],[[],[],[]])
        self.assertEqual(results,[[],"ConnectionError",[]])
        self.assertEqual(count,2)

    def test_redirect_is_not_a_second_lookup(self):
        old = self.replay("original","redirect")
        self.assertEqual(len(old[0]),4)
        self.assertIn(b"Host: other.invalid",old[0][2])
        sent,results,_ = self.replay("serial","redirect")
        self.assertEqual(sent,old[0][:2]+old[0][3:])
        self.assertEqual(results,[[],"HTTPError",[]])
