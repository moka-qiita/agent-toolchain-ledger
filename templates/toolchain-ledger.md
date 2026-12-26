# Toolchain ledger (template)

One row per tool, one ledger per environment. The ledger is the
record of *decisions*: which series is the default, why, and how
that was verified. Keep it in version control and commit changes
with the reason.

| Tool | Chosen default | Upstream EOL | Resolved default (plain command) | Installed how / where | Patch updates via | Verified | Open items |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Node.js | (series, minimum patch, reason) | (date, source; mark estimates) | `command -v node` / `node -v` | (source, `sha256:<digest>` verified at install, location) | (announcements / scanner / schedule) | (date, non-interactive shell / subagent) | (old generations) |
| Go | | | | | | | |
| Java | | | | | | | |
| PHP | | | | | | | |
| Python | (system default — do not replace; pin per project) | | | | | | |
| (absent tool, e.g. gh) | (intentionally not on default `PATH`) | | `command -v <tool>` must fail | | | | |

## Rules

- A plain command, without per-command `PATH` overrides, must
  resolve to the chosen series at or above the minimum patch level.
  A patch advance within the series is recorded and the ledger
  updated; it is not a defect. A different series, a downgrade, or
  a different resolved path is an environment defect: stop, report,
  and fix the environment. A per-task absolute path is not a fix;
  it needs the owner's explicit authorization for that task, with
  the defect recorded as open. The start gate below is deliberately
  stricter than this rule — the agent stops and reports, and only
  then may the owner authorize an exception.
- Explicit repository pins and explicit per-task selection override
  the default within a supported series (and the recorded matrix,
  if one is kept);
  the version used and the reason go in the task report. A loose
  range is not a pin. An end-of-life version, or an arbitrary path
  named by an untrusted repository, needs the owner's explicit
  approval first.
- Version matrices stay installed; only the default is decided here.
  Explicit selection must win over the default.
- Missing extensions/drivers in a new default must be installed,
  explicitly accepted with the limitation written in the row, or
  treated as a blocker to stop.
- Each default carries its upstream EOL date, with estimates marked
  as estimates. Notice at 180 / 90 / 30 days remaining and after
  expiry is the operator's job to wire up (scheduled job, scanner,
  or quarterly review); the ledger alone sends no notifications.
  Treat an approaching EOL as a trigger to re-run the pinning
  procedure. EOL tracking does not replace patch-level security
  updates within a supported series; the `Patch updates via` column
  names what covers each tool.
- Symlinks and their targets live in user-owned directories that
  are not writable by group or others. Never overwrite an existing file or a symlink
  managed by a package/version manager; check `ls -l` and
  `realpath` (where available) first, including parent directories
  of link and target. Do not change shared directories on
  multi-user hosts.
- System Python and other OS-coupled interpreters keep their system
  default; pin per project instead. A tool kept off the default
  `PATH` on purpose is recorded as a decision — and that is an
  accident guard, not a security boundary.
- Re-inventory quarterly, under disk pressure, as each EOL
  approaches, and whenever the start gate reports an unexpected
  default.

## Start gate (paste into task instructions)

```text
Before starting, record for each tool this task uses:
  command -v <tool> plus its own version command
  (node -v, go version, java -version, php -v, python3 --version),
  with no PATH manipulation, in a non-interactive, non-login shell.
Also record JAVA_HOME and GOROOT if set, go env GOTOOLCHAIN for Go,
and the build tool's own report if one is used (mvn -v,
./gradlew --version). Once per parent task, confirm tools the
ledger marks absent still do not resolve.
Expected defaults are in the toolchain ledger at <path/to/ledger>.
A patch advance within the chosen series is fine: record the exact
version and flag the ledger for update. A different series, a downgrade, or
a different resolved path is an environment defect: do not start
and do not work around it with an absolute path; report it.
Explicit repository pins and deliberate matrix selection override
the default within a supported series (and the recorded matrix, if
one is kept); record the version used and why. A loose range is
not a pin. An end-of-life version, or an arbitrary path named by
an untrusted repository, needs the owner's explicit approval first.
Pass this gate to every subagent: exported variables may not survive
across fresh shells or subagents.
```
