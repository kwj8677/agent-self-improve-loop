"""Improve the current global instructions against an unchanged, complete project harness."""
import argparse
from contextlib import contextmanager
import datetime
import fcntl
import math
import re
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import loop
from global_runtime import behavior_digest, copy_behavior

ENGINE = Path(__file__).resolve().with_name("loop.py")


@contextmanager
def promotion_lock(home):
    with (home / ".self-improve-loop.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def store(home):
    path = home
    for name in ("backups", "self-improve-loop", "candidates"):
        path /= name
        if path.is_symlink():
            raise ValueError("redirected candidate store")
    return path


def verify_live(home, meta, candidate):
    target = home / "AGENTS.md"
    if (meta["home"] != str(home) or meta["target"] != str(target)
            or target.is_symlink() or os.path.lexists(home / "AGENTS.override.md")):
        raise ValueError("global instructions redirected or overridden")
    baseline = target.read_bytes()
    if loop.digest(baseline) != meta["baseline_sha256"] or len(baseline) != meta["baseline_bytes"]:
        raise ValueError("global instructions changed")
    if behavior_digest(home) != meta["profile_digest"]:
        raise ValueError("Codex behavior profile changed")
    harness = Path(meta["harness"])
    loop.ensure_dedicated(harness)
    suite = Path(meta["suite"])
    if (harness.resolve(strict=True) != harness or not harness.is_dir()
            or suite.resolve(strict=True) != suite or harness.is_relative_to(home)
            or home.is_relative_to(harness) or loop.snapshot(harness) != meta["manifest"]
            or loop.tree_layout(harness) != meta["layout"]):
        raise ValueError("harness or suite changed")
    checks, sha, dependencies = loop.load_suite(suite, harness, "AGENTS.md")
    if sha != meta["suite_sha256"] or dependencies != meta["dependencies"]:
        raise ValueError("suite or checker changed")
    if not candidate.strip() or not 1 <= len(candidate.decode().splitlines()) <= 100:
        raise ValueError("global AGENTS.md must contain 1 to 100 lines")
    if loop.digest(candidate) != meta["sha256"]:
        raise ValueError("candidate mismatch")
    results = meta["checks"]
    if meta["passed"] is not True or set(results) != {c["name"] for c in checks}:
        raise ValueError("incomplete recheck")
    for row in results.values():
        if row["pass"] is not True or type(row["score"]) not in (float, int) or not math.isfinite(row["score"]):
            raise ValueError("invalid recheck")
    if type(meta["score"]) not in (float, int) or sum(row["score"] for row in results.values()) != meta["score"]:
        raise ValueError("score mismatch")
    return baseline


def install_winner(home, target, candidate, meta):
    with promotion_lock(home):
        baseline = verify_live(home, meta, candidate)
        backups = store(home).parent
        backups.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=home) as td:
            staged = Path(td) / "winner"
            with staged.open("xb") as handle:
                handle.write(candidate)
                handle.flush()
                os.fsync(handle.fileno())
            shutil.copymode(target, staged)
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            backup = backups / ("AGENTS.md." + stamp + "." + loop.digest(baseline)[:12])
            with backup.open("xb") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(baseline)
                handle.flush()
                os.fsync(handle.fileno())
            sync_directory(backups)
            if backup.read_bytes() != baseline:
                raise ValueError("backup differs from original")
            try:
                verify_live(home, meta, candidate)
            except Exception:
                backup.unlink()
                sync_directory(backups)
                raise
            os.replace(staged, target)
            sync_directory(home)
            if target.read_bytes() != candidate:
                raise ValueError("installed bytes differ")
        return backup


