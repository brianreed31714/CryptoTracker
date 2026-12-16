#!/usr/bin/env python3
"""
Push sanitized proposal artifacts to the private GitHub repo.

This intentionally stages only allowlisted analysis paths, never .env,
traders.json, raw runtime data, or secrets.
"""

from __future__ import annotations

import argparse
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent

ALLOWLIST = [
    "analysis/proposals",
]


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(args),
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=check,
    )


def publish_commit(parent, allowed):
    """Retry this exact allowlisted child only while the remote remains at parent."""
    import time

    import json
    import os
    from datetime import timezone

    def record(operation, category, code=None):
        # Private numeric and enum diagnostics only. Never persist Git output.
        directory = ROOT / "deploy" / "state"
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "proposal_git.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(),
                                      operation=operation, category=category, code=code)) + "\n")

    def command(*args):
        try:
            result = subprocess.run(["git", *args], cwd=ROOT, text=True,
                                    capture_output=True, timeout=25, errors="replace",
                                    env={**os.environ, "GIT_TERMINAL_PROMPT": "0",
                                         "GCM_INTERACTIVE": "Never"})
        except subprocess.TimeoutExpired:
            record(args[0], "timeout")
            return None
        except OSError as exc:
            record(args[0], "launch_failed", exc.errno)
            return None
        if result.returncode:
            error = (result.stderr or "").lower()
            kinds = {"authentication": ("authentication", "username", "credential", "403"),
                     "rejected": ("rejected", "non-fast-forward", "protected branch"),
                     "network": ("resolve host", "connection", "timed out", "ssl", "tls")}
            category = next((kind for kind, words in kinds.items()
                             if any(word in error for word in words)), "git_error")
            record(args[0], category, result.returncode)
            return None
        record(args[0], "ok", 0)
        return result.stdout.strip()

    head = command("rev-parse", "HEAD")
    if not head or command("rev-parse", "HEAD^") != parent:
        raise RuntimeError("Publication parent changed")
    paths = command("diff", "--no-renames", "--name-only", parent, head)
    if not paths or not set(paths.splitlines()).issubset(allowed):
        raise RuntimeError("Publication commit outside allowlist")
    for delay in (0, 2, 5, 10):
        if delay:
            time.sleep(delay)
        remote = command("ls-remote", "--exit-code", "origin", "refs/heads/main")
        if remote is None:
            continue
        if remote.split() == [head, "refs/heads/main"]:
            record("readback", "confirmed")
            return
        if remote.split() != [parent, "refs/heads/main"]:
            record("readback", "diverged")
            raise RuntimeError("Remote main changed. Reconcile via PR")
        if delay != 10:
            command("push", "origin", head + ":refs/heads/main")
    raise RuntimeError("Remote publication unconfirmed. Retain local commit for reconciliation")


def ensure_repo():
    r = run("git", "rev-parse", "--show-toplevel", check=False)
    if r.returncode != 0:
        raise RuntimeError("CryptoTracker folder is not a Git repository.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--message", default="")
    args = ap.parse_args()

    ensure_repo()

    for path in ALLOWLIST:
        run("git", "add", "--", path)

    status = run("git", "diff", "--cached", "--name-only").stdout.strip()
    if not status:
        # The following evidence step could otherwise push an unreviewed ancestor.
        import os
        if run("git", "branch", "--show-current").stdout.strip() != "main":
            raise RuntimeError("Proposal publication requires main")
        head = run("git", "rev-parse", "HEAD").stdout.strip()
        try:
            remote = subprocess.run(
                ["git", "ls-remote", "--exit-code", "origin", "refs/heads/main"],
                cwd=ROOT, text=True, capture_output=True, timeout=25,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("Cannot verify remote main before evidence publication") from None
        if remote.returncode or not head or remote.stdout.split() != [head, "refs/heads/main"]:
            raise RuntimeError("Unconfirmed main alignment. Stop before evidence publication")
        print("No proposal changes to push.")
        return

    # Refuse the push if anything outside the allowlist somehow became staged.
    staged = [x.strip() for x in status.splitlines() if x.strip()]
    bad = [x for x in staged if not any(x == a or x.startswith(a + "/") for a in ALLOWLIST)]
    if bad:
        raise RuntimeError(f"Refusing push: non-allowlisted staged files: {bad}")

    msg = args.message or f"Publish CryptoTracker proposals {datetime.now():%Y-%m-%d %H:%M}"
    parent = run("git", "rev-parse", "HEAD").stdout.strip()
    if run("git", "branch", "--show-current").stdout.strip() != "main":
        raise RuntimeError("Proposal publication requires main")
    run("git", "commit", "-m", msg)
    publish_commit(parent, set(staged))
    print("Proposal registry committed and pushed.")
    for x in staged:
        print(f"  {x}")


if __name__ == "__main__":
    main()
