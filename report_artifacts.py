"""Provider-free single-owner preparation for dated paper reports."""
from datetime import date
from hashlib import sha256
import json
import re


def frozen_manifest(day, html, data, markdown, *, source_commit, assembly_sha256):
    """Return canonical review bytes only. Never claim a date or send a report."""
    from crypto_report_scope import check_crypto_outputs

    if not all(type(raw) is bytes and raw for raw in (html, data, markdown)):
        raise ValueError("Three nonempty immutable artifacts required")
    if (date.fromisoformat(day).isoformat() != day
            or not re.fullmatch("[0-9a-f]{40}", source_commit)
            or not re.fullmatch("[0-9a-f]{64}", assembly_sha256)):
        raise ValueError("Invalid report identity")
    facts = _parse_record(data.decode("utf-8-sig"))
    hashes = {key: sha256(raw).hexdigest() for key, raw in
              (("html", html), ("json", data), ("markdown", markdown))}
    if facts.get("date") != day or facts.get("html_sha256") != hashes["html"]:
        raise ValueError("Report identity mismatch")
    sources = facts.get("source_hashes")
    if (not isinstance(sources, dict) or set(sources) != {"equity", "trades", "decisions"}
            or any(not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value)
                   for key, value in sources.items() if key != "decisions" or value is not None)):
        raise ValueError("Invalid ledger hashes")
    check_crypto_outputs(facts, html.decode("utf-8"), markdown.decode("utf-8").replace("\r\n", "\n"))
    record = dict(version=1, date=day, cutoff="16:00 America/Los_Angeles",
                  source_commit=source_commit, assembly_sha256=assembly_sha256,
                  source_hashes=sources, artifact_sha256=hashes)
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("ascii")


def verify_frozen_review(day, html, data, markdown, *, source_commit, assembly_sha256,
                         independently_reviewed_sha256):
    """Caller must authenticate the independent review and its digest separately."""
    current = frozen_manifest(day, html, data, markdown, source_commit=source_commit,
                              assembly_sha256=assembly_sha256)
    if type(independently_reviewed_sha256) is not str or sha256(current).hexdigest() != independently_reviewed_sha256:
        raise ValueError("Missing or mismatched independent content review")
    return html, data, markdown


def claim(eod, day, attempt, write):
    if date.fromisoformat(day).isoformat() != day or attempt["date"] != day:
        raise ValueError("Unexpected report date")
    eod.mkdir(parents=True, exist_ok=True)
    receipt = eod / (day + "-email-delivery.json")
    lock = eod / (day + "-email-send.lock")
    if receipt.exists() or lock.exists():
        raise RuntimeError("Accepted/uncertain delivery exists; no takeover")
    attempt.update(status="PREPARING", email_accepted=False)
    with lock.open("x", encoding="utf-8") as stream:
        json.dump(attempt, stream)
    if receipt.exists():
        raise RuntimeError("Receipt appeared after claim; no takeover")
    write(receipt, attempt)
    return attempt


def prepare_artifacts(root, day, body, facts, markdown, *, acquire, write, verify):
    """Return to the sender only after the owner verifies all three files."""
    eod = root / "eod"
    receipt = eod / (day + "-email-delivery.json")
    payload = body.encode("utf-8")
    digest = sha256(payload).hexdigest()
    if facts["date"] != day or facts["html_sha256"] != digest:
        raise ValueError("Report identity mismatch")
    attempt = acquire(eod, day, digest)
    html = root / "crypto_performance" / (day + "-all15-report.html")
    data = eod / (day + "-all15-report.json")
    md = eod / (day + "-all15-report.md")
    try:
        html.write_bytes(payload)
        write(data, facts)
        md.write_text(markdown, encoding="utf-8")
        hashes = verify(html, data, md, body, facts, markdown)
        if set(hashes) != {"html", "json", "markdown"} or hashes["html"] != digest:
            raise ValueError("Incomplete artifact verification")
    except Exception:
        # A crash can also leave PREPARING. Neither state allows automatic retry.
        attempt.update(status="PREPARATION_FAILED", email_accepted=False)
        write(receipt, attempt)
        raise
    attempt.update(status="ATTEMPTING", prepared_artifact_sha256=hashes)
    write(receipt, attempt)
    return attempt