def promote(home):
    parser = argparse.ArgumentParser(prog="self-improve-loop promote", allow_abbrev=False)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args(sys.argv[2:])
    if not re.fullmatch("[0-9a-f]{64}", args.sha256):
        parser.error("expected a full lowercase SHA-256")
    directory = args.candidate or store(home) / args.sha256
    data = directory / "AGENTS.md"
    metadata = directory / "candidate.json"
    if directory.is_symlink() or data.is_symlink() or metadata.is_symlink():
        raise ValueError("redirected candidate")
    meta = json.loads(metadata.read_text())
    candidate = data.read_bytes()
    if meta["sha256"] != args.sha256 or loop.digest(candidate) != args.sha256:
        raise ValueError("approval hash mismatch")
    target = home / "AGENTS.md"
    try:
        latest = loop.latest_route("prompt_edit")
    except (KeyError, TypeError):
        raise ValueError("route record has no valid timestamp") from None
    if latest is None:
        raise ValueError("no route record — self-improve-loop route --event prompt_edit then result <id> <Tool> passed")

    def parse_timestamp(value, error):
        try:
            timestamp = datetime.datetime.fromisoformat(value)
        except (TypeError, ValueError):
            raise ValueError(error) from None
        if timestamp.tzinfo is None:
            raise ValueError(error)
        return timestamp

    created_at = parse_timestamp(meta.get("created_at"), "candidate metadata has no valid created_at")
    routed_at = parse_timestamp(latest.get("at"), "route record has no valid timestamp")
    if routed_at < created_at:
        raise ValueError("prompt_edit route record predates the candidate — re-route with --event prompt_edit after staging")

    rec = latest.get("candidate_sha256")
    if not isinstance(rec, str) or not re.fullmatch("[0-9a-f]{64}", rec):
        raise ValueError("prompt_edit route record is not bound to a candidate — route --event prompt_edit --candidate <sha256>")
    if rec != args.sha256:
        raise ValueError("prompt_edit route record is bound to another candidate — re-route with --candidate <sha256>")

    required = latest.get("required")
    if not isinstance(required, list) or not required:
        raise ValueError("prompt_edit route record has no required checks")
    tools = latest.get("tools")
    if not isinstance(tools, dict):
        raise ValueError("prompt_edit route record has invalid tools")

    lines = len(candidate.decode().splitlines())
    policy = ["Promptfoo"]
    repeat = latest.get("repeat")
    if type(repeat) is not int or repeat < 0:
        raise ValueError("prompt_edit route record has invalid repeat")
    if lines >= 90 or repeat >= 2:
        policy.append("GEPA")

    pending = []
    for name in policy:
        if name not in required:
            if name == "GEPA" and lines >= 90:
                pending.append(f"GEPA required for {lines}-line candidate — route --event prompt_edit "
                               f"--agents-lines {lines} then record GEPA passed")
            else:
                pending.append(f"{name} not required by route record")
    for name in required:
        if not isinstance(name, str):
            raise ValueError("invalid required check name")
        if not isinstance(tools.get(name), dict):
            pending.append(f"{name} missing")
    for name, row in tools.items():
        if name in policy and name not in required:
            continue
        if not isinstance(row, dict):
            if name not in required:
                pending.append(f"{name} missing")
            continue
        state = row.get("state", "missing")
        if state == "passed":
            continue
        if name not in required and (state == "skipped" or
                                     (name == "Blackbox" and state == "executed")):
            continue
        pending.append(f'{name} {state} {row.get("command", "")}')
    if pending:
        raise ValueError("pending checks " + " / ".join(pending))
    backup = install_winner(home, target, candidate, meta)
    print(json.dumps(dict(applied=str(target), backup=str(backup), sha256=args.sha256,
                          harness_files=len(meta["manifest"]))))
    return 0


