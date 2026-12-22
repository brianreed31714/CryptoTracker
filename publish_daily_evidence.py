#!/usr/bin/env python3
"""Publish a sanitized CryptoTracker daily evidence bundle to the private repo.

Only allowlisted research/reporting files are copied. Secret/config files,
wallet credentials, local state, and arbitrary runtime files are never staged.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
PAPER_DIR = DATA_DIR / "paper_research"
PUBLISHED_ROOT = ROOT / "published" / "daily"

PAPER_CSV = (
    "candidate_observations.csv",
    "model_decisions.csv",
    "paper_trades.csv",
    "shadow_trades.csv",
    "model_equity.csv",
)

ROOT_DATA_CSV = (
    "surge_followup_log.csv",
    "surge_followup_audit.csv",
    "confirmation_feed_log.csv",
    "ai_confirmation_log.csv",
    "reacceleration_watch_log.csv",
    "discovery_source_log.csv",
    "x_api_usage_log.csv",
    "missed_opportunity_audit.csv",
)

DENIED_COLUMNS = {
    "api_key",
    "private_key",
    "secret",
    "seed_phrase",
    "mnemonic",
    "pushover_token",
    "wallet_private_key",
}


def _enabled():
    return str(
        os.getenv("EVIDENCE_PUBLISH_ENABLED", "1")
    ).strip().lower() not in {"0", "false", "no", "off"}


def _run(*args, check=True):
    return subprocess.run(
        list(args),
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=check,
    )


def _row_matches_date(row, report_date):
    for key in (
        "date",
        "report_date",
        "signal_time",
        "timestamp",
        "sample_time",
        "logged_at",
        "trade_time_utc",
        "created_at",
        "updated_at_utc",
    ):
        value = str(row.get(key) or "")
        if value.startswith(report_date):
            return True
    return False


def _safe_row(row):
    if None in row:
        raise ValueError("Unexpected extra CSV fields")
    clean = {
        key: value
        for key, value in row.items()
        if str(key).strip().lower() not in DENIED_COLUMNS
    }
    for key in clean:
        if key.strip().lower() == "exit_quote_status":
            from research.paper_stop_forensics import public_quote_status
            clean[key] = public_quote_status(clean[key])
    return clean


def _filter_csv(source, destination, report_date):
    if not source.exists() or source.stat().st_size == 0:
        return 0
    try:
        with source.open("r", newline="", encoding="utf-8") as handle:
            rows = [
                _safe_row(row)
                for row in csv.DictReader(handle)
                if _row_matches_date(row, report_date)
            ]
    except Exception:
        return 0

    if not rows:
        return 0

    fields = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def _extract_stop_input(source, destination, report_date):
    """Bind a stable source snapshot to the sanitized bytes before publication."""
    from research.paper_stop_forensics import STOP_PCT

    required = {"date", "model"}
    if source.name == "paper_trades.csv":
        required.update(("action", "reason"))
    else:
        required.update(("timestamp", "equity"))
    try:
        before = source.stat()
        snapshot = source.read_bytes()
        after = source.stat()
        observed = datetime.now(timezone.utc).isoformat()
        if (not snapshot or len(snapshot) != before.st_size or before.st_ino != after.st_ino
                or before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns):
            return None
        with io.TextIOWrapper(io.BytesIO(snapshot), newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream, strict=True)
            fields = reader.fieldnames or []
            if not required.issubset(fields) or len(fields) != len(set(fields)):
                return None
            rows = []
            for row in reader:
                if not row.get("date"):
                    return None
                if row["date"] == report_date:
                    if None in row or None in row.values():
                        return None
                    rows.append(_safe_row(row))
    except (OSError, ValueError, csv.Error):
        return None
    if not rows:
        return None
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    payload = output.getvalue().encode("utf-8")
    receipt = {
        "source": source.name,
        "report_date": report_date,
        "observed_at_utc": observed,
        "source_bytes": len(snapshot),
        "source_mtime_ns": before.st_mtime_ns,
        "source_sha256": hashlib.sha256(snapshot).hexdigest(),
        "sanitized_sha256": hashlib.sha256(payload).hexdigest(),
        "rows": len(rows),
        "focus_rows": {m: sum(r["model"] == m for r in rows) for m in STOP_PCT},
    }
    # Preserve the receipt bytes on both Git add and checkout. Scope these
    # rules to this day's raw directory, leaving older evidence untouched.
    attributes = destination.parent / ".gitattributes"
    rules = b"/model_equity.csv -text\n/paper_trades.csv -text\n"
    try:
        with attributes.open("xb") as stream:
            stream.write(rules)
    except FileExistsError:
        if attributes.read_bytes().replace(b"\r\n", b"\n") != rules:
            raise ValueError("Conflicting stop extract Git attributes")
    destination.write_bytes(payload)
    return receipt


def _copy_if_exists(source, destination):
    if not source.exists() or not source.is_file():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return True


def _repo_clean_before_publish():
    result = _run("git", "status", "--porcelain", check=False)
    return result.returncode == 0 and not result.stdout.strip()


def _publication_phase(report_date: str, *, observed_utc: datetime) -> str:
    """Calendar-day status only; never assert report integrity or host activation."""
    if observed_utc.tzinfo is None:
        raise ValueError("Publication timestamp must include a timezone")
    target = datetime.strptime(report_date, "%Y-%m-%d").date()
    today_pacific = observed_utc.astimezone(ZoneInfo("America/Los_Angeles")).date()
    if target > today_pacific:
        return "FUTURE_DATED"
    if target == today_pacific:
        return "INCOMPLETE_PACIFIC_DAY"
    return "ELAPSED_PACIFIC_DAY_UNVERIFIED"


def label_window_gaps(summary):
    """Expose both daily comparisons while preserving the existing geometric gap."""
    window = summary.get("trailing_seven_days")
    if window is None:
        return
    for row in [window["portfolio"], *window["books"].values()]:
        mean = row["mean_daily_pct"]
        row["arithmetic_mean_daily_target_gap_pp"] = None if mean is None else 1.0 - mean
        row["geometric_daily_target_gap_including_gaps_pp"] = row["target_gap_pp"]


def publish_daily_evidence(report_date=None):
    if not _enabled():
        return {"status": "DISABLED"}

    report_date = report_date or datetime.now().date().isoformat()

    # Never mix arbitrary local edits into an automated evidence commit.
    if not _repo_clean_before_publish():
        return {
            "status": "SKIPPED_DIRTY_REPO",
            "date": report_date,
        }

    destination = PUBLISHED_ROOT / report_date
    raw = destination / "raw"
    raw.mkdir(parents=True, exist_ok=True)

    counts = {}
    extracts = {}
    # Observe model activity before taking the trade ledger watermark.
    for name in ("model_equity.csv", "paper_trades.csv"):
        receipt = _extract_stop_input(PAPER_DIR / name, raw / name, report_date)
        if receipt:
            extracts[name] = receipt
            counts[name] = receipt["rows"]
    for name in PAPER_CSV:
        if name in {"model_equity.csv", "paper_trades.csv"}:
            continue
        count = _filter_csv(
            PAPER_DIR / name,
            raw / name,
            report_date,
        )
        if count:
            counts[name] = count

    for name in ROOT_DATA_CSV:
        count = _filter_csv(
            DATA_DIR / name,
            raw / name,
            report_date,
        )
        if count:
            counts[name] = count

    for dated_name in (
        f"trades_{report_date}.csv",
        f"missed_opportunities_{report_date}.csv",
        f"luna_outcomes_{report_date}.csv",
    ):
        if _copy_if_exists(
            DATA_DIR / dated_name,
            raw / dated_name,
        ):
            counts[dated_name] = "copied"

    paper_daily = PAPER_DIR / "daily"
    # Include only summaries copied during this run. A previously committed
    # summary with a missing input must remain intact and block publication.
    summaries = set()
    for suffix in ("json", "md"):
        name = f"paper_summary.{suffix}"
        if _copy_if_exists(paper_daily / f"{report_date}.{suffix}", destination / name):
            summaries.add(name)
    if _copy_if_exists(PAPER_DIR / "campaign_summary.json", destination / "campaign_summary.json"):
        summaries.add("campaign_summary.json")

    # Audits describe simulated execution and history reconciliation; they
    # never modify the trader, its positions, or its decision thresholds.
    from research.paper_quality_audit import csv_rows, audit_paper_day
    quality = audit_paper_day(csv_rows(raw / "paper_trades.csv"), report_date, PUBLISHED_ROOT)
    (destination / "quality_audit.json").write_text(
        json.dumps(quality, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    counts["quality_audit.json"] = "generated"

    # Automated research diagnostics are read-only and aggregate-only.
    # They publish with the ordinary EOD evidence; no manual reconciliation.
    from research.crypto_improvement_diagnostics import generate
    improvement = generate(
        PAPER_DIR / "paper_trades.csv",
        report_date,
        destination,
        float(os.getenv("PAPER_STARTING_EQUITY_USDC", "15")),
    )
    counts["improvement_diagnostics.json"] = "generated"
    counts["improvement_diagnostics.md"] = "generated"

    # Prospective shadow variants are marked explicitly as UNPRICED marks.
    # They never place orders or claim simulated returns are executable.
    from research.paper_shadow_experiments import generate as generate_shadow
    generate_shadow(PAPER_DIR / "shadow_trades.csv", report_date, destination)
    counts["shadow_experiments.json"] = "generated"
    counts["shadow_experiments.md"] = "generated"

    # Read-only paper liquidation readiness. The private state and any raw
    # Jupiter quote snapshot stay local; only sanitized per-sleeve aggregates
    # are committed. Missing or stale quotes are explicitly UNAVAILABLE.
    from research.paper_liquidation_mtm import generate as generate_mtm
    generate_mtm(
        PAPER_DIR / "state.json",
        PAPER_DIR / "liquidation_quotes.json",
        report_date,
        destination,
    )
    counts["liquidation_mtm_readiness.json"] = "generated"
    counts["liquidation_mtm_readiness.md"] = "generated"

    # Distinguish price-gap loss from estimated quote costs at STOP.
    # Holding duration is never mislabeled as quote age.
    from research.paper_stop_forensics import generate as generate_stop_audit
    # A prior publication may have left a dated CSV even if extraction failed.
    generate_stop_audit(raw / "paper_trades.csv", report_date, destination,
                        extracts=extracts)
    counts["stop_forensics.json"] = "generated"
    counts["stop_forensics.md"] = "generated"

    commit = _run(
        "git",
        "rev-parse",
        "HEAD",
        check=False,
    ).stdout.strip()

    observed_utc = datetime.now(timezone.utc)
    from research.paper_main_books import publication_summary
    main_books = publication_summary(
        PAPER_DIR, datetime.strptime(report_date, "%Y-%m-%d").date(), observed_utc,
    )
    label_window_gaps(main_books)
    (destination / "main_book_equity.json").write_text(
        json.dumps(main_books, indent=2, sort_keys=True, allow_nan=False), encoding="utf-8",
    )
    counts["main_book_equity.json"] = "generated"
    from evidence_integrity import local_names, check, verify_tree, tree_bytes, validate
    local_counts = {}
    for name in list(counts):
        if counts[name] == "copied":
            with (raw / name).open(encoding="utf-8-sig", newline="") as stream:
                counts[name] = sum(1 for _ in csv.DictReader(stream, strict=True))
        if name in local_names(report_date):
            local_counts[name] = counts.pop(name)
    manifest = {
        "local_only_counts": local_counts,
        "report_date": report_date,
        "published_at": datetime.now().isoformat(),  # legacy, timezone-naive
        "published_at_utc": observed_utc.isoformat(),
        "report_day_status": _publication_phase(report_date, observed_utc=observed_utc),
        "full_portfolio_equity_verified": False,
        "main_book_equity_status": main_books["status"],
        "source_commit": commit,
        "files": counts,
        "stop_extracts": extracts,
        "paper_only": str(
            os.getenv("LIVE_TRADING", "false")
        ).strip().lower() in {"0", "false", "no", "off"},
        "sanitized": True,
    }
    rel = destination.relative_to(ROOT).as_posix()
    paths = {("raw/" if n.endswith(".csv") else "") + n for n in counts}
    paths.add("raw/.gitattributes")
    paths.update(summaries)
    # Never stage a whole directory. Refuse stale or unexpected files before Git add.
    allowed = paths | {"manifest.json"} | {"raw/" + n for n in local_counts}
    for path in destination.rglob("*"):
        check(not path.is_symlink() and (path.is_dir() or
              path.relative_to(destination).as_posix() in allowed))
    original = {n: (destination / n).read_bytes() for n in paths}
    manifest["published_sha256"] = {n: hashlib.sha256(b).hexdigest() for n,b in original.items()}
    validate(report_date, manifest, original)
    _run("git", "add", "--", *(rel + "/" + n for n in sorted(paths)))
    staged = tree_bytes(ROOT, _run("git", "write-tree").stdout.strip(), report_date)
    staged.pop("manifest.json", None)
    check(set(staged) == paths)
    for name, data in staged.items():
        check(data == original[name] or data == original[name].replace(b"\r\n", b"\n"))
    manifest["published_sha256"] = {n: hashlib.sha256(b).hexdigest() for n,b in staged.items()}
    validate(report_date, manifest, staged)
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    _run("git", "add", "--", rel + "/manifest.json")
    snapshot = _run("git", "write-tree").stdout.strip()
    verify_tree(ROOT, snapshot, report_date, manifest)

    changed = _run(
        "git",
        "diff",
        "--cached",
        "--quiet",
        "--",
        rel,
        check=False,
    )
    check(changed.returncode in (0,1))
    if changed.returncode == 0:
        check(_run("git", "branch", "--show-current").stdout.strip() == "main")
        check(_run("git", "rev-parse", "HEAD").stdout.strip() == commit)
        check(_run("git", "rev-parse", commit + "^{tree}").stdout.strip() == snapshot)
        remote = _run("git", "ls-remote", "--exit-code", "origin", "refs/heads/main")
        check(remote.stdout.split() == [commit, "refs/heads/main"])
        verify_tree(ROOT, commit, report_date, manifest)
        return {
            "status": "NO_CHANGES",
            "date": report_date,
            "files": counts,
        }

    commit_result = _run(
        "git",
        "commit",
        "-m",
        f"Publish CryptoTracker evidence {report_date}",
        "--",
        rel,
        check=False,
    )
    if commit_result.returncode != 0:
        # Preserve the index for inspection, including concurrent staged edits.
        return {
            "status": "GIT_COMMIT_FAILED",
            "error": commit_result.stderr[-500:],
        }

    published = _run("git", "rev-parse", "HEAD").stdout.strip()
    check(_run("git", "show", "-s", "--format=%P", published).stdout.strip() == commit)
    check(_run("git", "rev-parse", published + "^{tree}").stdout.strip() == snapshot)
    verify_tree(ROOT, published, report_date, manifest)
    check(_run("git", "branch", "--show-current").stdout.strip() == "main")
    push = _run("git", "push", "origin", published + ":refs/heads/main", check=False)
    if push.returncode != 0:
        return {
            "status": "GIT_PUSH_FAILED",
            "error": push.stderr[-500:],
            "date": report_date,
        }

    remote = _run("git", "ls-remote", "--exit-code", "origin", "refs/heads/main")
    check(remote.stdout.split() == [published, "refs/heads/main"])
    verify_tree(ROOT, published, report_date, manifest)
    return {
        "status": "PUBLISHED",
        "date": report_date,
        "files": counts,
    }


def main(argv=None):
    """CLI for scheduled, completed-day publication without changing trader calls.

    The normal no-argument invocation retains its historical behavior. The
    opt-in completed-only mode fails closed before any Git or file writes.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Publish sanitized paper evidence")
    parser.add_argument("--date", help="Pacific report date (YYYY-MM-DD)")
    parser.add_argument("--completed-only", action="store_true",
                        help="Require an elapsed Pacific day and successful publication")
    args = parser.parse_args(argv)
    if args.completed_only:
        if not args.date:
            parser.error("--completed-only requires --date")
        try:
            phase = _publication_phase(args.date, observed_utc=datetime.now(timezone.utc))
        except (TypeError, ValueError):
            print(json.dumps({"status": "INVALID_REPORT_DATE"}))
            return 2
        if phase != "ELAPSED_PACIFIC_DAY_UNVERIFIED":
            print(json.dumps({"status": "NOT_A_COMPLETED_PACIFIC_DAY",
                              "date": args.date, "phase": phase}))
            return 2

    result = publish_daily_evidence(args.date)
    print(json.dumps(result, indent=2))
    if args.completed_only and result.get("status") not in {"PUBLISHED", "NO_CHANGES"}:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