def _parse_record(text):
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("Duplicate field")
        return dict(items)

    def invalid(_):
        raise ValueError("Invalid JSON number")

    record = json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    if not isinstance(record, dict):
        raise ValueError("Invalid record")
    return record


def _read_record(path):
    try:
        return _parse_record(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError, RecursionError) as exc:
        raise RuntimeError("Invalid delivery evidence") from exc


def recover_delivery(eod, day, subject, recipient, lookup, write, now):
    """Return None only for a fresh date with no previous Sent candidate."""
    lock = eod / (day + "-email-send.lock")
    receipt = eod / (day + "-email-delivery.json")
    if not receipt.exists():
        if lock.exists():
            raise RuntimeError("Missing delivery receipt: no automatic takeover")
        if lookup() != [] or lock.exists() or receipt.exists():
            raise RuntimeError("Unowned result or concurrent attempt")
        return None

    prior = _read_record(receipt)
    if prior.get("status") in ("PREPARING", "PREPARATION_FAILED"):
        raise RuntimeError("Incomplete preparation: no automatic takeover")
    owner = _read_record(lock)
    if owner.get("status") != "PREPARING" or owner.get("email_accepted") is not False:
        raise RuntimeError("Invalid owner")
    for key in ("date", "recipient", "subject", "attempt_id", "report_html_sha256", "attempted_at_utc"):
        value = prior.get(key)
        if not isinstance(value, str) or not value.strip() or value != owner.get(key):
            raise RuntimeError("Attempt identity mismatch")
    if (prior["date"], prior["subject"], prior["recipient"]) != (day, subject, recipient):
        raise RuntimeError("Wrong report")
    hashes = prior.get("prepared_artifact_sha256")
    if (not isinstance(hashes, dict) or set(hashes) != {"html", "json", "markdown"}
            or hashes["html"] != prior["report_html_sha256"]
            or not all(isinstance(v, str) and len(v) == 64 and set(v) <= set("0123456789abcdef")
                       for v in hashes.values())):
        raise RuntimeError("Invalid artifact identity")
    mid = prior.get("gmail_id")
    bound = isinstance(mid, str) and bool(mid.strip())
    if prior.get("status") in ("EMAIL_API_ACCEPTED", "EMAIL_CONFIRMED_IN_SENT"):
        if prior.get("email_accepted") is True and bound:
            return dict(status="ALREADY_ACCEPTED", date=day)
        raise RuntimeError("Invalid acceptance")
    if (prior.get("status") not in ("ATTEMPTING", "OUTCOME_UNCERTAIN")
            or prior.get("email_accepted") is not False):
        raise RuntimeError("Invalid delivery state")
    if not bound or prior["status"] != "OUTCOME_UNCERTAIN":
        raise RuntimeError("Unbound attempt: no automatic takeover")
    found = lookup()
    if not isinstance(found, list) or len(found) != 1 or not isinstance(found[0], dict):
        raise RuntimeError("Unbound Sent result")
    match = found[0]
    if (match.get("id") != mid or match.get("subject") != subject
            or match.get("to") != [recipient] or not isinstance(match.get("labels"), list)
            or "SENT" not in match["labels"]):
        raise RuntimeError("Unbound Sent identity")
    if _read_record(receipt) != prior or _read_record(lock) != owner:
        raise RuntimeError("Concurrent change during reconciliation")
    record = dict(prior, status="EMAIL_CONFIRMED_IN_SENT", email_accepted=True,
                  provider_sent_at=match.get("email_ts"), reconciled_at_utc=now().isoformat(),
                  no_resend=True)
    write(receipt, record)
    return record
