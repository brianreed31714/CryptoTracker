"""Offline coordinator candidate. Adapters must be injected by the trusted owner."""
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import json
from cryp11_alert_model import IncidentStore


class Verification(Enum):
    APPLIED = "APPLIED"
    ALREADY_RESOLVED = "ALREADY_RESOLVED"
    CONFLICT = "CONFLICT"
    STALE = "STALE"
    UNVERIFIED = "UNVERIFIED"

    def __bool__(self):
        return self is Verification.APPLIED


@dataclass(frozen=True)
class Evidence:
    incident: str
    attempt: int
    outcome: str
    receipt: str


class Coordinator:
    def __init__(self, path, authoritative_lookup):
        self._store = IncidentStore(path)
        self.lookup = authoritative_lookup
        self.db = self._store.db
        self.db.execute("""CREATE TABLE IF NOT EXISTS outbox(
            marker TEXT PRIMARY KEY, state TEXT NOT NULL)""")

    def reserve(self, incident, now):
        return self._store.claim(incident, now)

    def verify(self, incident, attempt, now):
        # Caller provides no outcome or receipt. Only the separately configured
        # read-only source can establish a definitive transport disposition.
        if type(attempt) is not int or attempt < 1:
            return Verification.UNVERIFIED
        try:
            proof = self.lookup(incident, attempt)
        except (TimeoutError, OSError):
            return Verification.UNVERIFIED
        if (type(proof) is not Evidence or proof.incident != incident
                or type(proof.attempt) is not int or proof.attempt != attempt
                or proof.outcome not in ("ACCEPTED", "REJECTED")
                or not isinstance(proof.receipt, str) or not proof.receipt.strip()):
            return Verification.UNVERIFIED
        return Verification(self._store.reconcile(
            incident, attempt, proof.outcome, proof.receipt, now, classify=True))

    def manual_review(self):
        return [dict(key=sha256(key.encode()).hexdigest(), attempt=attempt,
                     current_attempt=current, current_status=status,
                     status="CONFLICT" if known else "HISTORY_GAP", action="MANUAL_REVIEW", delivery="LOCAL_ONLY",
                     operator="Compare authoritative receipts. Hold all retries.")
                for key, attempt, current, status, known in self.db.execute(
                    """SELECT c.incident,c.attempt,i.attempt,i.status,h.attempt FROM proof_conflicts c
                       LEFT JOIN definitive_history h ON h.incident=c.incident AND h.attempt=c.attempt
                       JOIN incidents i ON i.incident=c.incident ORDER BY c.incident,c.attempt""")]

    def poll_callback(self, now, jira, attempts):
        dispositions = [self.verify(key, attempt, now).value for key, attempt in attempts]
        return dispositions, self.callback(now, jira)

    def callback(self, now, jira, *, after_claim=None):
        """Single original callback. Read back before and after any new post."""
        pending = self._store.escalation_report(now)
        for entry in pending:
            marker = "CRYP-11/" + entry["key"] + "/" + str(entry["attempt"]) + "/" + entry["status"]
            entry["marker"] = marker
            entry["delivery"] = "CHECK_REQUIRED"
            entry["operator"] = "Inspect exact marker and post history. No repost or transport retry."
            try:
                found = jira.find_exact(marker)
                if found is False:
                    if self.db.execute("SELECT 1 FROM outbox WHERE marker=?", (marker,)).fetchone():
                        continue
                    # Local preparation only. No post has been attempted at this point.
                    if jira.preflight(marker) is not True:
                        entry["operator"] = "Resolve preflight refusal. Recheck visibility before first post."
                        continue
                    with self.db:
                        claimed = self.db.execute(
                            "INSERT OR IGNORE INTO outbox VALUES (?, 'UNCERTAIN')", (marker,)
                        ).rowcount
                    if claimed:
                        if after_claim:
                            after_claim()
                        jira.post(marker, entry["action"])
                        found = jira.find_exact(marker)
                if found is True:
                    with self.db:
                        self.db.execute("INSERT OR REPLACE INTO outbox VALUES (?, 'VISIBLE')", (marker,))
                    entry["delivery"] = "VISIBLE"
                    entry["operator"] = "Review outstanding transport evidence independently."
            except (TimeoutError, OSError):
                pass
        return pending + self.manual_review()


def legacy_plan(payload, lookup):
    """Produce a redacted preview only. No installed database or file writes."""
    coordinator = Coordinator(":memory:", lookup)
    try:
        coordinator._store.seed_legacy(payload, {})
        records = json.loads(payload)
        for key, _, _ in coordinator._store.pending():
            try:
                proof = lookup(key, 1)
            except (TimeoutError, OSError):
                continue
            if (type(proof) is Evidence and proof.outcome == "ACCEPTED"
                    and proof.incident == key and type(proof.attempt) is int and proof.attempt == 1
                    and isinstance(proof.receipt, str) and proof.receipt.strip()
                    and proof.receipt == records[key].get("receipt")):
                coordinator._store.reconcile(key, 1, "ACCEPTED", proof.receipt, records[key]["attempt"])
        return dict(source_sha256=sha256(payload).hexdigest(), total=len(records),
                    unresolved=coordinator._store.escalation_report(0))
    finally:
        coordinator.db.close()
