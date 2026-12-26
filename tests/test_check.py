#!/usr/bin/env python3
"""Host-independent stdlib unittest suite for check.py (zero network)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CHECK_PY = ROOT_DIR / "scripts" / "check.py"


def make_fake_cmd(bin_dir: Path, name: str, body: str) -> Path:
    """Create an executable POSIX shell script inside bin_dir."""
    script = bin_dir / name
    script.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


def split_md_row(line: str) -> list[str]:
    """Split a GFM table row on unescaped '|' delimiters."""
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        raise AssertionError(f"malformed markdown table row: {line!r}")
    cells: list[str] = []
    buf: list[str] = []
    i = 1
    end = len(s) - 1
    while i < end:
        ch = s[i]
        if ch == "\\" and i + 1 < end:
            buf.append(ch)
            buf.append(s[i + 1])
            i += 2
            continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


class TestToolchainChecker(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.bin_dir = self.tmp_path / "node@26" / "bin"
        self.bin_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_ledger(self, data: object, filename: str = "ledger.json") -> Path:
        path = self.tmp_path / filename
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def run_checker(
        self,
        ledger_path: Path,
        *,
        as_json: bool = True,
        as_markdown: bool = False,
        today: str = "2026-12-26",
        extra_env: dict[str, str] | None = None,
        path_dirs: list[Path] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        cmd = [sys.executable, "-B", str(CHECK_PY), str(ledger_path), "--today", today]
        if as_json:
            cmd.append("--json")
        if as_markdown:
            cmd.append("--markdown")

        env = {
            "PATH": os.pathsep.join(str(p) for p in (path_dirs or [self.bin_dir])),
            "HOME": str(self.tmp_path),
        }
        if extra_env:
            env.update(extra_env)

        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def _table_lines(self, stdout: str) -> list[str]:
        return [ln for ln in stdout.splitlines() if ln.strip().startswith("|")]

    def test_all_ok_including_absent_stderr_java_and_go_env(self) -> None:
        make_fake_cmd(self.bin_dir, "node", 'echo "v26.1.4"')
        make_fake_cmd(
            self.bin_dir,
            "java",
            'echo \'openjdk version "21.0.13.1" 2026-11-17 LTS\' >&2',
        )
        make_fake_cmd(
            self.bin_dir,
            "go",
            'if [ "$1" = "version" ]; then echo "go version go1.27.5 linux/amd64"; '
            'elif [ "$1" = "env" ] && [ "$2" = "GOTOOLCHAIN" ]; then echo "local"; fi',
        )

        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Node.js",
                        "command": "node",
                        "version_args": ["-v"],
                        "series": "26",
                        "minimum": "26.0.0",
                        "eol": "2029-04-30",
                        "path_contains": "node@26",
                    },
                    {
                        "name": "Java",
                        "command": "java",
                        "version_args": ["-version"],
                        "series": "21",
                        "minimum": "21.0.13",
                        "eol": "2029-09-30",
                    },
                    {
                        "name": "Go",
                        "command": "go",
                        "version_args": ["version"],
                        "series": "1.27",
                        "minimum": "1.27.0",
                    },
                    {"name": "gh", "command": "gh", "absent": True},
                ]
            }
        )

        before_files = sorted(os.listdir(self.tmp_path))
        proc = self.run_checker(
            ledger,
            extra_env={"JAVA_HOME": "/fake/jdk21", "GOROOT": "/fake/go"},
        )
        after_files = sorted(os.listdir(self.tmp_path))
        self.assertEqual(before_files, after_files)
        self.assertEqual(proc.returncode, 0, proc.stderr)

        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["drift_count"], 0)
        self.assertEqual(data["warning_count"], 0)

        by_cmd = {r["command"]: r for r in data["tools"]}
        self.assertEqual(by_cmd["node"]["version"], "26.1.4")
        self.assertEqual(by_cmd["java"]["version"], "21.0.13.1")
        self.assertEqual(by_cmd["java"]["extra"]["java_home_env"], "/fake/jdk21")
        self.assertEqual(by_cmd["go"]["version"], "1.27.5")
        self.assertEqual(by_cmd["go"]["extra"]["go_env_gotoolchain"], "local")
        self.assertEqual(by_cmd["go"]["extra"]["goroot_env"], "/fake/go")
        self.assertEqual(by_cmd["gh"]["status"], "ok")
        self.assertIsNone(by_cmd["gh"]["resolved_path"])

    def test_symlink_realpath_matches_path_contains(self) -> None:
        real_dir = self.tmp_path / "opt" / "jdk21" / "bin"
        real_dir.mkdir(parents=True)
        real_java = make_fake_cmd(
            real_dir,
            "java",
            'echo \'openjdk version "21.0.5" LTS\' >&2',
        )
        link_dir = self.tmp_path / "usr_local_bin"
        link_dir.mkdir()
        (link_dir / "java").symlink_to(real_java)

        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Java",
                        "command": "java",
                        "version_args": ["-version"],
                        "series": "21",
                        "path_contains": "jdk21",
                    }
                ]
            }
        )
        proc = self.run_checker(ledger, path_dirs=[link_dir])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        res = data["tools"][0]
        self.assertEqual(res["resolved_path"], str(link_dir / "java"))
        self.assertEqual(res["realpath"], str(real_java.resolve()))
        self.assertEqual(res["status"], "ok")

    def test_series_prefix_trap_and_minimum_and_path_drift(self) -> None:
        make_fake_cmd(self.bin_dir, "node", 'echo "v24.1.0"')
        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Node.js",
                        "command": "node",
                        "version_args": ["-v"],
                        "series": "2",
                        "minimum": "26.0.0",
                        "path_contains": "node@99",
                    }
                ]
            }
        )
        proc = self.run_checker(ledger)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        drifts = data["tools"][0]["drifts"]
        self.assertEqual(len(drifts), 3)
        self.assertTrue(any("series mismatch" in d for d in drifts))
        self.assertTrue(any("below minimum" in d for d in drifts))
        self.assertTrue(any("path does not contain" in d for d in drifts))

    def test_prerelease_below_minimum_is_drift(self) -> None:
        make_fake_cmd(self.bin_dir, "node", 'echo "v26.0.0-rc.1"')
        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Node.js",
                        "command": "node",
                        "version_args": ["-v"],
                        "series": "26",
                        "minimum": "26.0.0",
                    }
                ]
            }
        )
        proc = self.run_checker(ledger)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertEqual(data["tools"][0]["version"], "26.0.0-rc.1")
        self.assertTrue(any("below minimum" in d for d in data["tools"][0]["drifts"]))

    def test_multiline_ipv4_ignored_before_version(self) -> None:
        make_fake_cmd(
            self.bin_dir,
            "mytool",
            'printf "2026-11-17\\nIP: 192.168.1.10\\nmytool version 3.4.5\\n"',
        )
        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "mytool",
                        "command": "mytool",
                        "series": "3",
                        "minimum": "3.4.0",
                    }
                ]
            }
        )
        proc = self.run_checker(ledger)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["tools"][0]["version"], "3.4.5")

    def test_absent_tool_present_is_drift(self) -> None:
        make_fake_cmd(self.bin_dir, "gh", 'echo "gh version 2.50.0"')
        ledger = self.write_ledger({"tools": [{"name": "gh", "command": "gh", "absent": True}]})
        proc = self.run_checker(ledger)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertEqual(data["tools"][0]["status"], "drift")
        self.assertIn("expected absent", data["tools"][0]["drifts"][0])

    def test_missing_required_tool_is_drift(self) -> None:
        ledger = self.write_ledger({"tools": [{"name": "Python", "command": "python3"}]})
        proc = self.run_checker(ledger)
        self.assertEqual(proc.returncode, 1)
        data = json.loads(proc.stdout)
        self.assertEqual(data["tools"][0]["status"], "drift")
        self.assertIn("not found on PATH", data["tools"][0]["drifts"][0])

    def test_eol_boundaries(self) -> None:
        make_fake_cmd(self.bin_dir, "node", 'echo "v26.0.1"')
        cases = [
            ("2026-12-25", 1, "drift", "expired", -1),
            ("2026-12-26", 0, "warning", "warning", 0),
            ("2027-06-24", 0, "warning", "warning", 180),
            ("2027-06-25", 0, "ok", "ok", 181),
        ]
        for eol_date, expected_rc, expected_status, expected_eol_status, expected_days in cases:
            with self.subTest(eol=eol_date):
                ledger = self.write_ledger(
                    {
                        "tools": [
                            {
                                "name": "Node.js",
                                "command": "node",
                                "version_args": ["-v"],
                                "series": "26",
                                "eol": eol_date,
                            }
                        ]
                    },
                    filename=f"ledger_{eol_date}.json",
                )
                proc = self.run_checker(ledger, today="2026-12-26")
                self.assertEqual(proc.returncode, expected_rc)
                data = json.loads(proc.stdout)
                self.assertEqual(data["status"], expected_status)
                self.assertEqual(data["tools"][0]["eol_status"], expected_eol_status)
                self.assertEqual(data["tools"][0]["eol_days_remaining"], expected_days)

    def test_human_readable_output(self) -> None:
        make_fake_cmd(self.bin_dir, "node", 'echo "v26.2.0"')
        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Node.js",
                        "command": "node",
                        "version_args": ["-v"],
                        "series": "26",
                        "eol": "2027-03-01",
                    }
                ]
            }
        )
        proc = self.run_checker(ledger, as_json=False, today="2026-12-26")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("[WARN ] Node.js (node): v26.2.0", proc.stdout)
        self.assertIn("WARN: EOL within 180 days", proc.stdout)
        self.assertIn("Summary: status=warning", proc.stdout)

    def test_unreadable_or_invalid_ledger_exits_2(self) -> None:
        missing = self.tmp_path / "does_not_exist.json"
        self.assertEqual(self.run_checker(missing).returncode, 2)

        bad_json = self.tmp_path / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.run_checker(bad_json).returncode, 2)

        non_utf8 = self.tmp_path / "non_utf8.json"
        non_utf8.write_bytes(b"\xff\xfe\x00")
        self.assertEqual(self.run_checker(non_utf8).returncode, 2)

        invalid_payloads = [
            ("array_root", []),
            ("missing_tools", {}),
            ("tools_not_list", {"tools": "bad"}),
            ("missing_command", {"tools": [{"name": "NoCmd"}]}),
            ("absent_string", {"tools": [{"command": "gh", "absent": "true"}]}),
            ("version_args_string", {"tools": [{"command": "node", "version_args": "-v"}]}),
            ("bad_eol_date", {"tools": [{"command": "node", "eol": "2026-02-30"}]}),
            ("bad_eol_compact", {"tools": [{"command": "node", "eol": "20261226"}]}),
            ("bad_minimum", {"tools": [{"command": "node", "minimum": "abc"}]}),
            ("empty_series", {"tools": [{"command": "node", "series": ""}]}),
        ]
        for label, payload in invalid_payloads:
            with self.subTest(case=label):
                p = self.write_ledger(payload, filename=f"{label}.json")
                proc = self.run_checker(p)
                self.assertEqual(proc.returncode, 2, f"{label}: stderr={proc.stderr}")
                self.assertTrue(proc.stderr.strip())

    def test_markdown_output_ok_warning_and_absent(self) -> None:
        make_fake_cmd(self.bin_dir, "node", 'echo "v26.1.4"')
        make_fake_cmd(self.bin_dir, "python3", 'echo "Python 3.11.9"')
        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Node.js",
                        "command": "node",
                        "version_args": ["-v"],
                        "series": "26",
                        "minimum": "26.0.0",
                        "eol": "2029-04-30",
                        "path_contains": "node@26",
                    },
                    {
                        "name": "Python 3",
                        "command": "python3",
                        "version_args": ["--version"],
                        "series": "3.11",
                        "minimum": "3.11.0",
                        "eol": "2027-03-01",
                    },
                    {"name": "gh", "command": "gh", "absent": True},
                ]
            }
        )

        before_files = sorted(os.listdir(self.tmp_path))
        proc = self.run_checker(ledger, as_json=False, as_markdown=True, today="2026-12-26")
        after_files = sorted(os.listdir(self.tmp_path))
        self.assertEqual(before_files, after_files)
        self.assertEqual(proc.returncode, 0, proc.stderr)

        lines = proc.stdout.splitlines()
        self.assertIn("generated from ledger JSON; do not edit by hand", lines[0])

        table_lines = self._table_lines(proc.stdout)
        self.assertEqual(len(table_lines), 5)  # header + separator + 3 tools
        self.assertEqual(
            split_md_row(table_lines[0]),
            ["Tool", "Chosen default", "Upstream EOL", "Resolved default", "Status"],
        )
        for row in table_lines:
            self.assertEqual(len(split_md_row(row)), 5)

        self.assertIn("series 26 (>= 26.0.0)", proc.stdout)
        self.assertIn("2029-04-30", proc.stdout)
        self.assertIn("2027-03-01", proc.stdout)
        self.assertIn("absent", proc.stdout.lower())
        self.assertIn("OK", proc.stdout)
        self.assertIn("WARN", proc.stdout)

    def test_markdown_output_on_drift_exits_1(self) -> None:
        make_fake_cmd(self.bin_dir, "node", 'echo "v24.1.0"')
        make_fake_cmd(self.bin_dir, "gh", 'echo "gh version 2.50.0"')
        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Node.js",
                        "command": "node",
                        "version_args": ["-v"],
                        "series": "26",
                        "minimum": "26.0.0",
                        "eol": "2029-04-30",
                    },
                    {"name": "gh", "command": "gh", "absent": True},
                ]
            }
        )

        proc = self.run_checker(ledger, as_json=False, as_markdown=True, today="2026-12-26")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("generated from ledger JSON; do not edit by hand", proc.stdout.splitlines()[0])

        table_lines = self._table_lines(proc.stdout)
        self.assertEqual(len(table_lines), 4)
        for row in table_lines:
            self.assertEqual(len(split_md_row(row)), 5)
        self.assertIn("DRIFT", proc.stdout)
        self.assertIn("series mismatch", proc.stdout)
        self.assertIn("expected absent", proc.stdout)

    def test_markdown_and_json_mutually_exclusive(self) -> None:
        ledger = self.write_ledger({"tools": []})
        proc = self.run_checker(ledger, as_json=True, as_markdown=True)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("not allowed with argument", proc.stderr)

    def test_markdown_escapes_pipe_and_handles_missing_tool(self) -> None:
        make_fake_cmd(self.bin_dir, "piped", 'echo "v1.2.3"')
        ledger = self.write_ledger(
            {
                "tools": [
                    {
                        "name": "Tool | Pipe",
                        "command": "piped",
                        "version_args": ["-v"],
                        "series": "1",
                    },
                    {
                        "name": "MissingTool",
                        "command": "missing_tool_xyz",
                        "series": "9",
                        "eol": "2028-01-01",
                    },
                ]
            }
        )
        proc = self.run_checker(ledger, as_json=False, as_markdown=True, today="2026-12-26")
        self.assertEqual(proc.returncode, 1)
        table_lines = self._table_lines(proc.stdout)
        self.assertEqual(len(table_lines), 4)
        for row in table_lines:
            self.assertEqual(len(split_md_row(row)), 5)
        self.assertIn(r"Tool \| Pipe", proc.stdout)
        self.assertIn("NOT FOUND", proc.stdout)
        self.assertIn("2028-01-01", proc.stdout)


if __name__ == "__main__":
    unittest.main()
