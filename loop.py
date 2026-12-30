import argparse
from datetime import datetime, timedelta, timezone
from contextlib import nullcontext, contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid

BOX = str(Path(__file__).resolve().with_name("blackbox.py"))
if not Path(BOX).is_file():
    BOX = shutil.which("blackbox.py") or BOX


def box_command():
    return [sys.executable, os.environ.get("LOOP_BLACKBOX_BIN", BOX)]


# Drop the rest of a credential-bearing line before truncating diagnostics.
CREDENTIAL = re.compile(
    r"(?i)(?:password|passwd|passphrase|token|api[_-]?key|access[_-]?key|"
    r"secret|authorization|auth|cookie|bearer|basic|digest)\b[\"']?\s*[:= \t].*"
    r"|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[\w.-]+"
    r"|://[^/\s@]+@")


def clean(message):
    masked = CREDENTIAL.sub("***", message.replace("\r", "\n"))
    return masked.encode(errors="replace")[-400:].decode(errors="ignore")


def diagnostic(prefix, message):
    # Preserve the stage even for verbose tools.
    budget = 400 - len(prefix.encode())
    return prefix + clean(message).encode()[-budget:].decode(errors="ignore")


def mask_output(value):
    if isinstance(value, list):
        return [mask_output(item) for item in value]
    if isinstance(value, dict):
        return {key: mask_output(item) for key, item in value.items()}
    if isinstance(value, str):
        return CREDENTIAL.sub("***", value)
    return value


def box(*args, payload=None):
    result = subprocess.run(
        [*box_command(), *args, "--json"],
        input=json.dumps(payload).encode(), capture_output=True, check=True, timeout=10)
    return json.loads(result.stdout)


def record(reason, **trace):
    ident = uuid.uuid4().hex
    try:
        result = box("record", "--kind", "loop", "--id", ident, "--state", "failed",
                     "--dedupe-seconds", "0", payload=dict(trace, reason=clean(reason)))
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("record")
        return ident
    except (OSError, ValueError, subprocess.SubprocessError):
        print("warning: blackbox record failed; continuing locally", file=sys.stderr)


def failure(stage, error):
    if isinstance(error, subprocess.TimeoutExpired):
        return f"{stage} timeout {error.timeout}s"
    if isinstance(error, subprocess.CalledProcessError):
        tail = clean((error.stderr or b"").decode(errors="replace").strip())
        return diagnostic(f"{stage} exit {error.returncode}: ", tail)
    if isinstance(error, ValueError) and not isinstance(error, (UnicodeError, json.JSONDecodeError)):
        return diagnostic(stage + " ", str(error) or "empty response")
    return f"{stage} {type(error).__name__}"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("unsupported entry")
        if path.is_file():
            files[str(path.relative_to(root))] = digest(path.read_bytes())
    return files


def execute(argv, cwd, prompt=b"", timeout=180, env=None):
    with subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True, env=env) as process:
        try:
            stdout, stderr = process.communicate(prompt, timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise
        result = subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
        result.check_returncode()
        return result


def video(path, ffmpeg="ffmpeg", timeout=180):
    if path.is_symlink() or path.suffix.lower() != ".mp4" or not path.is_file():
        raise ValueError("mp4")
    result = execute([ffmpeg, "-nostdin", "-i", str(path), "-map", "0:v:0",
                      "-vf", "freezedetect=n=-60dB:d=0.5", "-progress",
                      "pipe:1", "-f", "null", "-"], path.parent, timeout=timeout)
    progress = result.stdout.decode()
    times = re.findall(r"(?m)^out_time_us=(\d+)", progress)
    if not times:
        raise ValueError("duration")
    duration = int(times[-1]) / 1e6
    if duration <= 0 or "progress=end" not in progress:
        raise ValueError("duration")
    start = None
    frozen = 0
    last_end = 0
    for key, value in re.findall(r"freeze_(start|end): (\S+)", result.stderr.decode(errors="replace")):
        point = float(value)
        if not 0 <= point <= duration:
            raise ValueError("timestamp")
        if key == "start" and start is None and point >= last_end:
            start = point
        elif key == "end" and start is not None and point >= start:
            last_end = point
            frozen += point - start
            start = None
        else:
            raise ValueError("interval")
    if start is not None:
        frozen += duration - start
    return 1 - frozen / duration


def sample_luma(path, timeout):
    # Bound both decoding and matching work for this short-form gate.
    result = execute(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
                      "-map", "0:v:0", "-t", "60", "-vf",
                      "fps=12,scale=16:12:flags=area,format=gray",
                      "-f", "rawvideo", "pipe:1"], path.parent, timeout=timeout)
    size = 16 * 12
    return [result.stdout[i:i + size] for i in range(0, len(result.stdout), size)]


