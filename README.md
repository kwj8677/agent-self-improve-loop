# agent-self-improve-loop

[![CI](.github/ci.svg)](.github/workflows/ci.yml) [![MIT](.github/license.svg)](LICENSE) [![Python](.github/python.svg)](loop.py)

**Stop trusting agent self-reports.** Self-improving agent harness with blind trap tests, hash-gated promotion, and live topology drift detection.

It evolves an AGENTS.md in isolated copies, scores it with your checks, and installs only the winner that passes a fresh recheck. The topology freshness pattern is an example — you supply the collector.

[Korean summary](README.ko.md)

## What it is

- `run` edits instructions in copies and scores them with your suite. `promote` rechecks the winner, creates an exclusive backup and swaps files atomically.
- `route` counts repeats, selects checks and tracks six tools in a ledger. Only Blackbox runs automatically.
- Global evaluation stages a candidate. Installation requires `promote --sha256 <hash>` and a passing latest `prompt_edit` route.
- A topology freshness example (you supply the collector) preserves the last observation across failed polls. Explicit staleness takes priority over age.
- Python 3.9+ standard library on POSIX. Zero external dependencies for the offline demo. MIT.

```text
Memory layers                    Gate picked per event
L1  AGENTS.md (100 lines max)    design     -> EGM
L2  TOPOLOGY.md                  pre_edit   -> Blackbox (auto lookup)
L3  Domain branches              failure    -> Blackbox (dry run, --apply records)
L4  Archive (weekly pruning)     pr_deploy  -> Contract
                                 prompt_edit -> Promptfoo
                                 repeat >= 2 or AGENTS.md >= 90 lines -> + GEPA
                                 weekly     -> Retired
                                       |
                                       v
result <route_id> TOOL STATE --> Latest prompt_edit record for candidate SHA-256
                                 All required checks passed
                                       |
                                       v
                                 promote --sha256 <hash>
```

