import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from research.paper_forward_clock import HEAD_SCHEMA, advance_snapshot_head, reconcile_snapshot, storage_identity
from research.paper_forward_clock import verify_clock_bytes, verify_snapshot_bytes
from datetime import date, timedelta

from research.paper_forward_clock import MAIN_BOOKS, check_cycle, check_persisted_cycle, day_bounds, utc_stamp


class SnapshotTests(unittest.TestCase):
    def fixture(self, stamp="2026-12-18T07:59:30Z", local="2026-12-17T23:59:30",
                previous=None, day=date(2026, 12, 17)):
        runtime = "a" * 64
        seq = previous.clock.sequence + 1 if previous else 0
        clock = json.dumps(dict(runtime_sha256=runtime, completed_utc=stamp,
                                previous_sha256=previous.clock.digest if previous else None,
                                rows=[[name, seq, stamp] for name in MAIN_BOOKS])).encode()
        state = json.dumps(dict(last_cycle_at=local, models=dict.fromkeys(MAIN_BOOKS, {}))).encode()
        ledger = b"synthetic ledger"
        binding = json.dumps(dict(version=1, persisted_utc=stamp,
                                  previous_snapshot_sha256=previous.digest if previous else None,
                                  clock_sha256=hashlib.sha256(clock).hexdigest(),
                                  state_sha256=hashlib.sha256(state).hexdigest(),
                                  ledger_sha256=hashlib.sha256(ledger).hexdigest())).encode()
        return dict(binding=binding, expected_sha256=hashlib.sha256(binding).hexdigest(),
                    clock=clock, state=state, ledger=ledger, runtime_sha256=runtime,
                    day=day, observed_utc=stamp, previous=previous)

    def anchored(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "head.db"
        prior = verify_snapshot_bytes(**self.fixture())
        with closing(sqlite3.connect(path)) as db, db:
            for sql in HEAD_SCHEMA:
                db.execute(sql)
            db.execute("INSERT INTO snapshot_head VALUES(1,?)", (prior.digest,))
        return path, dict(self.fixture("2026-12-18T07:59:45Z", "2026-12-17T23:59:45", prior),
                          storage=storage_identity(path))

    def test_missing_head_never_bootstraps(self):
        path, args = self.anchored()
        missing = path.with_name("missing.db")
        with self.assertRaises(FileNotFoundError):
            advance_snapshot_head(missing, **args)
        self.assertFalse(missing.exists())
        with self.assertRaisesRegex(ValueError, "previous receipt"):
            advance_snapshot_head(path, storage=args["storage"], **self.fixture())
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM snapshot_head")
        with self.assertRaisesRegex(ValueError, "untrusted"):
            advance_snapshot_head(path, **args)

    def test_one_winner_across_connections(self):
        path, args = self.anchored()
        competing = self.fixture("2026-12-18T07:59:46Z", "2026-12-17T23:59:46", args["previous"])
        competing["storage"] = args["storage"]
        barrier = threading.Barrier(2, timeout=10)

        def advance(candidate):
            barrier.wait()
            try:
                return advance_snapshot_head(path, **candidate).digest
            except ValueError as exc:
                self.assertEqual(str(exc), "untrusted snapshot head")
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(advance, (args, competing)))
        self.assertEqual(results.count(None), 1)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT digest FROM snapshot_head").fetchall(),
                             [(digest,) for digest in results if digest])
        with self.assertRaisesRegex(ValueError, "untrusted"):
            advance_snapshot_head(path, **args)

    def test_storage_and_schema_drift(self):
        path, args = self.anchored()
        other, _ = self.anchored()
        with self.assertRaisesRegex(ValueError, "storage changed"):
            advance_snapshot_head(other, **args)
        with closing(sqlite3.connect(path)) as db:
            db.execute("DROP TRIGGER no_delete")
        with self.assertRaisesRegex(ValueError, "schema"):
            advance_snapshot_head(path, **args)

    def test_exit_after_commit_before_acknowledgment(self):
        path, args = self.anchored()
        storage = args.pop("storage")
        expected = verify_snapshot_bytes(**args)
        code = """
import os, sys
from test_paper_forward_clock import SnapshotTests, verify_snapshot_bytes, advance_snapshot_head, storage_identity
fixture = SnapshotTests().fixture
args = fixture("2026-12-18T07:59:45Z", "2026-12-17T23:59:45", verify_snapshot_bytes(**fixture()))
advance_snapshot_head(sys.argv[1], storage=storage_identity(sys.argv[1]), **args)
os._exit(73)
"""
        result = subprocess.run([sys.executable, "-B", "-c", code, str(path)],
                                cwd=Path(__file__).resolve().parent, timeout=20)
        self.assertEqual(result.returncode, 73)
        before = path.read_bytes()
        for _ in range(2):
            self.assertEqual(reconcile_snapshot(path, storage=storage, previous=args["previous"],
                                                expected=expected, day=args["day"]), expected)
        self.assertEqual(before, path.read_bytes())
        with self.assertRaisesRegex(ValueError, "disagree"):
            reconcile_snapshot(path, storage=storage, previous=args["previous"],
                               expected=args["previous"], day=args["day"])
        with self.assertRaisesRegex(ValueError, "untrusted"):
            advance_snapshot_head(path, storage=storage, **args)
        with closing(sqlite3.connect(path)) as db:
            for sql in ("DELETE FROM retained", "UPDATE retained SET ledger=x'01'",
                        "INSERT OR REPLACE INTO retained SELECT * FROM retained"):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                    db.execute(sql)
            db.execute("DROP TRIGGER no_update")
            db.execute("UPDATE retained SET ledger=x'01'")
            db.execute(HEAD_SCHEMA[2])
            db.commit()
        with self.assertRaisesRegex(ValueError, "ledger digest"):
            reconcile_snapshot(path, storage=storage, previous=args["previous"],
                               expected=expected, day=args["day"])

    def test_process_exit_before_commit_recovers_original_head(self):
        path, args = self.anchored()
        code = """
import os, sqlite3, sys
from test_paper_forward_clock import SnapshotTests, verify_snapshot_bytes, advance_snapshot_head
fixture = SnapshotTests().fixture
args = fixture("2026-12-18T07:59:45Z", "2026-12-17T23:59:45", verify_snapshot_bytes(**fixture()))
connect = sqlite3.connect
def instrument(*a, **kw):
    db = connect(*a, **kw)
    def crash(sql):
        if sql == "COMMIT":
            os._exit(72)
    db.set_trace_callback(crash)
    return db
sqlite3.connect = instrument
from research.paper_forward_clock import storage_identity
advance_snapshot_head(sys.argv[1], storage=storage_identity(sys.argv[1]), **args)
"""
        result = subprocess.run([sys.executable, "-B", "-c", code, str(path)],
                                cwd=Path(__file__).resolve().parent, timeout=20)
        self.assertEqual(result.returncode, 72)
        self.assertEqual(advance_snapshot_head(path, **args).digest, args["expected_sha256"])

    def test_swaps_replay_and_quote_crossing_midnight(self):
        args = self.fixture()
        first = verify_snapshot_bytes(**args)
        for key in ("clock", "state", "ledger", "binding"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_snapshot_bytes(**{**args, key: args[key] + b" "})
        with self.assertRaisesRegex(ValueError, "snapshot chain"):
            verify_snapshot_bytes(**dict(args, previous=first))
        with self.assertRaisesRegex(ValueError, "outside day"):
            verify_snapshot_bytes(**dict(args, observed_utc="2026-12-18T08:00:00Z"))
        with self.assertRaisesRegex(ValueError, "cycle or book"):
            verify_snapshot_bytes(**self.fixture(local="2026-12-17T23:59:29"))
        next_day = self.fixture("2026-12-18T08:00:00Z", "2026-12-18T00:00:00", first,
                                date(2026, 12, 18))
        self.assertEqual(verify_snapshot_bytes(**next_day).clock.sequence, 1)

    def test_distinct_folds_same_wall_time(self):
        day = date(2026, 11, 1)
        wall = "2026-11-01T01:30:00"
        first = verify_snapshot_bytes(**self.fixture("2026-11-01T08:30:00Z", wall, day=day))
        second = verify_snapshot_bytes(**self.fixture("2026-11-01T09:30:00Z", wall, first, day))
        self.assertEqual(second.clock.started - first.clock.started, timedelta(hours=1))
        self.assertNotEqual(first.digest, second.digest)

    def test_quote_expiry_and_unsupported_version(self):
        args = self.fixture("2026-12-17T08:00:00Z", "2026-12-17T00:00:00")
        verify_snapshot_bytes(**dict(args, observed_utc="2026-12-17T08:02:00Z"))
        with self.assertRaisesRegex(ValueError, "stale"):
            verify_snapshot_bytes(**dict(args, observed_utc="2026-12-17T08:02:00.000001Z"))
        for version in (True, 2):
            raw = json.dumps(dict(json.loads(args["binding"]), version=version)).encode()
            with self.assertRaisesRegex(ValueError, "snapshot format"):
                verify_snapshot_bytes(**dict(args, binding=raw, expected_sha256=hashlib.sha256(raw).hexdigest()))


class ForwardClockTests(unittest.TestCase):
    def test_linked_receipts_cannot_move_backwards(self):
        def verify(seq, prior, completed, persisted, observed):
            def label(seconds):
                return f"2026-12-15T09:00:{seconds:02d}Z"
            raw = json.dumps(dict(runtime_sha256="a"*64,
                                  previous_sha256=prior.digest if prior else None,
                                  completed_utc=label(completed),
                                  rows=[[name, seq, label(seq)] for name in MAIN_BOOKS])).encode()
            return verify_clock_bytes(raw, expected_sha256=hashlib.sha256(raw).hexdigest(),
                                      runtime_sha256="a"*64, day=date(2026, 12, 15), previous=prior,
                                      persisted_utc=label(persisted), observed_utc=label(observed))

        first = verify(0, None, 10, 20, 30)
        for times in ((9, 21, 31), (11, 19, 31), (11, 21, 29)):
            with self.subTest(times=times), self.assertRaisesRegex(ValueError, "receipt time regression"):
                verify(1, first, *times)
        self.assertEqual(verify(1, first, 11, 21, 31).sequence, 1)

    def test_persisted_chain_across_pacific_midnight(self):
        def record(seq, stamp, prior):
            return dict(runtime_sha256="a"*64, previous_sha256=prior, completed_utc=stamp,
                        rows=[[name, seq, stamp] for name in MAIN_BOOKS])

        def verify(doc, day, prev, *, raw=None, digest=None, runtime="a"*64):
            if raw is None:
                raw = json.dumps(doc).encode()
            return verify_clock_bytes(raw, expected_sha256=digest or hashlib.sha256(raw).hexdigest(),
                                      runtime_sha256=runtime, day=day, previous=prev,
                                      persisted_utc=doc["completed_utc"], observed_utc=doc["completed_utc"])

        first = record(0, "2026-12-16T07:59:59Z", None)
        prior = verify(first, date(2026, 12, 15), None)
        day = date(2026, 12, 16)
        second = record(1, "2026-12-16T08:00:00Z", prior.digest)
        self.assertEqual(verify(second, day, prior).sequence, 1)
        for doc, prev, options in (
                (second, prior, dict(digest="0"*64)),
                (second, prior, dict(runtime="b"*64)),
                (dict(second, runtime_sha256="b"*64), prior, dict(runtime="b"*64)),
                (dict(second, previous_sha256="f"*64), prior, {}),
                (second, None, {}),
                (dict(second, previous_sha256=None), None, {}),
                (dict(second, rows=second["rows"][:-1]), prior, {}),
                (second, prior, dict(raw=b'{"rows":[],' + json.dumps(second).encode()[1:]))):
            with self.assertRaises(ValueError):
                verify(doc, day, prev, **options)

    def setUp(self):
        self.day = date(2026, 11, 1)
        self.rows = [(book, 4, "2026-11-01T08:00:00Z") for book in MAIN_BOOKS]

    def check(self, rows, observed="2026-11-01T08:02:00Z", previous=None):
        return check_cycle(rows, observed_utc=observed, day=self.day, previous=previous)

    def test_elapsed(self):
        for day, hours in [(self.day, 25), (date(2026, 3, 8), 23), (date(2026, 12, 13), 24)]:
            start, stop = day_bounds(day)
            self.assertEqual(stop - start, timedelta(hours=hours))

    def test_persistence_does_not_refresh_old_cycle(self):
        args = dict(day=self.day, completed_utc="2026-11-01T08:01:40Z",
                    persisted_utc="2026-11-01T08:02:00Z", observed_utc="2026-11-01T08:02:00Z")
        self.assertEqual(check_persisted_cycle(self.rows, **args), self.check(self.rows))
        for changes in (
            dict(completed_utc="2026-11-01T07:59:59Z"),
            dict(persisted_utc="2026-11-01T08:01:39Z"),
            dict(persisted_utc="2026-11-01T08:02:01Z"),
            dict(completed_utc="2026-11-01T08:01:40"),
            dict(persisted_utc="2026-11-01T01:02:00-07:00"),
            dict(observed_utc="2026-11-01T08:02:00.000001Z"),
            dict(previous=(2, utc_stamp("2026-11-01T07:59:59Z"))),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check_persisted_cycle(self.rows, **{**args, **changes})
        with self.assertRaises(ValueError):
            check_persisted_cycle(self.rows[:-1], **args)

    def test_utc_only(self):
        for label in ["2026-11-01T01:00:00", "2026-03-08T02:30:00", "2026-11-01",
                      "2026-11-01T01:00:00-07:00", "2026-11-01T08:00:00.0000001Z"]:
            self.assertRaises(ValueError, utc_stamp, label)
        self.assertEqual(utc_stamp("2026-11-01T08:00:00+00:00"), self.check(self.rows)[1])

    def test_freshness(self):
        for stamp in ["2026-11-01T08:02:00.000001Z", "2026-11-01T07:59:59Z",
                      "2026-11-01T09:00:00Z"]:
            self.assertRaises(ValueError, self.check, self.rows, stamp)

    def test_membership(self):
        first = self.rows[0]
        for rows in [[], self.rows[1:], self.rows + [first], [("other", *first[1:])] + self.rows[1:]]:
            self.assertRaises(ValueError, self.check, rows)

    def test_fold_and_sequence(self):
        previous = self.check(self.rows)
        later = "2026-11-01T09:00:00Z"
        rows = [(book, 5, later) for book in MAIN_BOOKS]
        self.assertEqual(self.check(rows, later, previous)[0], 5)
        self.assertRaises(ValueError, self.check, rows, later, (3, previous[1]))
        self.assertRaises(ValueError, self.check, rows, later, (4, utc_stamp(later)))
        self.assertRaises(ValueError, self.check, self.rows[:7] + rows[7:], later)
        mixed = [(book, 4, later) for book in MAIN_BOOKS]
        self.assertRaises(ValueError, self.check, self.rows[:7] + mixed[7:], later)

    def test_midnight_belongs_to_new_day(self):
        for day in (date(2026, 3, 8), self.day, date(2026, 12, 13)):
            with self.subTest(day=day):
                _, end = day_bounds(day)
                next_day = day + timedelta(days=1)
                self.assertEqual(day_bounds(next_day)[0], end)
                before = (end - timedelta(microseconds=1)).isoformat()
                midnight = end.isoformat()
                closing = [(book, 7, before) for book in MAIN_BOOKS]
                opening = [(book, 8, midnight) for book in MAIN_BOOKS]
                prior = check_cycle(closing, observed_utc=before, day=day)
                for wrong_rows, wrong_day in ((closing, day), (closing, next_day), (opening, day)):
                    with self.assertRaises(ValueError):
                        check_cycle(wrong_rows, observed_utc=midnight, day=wrong_day)
                current = check_cycle(opening, observed_utc=midnight, day=next_day, previous=prior)
                self.assertEqual(current, (8, end))
                with self.assertRaises(ValueError):
                    check_cycle(opening, observed_utc=midnight, day=next_day, previous=current)
                later = (end + timedelta(seconds=1)).isoformat()
                following = [(book, 9, later) for book in MAIN_BOOKS]
                with self.assertRaises(ValueError):
                    check_cycle(following, observed_utc=later, day=next_day, previous=prior)
                self.assertEqual(check_cycle(following, observed_utc=later, day=next_day,
                                             previous=current)[0], 9)
