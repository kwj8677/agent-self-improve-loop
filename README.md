# agent-self-improve-loop

[![CI](.github/ci.svg)](.github/workflows/ci.yml) [![MIT](.github/license.svg)](LICENSE) [![Python](.github/python.svg)](loop.py)

Evolve short agent instructions against a command-line gate and install the best passing revision. [한국어](README.ko.md)

    file → v0 → temporary copy → grader → redacted history
                  ↑                         ↓
                  └──── proposal ← external mutator
    winning PASS → fresh check → exclusive backup → atomic replacement

```mermaid
flowchart LR
  A[Source] --> B[v0]
  B --> C[Fresh copy]
  C --> D[Grader]
  D --> E[History]
  E --> F[Mutator]
  F --> C
  E --> G{Passing leader?}
  G -->|yes| H[Digest and recheck]
  H --> I[Backup and replace]
```

## Repository map

|File|Role|
|---|---|
|[loop.py](loop.py)|CLI, ranking and safe writes|
|[test_loop.py](test_loop.py)|Subprocess regression suite|
|[demo.sh](demo.sh)|Disposable experiment|
|examples/agents-md/{AGENTS.md,grade.py,propose.py}|Seed, rule checker and compressor|
|examples/freezedetect/grade.py|Video gate|
|[Architecture](docs/architecture.md)|Persistence and crash boundaries|
|[CI](.github/workflows/ci.yml)|Python 3.9 / 3.12|
|[SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md)|Threats and releases|

## Quickstart

Use Linux and Python 3.9 or later. CI checks Python 3.9 and 3.12. Clone the repository or extract a release archive and run `loop.py` directly. It uses only the standard library and needs no package installation.

```sh
git clone https://github.com/kwj8677/agent-self-improve-loop.git
cd agent-self-improve-loop
python3 loop.py --version
sh demo.sh
```

```text
{"event": "init", "version": "v0"}
{"event": "eval", "version": "v0", "parent": null, "passed": false, "digest": "f381b613d66eb41571cee93151b0591a4067600977337e32c21e4d21140d2bfe", "score": 1, "bytes": 24, "reason": "exit=0 Missing Run tests."}
{"event": "eval", "version": "v1", "parent": "v0", "passed": true, "digest": "41a6ab82a7b93c79509151a232faabdbb953e7019cf1d641efc6917212e4e760", "score": 2, "bytes": 23, "reason": "exit=0 OK"}
{"event": "eval", "version": "v2", "parent": "v1", "passed": true, "digest": "41a6ab82a7b93c79509151a232faabdbb953e7019cf1d641efc6917212e4e760", "score": 2, "bytes": 23, "reason": "exit=0 OK"}
{"event": "promote", "version": "v1"}
Be concise.
Run tests.
```

### Offline case

This offline case uses synthetic instructions and a deterministic rule check. The seed fails for a missing rule. The mutator adds that rule and removes a duplicate. Both proposals pass with the same score and byte count, so the earlier proposal wins. Promotion rechecks it and writes a backup before replacing the disposable copy. The example measures rule compliance and size.

## CLI

```sh
work=$(mktemp -d)
cp examples/agents-md/*.* "$work/"
f="$work/AGENTS.md"
python3 loop.py init "$f" --grader 'python3 grade.py' --mutator 'python3 propose.py' --limit 11264 --timeout 10
python3 loop.py eval "$f" || test "$?" = 1
python3 loop.py mutate "$f" --rounds 1
python3 loop.py status "$f"
python3 loop.py promote "$f"
```

Use a fresh project copy and one UTF-8 target per directory. The numbers above are defaults. All take positive integers. Use --help at either level.

- init requires --grader and stores optional --mutator. Limit counts bytes including line endings. Timeout applies separately to each plugin in seconds.
- eval always grades v0. mutate needs an evaluation and a configured command. Each round takes the current leader as parent.
- status prints all events then leader (null before evaluation). Latest grade per version wins over earlier observations. Rank by PASS, higher score, fewer bytes, then earlier insertion.
- promote may select v0 itself. Exit 0 means success, 1 means last grade failed even if an earlier round passed, 2 means usage, state, mutation or promotion error.

```text
.loop.lock                 flock
.loop/config               JSON (file, grader, mutator, limit, timeout, action)
.loop/v0                   original
.loop/v1 ...               proposals
.loop/history.jsonl        init / eval / error / blocked / promote
```

## Plugin contract

```text
grader stdin  {"text": string}
mutator stdin {"text": string, "history": object[], "limit": integer, "goal": string}
grader stdout {"pass": boolean, "score": finite number, "reason": string}
```

Commands use shlex splitting without shell expansion. Each starts in a new copy of the target directory without .git, .loop, *.bak or symlinks. The target contains the input text. History holds up to ten recent events including version, parent, bytes, digest, passed, score and masked reason for evaluations.

Only the final stdout line counts. Require zero exit and literal true. Invalid JSON, missing fields or timeout fail with null score. A mutator must exit zero and emit only nonblank replacement text. Its trailing newline counts. Oversize output stays on disk and fails before grading. Mutation errors stop the run.

grade.py

```python
import json, sys
ok = "Run tests." in json.load(sys.stdin)["text"]
print(json.dumps({"pass": ok, "score": int(ok), "reason": "test rule"}))
```

propose.py

```python
import json, sys
request = json.load(sys.stdin)
print(request["text"].strip() + "\nRun tests.")
```

## Recovery

|Condition and outcome|After review|
|---|---|
|Source drift blocks install|`diff .loop/v0 "$f"`|
|Digest mismatch blocks install|`mv .loop "$review/state"`|
|Failed recheck or score drift blocks install|`python3 loop.py status "$f"`|
|Existing backup blocks overwrite|`mv -i "$f.bak" "$review/original.bak"`|
|Malformed grade fails evaluation|`python3 loop.py eval "$f"`|
|Rollback after promotion|`cp "$f.bak" "$f"`|

Run recovery commands inside the target directory with f=AGENTS.md. Before moving evidence, set `review` to a new private directory outside the project. Initialize again after moving state.

## Security / 보안

Run only commands you have reviewed, in a disposable project. The temporary copy isolates relative writes. Plugins run with your OS permissions and retain access to the environment, network, and absolute paths. Keep secrets out of the project and commands. Trust local state and keep external editors idle during promotion. Single-leader search can stall. [Security](SECURITY.md)

## Video

```sh
python3 examples/freezedetect/grade.py demo.mp4
ffmpeg -nostdin -i demo.mp4 -an -vf freezedetect=n=-60dB:d=2 -f null -
```

Missing input argument or missing ffmpeg prints SKIP and exits 1. A freeze_start marker at the two-second threshold fails even with exit zero. Decoder failure rejects the file. Only stubs tested. This checks fixed media independently of instruction text.
