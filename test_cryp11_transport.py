"""Loopback only, with synthetic fields and a local one-request test fixture."""
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import cryp11_transport as transport
from cryp11_normal import handle


class Transport(unittest.TestCase):
    def test_proxy_or_missing_credentials_stop_before_transfer(self):
        with patch.object(transport, "_transfer") as transfer:
            for key in ("https_proxy", "ALL_PROXY"):
                with patch.dict("os.environ", {key: "private"}, clear=True):
                    with self.assertRaisesRegex(RuntimeError, "^Proxy policy requires review$"):
                        transport.normal_route("dummy", "dummy")("demo", timeout=10)
            with patch.dict("os.environ", {}, clear=True):
                for fields in ((None, "dummy"), ("dummy", " ")):
                    with self.assertRaisesRegex(ValueError, "^Missing route credentials$"):
                        transport.normal_route(*fields)("demo", timeout=10)
            transfer.assert_not_called()

    def test_production_options_without_network(self):
        curl = transport.curl
        with patch.object(curl, "Curl") as factory, patch.dict("os.environ", {}, clear=True):
            transport.normal_route("dummy", "dummy")("demo", timeout=10)
            client = factory.return_value
            client.perform.assert_called_once()
            options = dict(call.args for call in client.setopt.call_args_list)
            self.assertEqual(options[curl.URL], "https://api.pushover.net/1/messages.json")
            self.assertEqual(options[curl.PROTOCOLS], curl.PROTO_HTTPS)
            self.assertEqual(options[curl.SSL_VERIFYHOST], 2)
            self.assertEqual(options[curl.SSL_VERIFYPEER], 1)
            self.assertEqual(options[curl.SSLVERSION], curl.SSLVERSION_TLSv1_2)
            self.assertEqual(options[curl.PROXY], "")

    def simulate(self, parts, delay=0, limit=500):
        requests = []
        with socket.socket() as server, tempfile.TemporaryDirectory() as tmp:
            server.bind(("127.0.0.1", 0))
            server.listen()
            server.settimeout(2)
            url = "http://127.0.0.1:%d/" % server.getsockname()[1]
            def fixture():
                with server.accept()[0] as conn:
                    conn.settimeout(2)
                    requests.append(conn.recv(4096))
                    try:
                        for part in parts:
                            conn.sendall(part)
                            time.sleep(delay)
                    except OSError:
                        pass
            thread = threading.Thread(target=fixture)
            thread.start()
            jira = Mock()
            jira.find_exact.return_value = False
            jira.preflight.return_value = True
            route = transport.normal_route("dummy", "dummy")
            path = Path(tmp) / "fixture.db"
            transfer = transport._transfer
            def shortened(payload, milliseconds):
                self.assertEqual(milliseconds, 10000)
                return transfer(payload, limit)
            try:
                with patch.dict("os.environ", {}, clear=True), patch.object(
                        transport, "_PROTOCOL", transport.curl.PROTO_HTTP), patch.object(
                        transport, "ENDPOINT", url), patch.object(
                        transport, "_transfer", side_effect=shortened) as calls:
                    start = time.monotonic()
                    result, rows = handle(path, "private", "dummy", 1, route, jira)
                    elapsed = time.monotonic() - start
                    self.assertEqual(handle(path, "private", "dummy", 902, route, jira)[0],
                                     "SUPPRESSED")
                    calls.assert_called_once()
            finally:
                thread.join(3)
            self.assertEqual(len(requests), 1)
            if rows:
                jira.post.assert_called_once()
                self.assertNotIn("private", str(jira.post.call_args))
                self.assertNotIn("dummy", str(jira.post.call_args))
            return result, elapsed

    def test_stream_deadline(self):
        with self.assertLogs("cryp11_normal") as logs:
            result, elapsed = self.simulate(
                [b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n"] + [b"x"]*100,
                delay=.04, limit=250)
        self.assertEqual(result, "OUTCOME_UNCERTAIN")
        self.assertTrue(.19 < elapsed < 1.5, elapsed)
        self.assertNotIn("dummy", str(logs.output))

    def test_unbounded_stream(self):
        self.assertEqual(self.simulate([b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n",
                                        b"x"*65537])[0], "OUTCOME_UNCERTAIN")

    def test_actual_ten_second_budget(self):
        result, elapsed = self.simulate(
            [b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n"] + [b"x"]*100,
            delay=.2, limit=10000)
        self.assertEqual(result, "OUTCOME_UNCERTAIN")
        self.assertTrue(9.5 < elapsed < 12, elapsed)

    def test_direct(self):
        self.assertEqual(self.simulate([b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n',
                                        b'{"status":1,"request":"example"}'])[0], "API_ACCEPTED")
