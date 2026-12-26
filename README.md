# agent-toolchain-ledger

[日本語要約](README.ja.md)

The version that is *installed* in your agent's environment is often
not the version that *runs*.

AI agents increasingly execute in sandboxes and shared machines where
the platform provides the box and a persistent home directory — and
nobody upgrades the preinstalled Node, Java, PHP, or Go. A newer
runtime sits in a user-local directory that is not on `PATH`, so tasks
silently verify with the old system version. Several generations of
the same tool accumulate, and whichever one a task happens to
reference wins. Tests pass, but on a version nobody chose.

Scope: POSIX (Linux/macOS) environments you cannot simply rebuild —
no image build to pin versions in, no root, a persistent home
directory, and no version manager or declarative environment tool
(mise, aqua, Nix, devcontainers) available or permitted. If you can
pin the image or use one of those tools, do that instead; this is
the fallback procedure for the environments where you cannot. It
prevents accidents and silent drift; it is not a security boundary
against code running as the same user.

This repository is a procedure and template for pinning that down,
plus one read-only checker script (Python 3, standard library only)
that compares plain-command resolution against the ledger:

- **Inventory** what a plain command actually resolves to, plus every
  parallel installation. Measure; do not assume.
- **Decide one default** per tool, and check the contents, not just
  the version (extensions and drivers included).
- **Link the whole command set** into a user-owned directory (not
  writable by group or others) that already precedes the system
  directories on the default `PATH` — never overwriting an existing
  file or a managed symlink, and never changing shared directories
  on multi-user hosts.
- **Verify without `PATH` manipulation**, from a fresh shell and from
  a subagent given no `PATH` instructions.
- **Record the decision** in a ledger JSON kept in version control —
  the single source of truth for series, minimum patch, end-of-life
  date, absent tools, and path conditions. Markdown holds the reasons;
  any ledger table there is generated, never edited by hand.
- **Gate every task**: record resolved paths and versions at the
  start; stop on an unexpected series or path, while a patch-level
  advance within the chosen series is recorded, not treated as a
  defect. Repository pins override only within a supported series
  (and the recorded matrix, if one is kept); end-of-life versions
  and untrusted paths need owner approval.

End-of-life here is self-managed: the ledger carries the dates,
staged notice (180 / 90 / 30 days, then expired) is the operator's
job to wire up, and EOL tracking does not replace patch-level
security updates — the ledger records what covers those.

## Contents

- [docs/agent-environment.md](docs/agent-environment.md) — the full
  procedure, including exceptions (version matrices, system Python,
  intentionally absent tools).
- [docs/workflow.md](docs/workflow.md) — the operating loop: roles,
  the per-task gate, and re-inventory triggers.
- [scripts/check.py](scripts/check.py) — the read-only checker.
  `check.py ledger.json` for humans, `--json` for agent handoff,
  `--markdown` for a generated ledger table. Exit 0 = no drift,
  1 = drift, 2 = ledger unreadable. Tests are stdlib `unittest`
  with no network: `python3 -m unittest discover -s tests`.
- [templates/ledger.example.json](templates/ledger.example.json) —
  the ledger format. Example values are a snapshot at publication;
  replace with your own environment's decisions.
- [templates/toolchain-ledger.md](templates/toolchain-ledger.md) — the
  rules and a paste-ready start gate for task instructions.

## Aim and non-goals

Aim: give the operator of a constrained agent environment one
copyable pass — inventory, decide, link, verify, record, gate — so
verification never silently runs on a version nobody chose. Success
is an operator running it once in their own environment and the next
task noticing drift, not adoption counts, automation coverage, or
language coverage.

Non-goals:

- Replacing version managers or declarative tools (see Scope).
- Becoming a general executable tool: one read-only checker script
  is the limit — no installer, CLI framework, CI, notification
  service, or daemon; automation beyond comparison belongs
  elsewhere.
- Being a security boundary, including credential isolation and
  full supply-chain verification.
- Being an encyclopedia: POSIX and representative runtimes only;
  language specifics appear only where they change the procedure.
- Managing the runtimes a project declares (see Related), or
  publishing anyone's real ledger.
- Growing features to chase adoption.

Additions are judged against that boundary: they must reduce
accidents in constrained environments, support the operator's
judgment rather than replace it, and state a general principle rather
than one environment's trivia. Anything that adds a surface to keep
in sync has to remove one elsewhere — the checker and ledger JSON
replaced the hand-maintained ledger table.

## Related

A companion project (not yet published) tracks the other side of
the same problem: the runtimes a project *declares* in its files,
and their end-of-life dates. Declared side there,
execution-environment side here.

## License

MIT