def frame_error(left, right):
    return sum(abs(a - b) for a, b in zip(left, right)) / len(left)


def contains_source_motion(source, rendered):
    # Five ordered samples spaced a quarter second apart span one second.
    # A match also needs visible change above the re-encoding error.
    for start in range(0, len(rendered) - 12, 3):
        output = rendered[start:start + 13:3]
        movement = max(frame_error(output[0], frame) for frame in output[1:])
        if movement < 2:
            continue
        tolerance = min(5, movement / 2)
        for offset in range(len(source) - 12):
            if all(frame_error(frame, source[offset + 3 * i]) <= tolerance
                   for i, frame in enumerate(output)):
                return True
    return False


def load_suite(path, root, target):
    if path.is_symlink() or not path.is_file():
        raise ValueError("suite must be a regular file")
    raw = path.read_bytes()
    suite = json.loads(raw)
    if not isinstance(suite, dict) or set(suite) != {"checks"}:
        raise ValueError("suite schema")
    checks = suite["checks"]
    if not isinstance(checks, list) or not checks:
        raise ValueError("empty suite")
    names = set()
    dependencies = {}
    for check in checks:
        if not isinstance(check, dict) or set(check) != {"name", "argv"}:
            raise ValueError("suite check schema")
        name, argv = check["name"], check["argv"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("empty or duplicate check name")
        names.add(name)
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
            raise ValueError("suite argv")
        if not Path(argv[0]).is_absolute():
            raise ValueError("use an absolute checker executable")
        for arg in argv:
            candidates = [arg]
            if "=" in arg:
                candidates.append(arg.split("=", 1)[1])
            for candidate in candidates:
                dep = Path(candidate)
                if dep.is_absolute():
                    path = dep.resolve()
                    if path.is_relative_to(root):
                        raise ValueError("use a relative path for checker inputs inside harness")
                    if str(path) not in dependencies and path.is_file():
                        dependencies[str(path)] = digest(path.read_bytes())
                elif ".." in dep.parts:
                    raise ValueError("relative checker path escapes harness")
                elif (root / dep).resolve() == root / target:
                    # A target can be a checker input, but must never be the checker code.
                    if dep.suffix in {".py", ".sh"}:
                        raise ValueError("checker cannot be the mutable target")
    return checks, digest(raw), dependencies


def tree_layout(root):
    return {str(p.relative_to(root)): [p.is_dir(), p.stat().st_mode & 0o7777]
            for p in root.rglob("*")}


def suite_grade(run, cfg, data):
    cfg["results"] = {}
    root = Path(cfg["root"])
    frozen = run / "v0"
    checks, sha, deps = load_suite(Path(cfg["suite"]), root, cfg["file"])
    if sha != cfg["suite_sha"] or deps != cfg["dependencies"]:
        raise ValueError("suite or checker changed")
    if frozen.is_symlink() or snapshot(frozen) != cfg["files"] or tree_layout(frozen) != cfg["layout"]:
        raise ValueError("harness snapshot changed")
    if (cfg.get("global_profile") or os.environ.get("LOOP_PROFILE_HOME")) and "AGENTS.md" in cfg["files"]:
        instructions = data if cfg["file"] == "AGENTS.md" else (frozen / "AGENTS.md").read_bytes()
        if len(instructions.decode().splitlines()) > 100:
            return False, None, "global AGENTS.md exceeds 100 lines"
    if len(data) > cfg["limit"]:
        return False, None, "bytes"
    results = cfg["results"]
    for check in checks:
        settings = dict(cfg, judge=check["argv"], explicit=True)
        passed, score, reason = grade_one(run, settings, data)
        results[check["name"]] = {"pass": passed, "score": score, "reason": reason}
    passed = all(row["pass"] for row in results.values())
    score = sum(row["score"] or 0 for row in results.values())
    if not math.isfinite(score):
        raise ValueError("nonfinite aggregate")
    reason = "all checks passed" if passed else ", ".join(
        name + ": " + row["reason"] for name, row in results.items() if not row["pass"])
    return passed, score, reason


def grade(run, cfg, data):
    if "suite" in cfg:
        return suite_grade(run, cfg, data)
    return grade_one(run, cfg, data)


def checker_environment(cfg, data):
    if "suite" in cfg and os.environ.get("LOOP_PROFILE_HOME"):
        from global_runtime import candidate_environment
        return candidate_environment(data, os.environ)
    return nullcontext(None)


def grade_one(run, cfg, data):
    if len(data) > cfg["limit"]:
        return False, None, "bytes"
    with tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) as tmp:
        work = Path(tmp) / "copy"
        shutil.copytree(run / "v0", work)
        target = work / cfg["file"]
        target.write_bytes(data)
        stage = "judge"
        try:
            clip = work / "result.mp4"
            if cfg["video"]:
                clip.unlink(missing_ok=True)
            with checker_environment(cfg, data) as env:
                raw = execute(cfg["judge"], work, timeout=cfg.get("timeout", 180), env=env).stdout.strip()
            if not raw and cfg.get("explicit"):
                raise ValueError("missing explicit result")
            result = json.loads(raw) if raw else {"pass": True, "score": 1}
            if not isinstance(result, dict) or not {"pass", "score"} <= result.keys():
                raise ValueError("schema")
            reason = result.get("reason", "")
            if not isinstance(reason, str):
                raise ValueError("reason")
            reason = clean(reason)
            score = result["score"]
            passed = result["pass"]
            if type(score) not in (float, int) or not math.isfinite(score) or type(passed) != bool:
                raise ValueError("schema")
            if target.read_bytes() != data or target.is_symlink():
                raise ValueError("modified")
            if cfg["video"]:
                stage = "video"
                motion = video(clip, timeout=cfg.get("timeout", 180))
                score *= motion
                if motion < cfg["motion"]:
                    return False, score, diagnostic("freeze: ", reason) if reason else "freeze"
                if passed and cfg.get("source_clip"):
                    stage = "source footage"
                    timeout = cfg.get("timeout", 180)
                    source = run / "v0" / cfg["source_clip"]
                    if not contains_source_motion(sample_luma(source, timeout),
                                                  sample_luma(clip, timeout)):
                        return False, 0, "no matching second of moving source footage"
            return passed, score, reason or ("pass" if passed else "judge")
        except (ValueError, KeyError, IndexError, TypeError, OverflowError,
                OSError, subprocess.SubprocessError) as error:
            return False, None, failure(stage, error)


