"""Offline stable-schema CSV candidate. No installed caller or automatic repair.

A disposable copy must be validated once, before writers start. Like the
CRYP-3 snapshot consumer, use BEGIN IMMEDIATE and compare the last head
before advancing it. An interrupted CSV append leaves a size mismatch.
All cooperating writers must share the same sidecar. This does not protect
against an unrelated program writing the CSV directly.
"""
from contextlib import closing
import csv
import io
import os
import sqlite3
import stat


def _head(file):
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
        raise ValueError("Expected one regular ledger")
    return str(info.st_dev), str(info.st_ino), info.st_size, info.st_mtime_ns


def _journal(path):
    if path.is_symlink() or path.resolve(strict=True) != path.absolute():
        raise ValueError("Redirected ledger")
    return path.with_suffix(path.suffix + ".head.sqlite3")


def prepare_copy(path):
    """Explicit one-time setup for a quiescent test copy. Never replace a head."""
    journal = _journal(path)
    with path.open("rb") as file:
        initial = _head(file)
        if initial[2] < 2:
            raise ValueError("Empty ledger")
        file.seek(-1, os.SEEK_END)
        if file.read() != b"\n":
            raise ValueError("Incomplete tail")
        file.seek(0)
        with io.TextIOWrapper(file, encoding="utf-8", newline="") as text:
            reader = csv.reader(text, strict=True)
            fields = next(reader, [])
            if reader.line_num != 1 or not fields or not all(fields) or len(set(fields)) != len(fields):
                raise ValueError("Invalid header")
            for row in reader:
                if len(row) != len(fields):
                    raise ValueError("Invalid historical row")
            if _head(file) != initial:
                raise ValueError("Changed during validation")
    journal.touch(exist_ok=False)
    with closing(sqlite3.connect(journal)) as db, db:
        db.execute("CREATE TABLE head(device TEXT, inode TEXT, size INTEGER, modified INTEGER)")
        db.execute("INSERT INTO head VALUES (?,?,?,?)", initial)


def _append(file, payload):
    if file.write(payload) != len(payload):
        raise OSError("Incomplete append")
    file.flush()
    os.fsync(file.fileno())


def append_batch(path, rows):
    """Append under the existing schema only. A new column needs a separate migration."""
    journal = _journal(path)
    if journal.is_symlink() or journal.stat().st_nlink != 1:
        raise ValueError("Redirected head")
    uri = journal.resolve(strict=True).as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        expected = db.execute("SELECT * FROM head").fetchall()
        flags = os.O_RDWR | os.O_APPEND | getattr(os,"O_BINARY",0) | getattr(os,"O_NOFOLLOW",0)
        with os.fdopen(os.open(path, flags), "r+b") as file:
            before = _head(file)
            if expected != [before]:
                raise ValueError("Changed or interrupted ledger. Preserve for review.")
            header = file.readline().decode("utf-8")
            fields = next(csv.reader([header], strict=True))
            block = io.StringIO(newline="")
            writer = csv.DictWriter(block, fieldnames=fields, extrasaction="raise")
            writer.writerows(rows)
            payload = block.getvalue().encode("utf-8")
            if not payload or _head(file) != before:
                raise ValueError("Empty batch or changed file")
            file.seek(0, os.SEEK_END)
            _append(file, payload)
            if _head(file)[2] != before[2] + len(payload):
                raise ValueError("Unexpected ledger growth")
        # Windows updates the last-write timestamp when the write handle closes.
        with path.open("rb") as file:
            after = _head(file)
            if after[:2] != before[:2] or after[2] != before[2] + len(payload):
                raise ValueError("Ledger changed after append")
            file.seek(before[2])
            if file.read() != payload:
                raise ValueError("Appended bytes differ")
        changed = db.execute("UPDATE head SET size=?,modified=? WHERE device=? AND inode=? "
                             "AND size=? AND modified=?", (*after[2:], *before))
        if changed.rowcount != 1:
            raise ValueError("Unexpected head")
