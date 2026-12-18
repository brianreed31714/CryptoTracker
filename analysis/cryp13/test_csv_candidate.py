"""Disposable ledger tests only. No access to installed paper data."""
from contextlib import closing
import csv
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest
from unittest.mock import patch

import test_cycle_inputs as base
from analysis.cryp13 import csv_candidate as writer

HEADER = b'model,action,detail\r\n'
HISTORY = HEADER + b'control,HOLD,"x,y"\r\n'
ROWS = [dict(action="HOLD",model=str(n),detail="multi\nline") for n in range(15)]


def compare(root, count):
    times = []
    data = HEADER + (HISTORY[len(HEADER):] * count)
    for mode in ("control","single","batch"):
        file = root/(mode+".csv")
        file.write_bytes(data)
        if mode != "control":
            writer.prepare_copy(file)
        start = perf_counter()
        if mode == "batch":
            writer.append_batch(file, ROWS)
        else:
            for row in ROWS:
                if mode == "control":
                    base.lab._append_csv(file,row)
                else:
                    writer.append_batch(file,[row])
        times.append(perf_counter()-start)
        if file.read_bytes() != (root/"control.csv").read_bytes():
            raise AssertionError("Control output mismatch")
    return times


class Writer(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"copy.csv"
        self.path.write_bytes(HISTORY)

    def test_byte_parity(self):
        compare(self.path.parent, 100)

    def test_second_connection_cannot_append_during_claim(self):
        writer.prepare_copy(self.path)
        with closing(sqlite3.connect(writer._journal(self.path))) as first:
            first.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                writer.append_batch(self.path, ROWS)
            self.assertEqual(self.path.read_bytes(),HISTORY)
            first.rollback()
        writer.append_batch(self.path, ROWS)
        with self.path.open(newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream))[1:],ROWS)

    def test_missing_and_replaced_ledger_are_not_recreated_or_adopted(self):
        writer.prepare_copy(self.path)
        saved = self.path.with_suffix(".original")
        self.path.rename(saved)
        with self.assertRaises(FileNotFoundError):
            writer.append_batch(self.path,ROWS)
        self.assertFalse(self.path.exists())
        self.path.write_bytes(HISTORY)
        with self.assertRaises(ValueError):
            writer.append_batch(self.path,ROWS)
        self.assertEqual(self.path.read_bytes(),HISTORY)
        self.assertEqual(saved.read_bytes(),HISTORY)

    def test_no_rewrite_on_growth_or_invalid_tail(self):
        for suffix in (b'a,b,c',b'a,b,"interrupted\r\n',b'a,b\r\n'):
            self.path.write_bytes(HISTORY+suffix)
            with self.assertRaises((ValueError,csv.Error)):
                writer.prepare_copy(self.path)
            self.assertEqual(self.path.read_bytes(),HISTORY+suffix)
        self.path.write_bytes(HISTORY)
        writer.prepare_copy(self.path)
        with self.assertRaises(ValueError):
            writer.append_batch(self.path, ROWS+[dict(new_column=1)])
        self.assertEqual(self.path.read_bytes(),HISTORY)
        writer.append_batch(self.path,ROWS)

    def test_interruption_after_prefix_or_full_write_blocks_retry(self):
        for length in (7,None):
            path = self.path.with_name(str(length)+".csv")
            path.write_bytes(HISTORY)
            writer.prepare_copy(path)
            def interrupted(file,payload):
                file.write(payload[:length])
                file.flush()
                raise OSError("injected interruption")
            with patch.object(writer,"_append",interrupted), self.assertRaises(OSError):
                writer.append_batch(path,ROWS)
            retained = path.read_bytes()
            self.assertTrue(retained.startswith(HISTORY))
            self.assertGreater(len(retained),len(HISTORY))
            with self.assertRaises(ValueError):
                writer.append_batch(path,ROWS)
            with self.assertRaises((FileExistsError,ValueError)):
                writer.prepare_copy(path)
            self.assertEqual(path.read_bytes(),retained)


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        print("Control, single, batch seconds excluding setup:",compare(Path(root),50000))
