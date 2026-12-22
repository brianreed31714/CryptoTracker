"""Candidate for the existing normal route. No credential discovery or startup."""
import os
from urllib.parse import urlencode
import pycurl as curl

ENDPOINT = "https://api.pushover.net/1/messages.json"
LIMIT = 65536
_PROTOCOL = curl.PROTO_HTTPS


def normal_route(token, user):
    def submit(message, *, timeout):
        if any(k.lower() in {"https_proxy", "all_proxy"} and v for k, v in os.environ.items()):
            raise RuntimeError("Proxy policy requires review")
        if not all(isinstance(value, str) and value.strip() for value in (token, user)):
            raise ValueError("Missing route credentials")
        if timeout != 10 or not (curl.version_info()[4] & curl.VERSION_ASYNCHDNS):
            raise RuntimeError("Unsupported deadline configuration")
        payload = urlencode(dict(token=token, user=user, title="TradingOps engineering",
                                 message=message)).encode("ascii")
        return _transfer(payload, 10000)
    return submit


def _transfer(payload, milliseconds):
    body = bytearray()

    def consume(chunk):
        if len(chunk) > LIMIT - len(body):
            return 0
        body.extend(chunk)
        return len(chunk)

    client = curl.Curl()
    try:
        client.setopt(curl.URL, ENDPOINT)
        client.setopt(curl.PROTOCOLS, _PROTOCOL)
        client.setopt(curl.SSL_VERIFYHOST, 2)
        client.setopt(curl.SSL_VERIFYPEER, 1)
        client.setopt(curl.SSLVERSION, curl.SSLVERSION_TLSv1_2)
        client.setopt(curl.PROXY, "")
        client.setopt(curl.FOLLOWLOCATION, 0)
        client.setopt(curl.HTTP_VERSION, curl.CURL_HTTP_VERSION_1_1)
        client.setopt(curl.HTTPHEADER, ["Expect:"])
        client.setopt(curl.POSTFIELDS, payload)
        client.setopt(curl.TIMEOUT_MS, milliseconds)
        client.setopt(curl.NOSIGNAL, 1)
        client.setopt(curl.MAXFILESIZE, LIMIT)
        client.setopt(curl.WRITEFUNCTION, consume)
        client.perform()
        return client.getinfo(curl.RESPONSE_CODE), bytes(body)
    except curl.error:
        raise OSError("Provider outcome unknown") from None
    finally:
        client.close()
