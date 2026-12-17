"""Offline shared alert policy. No transport, credentials or production state."""
import sqlite3


class IncidentStore:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS incidents (
            incident TEXT PRIMARY KEY, attempt INTEGER, status TEXT,
            changed INTEGER, evidence TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS proof_conflicts(
            incident TEXT, attempt INTEGER, PRIMARY KEY(incident,attempt))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS definitive_history(
            incident TEXT, attempt INTEGER, status TEXT, evidence TEXT,
            PRIMARY KEY(incident,attempt))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS disputed_proofs(
            incident TEXT, attempt INTEGER, status TEXT, evidence TEXT,
            PRIMARY KEY(incident,attempt,status,evidence))""")
        with self.db:
            self.db.execute("""INSERT OR IGNORE INTO definitive_history
                SELECT incident,attempt,status,evidence FROM incidents
                WHERE status IN ('ACCEPTED','REJECTED')""")
            # Preserve both tables. Only rejected outcomes can precede a retry.
            self.db.execute("""INSERT OR IGNORE INTO proof_conflicts
                SELECT h.incident,h.attempt FROM definitive_history h
                JOIN incidents i ON i.incident=h.incident
                WHERE h.attempt > i.attempt OR h.attempt < 1
                   OR h.status IS NULL OR h.status NOT IN ('ACCEPTED','REJECTED')
                   OR NULLIF(TRIM(h.evidence),'') IS NULL
                   OR (h.attempt < i.attempt AND h.status IS NOT 'REJECTED')
                   OR (h.attempt=i.attempt AND
                       (h.status IS NOT i.status OR h.evidence IS NOT i.evidence))""")
            # Flag the earliest missing prior receipt without inventing an outcome.
            for key, current in self.db.execute("SELECT incident,attempt FROM incidents WHERE attempt>1"):
                expected = 1
                for (number,) in self.db.execute(
                        "SELECT attempt FROM definitive_history WHERE incident=? AND attempt<? ORDER BY attempt",
                        (key, current)):
                    if number != expected:
                        break
                    expected += 1
                if expected < current:
                    self.db.execute("INSERT OR IGNORE INTO proof_conflicts VALUES (?,?)", (key, expected))

    def seed_legacy(self, payload, confirmed):
        """Offline, atomic mapping from frozen JSON and independently verified receipts."""
        import json
        import math

        def unique(pairs):
            if len(dict(pairs)) != len(pairs):
                raise ValueError("Duplicate legacy key")
            return dict(pairs)

        records = json.loads(payload, object_pairs_hook=unique)
        if not isinstance(records, dict) or not records or not set(confirmed) <= records.keys():
            raise ValueError("Missing legacy inventory")
        with self.db:
            for key, record in records.items():
                if not key.strip() or not isinstance(record, dict):
                    raise ValueError("Invalid incident")
                stamp = record.get("attempt")
                if type(stamp) not in (int, float) or not math.isfinite(stamp) or stamp < 0:
                    raise ValueError("Invalid attempt time")
                receipt = record.get("receipt")
                accepted = (isinstance(receipt, str) and bool(receipt.strip())
                            and confirmed.get(key) == receipt)
                if key in confirmed and not accepted:
                    raise ValueError("Receipt conflict")
                status = "ACCEPTED" if accepted else "OUTCOME_UNCERTAIN"
                row = (key, 1, status, stamp, receipt if accepted else None)
                self.db.execute("INSERT OR IGNORE INTO incidents VALUES (?,?,?,?,?)", row)
                if self.db.execute("SELECT * FROM incidents WHERE incident=?", (key,)).fetchone() != row:
                    raise ValueError("Existing state conflict")
                if accepted:
                    self.db.execute("INSERT OR IGNORE INTO definitive_history VALUES (?,?,?,?)",
                                    (key, 1, status, receipt))

    def claim(self, incident, now):
        # Commit uncertainty before crossing the transport boundary. An interrupted
        # attempt remains visible to the operator, including after process restart.
        with self.db:
            row = self.db.execute("""
                INSERT INTO incidents VALUES (?,1,'OUTCOME_UNCERTAIN',?,NULL)
                ON CONFLICT(incident) DO UPDATE SET attempt=attempt+1,
                    status='OUTCOME_UNCERTAIN', changed=excluded.changed, evidence=NULL
                WHERE status='REJECTED' AND excluded.changed >= changed+300
                    AND NOT EXISTS (SELECT 1 FROM proof_conflicts c
                        WHERE c.incident=incidents.incident)
                RETURNING attempt""", (incident, now)).fetchone()
        return row[0] if row else None

    def reconcile(self, incident, attempt, outcome, evidence, now, *, classify=False):
        # Only authoritative proof for this exact attempt. Timeout, missing
        # response and absence of a device acknowledgment never prove rejection.
        if outcome not in ('ACCEPTED', 'REJECTED') or not evidence.strip():
            raise ValueError("Definitive evidence required")
        with self.db:
            result = self.db.execute("""UPDATE incidents SET status=?, evidence=?, changed=?
                WHERE incident=? AND attempt=? AND status='OUTCOME_UNCERTAIN'
                AND changed<=?""", (outcome, evidence, now, incident, attempt, now))
            if result.rowcount != 1:
                if classify:
                    row = self.db.execute(
                        "SELECT attempt,status,evidence FROM incidents WHERE incident=?", (incident,)
                    ).fetchone()
                    if not row or attempt > row[0]:
                        return "STALE"
                    if attempt == row[0]:
                        if row[1] == "OUTCOME_UNCERTAIN":
                            return "STALE"
                        if row[1:] == (outcome, evidence):
                            return "ALREADY_RESOLVED"
                    else:
                        prior = self.db.execute("""SELECT status,evidence FROM definitive_history
                            WHERE incident=? AND attempt=?""", (incident, attempt)).fetchone()
                        if prior == (outcome, evidence):
                            return "STALE"
                        # Missing pre-upgrade proof cannot clear a hold.
                    self.db.execute("INSERT OR IGNORE INTO disputed_proofs VALUES (?,?,?,?)",
                                    (incident, attempt, outcome, evidence))
                    self.db.execute("INSERT OR IGNORE INTO proof_conflicts VALUES (?,?)",
                                    (incident, attempt))
                    return "CONFLICT"
                raise ValueError("Stale or conflicting reconciliation")
            self.db.execute("INSERT INTO definitive_history VALUES (?,?,?,?)",
                            (incident, attempt, outcome, evidence))
            if classify:
                return "APPLIED"

    def pending(self):
        # Escalate via the original callback independently of the push channel.
        return self.db.execute("""SELECT incident,attempt,status FROM incidents
            WHERE status!='ACCEPTED' ORDER BY incident""").fetchall()

    def escalation_report(self, now):
        """Read-only callback input. Never expose raw incident names or receipts."""
        from hashlib import sha256
        rows = self.db.execute("""SELECT incident,attempt,status,changed FROM incidents
            WHERE status!='ACCEPTED' AND NOT EXISTS (SELECT 1 FROM proof_conflicts c
                WHERE c.incident=incidents.incident) ORDER BY incident""")
        return [
            dict(key=sha256(incident.encode()).hexdigest(), attempt=attempt, status=status,
                 action=("MANUAL_RECONCILIATION" if status == "OUTCOME_UNCERTAIN"
                         else "RETRY_ELIGIBLE" if now >= changed + 300 else "BACKOFF"))
            for incident, attempt, status, changed in rows
        ]
