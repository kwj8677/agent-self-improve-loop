"""Temporary Codex instruction/profile scope for trusted, isolated global harness checks."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import os
import shutil
import tempfile

# Copy authored behavior and installed tools. Session DBs and account files are not harness inputs.
TREES = ("agents", "skills", "rules", "hooks", "plugins/cache")
FILES = ("config.toml", "hooks.json", "optional-skills.tsv", "models_cache.json")


def check_links(source):
    root = source.resolve()
    for name in TREES + FILES:
        prefix = Path()
        for part in Path(name).parts:
            prefix /= part
            if (source / prefix).is_symlink():
                raise ValueError(f"unsupported profile symlink: {prefix}")
    for name in TREES:
        for entry in (source / name).rglob("*"):
            if not entry.is_symlink():
                continue
            try:
                target = (entry.parent / os.readlink(entry)).resolve(strict=False)
                relative = target.relative_to(root)
                if any(relative.is_relative_to(tree) for tree in TREES) or relative.as_posix() in FILES:
                    continue
            except (ValueError, RuntimeError, OSError):
                pass
            raise ValueError(f"unsupported profile symlink: {entry.relative_to(source)}")


def frozen_link(entry, root):
    target = os.readlink(entry)
    if os.path.isabs(target) and Path(target).is_relative_to(root):
        return os.path.relpath(target, entry.parent)
    return target


def copy_behavior(source, dest):
    check_links(source)
    for name in FILES:
        if (source / name).is_file():
            shutil.copy2(source / name, dest / name)
    for name in TREES:
        if (source / name).is_dir():
            child = dest / name
            child.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source / name, child, symlinks=True)
            for entry in child.rglob("*"):
                if entry.is_symlink():
                    target = frozen_link(source / entry.relative_to(dest), source)
                    if target != os.readlink(entry):
                        entry.unlink()
                        entry.symlink_to(target)


def behavior_digest(source):
    check_links(source)
    result = hashlib.sha256()
    for name in (*FILES, *TREES):
        path = source / name
        paths = [path]
        if path.is_dir():
            paths.extend(sorted(path.rglob("*")))
        for entry in paths:
            if not entry.exists() and not entry.is_symlink():
                continue
            mode = entry.lstat().st_mode
            if entry.is_symlink():
                content = frozen_link(entry, source).encode()
            elif entry.is_file():
                content = entry.read_bytes()
            else:
                content = b""
            result.update(str(entry.relative_to(source)).encode() + b"\0")
            result.update(str(mode).encode() + b"\0" + hashlib.sha256(content).digest())
    return result.hexdigest()


@contextmanager
def candidate_environment(data, parent_env):
    source = Path(parent_env["LOOP_PROFILE_HOME"])
    with tempfile.TemporaryDirectory(prefix="codex-loop-profile-") as td:
        current = Path(td)
        (current / "AGENTS.md").write_bytes(data)
        copy_behavior(source, current)
        # Keep authorization with the existing account. No credentials enter the project,
        # its snapshots, blackbox data or published winner.
        if (source / "auth.json").is_file():
            (current / "auth.json").symlink_to(source / "auth.json")
        env = dict(parent_env, CODEX_HOME=str(current), CODEX_SQLITE_HOME=str(current))
        yield env
