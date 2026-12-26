# Agent environment ledger

This document covers the toolchain installed in the environment where
an AI agent (or any automation) actually runs — as opposed to the
runtimes a project *declares* in its files. It assumes a POSIX
(Linux/macOS) environment; Windows needs different mechanics.

Scope first: if you can pin versions in an image build, or use a
version manager or declarative environment tool (mise, aqua, Nix,
devcontainers), do that — those
solve this declaratively. This procedure is the fallback for
environments where you cannot: no image build, no root, a
persistent home directory, no manager available or permitted. It
prevents accidents and silent drift; against code running as the
same user, which can rewrite the links and the ledger, it is not a
security boundary.

## The problem

Agent sandboxes and shared dev environments are usually self-managed:
the platform provides a machine and a persistent home directory, but
nobody upgrades the preinstalled Node, Java, PHP, or Go. Worse, the
version that is *installed* is often not the version that *runs*:

- A newer runtime sits in a user-local directory that is not on `PATH`,
  so tasks silently verify with the old system version.
- Several generations of the same tool accumulate, and whichever one a
  task happens to reference wins.
- A version matrix kept for compatibility testing (for example several
  JDKs) has a default that is not part of the matrix at all.
- Tools that look available (environment variables, `PATH` entries)
  turn out to have no binary behind them.

The failure mode is quiet: tests pass, but on a version nobody chose.

## The procedure

For each tool, decide one default version and make it the version a
plain command resolves to — without per-command `PATH` overrides or
shell profile tricks.

1. **Inventory.** Record what a plain command resolves to
   (`command -v <tool>` plus each tool's own version command —
   `node -v`, `go version`, `java -version`, `php -v`,
   `python3 --version`; note `go --version` and pre-9
   `java --version` do not work), every parallel
   installation, and relevant environment variables (`JAVA_HOME`,
   `GOROOT`, and friends; for Go, `go env GOTOOLCHAIN GOROOT`).
   Measure in the shell form the agent actually runs — non-interactive,
   non-login — because `~/.local/bin` is often absent from that
   `PATH` even when a login shell has it, and `command -v` can
   return an alias, function, or version-manager shim rather than
   the binary that will execute; if it does, confirm the real
   target with `realpath` or `type -a` before recording it.
   Measure; do not assume.
2. **Decide the default.** One default per tool, recorded as a
   series plus a minimum patch level (for example `22.x`, at least
   `22.12.0`), not only an exact version: patch updates within the
   series are expected and must not trip the start gate. Obsolete
   generations are removal candidates. Intentional version matrices
   stay, but the default must be a member of the matrix, chosen on
   purpose.
3. **Check the contents, not just the version.** A newer binary may
   lack extensions or drivers the old one had (for PHP, compare
   `php -m` between the old and new installations and treat the old
   module list as the baseline). Missing extensions or drivers must
   be installed, explicitly accepted with the limitation recorded,
   or treated as a blocker to stop.
4. **Link the whole command set.** Put symlinks for the complete set
   (`node`/`npm`/`npx`, plus `corepack` only where it exists — it is
   no longer bundled from Node.js 25 and must be installed
   separately there; `go`/`gofmt`; the JDK tools, which number in
   the dozens, so inventory the set rather than linking from memory;
   `php` plus its companions) into a directory that already precedes
   the system directories on the default `PATH` **and is owned by
   the user the agent runs as, not writable by group or others**
   (for example `~/.local/bin` with mode 0700/0755, when it is on
   the non-interactive `PATH`). A group- or world-writable directory
   early on `PATH` is a classic hijack risk. On a host shared with
   other users or system services, do not change shared directories
   such as `/usr/local/bin`: that changes everyone else's defaults
   too. If no such directory precedes the system directories on the
   non-interactive `PATH`, this procedure cannot apply safely;
   escalate to the environment or image owner instead of linking
   at runtime.
   Never overwrite an existing entry with the same name — neither a
   real file nor a symlink managed by a package or version manager
   (`update-alternatives`, Homebrew, asdf/mise, and friends).
   Check ownership first (`ls -l`, and `realpath` where available —
   `readlink -f` is not POSIX and missing on older macOS/BSD),
   including the parent directories of both the link and its
   target: a writable parent defeats the link directory's own mode.
   If something already manages the name, stop and report instead.
   Some tools locate their libraries relative to the invoked path
   and break through a symlink; step 5 must exercise the tool
   through the link, and a tool that breaks gets a thin
   `exec "/abs/path" "$@"` wrapper or is not linked at all.
   Two completeness traps: linking `node`/`npm` does not put
   globally installed npm CLIs on `PATH` (they land under
   `npm prefix -g`, a different `bin/`), and linking JDK binaries
   does not set `JAVA_HOME`, which Maven/Gradle actually read —
   pair the links with the `JAVA_HOME` handling under Exceptions.
5. **Verify without `PATH` manipulation.** From a fresh shell in
   the form the agent actually runs (non-interactive, non-login) —
   and, for agent environments, from a subagent that was given no
   `PATH` instructions — confirm the resolved path and version,
   exercising each tool through its link. Exported variables do not
   reliably survive across shells or agents, so the default has to
   hold without them.
