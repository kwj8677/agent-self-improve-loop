# agent-self-improve-loop

![Python](https://img.shields.io/badge/Python-3.9%2B-blue) ![License](https://img.shields.io/badge/license-MIT-green)

Evolve short agent instructions against a command-line gate and install the best passing revision. [한국어](README.ko.md)

    file → v0 → temporary copy → grader → redacted history
                  ↑                         ↓
                  └──── proposal ← external mutator
    winning PASS → fresh check → exclusive backup → atomic replacement

## 30-second demo

Run from the checkout on Linux with Python 3.9+ and no packages.
The offline mutator reads the missing rule from feedback and removes duplicates.

```sh
sh demo.sh
python3 -m unittest -v
```

Actual demo output (excerpt):

```text
{"event": "promote", "version": "v1"}
Be concise.
Run tests.
```

## CLI

```sh
file=examples/agents-md/AGENTS.md
python3 loop.py init "$file" --grader 'python3 grade.py' --mutator 'python3 propose.py'
python3 loop.py eval "$file" || test "$?" = 1
python3 loop.py mutate "$file" --rounds 2
python3 loop.py status "$file"
python3 loop.py promote "$file"
```

One UTF-8 target per directory. Use a fresh copy for each experiment.

|Command with FILE|Behavior|
|---|---|
|init --grader CMD [--mutator CMD]|Snapshot v0, set --limit 11264 bytes and --timeout 10 seconds per command by default|
|eval|Grade v0|
|mutate --rounds N|Propose and grade N times (default 1). Prefer PASS, higher score, then fewer bytes|
|status|Replay .loop/history.jsonl and show leader|
|promote|Require matching digest, PASS and identical score on rerun|

Use --help at either level. Exit 0 means success, 1 means last evaluation failed, 2 means usage, state or proposal error.

## Plugin contract

Commands use shell-like quoting without shell expansion in a fresh directory copy excluding .git, .loop, symlinks and backups. Graders read the candidate at its original name. Only exit zero plus literal true passes. End stdout with one JSON line containing a finite numeric score and string reason:

```json
{"pass":false,"score":1,"reason":"Missing Run tests."}
```

Mutators read stdin JSON with text, history (last ten events), limit and goal. Return only complete UTF-8 replacement text on stdout and exit zero. Over-budget proposals fail before grading.

|Action|Effect|
|---|---|
|Fail or changed source|Keep original|
|Promote|Create FILE.bak exclusively, then replace FILE|
|Rollback|Run `cp "$file.bak" "$file"`|

## Limits

Trust both plugins and local state. Copies isolate relative writes only. Processes inherit environment, network and host access. Keep secrets out of inputs. Reason masking is heuristic and raw snapshots are private local files. Use small projects and bounded output. Advisory locks coordinate CLI runs only. This single-leader search can stall.

Run `python3 examples/freezedetect/grade.py` for a failing SKIP or append a video path to reject freezes of two seconds or longer. Real video unverified. This standalone media gate needs an adapter to link instructions to video generation.
