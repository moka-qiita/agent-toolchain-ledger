# Operating workflow

Who runs what, and when. The procedure itself is in
[agent-environment.md](agent-environment.md); this page is the loop
around it.

Roles stay apart:

- The **owner** decides defaults and approves exceptions.
- The **agent** measures and reports; it does not silently fix or
  work around drift.
- The **checker** only compares plain-command resolution against the
  ledger. It makes no decisions.

The ledger JSON is the single source of truth for chosen defaults
(series, minimum patch, EOL, absent tools, path conditions). Markdown
holds the reasons for those decisions and the start-gate text. Any
ledger table in Markdown is generated from the JSON
(`check.py ledger.json --markdown`) and is never edited by hand.
Example ledger values are a snapshot at publication; replace with
your own environment's decisions.

## Once, at adoption

1. Inventory: measure what each plain command resolves to and which
   generations coexist. Do not guess.
2. Decide one default per tool: series plus minimum patch level.
   Record the reason in Markdown.
3. Write the decision into `ledger.json`.
4. Link the full command set so the plain command resolves to the
   chosen default.
5. Verify with the checker until it exits 0. Where no checker can be
   placed, verify by hand in a non-interactive, non-login shell and
   record the values.

## Every task

1. Paste the start gate into the task instructions, with the ledger
   path filled in.
2. The agent runs the checker (`--json` for agent-to-agent handoff)
   and reports the result before starting.
3. Exit 0: start work.
4. Exit 1: stop and report. Do not work around drift with an absolute
   path. A patch advance within the chosen series is the one
   exception: record the exact version, continue, and flag the ledger
   for update.
5. Pass the gate to every subagent; exported variables may not
   survive across fresh shells or subagents.

## Periodically, and on triggers

Re-run the inventory quarterly, under disk pressure, as each EOL
approaches (180 / 90 / 30 days, then expired), and whenever the start
gate reports an unexpected default.

1. Re-inventory and review the chosen defaults.
2. Update `ledger.json`; record the reason for any change in Markdown.
3. Re-verify with the checker and regenerate the Markdown table.

EOL tracking does not replace patch-level security updates within a
supported series; the ledger names what covers each tool.

## Exceptions

- Explicit repository pins and deliberate matrix selection override
  the default within a supported series (and the recorded matrix, if
  one is kept). Record the version used and why. A loose range is not
  a pin.
- An end-of-life version, or an arbitrary path named by an untrusted
  repository, needs the owner's explicit approval first.
- A tool kept off the default `PATH` on purpose is recorded as absent
  in the ledger, and the checker confirms it still does not resolve.
  That is an accident guard, not a security boundary.
