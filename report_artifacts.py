"""Provider-free single-owner preparation for dated paper reports."""
from datetime import date
from hashlib import sha256
import json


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

def _read_record(path):
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("Duplicate field")
        return dict(items)

    def invalid(_):
        raise ValueError("Invalid JSON number")

    try:
        record = json.loads(path.read_text(encoding="utf-8-sig"),
                            object_pairs_hook=unique, parse_constant=invalid)
        if not isinstance(record, dict):
            raise ValueError("Invalid record")
        return record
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
