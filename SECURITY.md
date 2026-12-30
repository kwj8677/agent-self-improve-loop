# Security and incident response

## Trust boundary

Symlinks inside copied profile trees must resolve within the copied profile entries. Other links in those trees are rejected.
Use a dedicated input directory. The loop copies hidden files too. Exclude version
history, environment files, account data, customer records and external links.
Review every judge, mutator, suite, candidate and winner manifest before use.
Subprocesses inherit the caller's privileges and environment. A temporary copy
isolates ordinary edits but does not restrict filesystem or network access.
Use a separate restricted account or container for untrusted inputs.

Global evaluation copies behavior settings into a temporary profile. Hooks and
plugins can execute code. An authorization link can still reach the active
account. Use a disposable profile for experiments. The default mutator sends
instructions and recent feedback to Codex. For offline work supply a trusted
local mutator with `--mutator`.

## Incident data

Keep secrets out of arguments, prompts, candidates and diagnostics. Emit fixed
diagnostic messages. Pattern masking can miss personal data, unusual keys and
arbitrary strings. Set `LOOP_BLACKBOX_DIR` to a private directory per project.
The incident list can include unrelated records in a shared store. Protect the
route ledger, backups and run directories as carefully as source files.

## Before promotion

Only standalone absolute file arguments and `--option=/absolute/path` values are automatically tracked as file dependencies. Other external state read by checkers is outside this protection.

Read the candidate diff and check the suite and its dependencies. A digest
cannot protect against wholesale replacement of the run and its metadata.
Avoid concurrent edits. The final rename is atomic on one filesystem. The
entire evaluation and promotion sequence has no single lock.
The ledger is trusted local state. Approval checks for a passing entry for each required tool, but a local attacker who can write both the ledger and `AGENTS.md` can bypass this protection.

## If data escapes

Stop the run and restrict access. Revoke and rotate exposed credentials.
Inspect profiles, runs, logs, incident files, backups and the route ledger.
Use synthetic inputs when sharing a reproduction.

## Local incident commands

The bundled Python store uses a per-directory writer lock and atomic file
replacement. A crash between the incident write and index update may leave
an unindexed file. Review both incidents/ and index.jsonl during recovery.
A positive dedupe window reuses a recent record with the same kind, state and
masked summary. Set the window to zero to keep every occurrence.

```sh
python3 blackbox.py path
printf '%s' '{"reason":"fixture mismatch"}' | python3 blackbox.py record --kind test --id sample --state failed --dedupe-seconds 60 --json
python3 blackbox.py last --n 5 --json
python3 blackbox.py show sample --json
```

An override in `LOOP_BLACKBOX_BIN` runs under the current Python interpreter.
It must accept the same arguments and return JSON. Keep its index in the same
directory for automatic repeat detection.
