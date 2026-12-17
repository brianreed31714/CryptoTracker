"""Offline only. No network clients, credentials or scheduler."""
import json
import logging
import sqlite3
from time import monotonic
from cryp11_integration import Coordinator


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("ambiguous response")
    return dict(pairs)


def handle(path, incident, message, now, normal_route, jira):
    """Only the original owner supplies the synchronous normal route and Jira adapter."""
    owner = Coordinator(path, None)
    try:
        attempt = owner.reserve(incident, now)
        result = "SUPPRESSED"
        try:
            if attempt is not None:
                result = "OUTCOME_UNCERTAIN"
                request = direct_reply(normal_route, message)
            if attempt is not None and request:
                applied = owner._store.reconcile(incident, attempt, "ACCEPTED",
                                                  request, now, classify=True)
                result = "API_ACCEPTED" if applied == "APPLIED" else applied
        finally:
            rows = owner.callback(now, jira)
        return result, rows
    finally:
        owner.db.close()


def direct_reply(route, message):
    """Route must enforce a total 10s deadline including reads, with no retries."""
    deadline = monotonic() + 10
    try:
        code, raw = route(message, timeout=10)
        if type(raw) not in (bytes, str) or len(raw) > 65536:
            return None
        body = json.loads(raw, object_pairs_hook=unique)
    except (AssertionError, sqlite3.Error, MemoryError, NotImplementedError):
        raise
    except Exception as exc:
        # Only the injected I/O and decoding boundary. Never log message or URL.
        logging.getLogger(__name__).warning("Uncertain provider response (%s)", type(exc).__name__)
        return None
    request = body.get("request") if type(body) is dict else None
    if (monotonic() < deadline and type(code) is int and code == 200
            and type(request) is str and request.isascii() and request.isprintable()
            and request.strip() == request and request
            and type(body.get("status")) is int and body["status"] == 1
            and not body.get("errors")):
        return request
