#!/usr/bin/env python3
"""Read-only toolchain ledger checker (Python 3 stdlib only).

Compares plain-command resolution on the invoking shell's PATH against a
machine-readable JSON ledger so toolchain drift is measured, not remembered.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

EOL_WARNING_DAYS = 180
CMD_TIMEOUT_SEC = 15
GO_ENV_TIMEOUT_SEC = 10

SERIES_RE = re.compile(r"^\d+(?:\.\d+)*$")
MINIMUM_RE = re.compile(r"^\d+(?:\.\d+){0,3}(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MD_BREAK_RE = re.compile(r"[\r\n\u2028\u2029]+")

VERSION_RE = re.compile(
    r"""
    (?<![.\d])
    (?:(?<=\s)|(?<=^)|(?<=["'(\[:])|(?<=[gG][oO])|(?<=[vV])|(?<=[-/_]))
    (?P<core>\d+\.\d+(?:\.\d+){0,2})
    (?:-(?P<pre>[0-9A-Za-z][0-9A-Za-z.-]*))?
    (?:\+(?P<build>[0-9A-Za-z.-]+))?
    (?!\.\d|\d)
    """,
    re.VERBOSE,
)
IPV4_CTX_RE = re.compile(r"(?i)\b(?:ip(?:v4)?|addr(?:ess)?|host|listening|bind|server)\s*[:=]\s*$")
DATE_CTX_RE = re.compile(r"(?i)\b(?:built|date|released?|updated?)\s*[:=]\s*$")
BARE_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
ISO_DOT_DATE_RE = re.compile(r"^(?:19|20)\d{2}\.(?:0[1-9]|1[0-2])\.(?:0[1-9]|[12]\d|3[01])$")
VERSION_CUE_RE = re.compile(r"(?i)(?:version|ver|release|v|go)\s*[\"']?$")


class LedgerError(ValueError):
    """Raised when the ledger cannot be read or fails schema validation."""


def parse_version(output: str) -> Optional[str]:
    """Extract the first X.Y[.Z[.W]][-pre] version string from command output."""
    for line in output.splitlines():
        for match in VERSION_RE.finditer(line):
            core = match.group("core")
            pre = match.group("pre")
            prefix_ctx = line[: match.start()]
            if IPV4_CTX_RE.search(prefix_ctx) or DATE_CTX_RE.search(prefix_ctx):
                continue
            if ISO_DOT_DATE_RE.match(core) and not VERSION_CUE_RE.search(prefix_ctx):
                continue
            if BARE_IPV4_RE.match(core) and not VERSION_CUE_RE.search(prefix_ctx):
                continue
            return f"{core}-{pre}" if pre else core
    return None


def parse_version_tuple(ver_str: str) -> Tuple[Tuple[int, ...], Optional[str]]:
    """Split a version string into numeric core tuple and optional pre-release."""
    no_build = ver_str.partition("+")[0]
    core, _, pre = no_build.partition("-")
    parts = tuple(int(p) for p in core.split("."))
    return parts, (pre if pre else None)


def series_matches(version: str, series: str) -> bool:
    """Segment-wise prefix comparison (avoids '2' matching '24.0.0')."""
    v_parts, _ = parse_version_tuple(version)
    s_parts, _ = parse_version_tuple(series)
    if not s_parts or len(v_parts) < len(s_parts):
        return False
    return v_parts[: len(s_parts)] == s_parts


def compare_versions(left: str, right: str) -> int:
    """SemVer-aware numeric comparison returning -1, 0, or 1."""
    l_core, l_pre = parse_version_tuple(left)
    r_core, r_pre = parse_version_tuple(right)
    width = max(len(l_core), len(r_core))
    l_pad = l_core + (0,) * (width - len(l_core))
    r_pad = r_core + (0,) * (width - len(r_core))
    if l_pad != r_pad:
        return -1 if l_pad < r_pad else 1
    if l_pre is None and r_pre is None:
        return 0
    if l_pre is None:
        return 1
    if r_pre is None:
        return -1
    l_ids = l_pre.split(".")
    r_ids = r_pre.split(".")
    for x, y in zip(l_ids, r_ids):
        xn, yn = x.isdigit(), y.isdigit()
        if xn and yn and int(x) != int(y):
            return -1 if int(x) < int(y) else 1
        if xn != yn:
            return -1 if xn else 1
        if x != y:
            return -1 if x < y else 1
    if len(l_ids) == len(r_ids):
        return 0
    return -1 if len(l_ids) < len(r_ids) else 1


def default_version_args(command: str) -> List[str]:
    """Sensible default version flags when version_args is omitted."""
    if command == "go":
        return ["version"]
    if command in ("java", "javac"):
        return ["-version"]
    return ["--version"]


def load_ledger(path: str) -> Dict[str, Any]:
    """Read and strictly validate the JSON ledger. Raises LedgerError on failure."""
    try:
        with open(path, "r", encoding="utf-8", errors="strict") as fh:
            data = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LedgerError(f"failed to read ledger '{path}': {exc}") from exc

    if not isinstance(data, dict):
        raise LedgerError("ledger root must be a JSON object")

    tools = data.get("tools")
    if not isinstance(tools, list):
        raise LedgerError("ledger must contain a 'tools' list")

    for idx, entry in enumerate(tools):
        if not isinstance(entry, dict):
            raise LedgerError(f"tools[{idx}] must be an object")

        cmd = entry.get("command")
        if (
            not isinstance(cmd, str)
            or not cmd
            or cmd != cmd.strip()
            or "\x00" in cmd
            or os.sep in cmd
            or (os.altsep and os.altsep in cmd)
        ):
            raise LedgerError(
                f"tools[{idx}].command must be a non-empty plain command name"
            )

        if "name" in entry and (not isinstance(entry["name"], str) or not entry["name"].strip()):
            raise LedgerError(f"tools[{idx}].name must be a non-empty string")

        if "absent" in entry and not isinstance(entry["absent"], bool):
            raise LedgerError(f"tools[{idx}].absent must be a boolean")

        if "version_args" in entry:
            vargs = entry["version_args"]
            if not isinstance(vargs, list) or not all(
                isinstance(a, str) and "\x00" not in a for a in vargs
            ):
                raise LedgerError(f"tools[{idx}].version_args must be a list of strings")

        if "series" in entry:
            series = entry["series"]
            if not isinstance(series, str) or not SERIES_RE.match(series):
                raise LedgerError(f"tools[{idx}].series must be a dotted numeric string")

        if "minimum" in entry:
            minimum = entry["minimum"]
            if not isinstance(minimum, str) or not MINIMUM_RE.match(minimum):
                raise LedgerError(f"tools[{idx}].minimum must be a valid version string")

        if "eol" in entry:
            eol = entry["eol"]
            if not isinstance(eol, str) or not ISO_DATE_RE.match(eol):
                raise LedgerError(f"tools[{idx}].eol must be a YYYY-MM-DD string")
            try:
                datetime.date.fromisoformat(eol)
            except ValueError as exc:
                raise LedgerError(f"tools[{idx}].eol invalid calendar date '{eol}': {exc}") from exc

        if "path_contains" in entry and (
            not isinstance(entry["path_contains"], str) or not entry["path_contains"]
        ):
            raise LedgerError(f"tools[{idx}].path_contains must be a non-empty string")

    return data


def _run_readonly(cmd: List[str], timeout: int) -> Tuple[Optional[int], str, Optional[str]]:
    """Run a command read-only without shell or PATH/env mutation."""
    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, "", f"command timed out after {timeout}s"
    except OSError as exc:
        return None, "", f"failed to execute command: {exc}"

    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    return proc.returncode, combined, None


def _collect_extras(command: str, resolved_path: Optional[str]) -> Dict[str, Optional[str]]:
    """Collect go/java read-only diagnostics with stable JSON keys."""
    extra: Dict[str, Optional[str]] = {
        "go_env_gotoolchain": None,
        "goroot_env": None,
        "java_home_env": None,
    }
    if resolved_path is None:
        return extra

    if command == "go":
        rc, out, err = _run_readonly([resolved_path, "env", "GOTOOLCHAIN"], GO_ENV_TIMEOUT_SEC)
        if err is None and rc == 0:
            extra["go_env_gotoolchain"] = out.strip()
        goroot = os.environ.get("GOROOT")
        if goroot:
            extra["goroot_env"] = goroot
    elif command == "java":
        java_home = os.environ.get("JAVA_HOME")
        if java_home:
            extra["java_home_env"] = java_home

    return extra


def check_tool(entry: Dict[str, Any], today: datetime.date) -> Dict[str, Any]:
    """Evaluate one ledger entry against the invoking shell's default PATH."""
    command = entry["command"]
    name = entry.get("name") or command
    expect_absent = bool(entry.get("absent", False))

    drifts: List[str] = []
    warnings: List[str] = []

    raw_which = shutil.which(command)
    resolved_path = os.path.abspath(raw_which) if raw_which else None
    realpath = os.path.realpath(resolved_path) if resolved_path else None
    extra = _collect_extras(command, None if expect_absent else resolved_path)

    result: Dict[str, Any] = {
        "name": name,
        "command": command,
        "absent": expect_absent,
        "status": "ok",
        "resolved_path": resolved_path,
        "realpath": realpath,
        "version": None,
        "expected": {
            "series": entry.get("series"),
            "minimum": entry.get("minimum"),
            "eol": entry.get("eol"),
            "path_contains": entry.get("path_contains"),
        },
        "extra": extra,
        "eol_status": "none",
        "eol_days_remaining": None,
        "drifts": drifts,
        "warnings": warnings,
    }

    if expect_absent:
        if resolved_path is not None:
            drifts.append(f"expected absent, but resolved to {resolved_path}")
        result["status"] = "drift" if drifts else "ok"
        return result

    if resolved_path is None:
        drifts.append(f"command '{command}' not found on PATH")
        result["status"] = "drift"
        return result

    path_contains = entry.get("path_contains")
    if path_contains:
        in_resolved = path_contains in resolved_path
        in_real = realpath is not None and path_contains in realpath
        if not (in_resolved or in_real):
            drifts.append(
                f"resolved path does not contain '{path_contains}' "
                f"(resolved={resolved_path}, realpath={realpath})"
            )

    version_args = entry.get("version_args")
    if version_args is None:
        version_args = default_version_args(command)

    rc, combined_out, run_err = _run_readonly([resolved_path, *version_args], CMD_TIMEOUT_SEC)
    if run_err is not None:
        drifts.append(run_err)
    else:
        parsed_ver = parse_version(combined_out)
        if parsed_ver is None:
            drifts.append(
                f"could not parse X.Y[.Z] version from '{command} {' '.join(version_args)}' (exit={rc})"
            )
        else:
            result["version"] = parsed_ver
            series = entry.get("series")
            if series is not None and not series_matches(parsed_ver, series):
                drifts.append(f"series mismatch: expected {series}, got {parsed_ver}")
            minimum = entry.get("minimum")
            if minimum is not None and compare_versions(parsed_ver, minimum) < 0:
                drifts.append(f"version {parsed_ver} is below minimum {minimum}")

    eol = entry.get("eol")
    if eol is not None:
        eol_date = datetime.date.fromisoformat(eol)
        days_remaining = (eol_date - today).days
        result["eol_days_remaining"] = days_remaining
        if days_remaining < 0:
            result["eol_status"] = "expired"
            drifts.append(f"EOL passed on {eol} ({abs(days_remaining)} days ago)")
        elif days_remaining <= EOL_WARNING_DAYS:
            result["eol_status"] = "warning"
            warnings.append(f"EOL within {EOL_WARNING_DAYS} days: {eol} ({days_remaining} days left)")
        else:
            result["eol_status"] = "ok"

    result["status"] = "drift" if drifts else ("warning" if warnings else "ok")
    return result


def evaluate_ledger(ledger: Dict[str, Any], ledger_path: str, today: datetime.date) -> Dict[str, Any]:
    """Evaluate all tools in a ledger and return a machine-readable report."""
    tools = [check_tool(entry, today) for entry in ledger["tools"]]
    drift_count = sum(len(t["drifts"]) for t in tools)
    warning_count = sum(len(t["warnings"]) for t in tools)
    status = "drift" if drift_count > 0 else ("warning" if warning_count > 0 else "ok")

    return {
        "schema_version": "1",
        "status": status,
        "ledger_path": ledger_path,
        "checked_date": today.isoformat(),
        "drift_count": drift_count,
        "warning_count": warning_count,
        "tools": tools,
    }


def format_human(report: Dict[str, Any]) -> str:
    """Format the report as deterministic human-readable lines."""
    lines: List[str] = []
    tag_map = {"ok": "OK", "warning": "WARN", "drift": "DRIFT"}

    for item in report["tools"]:
        tag = tag_map[item["status"]]
        name = item["name"]
        cmd = item["command"]

        if item["absent"]:
            detail = (
                f"found at {item['resolved_path']} (expected absent)"
                if item["status"] == "drift"
                else "absent (ok)"
            )
        else:
            ver = item["version"] or "unknown"
            rpath = item["resolved_path"] or "NOT FOUND"
            real = item["realpath"]
            path_part = rpath if (not real or real == rpath) else f"{rpath} -> {real}"
            detail = f"v{ver}  {path_part}"

        extra_bits = [f"{k}={v}" for k, v in item["extra"].items() if v is not None]
        extra_str = f"  [{', '.join(extra_bits)}]" if extra_bits else ""

        lines.append(f"[{tag:5s}] {name} ({cmd}): {detail}{extra_str}")
        for warn in item["warnings"]:
            lines.append(f"        WARN: {warn}")
        for drift in item["drifts"]:
            lines.append(f"        DRIFT: {drift}")

    lines.append(
        f"Summary: status={report['status']} "
        f"tools={len(report['tools'])} "
        f"drifts={report['drift_count']} "
        f"warnings={report['warning_count']} "
        f"(date={report['checked_date']})"
    )
    return "\n".join(lines)


def escape_md_cell(text: str) -> str:
    """Escape text for safe single-line GFM table cell rendering."""
    cleaned = MD_BREAK_RE.sub(" ", text)
    cleaned = cleaned.replace("\\", "\\\\")
    cleaned = cleaned.replace("|", "\\|")
    cleaned = cleaned.replace("`", "\\`")
    cleaned = cleaned.replace("<", "&lt;").replace(">", "&gt;")
    return cleaned.strip()


def format_markdown(report: Dict[str, Any]) -> str:
    """Format the report as a generated Markdown table (stdout only)."""
    lines = [
        "> generated from ledger JSON; do not edit by hand",
        "",
        "| Tool | Chosen default | Upstream EOL | Resolved default | Status |",
        "| --- | --- | --- | --- | --- |",
    ]
    tools = report["tools"]
    if not tools:
        lines.append("| *(no tools configured)* | - | - | - | OK |")
        return "\n".join(lines)

    for item in tools:
        name = escape_md_cell(item["name"])
        cmd = escape_md_cell(item["command"])
        tool_col = cmd if name == cmd else f"{name} ({cmd})"

        exp = item.get("expected") or {}
        if item["absent"]:
            chosen_col = "absent"
        else:
            series = exp.get("series")
            minimum = exp.get("minimum")
            if series is not None and minimum is not None:
                chosen_col = f"series {escape_md_cell(series)} (>= {escape_md_cell(minimum)})"
            elif series is not None:
                chosen_col = f"series {escape_md_cell(series)}"
            elif minimum is not None:
                chosen_col = f">= {escape_md_cell(minimum)}"
            else:
                chosen_col = "-"

        eol = exp.get("eol")
        eol_status = item["eol_status"]
        days = item["eol_days_remaining"]
        if eol is None:
            eol_col = "-"
        elif days is None:
            eol_col = escape_md_cell(eol)
        elif eol_status == "expired":
            eol_col = f"{escape_md_cell(eol)} (expired {abs(days)}d ago)"
        elif eol_status == "warning":
            eol_col = f"{escape_md_cell(eol)} ({days}d left, warning)"
        else:
            eol_col = f"{escape_md_cell(eol)} ({days}d left)"

        rpath = item["resolved_path"]
        real = item["realpath"]
        ver = item["version"]
        if item["absent"]:
            if rpath is None:
                resolved_col = "absent"
            else:
                rp_s = escape_md_cell(rpath)
                rl_s = escape_md_cell(real) if real else rp_s
                resolved_col = rp_s if rl_s == rp_s else f"{rp_s} -> {rl_s}"
        elif rpath is None:
            resolved_col = "NOT FOUND"
        else:
            vp = f"v{escape_md_cell(ver)}" if ver else "version unknown"
            rp_s = escape_md_cell(rpath)
            rl_s = escape_md_cell(real) if real else rp_s
            path_part = rp_s if rl_s == rp_s else f"{rp_s} -> {rl_s}"
            resolved_col = f"{vp} {path_part}"

        if item["status"] == "ok":
            status_col = "OK (absent)" if item["absent"] else "OK"
        elif item["status"] == "warning":
            notes = "; ".join(escape_md_cell(w) for w in item["warnings"])
            status_col = f"WARN ({notes})"
        else:
            notes = "; ".join(escape_md_cell(m) for m in (item["drifts"] + item["warnings"]))
            status_col = f"DRIFT ({notes})"

        lines.append(
            f"| {tool_col} | {chosen_col} | {eol_col} | {resolved_col} | {status_col} |"
        )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only toolchain ledger checker (Python 3 stdlib only)."
    )
    parser.add_argument("ledger", help="Path to JSON toolchain ledger file")
    fmt_group = parser.add_mutually_exclusive_group()
    fmt_group.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON output",
    )
    fmt_group.add_argument(
        "--markdown",
        dest="as_markdown",
        action="store_true",
        help="Emit generated Markdown table to stdout (read-only)",
    )
    parser.add_argument(
        "--today",
        dest="today",
        default=None,
        help="Override current date (YYYY-MM-DD) for deterministic EOL checks",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.today is not None:
        if not ISO_DATE_RE.match(args.today):
            print(f"error: invalid --today date '{args.today}' (expected YYYY-MM-DD)", file=sys.stderr)
            return 2
        try:
            today = datetime.date.fromisoformat(args.today)
        except ValueError as exc:
            print(f"error: invalid --today date '{args.today}': {exc}", file=sys.stderr)
            return 2
    else:
        today = datetime.date.today()

    try:
        ledger = load_ledger(args.ledger)
    except LedgerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = evaluate_ledger(ledger, args.ledger, today)
    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    elif args.as_markdown:
        print(format_markdown(report))
    else:
        print(format_human(report))

    return 1 if report["drift_count"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
