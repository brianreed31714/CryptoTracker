"""Observed paper events between consecutive report samples, never fill estimates."""
from collections import Counter
import csv
import hashlib
from datetime import datetime, timedelta
from crypto_report_scope import check_crypto_row


def decision_snapshot(path, prior, day):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        def lines():
            remaining = stream.seek(0, 2)
            stream.seek(0)
            first = True
            while remaining:
                line = stream.readline(remaining)
                if not line.endswith(b"\n"):
                    break
                remaining -= len(line)
                digest.update(line)
                yield line.decode("utf-8-sig" if first else "utf-8")
                first = False
        reader = csv.DictReader(lines(), strict=True)
        required = {"model", "timestamp", "date", "action", "reason", "token_address"}
        fields = reader.fieldnames or []
        if not required.issubset(fields) or len(set(fields)) != len(fields):
            raise csv.Error("Invalid decision ledger header")
        rows = []
        for row in reader:
            if row.get("date") not in (prior, day):
                continue
            if None in row or None in row.values() or row["timestamp"][:10] != row["date"]:
                raise csv.Error("Invalid decision ledger row")
            rows.append(row)
    return rows, digest.hexdigest()


def interval_decisions(model, equity, decisions, trades):
    if model["paper_volume"][0]["observed"] is None or not model["reconciled"]:
        return decision_counts([], [], [])
    def within(rows):
        return (r for r in rows if r.get("model") == model["model"] and
                model["beginning_timestamp"] < r.get("timestamp", "") <= model["ending_timestamp"])
    return decision_counts(within(decisions),
                           ((r["model"], r["timestamp"]) for r in within(equity)),
                           ((r["model"], r["timestamp"], r["token_address"]) for r in within(trades)
                            if r["action"] == "BUY"))


def decision_summary(report):
    row = (report or {}).get("cycles")
    note = " Candidate counts and rejection rate N/A because individual evaluations are unverified."
    if not row:
        return "Decision cycles N/A." + note
    rate = "N/A" if row["rejected_pct"] is None else f'{row["rejected_pct"]:.2f}%'
    return ("{total} cycles including {holds} holds. Of {entry_decisions} entry decisions, "
            "{entries} entered, {no_nomination} had no nomination and {other_rejections} were otherwise "
            "rejected. Cycle rejection rate " + rate + ".").format(**row) + note


def decision_counts(decisions, cycles, buys):
    """One decision per model cycle. Candidate evaluations are not logged here."""
    result = dict(candidate_evaluated=None, candidate_accepted=None, candidate_rejected=None,
                  candidate_rejection_pct=None, cycles=None)
    expected = Counter(cycles)
    if not expected or any(n != 1 for n in expected.values()):
        return result
    observed, entries, counts = Counter(), Counter(), Counter()
    for row in decisions:
        check_crypto_row(row)
        key = (row["model"], row["timestamp"])
        observed[key] += 1
        action = row["action"]
        if action == "ENTER" and row.get("token_address"):
            entries[key + (row["token_address"],)] += 1
            counts["enter"] += 1
        elif action == "REJECT" and row.get("reason"):
            counts["no_nomination" if row["reason"] == "no_eligible_candidate" else "other_reject"] += 1
        elif action == "HOLD":
            counts["hold"] += 1
        else:
            return result
    if observed != expected or entries != Counter(buys):
        return result
    denominator = len(expected) - counts["hold"]
    result["cycles"] = dict(total=len(expected), holds=counts["hold"], entries=counts["enter"],
                            no_nomination=counts["no_nomination"], other_rejections=counts["other_reject"],
                            entry_decisions=denominator,
                            rejected_pct=100*(denominator-counts["enter"])/denominator if denominator else None)
    return result