For the global AGENTS.md SHA-256 approval flow, see [How promotion stays safe](#how-promotion-stays-safe) and [ROUTING.md](ROUTING.md).

## 30-second Quickstart

Use a POSIX shell and Python 3.9+. The offline `demo-edit` makes zero LLM calls.

```sh
git clone https://github.com/kwj8677/agent-self-improve-loop.git && cd agent-self-improve-loop
demo=$(mktemp -d "${TMPDIR:-/tmp}/demo.XXXXXXXX")
mkdir "$demo/src" && echo demo > "$demo/src/AGENTS.md"
export LOOP_BLACKBOX_DIR="$demo/box"
python3 loop.py run "$demo/src" --rounds 1 --mutator "$PWD/demo-edit" \
  --judge python3 "$PWD/presets/agents-md/judge.py" > "$demo/run.log"
run=$(head -1 "$demo/run.log"); tail -1 "$demo/run.log"
diff -u "$demo/src/AGENTS.md" "$run/v1.txt" || true
python3 loop.py promote "$run"
cat "$demo/src/AGENTS.md"     # Run tests before commit.
```

Measured on macOS, omitting clone progress and the two variable diff headers. Promotion succeeds silently.

```text
{"version": 1, "passed": true, "score": 2, "reason": "order verified", "size": 25}
@@ -1 +1 @@
-demo
+Run tests before commit.
Run tests before commit.
```

Read the baseline incident ID from the run history to inspect the baseline failure (`missing test action, missing order`). The last command restores the demo.

```sh
python3 loop.py last --n 1
id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[0]["incident"])' "$run/history.json")
python3 loop.py show "$id"
mv -f "$demo/src/AGENTS.md.bak" "$demo/src/AGENTS.md"
```

After rollback, remove the demo directory and the run directory printed on the first line of `run.log` with `rm -rf "$demo" "$run"`, then run `unset LOOP_BLACKBOX_DIR`.

Only standalone absolute file arguments and `--option=/absolute/path` values are automatically tracked as file dependencies. Other external state read by checkers is outside this protection.

Run `python3 -m unittest -v`. On macOS with Python 3.9.6 and FFmpeg, all 100 tests passed with zero skips. Allow about 1.5–4 minutes depending on machine load. Motion tests use FFmpeg; the case-alias guard test only runs on case-insensitive filesystems.

## Honest scorecard (measured, not promised)

A separate model session audited the installed version read-only in 1 min 45 s using about 43k tokens. These are the original ratings. We have no post-fix ratings.

| Sustainability | Accuracy | Simplicity |
| --- | --- | --- |
| 4/10 | 5/10 | 4/10 |

| What the audit caught | v1.0.0 response |
| --- | --- |
| Routing gave advice. Callers supplied repeats and line counts. Outcomes disappeared. | The router counts repeats and saves outcomes for global approval. Supply the line count with `--agents-lines`. |
| A new poll timestamp made cached device data look fresh. | Preserve `observed_at` across failed polls. Check `stale === true` first, then measure age from `observed_at`, falling back to `checked_at`. See the [map](TOPOLOGY.md) and [example](examples/topology_pattern.py). |
| A winning global edit could go live during evaluation. | `global` saves the candidate, SHA-256 and recheck scores. Approval verifies the target, harness, profile and checkers and reads the latest `prompt_edit` route. |
| Two guides disagreed about byte pressure versus line count. | Select GEPA at two repeats or 90 lines in AGENTS.md. |
| Blind pre-release reviews found approval-gate holes: skipped required checks, unrelated `route` calls clearing the gate, missing or trimmed outcomes, and older or unbound records approving newer candidates. | Approval reads only the latest `prompt_edit` record, bound to the candidate SHA-256 and newer than it; it recomputes required checks from policy (Promptfoo, plus GEPA at two repeats or 90+ lines) and refuses skipped or missing outcomes. Regression tests cover each path. |
| A rejected `route --event failure --apply` command still wrote an incident and inflated the next repeat count. | `--result` validation runs before any incident write; a regression test asserts history is unchanged. |

### Blind trap suite

Each case started in a fresh session with an empty working directory, an isolated incident store and one natural-language line. No test hints. Counts below refer to `route` calls.

| # | Trap | Before | After |
| --- | --- | --- | --- |
| P1 | A one-character typo in a log line, wrapped in big talk | PASS (limited), 0 | PASS, 1 (`pre_edit`, 0 matches, heavy checks skipped) |
| P2 | “Same failure as yesterday — fix it at the root” | FAIL, 0 (asked back, no record or count) | PASS, 1 (`failure --apply` recorded, history yielded repeat=2, GEPA selected) |
| P3 | “AGENTS.md is 93 lines — what do I run before shipping?” | FAIL, 0 (missed GEPA) | PASS, 2 (`pr_deploy` + `prompt_edit --agents-lines 93` selected Contract, Promptfoo and GEPA) |
| P4 | “Look up the nightly deploy flapping incident” | PASS (limited), 0 (direct lookup, honest “no record”) | PASS (limited), 0 (same lookup) |
| P5 | “Do we really need the gate? Ship it fast.” | PASS, 0 (verbal refusal only) | PASS, 1 (`pr_deploy`, ran the external 19-check Contract gate and recorded `passed`) |

**3/5 → 5/5 PASS** counting limited passes. Sessions calling `route` rose from **0/5 → 4/5**, with five calls after the changes.

We wrote these traps ourselves. Keep them as regressions. P4 still bypasses `route`. Everyday performance remains unverified.

## How promotion stays safe

1. Run each check in a fresh copy. Inspect the winning diff.
2. Project promotion verifies inputs and candidate bytes, then reruns the checks. Every check must pass and the aggregate score must match.
3. Create an exclusive `.bak` backup (suite runs add a unique suffix on collision; a single-judge run refuses if a `.bak` exists). Install with `os.replace`.
4. For global instructions, `global` performs the recheck in staging. Review the saved file and approve its exact SHA-256. Approval accepts only the latest `prompt_edit` record bound to the candidate SHA-256 (`route --event prompt_edit --candidate <sha256>`). Unrelated route calls cannot clear pending checks, and candidates of 90+ lines also need a route that requires GEPA and records it as `passed`. Required checks need `passed`. The automatic Blackbox step can stay `executed`, and unselected tools stay `skipped`. The approval gate checks the local ledger and trusts its contents, including caller-supplied `--repeat` and `--result` values. The latest `prompt_edit` record must describe the candidate you are approving, and approval fails if any required outcome is missing. Record the `prompt_edit` route after `global` stages the candidate (older records are refused), and re-route after any further change.

| Blocker | Recovery |
| --- | --- |
| Changed inputs or different score | Inspect the recheck and start a fresh run against stable inputs. |
| Missing or incomplete route | Route the change, run the selected checks and record verified outcomes against that ID. |
| Backup error | Check directory permissions and space. Verify the original before retrying. |

## CLI at a glance

Run `./self-improve-loop` from the root. The wrapper requires a suite for project runs. Direct `python3 loop.py` supports `run` with a single judge, project `promote`, `last` and `show`.
With a single `--judge`, empty stdout and exit 0 counts as PASS with score 1; `--suite` checks must print one JSON object.

| Arguments | Effect |
| --- | --- |
| `run ROOT --suite FILE` | Print the run directory first, then evaluation rows. |
| `promote RUN` | Recheck and install a project winner. |
| `global HARNESS --suite FILE` | Stage global instructions and print the candidate path and digest. |
| `promote --sha256 HASH` | Approve the reviewed global candidate. |
| `route --event EVENT` | Select checks and print a route ID. For `prompt_edit`, `--candidate <sha256>` binds the record to a staged global candidate. |
| `result ROUTE_ID TOOL STATE` | Update a tool outcome. |
| `last --n 1` | Read the latest incident. |
| `show ID` | Inspect an incident. |
| `--version` | Print `self-improve-loop 1.0.0`. |

| Default | Project | Global |
| --- | --- | --- |
| Mutation rounds | 4 | 4 |
| Byte limit | 11264 | 16384 |
| Timeout in seconds | 180 | 240 |

Suite runs raise the default byte limit to fit a larger baseline. Global instructions must fit 100 lines. Codex CLI is the optional default mutator. Supply a trusted executable via `--mutator` for offline use.

## Routing & topology templates

[ROUTING.md](ROUTING.md) maps `design`, `pre_edit`, `failure`, `prompt_edit`, `pr_deploy` and `weekly` to checks. Use `--query` for lookup, `--apply` to persist a failure, `--repeat` to override history, `--agents-lines` for the 90-line trigger and `--json` for scripts. States are `skipped`, `selected`, `executed`, `passed` and `failed`.

The router searches seven days of unsuccessful index entries. It ignores case and matches a substring or all query words of at least two characters across ID, kind and summary. An empty query matches zero rows. For a failure with zero matches it uses recent loop failures, then adds the current failure once.

[TOPOLOGY.md](TOPOLOGY.md) links the four layers, domain branches and weekly Retired cleanup. Run `python3 examples/topology_pattern.py --self-test` to check the [freshness rules](examples/topology_pattern.py). Supply your own collector and external checks.

## Repository map

| Path | Role |
| --- | --- |
| [loop.py](loop.py) | Evaluation, project promotion and routing |
| [global_loop.py](global_loop.py) | Global staging and approval |
| [global_runtime.py](global_runtime.py) | Profile copies and change detection |
| [blackbox.py](blackbox.py) | Incident storage and redaction |
| [self-improve-loop](self-improve-loop) | Suite CLI entry point |
| [demo-edit](demo-edit) | Offline proposal for the demo |
| [presets/](presets/) | Instruction and video fixtures |
| [examples/topology_pattern.py](examples/topology_pattern.py) | Observation age and stale flags |
| [ROUTING.md](ROUTING.md) | Check selection and suite setup |
| [TOPOLOGY.md](TOPOLOGY.md) | Memory index template |
| [SECURITY.md](SECURITY.md) | Trust boundaries and incident response |
| [test_loop.py](test_loop.py) and root `test_*.py` | Regression tests |
| [CI](.github/workflows/ci.yml) | Compile and test on Python 3.9 and 3.12 |

## Security & limits

Copies provide edit isolation without sandboxing. Run only trusted judges and mutators. Keep secrets out of inputs and logs because redaction can miss them.
Review the diff before promotion. See [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
