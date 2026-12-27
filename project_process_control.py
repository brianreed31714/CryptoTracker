"""Project-scoped Windows process discovery and guarded service cleanup."""
from __future__ import annotations
import hashlib
import json
import ntpath
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _processes():
    if os.name != "nt":
        raise RuntimeError("Controlled restart requires Windows process inspection")
    ps = r"""Get-CimInstance Win32_Process |
Where-Object { $_.Name -match '^(python|pythonw)(\.exe)?$' } |
ForEach-Object { [pscustomobject]@{
ProcessId=[int]$_.ProcessId; ParentProcessId=[int]$_.ParentProcessId;
CommandLine=[string]$_.CommandLine;
StartedUtc=if($_.CreationDate){$_.CreationDate.ToUniversalTime().ToString('o')}else{''}
}} | ConvertTo-Json -Compress"""
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        capture_output=True, text=True, timeout=25,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise RuntimeError("Process inspection failed")
    value = json.loads(r.stdout or "null")
    return value if isinstance(value, list) else ([value] if value else [])


def _normal(path):
    value = os.path.realpath(path) if os.name == "nt" else str(path)
    return ntpath.normcase(ntpath.normpath(value))


def script_argument(command):
    """Only the actual Python/Streamlit entrypoint counts; -c bodies/arguments never do."""
    try:
        words = shlex.split(command or "", posix=False)
    except ValueError:
        return None
    words = [w[1:-1] if len(w) >= 2 and w[0] == w[-1] == '"' else w for w in words]
    if not words or ntpath.basename(words[0]).lower() not in ("python", "python.exe", "pythonw", "pythonw.exe"):
        return None
    i = 1
    while i < len(words):
        token = words[i]
        if token in ("-c", "-", "--help", "--version", "-h", "-V"):
            return None
        if token == "-m":
            if words[i+1:i+3] != ["streamlit", "run"] or i+3 >= len(words):
                return None
            target = words[i+3]
            return target if target.lower().endswith(".py") and not target.startswith("-") else None
        if token == "--":
            i += 1
            break
        if token in ("-W", "-X"):
            i += 2
            continue
        if token.startswith("-"):
            if token not in ("-B", "-u", "-E", "-I", "-s", "-S", "-O", "-OO", "-q", "-b", "-bb"):
                return None
            i += 1
            continue
        break
    if i >= len(words) or not words[i].lower().endswith(".py"):
        return None
    return words[i]


def exact_script_running(command_lines, basename, *, root=None):
    directory = _normal(root or ROOT)
    expected = _normal(ntpath.join(directory, str(basename)))
    if not str(basename).lower().endswith(".py") or not expected.startswith(directory + "\\"):
        raise ValueError("Expected a script inside the canonical checkout")
    return any(script is not None and ntpath.isabs(script) and _normal(script) == expected
               for script in (script_argument(command) for command in command_lines))


def _selected(project, rows, root=None):
    directory = _normal(root or (ROOT if project == "crypto" else ROOT.parent / "StockTracker"))
    patterns = {
        "stock": (r"momentum_trader_v[\w.\-]*\.py", r"xom_geo_feed_v[\w.\-]*\.py", r"momentum_dashboard_v[\w.\-]*\.py"),
        "crypto": (r"auto_trader_with_alerts_v[\w.\-]*\.py", r"cryptotracker_dashboard_v[\w.\-]*\.py",
                   r"smart_money_monitor_v[\w.\-]*\.py"),
    }[project]
    for row in rows:
        command = row.get("CommandLine") or ""
        script = script_argument(command)
        if script is None or not ntpath.isabs(script):
            continue
        actual = _normal(script)
        name = ntpath.basename(actual)
        parent = ntpath.dirname(actual)
        expected_parent = directory + "\\smartmoneymonitor" if name.startswith("smart_money_monitor_v") else directory
        if parent == expected_parent and any(re.fullmatch(pattern, name, re.I) for pattern in patterns):
            yield row, actual


def project_services(project, *, root=None):
    return [(int(row["ProcessId"]), row["CommandLine"]) for row, _ in _selected(project, _processes(), root)]


def service_snapshot(project, *, root=None):
    processes = []
    for row, script in _selected(project, _processes(), root):
        processes.append(dict(pid=int(row["ProcessId"]), script=script,
            started_utc=str(row.get("StartedUtc") or ""), parent_pid=int(row.get("ParentProcessId") or 0),
            command_sha256=hashlib.sha256(row["CommandLine"].encode("utf-8")).hexdigest()))
    return sorted(processes, key=lambda p:p["pid"])


def stop_project_services(project, exclude=(), *, expected=None):
    exclude = {int(x) for x in exclude} | {os.getpid()}
    targets = [r for r in service_snapshot(project) if r["pid"] not in exclude]
    if expected is not None:
        if (not expected or any(not r.get("started_utc") for r in expected)
                or targets != sorted(expected, key=lambda p:p["pid"])):
            raise RuntimeError("Pre-stop process identity changed; no process stopped")
    for row in targets:
        # Protect against PID reuse and command/checkout drift immediately before each stop.
        current = {r["pid"]:r for r in service_snapshot(project)}.get(row["pid"])
        if current is None:
            continue
        if current != row:
            raise RuntimeError("Process identity changed before stop")
        result = subprocess.run(["taskkill", "/PID", str(row["pid"]), "/T", "/F"],
            capture_output=True, text=True, timeout=20)
        if result.returncode and row["pid"] in {p for p,_ in project_services(project)}:
            raise RuntimeError(f"Could not stop {project} service PID {row['pid']}")
    deadline = time.monotonic()+20
    while time.monotonic()<deadline:
        remaining = [(p,c) for p,c in project_services(project) if p not in exclude]
        if not remaining:
            return [row["pid"] for row in targets]
        time.sleep(.5)
    raise RuntimeError("Project processes remain after cleanup")