def observed_events(opening, ending, events, *, combined=None):
    if not opening or not ending:
        return None
    try:
        check_crypto_row(opening)
        check_crypto_row(ending)
        start, stop = (datetime.fromisoformat(row["timestamp"]) for row in (opening, ending))
        if start >= stop or opening["model"] != ending["model"]:
            return None
        counts = Counter()
        groups, seen = set(), set()
        for event in events:
            if event["model"] != opening["model"]:
                continue
            stamp = datetime.fromisoformat(event["timestamp"])
            if not start < stamp <= stop:
                continue
            check_crypto_row(event, trade=True)
            action = event["action"]
            mint = event["token_address"].strip()
            entry = datetime.fromisoformat(event["entry_time"])
            key = (action, mint, entry, stamp)
            if not mint or entry > stamp or key in seen or action not in ("BUY", "SELL", "PARTIAL_SELL"):
                return None
            counts[action] += 1
            seen.add(key)
            groups.add((mint, entry))
        if counts["SELL"] != int(ending["completed"]) - int(opening["completed"]):
            return None
        if combined is not None:
            combined.update(groups)
        return dict(buys=counts["BUY"], final_sells=counts["SELL"],
                    partial_sells=counts["PARTIAL_SELL"], mints=len({m for m, _ in groups}),
                    entry_groups=len(groups))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def daily_history(day, model, records, events, length=30, *, combined=None):
    """Keep missing dates explicit in both 7- and 30-observation comparisons."""
    rows = [e for e in events if e.get("model") == model]
    result = []
    for offset in range(length):
        date = day - timedelta(days=offset)
        start = records.get((str(date - timedelta(days=1)), model))
        end = records.get((str(date), model))
        cutoff = datetime.combine(date, datetime.min.time()).replace(hour=16)
        def usable(row, limit):
            if not row or row.get("active") is False:
                return False
            try:
                return timedelta(0) <= limit - datetime.fromisoformat(row["timestamp"]) <= timedelta(minutes=10)
            except (TypeError, ValueError, KeyError):
                return False
        valid = usable(start, cutoff - timedelta(days=1)) and usable(end, cutoff)
        result.append(dict(date=str(date), coverage="OBSERVED_ONLY", observed=observed_events(
            start, end, rows, combined=combined if offset == 0 else None) if valid else None))
    return result


def book_volume(models, roster, combined):
    if len(models) != len(roster) or {m["model"] for m in models} != set(roster):
        return None
    rows = [m["paper_volume"][0]["observed"] for m in models]
    if not all(rows) or not all(m.get("reconciled") for m in models):
        return None
    counts = {k: sum(row[k] for row in rows) for k in ("buys", "final_sells", "partial_sells")}
    return dict(counts, coverage="OBSERVED_ONLY", mints=len({mint for mint, _ in combined}), entry_groups=len(combined))


def book_summary(row):
    prefix = "Main 15 observed paper events. Missing buys or partial sales may go undetected. "
    if row is None:
        return prefix + "N/A due to incomplete or unreconciled observations."
    return prefix + ("{buys} buys, {final_sells} final sells, {partial_sells} partial sells across "
                     "{mints} distinct mints and {entry_groups} mint/entry-time groups.").format(**row)


def volume_summary(history):
    if not history:
        return "Paper event counts unavailable."
    parts = ["Recorded paper events between 16:00 samples (source timezone unverified, no real fills)."]
    parts.append("Observed counts only. Final sale reconciliation cannot establish buy or partial sale completeness.")
    today = history[0]["observed"]
    parts.append(("Buys {buys}, final sells {final_sells}, partial sells {partial_sells}, "
                  "distinct mints {mints}, mint/entry-time groups {entry_groups}.").format(**today)
                 if today else "Current interval N/A.")
    for days in (7, 30):
        rows = [r["observed"] for r in history[:days] if r["observed"] is not None]
        totals = "/".join(str(sum(r[k] for r in rows)) for k in ("buys", "final_sells", "partial_sells"))
        parts.append(f"{days}-day buys/final/partial {totals if len(rows)==days else 'N/A'} "
                     f"({len(rows)}/{days} intervals available).")
    return " ".join(parts)
