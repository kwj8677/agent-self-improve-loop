# Choosing a check

EGM → Blackbox → Contract → Promptfoo → GEPA → Retired

Choose the check that answers the current question. Run GEPA alongside it at
two failures or 90 instruction lines. External commands are examples for a
project that already provides those tools.

| Tool | Use when | Skip when | Example |
| --- | --- | --- | --- |
| EGM | Before a large design change, once | Routine edits | `/egm` |
| Blackbox | Looking up prior evidence or recording failure | No lookup or incident | `python3 blackbox.py last --json` |
| Contract | Reviewing a PR or preparing deployment | Local drafting | `node scripts/contract-check.mjs` |
| Promptfoo | After changing instructions, routing, skills or prompts | Behavior inputs unchanged | `promptfoo eval -c promptfooconfig.yaml` |
| GEPA | Repeat count ≥2 or AGENTS.md ≥90 lines | Both below threshold | `./self-improve-loop run "$ROOT" --suite "$SUITE"` |
| Retired | Weekly cleanup or explicit pruning | An unresolved case | Remove resolved suite entries and cite the closing incident ID |

## Automatic selection

Use `./self-improve-loop route --event EVENT --json`. The six events are
`design`, `pre_edit`, `failure`, `prompt_edit`, `pr_deploy` and `weekly`.
Only Blackbox runs automatically. A pre_edit lookup checks the latest ten
summaries, kinds and IDs. An empty query yields zero matches. Failure records
are dry runs until you add `--apply`.

For automatic repeat counts the router searches seven days of unsuccessful
index rows using a case-insensitive substring or all significant query tokens.
An unmatched failure falls back to loop failures and counts the current failure
once. An empty `--query` matches zero incidents for `pre_edit`; `failure --apply` still records one current failure. Supply `--repeat` to override history and `--agents-lines` for the line count.

```sh
./self-improve-loop route --event pre_edit --query "missing output"
./self-improve-loop route --event failure --query "missing output" --apply
```

For global approval, stage with `./self-improve-loop global "$HARNESS" --suite "$SUITE"`
and set `HASH` to the printed SHA-256 after reviewing the candidate. Run
`./self-improve-loop route --event prompt_edit --candidate <sha256> [--agents-lines N]`,
execute the selected checks, record their outcomes with `result`, then run
`./self-improve-loop promote --sha256 <sha256>`. For a 90-line candidate:

```sh
ID=$(./self-improve-loop route --event prompt_edit --candidate "$HASH" --agents-lines 90 --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["route_id"])')
# Run both checks and record each pass only after verifying it.
./self-improve-loop result "$ID" Promptfoo passed
./self-improve-loop result "$ID" GEPA passed
./self-improve-loop promote --sha256 "$HASH"
```

Record only verified outcomes. For an already completed
check use `./self-improve-loop route --event prompt_edit --candidate "$HASH" --result Promptfoo=passed`. The ledger in
`LOOP_ROUTE_DIR` defaults to routes/ below the incident store. Each tool starts
selected or skipped. Record executed, passed or failed as evidence arrives.
Global approval refuses stale, unbound or mismatched latest `prompt_edit` records.
After any edit, stage again and route with the new digest. All required checks
must pass. Candidates of 90+ lines require GEPA on that record and a passing result. An executed Blackbox check satisfies its own gate.

## Evaluation and approval

Clone a dedicated harness. Run all suite checks in fresh copies. Recheck the
winner against unchanged inputs and require every check to pass. Inspect the
diff, back up the original and replace it atomically. For a project use
`./self-improve-loop promote "$RUN"`. For global instructions run
`./self-improve-loop global "$HARNESS" --suite "$SUITE"` to stage a candidate.
Review its exact bytes and approve with `./self-improve-loop promote --sha256 "$HASH"`.
A changed target, profile or checker invalidates approval.

Keep published traps as regressions. For a blind test, have an independent
author record the expected outcome before the candidate sees the case. Count
both bad candidates accepted and good candidates rejected.

## Offline suite

Use Python 3.9+ on a POSIX host. Pass a trusted executable with `--mutator`
to generate candidates locally. The default generator uses the optional Codex
CLI. For each named check, provide an absolute executable and a command that
prints one JSON object with a boolean `pass`, a numeric `score` and a short
`reason`. Generate a one-check suite for the bundled instruction fixture from
the repository root with the following command. Keep the suite outside the
input tree.

```sh
python3 -c 'import json, pathlib, sys; print(json.dumps({"checks":[{"name":"order","argv":[sys.executable,str(pathlib.Path("presets/agents-md/judge.py").resolve())]}]}))' > "$SUITE"
./self-improve-loop run "$ROOT" --suite "$SUITE" --mutator "$PWD/demo-edit" --rounds 1
```