def main():
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
    if sys.argv[1:2] == ["promote"]:
        return promote(home)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("harness", type=Path)
    parser.add_argument("--suite", required=True, type=Path)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--model")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--mutator", type=Path)
    args = parser.parse_args()
    target = home / "AGENTS.md"
    project = args.harness.resolve(strict=True)
    loop.ensure_dedicated(project)
    if args.harness.is_symlink() or not project.is_dir() or loop.same_path(project, home) or project in home.parents or home in project.parents:
        parser.error("select a dedicated project harness outside CODEX_HOME")
    if target.is_symlink() or (home / "AGENTS.override.md").exists():
        parser.error("global instructions are redirected or overridden")
    baseline = target.read_bytes()
    if args.suite.is_symlink() or project in (Path(tempfile.gettempdir()).resolve(), *Path(tempfile.gettempdir()).resolve().parents):
        parser.error("use a regular suite and a dedicated harness outside the staging parent")
    suite = args.suite.resolve(strict=True)
    # Reject absolute grader inputs pointing at the live project. Its clone is harness/.
    _, suite_sha, dependencies = loop.load_suite(suite, project, "AGENTS.md")
    manifest = loop.snapshot(project)
    layout = loop.tree_layout(project)
    with tempfile.TemporaryDirectory(prefix="self-improve-global-") as td:
        runtime = Path(td) / "runtime"
        runtime.mkdir(mode=0o700)
        profile_digest = behavior_digest(home)
        copy_behavior(home, runtime)
        if behavior_digest(runtime) != profile_digest:
            raise ValueError("incomplete behavior profile clone")
        if (home / "auth.json").is_file():
            (runtime / "auth.json").symlink_to(home / "auth.json")
        staging = Path(td) / "profile"
        staging.mkdir()
        shutil.copytree(project, staging / "harness")
        (staging / "AGENTS.md").write_bytes(baseline)
        if loop.snapshot(staging / "harness") != manifest or loop.tree_layout(staging / "harness") != layout:
            raise ValueError("incomplete clone")
        options = ["--suite", str(suite), "--rounds", str(args.rounds), "--limit",
                   str(args.limit if args.limit is not None else max(16384, len(baseline))),
                   "--timeout", str(args.timeout), *(["--model", args.model] if args.model else []), "--effort", args.effort]
        if args.mutator:
            options += ["--mutator", str(args.mutator.resolve(strict=True))]
        runner = [sys.executable, str(ENGINE)]
        child_env = dict(os.environ, LOOP_PROFILE_HOME=str(runtime), LOOP_STRICT_ONLY="1")
        with subprocess.Popen(runner + ["run", str(staging)] + options, stdout=subprocess.PIPE, text=True, env=child_env) as worker:
            first = worker.stdout.readline().strip()
            if first:
                print(first, flush=True)
            for line in worker.stdout:
                print(line, end="", flush=True)
            if worker.wait():
                return worker.returncode
        run = Path(first)
        subprocess.run(runner + ["promote", str(run)], check=True, env=child_env)
        receipt = json.loads((run / "recheck.json").read_text())
        candidate = (staging / "AGENTS.md").read_bytes()
        sha = receipt["sha"]
        meta = dict(sha256=sha, score=receipt["score"], checks=receipt["checks"],
                    passed=receipt["passed"], baseline_sha256=loop.digest(baseline),
                    baseline_bytes=len(baseline), target=str(target), home=str(home),
                    harness=str(project), manifest=manifest, layout=layout,
                    suite=str(suite), suite_sha256=suite_sha, dependencies=dependencies,
                    profile_digest=profile_digest,
                    created_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
        verify_live(home, meta, candidate)
        directory = store(home) / sha
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / "AGENTS.md"
        if directory.is_symlink() or path.is_symlink():
            raise ValueError("redirected candidate")
        with promotion_lock(home):
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
                out.write(candidate)
                out.flush()
                os.fsync(out.fileno())
            os.replace(out.name, path)
            loop.write_receipt(directory / "candidate.json", meta)
            sync_directory(directory)
        command = f"self-improve-loop promote --sha256 {sha}"
        print(f"Candidate: {path}\nSHA-256: {sha}\nRecheck score: {receipt['score']}\nNext:")
        print(f"  self-improve-loop route --event prompt_edit --candidate {sha} [--agents-lines N]")
        print("  self-improve-loop result <route_id> Promptfoo passed   # after running each selected check")
        if len(candidate.decode().splitlines()) >= 90:
            print("  self-improve-loop result <route_id> GEPA passed        # candidates of 90+ lines (or repeat >= 2)")
        print(f"  {command}")
        print(json.dumps(dict(candidate=str(path), sha256=sha, score=receipt["score"],
                              checks=receipt["checks"], applied=False, promote=command)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (TypeError, AttributeError, OverflowError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