def log_row(feedback, version, passed, score, reason, size, cfg=None):
    row = dict(version=version, passed=passed, score=score, reason=clean(reason), size=size)
    strict = cfg is not None and "suite" in cfg
    if strict:
        row["checks"] = cfg.get("results", {}).copy()
    if not passed:
        details = {"checks": row["checks"]} if strict else {}
        row["incident"] = record(row["reason"], version=version, score=score, size=size, **details)
        if strict:
            if not row["incident"]:
                raise ValueError("mandatory blackbox write failed")
            incident = box("show", row["incident"])
            if not isinstance(incident, dict) or incident.get("id") != row["incident"]:
                raise ValueError("mandatory blackbox readback failed")
            row["evidence"] = clean(incident["reason"])
    feedback.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)


def evolve(args):
    if args.root.is_symlink():
        raise ValueError("link")
    root = args.root.resolve(strict=True)
    if Path(tempfile.gettempdir()).resolve().is_relative_to(root) or not root.is_dir():
        raise ValueError("use a dedicated folder")
    if not args.suite and os.environ.get("LOOP_STRICT_ONLY") == "1":
        raise ValueError("strict run requires --suite")
    if bool(args.suite) == bool(args.judge):
        raise ValueError("specify exactly one of --suite or --judge")
    ensure_dedicated(root)
    files = snapshot(root)
    if (args.timeout < 1 or args.file not in files
            or args.rounds < 0 or (args.limit is not None and args.limit < 1) or not 0 <= args.motion <= 1):
        raise ValueError("arguments")
    if args.source_clip and (args.preset != "video-harness" or args.source_clip not in files
                             or args.source_clip in {args.file, "result.mp4"}):
        raise ValueError("source clip must be a separate harness input for video-harness")
    run = Path(tempfile.mkdtemp(prefix="self-improve-", dir=tempfile.gettempdir()))
    print(run, flush=True)
    shutil.copytree(root, run / "v0")
    if snapshot(run / "v0") != files:
        raise ValueError("changed")
    cfg = dict(root=str(root), files=files, file=args.file, judge=args.judge,
               timeout=args.timeout, limit=args.limit or 11264, video=args.preset == "video-harness", motion=args.motion)
    if args.source_clip:
        cfg["source_clip"] = args.source_clip
    if args.suite:
        _, sha, dependencies = load_suite(args.suite, root, args.file)
        cfg.update(suite=str(args.suite.absolute()), suite_sha=sha, dependencies=dependencies,
                   global_profile=bool(os.environ.get("LOOP_PROFILE_HOME")),
                   layout=tree_layout(root))
        if cfg["layout"] != tree_layout(run / "v0"):
            raise ValueError("changed layout")
        if args.limit is None:
            cfg["limit"] = max(11264, len((root / args.file).read_bytes()))
    parent = (run / "v0" / args.file).read_bytes()
    best = None
    feedback = []
    for i in range(args.rounds + 1):
        candidate = parent
        if i:
            prompt = ("Return only revised instruction text. Preserve constraints, improve "
                      "failed behavior and compress. UTF8 byte limit %d. History %s\n" %
                      (cfg["limit"], json.dumps(feedback[-6:]))).encode() + parent
            if args.suite:
                prompt = ("Reflect on the recorded failed checks and their evidence. Preserve passing "
                          "behaviors and constraints, mutate the instruction and compress redundancy. "
                          "Return only the complete candidate. Up to %d bytes; global AGENTS.md max "
                          "100 lines when targeting the global file. Recent evaluations: %s\n" %
                          (cfg["limit"], json.dumps(feedback[-6:], ensure_ascii=False))).encode() + parent
            try:
                # A strict mutator works against the complete winning harness, without
                # sharing its writable working directory with the baseline or receipts.
                scratch = tempfile.TemporaryDirectory(dir=tempfile.gettempdir()) if args.suite else nullcontext(None)
                with scratch as tmp, checker_environment(cfg, parent) as env:
                    workspace = run
                    if args.suite:
                        workspace = Path(tmp) / "copy"
                        shutil.copytree(run / "v0", workspace)
                        (workspace / args.file).write_bytes(parent)
                    if args.mutator:
                        candidate = execute([args.mutator], workspace, prompt, args.timeout, env=env).stdout
                    else:
                        output = run / ("answer%d" % i)
                        execute(["codex", "exec", *(["-m", args.model] if args.model else []), "--effort", args.effort,
                                 "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                                 "-o", str(output), "-"], workspace, prompt, args.timeout, env=env)
                        candidate = output.read_bytes()
                if not candidate.strip():
                    raise ValueError()
                candidate.decode()
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                cfg["results"] = {}
                log_row(feedback, i, False, None, failure("mutation", error), 0, cfg)
                continue
            (run / ("v%d.txt" % i)).write_bytes(candidate)
        passed, score, reason = grade(run, cfg, candidate)
        log_row(feedback, i, passed, score, reason, len(candidate), cfg)
        rank = (passed, score, -len(candidate))
        if score is not None and (best is None or rank > best):
            best = rank
            parent = candidate
            cfg.update(version=i, sha=digest(candidate), score=score)
            if args.suite:
                cfg["winning_checks"] = {name: (r["pass"], r["score"]) for name, r in cfg["results"].items()}
    (run / "history.json").write_text(json.dumps(feedback))
    if best and best[0] and cfg["version"]:
        (run / "winner.json").write_text(json.dumps(cfg))
        return 0
    return 1


def same_path(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def ensure_dedicated(root, target=None):
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    for directory in (home, codex):
        if any(same_path(root, guard) for guard in [directory, *directory.parents]):
            raise ValueError("use a dedicated harness, not live account data")
        if target is not None and same_path(target, directory / "AGENTS.md"):
            raise ValueError("use a dedicated harness, not live account data")


def promote(run):
    if run.is_symlink() or (run / "winner.json").is_symlink():
        raise ValueError("link")
    cfg = json.loads((run / "winner.json").read_text())
    if not cfg.get("suite") and os.environ.get("LOOP_STRICT_ONLY") == "1":
        raise ValueError("strict promotion requires a suite")
    root = Path(cfg["root"])
    ensure_dedicated(root)
    if root.is_symlink():
        raise ValueError("link")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        promote_locked(run, cfg, root)
    finally:
        os.close(fd)


def promote_locked(run, cfg, root):
    name = cfg["file"]
    ensure_dedicated(root, root / name)
    candidate = run / ("v%d.txt" % cfg["version"])
    if candidate.is_symlink() or (run / "v0").is_symlink():
        raise ValueError("link")
    data = candidate.read_bytes()
    if name not in cfg["files"] or digest(data) != cfg["sha"] or snapshot(run / "v0") != cfg["files"]:
        raise ValueError("integrity")
    if (root.is_symlink() or snapshot(root) != cfg["files"] or
            ("suite" in cfg and tree_layout(root) != cfg["layout"])):
        raise ValueError("source drift")
    passed, score, reason = grade(run, cfg, data)
    stable = True
    if "suite" in cfg:
        stable = {k: [v["pass"], v["score"]] for k, v in cfg["results"].items()} == cfg["winning_checks"]
        receipt = dict(sha=cfg["sha"], checks=cfg["results"], score=score,
                       passed=passed and score == cfg["score"] and stable, promoted=False)
        write_receipt(run / "recheck.json", receipt)
    if not passed or score != cfg["score"] or not stable:
        incident = record("recheck", gate=clean(reason), checks=cfg.get("results", {}))
        if "suite" in cfg and not incident:
            raise ValueError("mandatory blackbox write failed on recheck")
        raise ValueError(diagnostic("recheck: ", reason))
    if (root.is_symlink() or snapshot(root) != cfg["files"] or
            ("suite" in cfg and tree_layout(root) != cfg["layout"])):
        raise ValueError("source drift")
    path = root / name
    backup = path.with_name(path.name + ".bak")
    if "suite" in cfg and (backup.exists() or backup.is_symlink()):
        backup = path.with_name(path.name + ".bak-" + uuid.uuid4().hex)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "new"
        staged.write_bytes(data)
        shutil.copymode(path, staged)
        original = Path(tmp) / "original"
        shutil.copy(path, original)
        os.link(original, backup)
        if digest(backup.read_bytes()) != cfg["files"][name] or digest(path.read_bytes()) != cfg["files"][name]:
            raise ValueError("backup or source changed")
        os.replace(staged, path)
    if "suite" in cfg:
        receipt.update(promoted=True, backup=str(backup), backup_sha=cfg["files"][name])
        write_receipt(run / "recheck.json", receipt)


def write_receipt(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(payload, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


ROUTES = {
    "design": ("EGM", "before a large design change (once)", "/egm"),
    "prompt_edit": ("Promptfoo", "after editing instructions, routing, skills or prompts",
                    "promptfoo eval -c promptfooconfig.yaml"),
    "pr_deploy": ("Contract", "PR or deploy check", "node scripts/contract-check.mjs"),
    "weekly": ("Retired", "weekly cleanup or explicit pruning",
               "prune resolved suite entries and cite the closing incident ID"),
}


STATES = ("executed", "passed", "failed", "skipped")


def blackbox_base():
    return Path(os.getenv("LOOP_BLACKBOX_DIR", "~/.local/state/self-improve-loop/blackbox")).expanduser()


def route_dir():
    return Path(os.getenv("LOOP_ROUTE_DIR", blackbox_base() / "routes"))


def row_matches(row, query):
    if not query:
        return False
    fields = [str(row.get(key, "")).casefold() for key in ("id", "kind", "summary")]
    if any(query.casefold() in field for field in fields):
        return True
    tokens = [word.casefold() for word in query.split() if len(word) >= 2]
    combined = " ".join(fields)
    return bool(tokens) and all(token in combined for token in tokens)


def prior_count(event, query):
    if not query and event != "failure":
        return 0
    now = datetime.now(timezone.utc)
    count = 0
    loop_failures = 0
    try:
        with (blackbox_base() / "index.jsonl").open("rb") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    at = datetime.fromisoformat(row["at"].replace("Z", "+00:00"))
                    if not now - timedelta(days=7) <= at <= now:
                        continue
                except (ValueError, TypeError, AttributeError, KeyError):
                    continue
                if str(row.get("state")).casefold() in ("pass", "passed", "ok", "success"):
                    continue
                if row.get("kind") == "loop":
                    loop_failures += 1
                if row_matches(row, query):
                    count += 1
    except OSError:
        return 0
    if event == "failure" and count == 0:
        return loop_failures
    return count


def save_route(entry):
    folder = route_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path = Path(tmp) / "record"
        path.write_text(json.dumps(entry, ensure_ascii=False))
        path.chmod(0o600)
        path.replace(folder / (entry["id"] + ".json"))


def latest_route(event=None):
    records = (json.loads(path.read_text()) for path in route_dir().glob("*.json"))
    if event is not None:
        records = (row for row in records if row.get("event") == event)
    return max(records, key=lambda row: row["at"], default=None)


def update_result(tools, name, state, inline=False, required=()):
    if name not in tools or state not in STATES:
        raise ValueError("unknown tool or state")
    if state == "skipped" and name in required:
        raise ValueError(f"{name} is required and cannot be skipped")
    row = tools[name]
    if row["state"] == "skipped" or (inline and row["state"] != "selected"):
        raise ValueError(f"{name} is not selected")
    row.update(state=state, auto_run=False)


@contextmanager
def closing_fd(fd):
    try:
        yield fd
    finally:
        os.close(fd)


def result(args):
    if not re.fullmatch("[0-9a-f]{32}", args.route_id):
        raise ValueError("invalid route id")
    path = route_dir() / (args.route_id + ".json")
    if not path.exists():
        raise ValueError(f"route record not found: {args.route_id}")
    # The record inode changes on atomic replacement, so lock the stable directory.
    with closing_fd(os.open(route_dir(), os.O_RDONLY)) as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            entry = json.loads(path.read_text())
        except FileNotFoundError:
            raise ValueError(f"route record not found: {args.route_id}") from None
        if not isinstance(entry, dict) or not {"id", "tools", "required"} <= entry.keys():
            raise ValueError("route record is missing required fields")
        update_result(entry["tools"], args.tool, args.state, required=entry["required"])
        if args.note is not None:
            entry["tools"][args.tool]["note"] = clean(args.note)
        save_route(entry)
    print(json.dumps(entry, ensure_ascii=False))


def route(args):
    event = args.event
    if args.candidate is not None:
        if event != "prompt_edit":
            raise ValueError("--candidate requires --event prompt_edit")
        if not re.fullmatch("[0-9a-f]{64}", args.candidate):
            raise ValueError("--candidate requires 64 lowercase hex digits")
    folder = route_dir()
    if folder.exists() and not folder.is_dir():
        raise ValueError(f"route directory is not a directory: {folder}")
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=folder):
            pass
    except OSError as error:
        raise ValueError(f"route directory is not writable: {folder}") from error

    args.query = clean(args.query.strip())
    current = int(event == "failure")
    source = "explicit"
    prior = None
    evidence = ""
    if args.repeat is None:
        source = "auto"
        prior = prior_count(event, args.query)
        args.repeat = prior + current
        evidence = f"auto: prior={prior} + current {current}, "
    for spec in args.result:
        name, _, state = spec.partition("=")
        if name != "GEPA" and (event not in ROUTES or ROUTES[event][0] != name):
            raise ValueError("tool is not selected")
        if state not in STATES:
            raise ValueError("invalid state")
    results = {}

    def decide(name, fire, reason, command=""):
        results[name] = dict(state="selected" if fire else "skipped", reason=reason,
                             command=command, auto_run=False)

    for trigger, (name, reason, command) in ROUTES.items():
        decide(name, event == trigger, reason if event == trigger else f"{trigger} only",
               command if event == trigger else "")
    fire = args.repeat >= 2 or (args.agents_lines is not None and args.agents_lines >= 90)
    gepa = 'self-improve-loop run "$ROOT" --suite "$SUITE"'
    decide("GEPA", fire, f"repeat={args.repeat} ({evidence}≥2) or agents_lines={args.agents_lines} (≥90)",
           gepa if fire else "")
    required = [name for name, row in results.items()
                if name != "Blackbox" and row["state"] == "selected"]
    for spec in args.result:
        update_result(results, *spec.split("=", 1), inline=True, required=required)

    incident_id = None
    lookup = event == "pre_edit"
    if lookup or event == "failure":
        command = shlex.join(box_command())
        try:
            if lookup:
                command += " last --n 10 --json"
                rows = mask_output(box("last", "--n", "10"))
                fields = ("id", "kind", "summary")
                matches = [{k: row.get(k, "") for k in fields} for row in rows
                           if row_matches(row, args.query)]
                decide("Blackbox", True, f"lookup {len(matches)} match(es) " + (json.dumps(matches, ensure_ascii=False) if args.query else "empty query matches nothing"), command)
            else:
                payload = dict(reason=args.query or "failure", repeat=args.repeat)
                options = ["record", "--kind", "loop", "--state", "failed", "--dedupe-seconds", "0"]
                command = f"printf %s {shlex.quote(json.dumps(payload, ensure_ascii=False))} | {command} {shlex.join(options)} --json"
                if args.apply:
                    response = box(*options, payload=payload)
                    if response.get("ok") is not True:
                        raise ValueError()
                    incident_id = response.get("id")
                decide("Blackbox", True, "failure recorded" if args.apply else "failure record dry-run", command)
            if lookup or args.apply:
                results["Blackbox"].update(state="executed", auto_run=True)
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            decide("Blackbox", True, "warning: call failed", command)
            results["Blackbox"].update(state="failed", auto_run=True)
    else:
        decide("Blackbox", False, "only for failure or pre_edit")
    ident = uuid.uuid4().hex
    entry = dict(id=ident, at=datetime.now(timezone.utc).isoformat(), event=event,
                 candidate_sha256=args.candidate, query=args.query, repeat=args.repeat, repeat_source=source,
                 repeat_prior=prior, tools=results, required=required)
    try:
        save_route(entry)
    except (OSError, ValueError) as error:
        if incident_id:
            raise ValueError(f"failure recorded as {incident_id} but route ledger write failed: {error}") from error
        raise
    if event == "failure" and args.apply and results["Blackbox"]["state"] == "failed":
        raise ValueError("failure record failed")
    if args.json:
        entry["results"] = entry.pop("tools")
        print(json.dumps(dict(vars(args), route_id=ident, **entry), ensure_ascii=False))
    else:
        print(f"route_id={ident} · result {ident} TOOL STATE")
        for name, row in results.items():
            hint = " advisory only (not executed)" if row["state"] == "selected" else ""
            print(f'{name} {row["state"]}{hint} {row["reason"]} {row["command"]}'.rstrip())


def non_negative(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return value


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True, dest="command")
    run = commands.add_parser("run")
    run.add_argument("root", type=Path)
    run.add_argument("--file", default="AGENTS.md")
    run.add_argument("--preset", choices=["agents-md", "video-harness"], default="agents-md")
    run.add_argument("--source-clip", help="require one matching second from this harness-relative source clip")
    run.add_argument("--motion", type=float, default=0.9)
    run.add_argument("--timeout", type=int, default=180)
    run.add_argument("--limit", type=int)
    run.add_argument("--rounds", type=int, default=4)
    run.add_argument("--model")
    run.add_argument("--effort", default="medium")
    run.add_argument("--mutator")
    run.add_argument("--suite", type=Path, help="JSON suite of named objective checks")
    run.add_argument("--judge", nargs=argparse.REMAINDER)
    commands.add_parser("promote").add_argument("run", type=Path)
    commands.add_parser("last").add_argument("--n", type=non_negative, default=5)
    commands.add_parser("show").add_argument("id")
    switch = commands.add_parser("route")
    switch.add_argument("--event", required=True, choices=["failure", "pre_edit", *ROUTES])
    switch.add_argument("--candidate", help="SHA-256 of the staged prompt_edit candidate")
    switch.add_argument("--repeat", type=non_negative)
    switch.add_argument("--result", action="append", default=[])
    report = commands.add_parser("result")
    report.add_argument("route_id")
    report.add_argument("tool")
    report.add_argument("state", choices=STATES)
    report.add_argument("--note")
    switch.add_argument("--agents-lines", type=non_negative)
    switch.add_argument("--query", default="")
    switch.add_argument("--apply", action="store_true")
    switch.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.command == "result":
        return result(args)
    if args.command == "route":
        return route(args)
    if args.command == "run":
        return evolve(args)
    if args.command == "promote":
        promote(args.run)
    elif args.command == "last":
        print(json.dumps(mask_output(box("last", "--n", str(args.n))), ensure_ascii=False))
    else:
        print(json.dumps(mask_output(box("show", args.id)), ensure_ascii=False))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        if isinstance(error, FileExistsError):
            raise SystemExit("backup or destination exists")
        raise SystemExit(failure("loop", error))
