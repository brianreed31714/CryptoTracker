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