6. **Record it.** The ledger JSON is the single source of truth:
   one entry per tool with `command`, `version_args`, chosen
   `series` (one or two dotted components, e.g. `24` or `8.4`),
   `minimum` patch, upstream `eol` date, `path_contains`, or
   `absent: true` for tools kept off the default `PATH`. Example
   values are a snapshot at publication; replace with your own
   environment's decisions. Markdown next to it holds what JSON
   cannot: why each default was chosen, the EOL source (label
   estimates as estimates), how it was installed — source, and the
   checksum verified at install time (`sha256:<digest>`, plus
   signature verification where upstream provides it) — what covers
   patch updates, when and how it was verified, and what remains
   open, including accepted missing extensions and matrix members.
   A ledger table in Markdown is generated from the JSON, never
   edited by hand. Keep both in version control; commit changes
   with the reason. One ledger per environment: an entry that is
   right for one host or architecture is a false alarm on another.
7. **Gate every task.** At the start of a task, record the resolved
   path and version of each tool the task will use, the environment
   variables that can silently redirect execution (`JAVA_HOME`,
   `GOROOT`, `go env GOTOOLCHAIN` — with the default `auto`, a
   `go.mod` requiring a newer Go switches toolchains after the gate
   passes), the build tool's own report where one is used
   (`mvn -v`, `./gradlew --version`), and that intentionally absent
   tools still do not resolve. Three cases, kept apart:
   - *Patch advance*: same series, patch level at or above the
     ledger's minimum. Proceed and record the exact version; flag
     the ledger for update (or update it, if you have write scope),
     raising the minimum only when intentionally raising the floor.
     Security patches must never stop all work.
   - *Unexpected default*: a different series, a downgrade below
     the minimum, or a different resolved path. That is an
     environment defect. Stop and report it; fix the environment,
     not the task. Do not paper over it with a per-task absolute
     path unless the owner explicitly authorizes that for this
     task, with the defect still recorded as open.
   - *Intentional override*: a repository's own explicit pin
     (`.nvmrc`, `packageManager`, `composer.json`'s
     `config.platform.php`, an explicit `JAVA_HOME`) or a deliberate
     matrix selection, within a supported series (and the recorded
     matrix, if one is kept). These win over the default, with the version
     used and the reason recorded in the report. A loose range
     (`engines: ">=18"`) is not a pin and does not override; an
     end-of-life version, or an arbitrary path named by an
     untrusted repository, needs the owner's explicit approval.
8. **Check persistence.** Defaults that live in a home directory may
   not survive a new session or a replaced machine, and a replaced
   machine can also strand binaries built for the old OS or
   architecture. The start gate is what catches the regression;
   re-run the inventory quarterly, when disk pressure forces a
   cleanup, as each EOL approaches, and whenever the start gate
   reports an unexpected default.

## EOL is self-managed

Nothing upgrades these installations for you, so the ledger carries
each default's end-of-life date next to the version. Staged notice
(180 / 90 / 30 days, then expired) only happens if the operator
wires it up — a scheduled job, a scanner, or at minimum the
quarterly review; a date in a ledger notifies nobody.
Treat an approaching EOL as a trigger to repeat the procedure
above — not as a surprise. Verify EOL dates against the upstream
schedule; label estimates as estimates until confirmed.

EOL tracking is not patch management. It watches when a release
series stops receiving fixes; it does not deliver the security
fixes published *within* a supported series. A pinned default left
alone between quarterly reviews can sit on a vulnerable patch level
for months. Pair the ledger with a patch-level update path —
upstream security announcements, OS package updates, a vulnerability
scanner, or a scheduled patch bump — and record in the ledger which
one covers each tool.

## Exceptions

- **Version matrices** (several JDKs, several Pythons): decide only
  the default. Other versions are selected explicitly per task, and
  the explicit selection must win over the default — for Maven, that
  means a conditional `JAVA_HOME` in `~/.mavenrc` that only applies
  when `JAVA_HOME` is unset; note `~/.mavenrc` is a Maven-only
  mechanism, ignored under `MAVEN_SKIP_RC` and by `mvnd`, so verify
  with `mvn -v` rather than trusting the file. Gradle does not read
  `~/.mavenrc`; set `org.gradle.java.home` or the project's own
  configuration separately, and remember a running Gradle daemon
  keeps the JVM process it started with, even if a symlink
  underneath it changes: `./gradlew --status` lists running
  daemons, `./gradlew --version` shows the JVM, and
  `./gradlew --stop` clears stale daemons.
- **System Python** and other OS-coupled interpreters: do not replace
  the system default casually; OS scripts may depend on it. Pin
  per-project instead.
- **Intentionally absent tools**: if a tool must not be on the default
  `PATH` (for example a `gh` binary the agent should not use for
  writes), record that as a decision in the ledger, not as an
  oversight. Keeping a binary off `PATH` only prevents accidental
  invocation; it is not a security boundary. If the agent can read
  the binary's path or its credentials, it can still run it by
  absolute path. Real separation needs permissions, credential
  isolation, or a different environment.

Templates live in
[`templates/ledger.example.json`](../templates/ledger.example.json)
(the ledger format) and
[`templates/toolchain-ledger.md`](../templates/toolchain-ledger.md)
(rules and the start gate). The operating loop is in
[`docs/workflow.md`](workflow.md); the read-only checker is
[`scripts/check.py`](../scripts/check.py).
