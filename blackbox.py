#!/usr/bin/env python3
"""Local incident store for the loop CLI (POSIX)."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import re
import sys
import tempfile
import uuid

from loop import CREDENTIAL, blackbox_base, clean

SENSITIVE = re.compile(r"password|passwd|passphrase|token|api[_-]?key|access[_-]?key|"
                       r"secret|authorization|cookie|auth|credential|private[_-]?key", re.I)


def redact(value):
    if isinstance(value, dict):
        return {key: "***" if SENSITIVE.search(key) else redact(item)
                for key, item in value.items() if key.casefold() not in ("host", "hostname")}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return CREDENTIAL.sub("***", value.replace("\r", "\n"))
    return value


def atomic(path, text):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        staged = Path(folder) / "data"
        staged.write_text(text, encoding="utf-8")
        staged.chmod(0o600)
        staged.replace(path)


def history(index):
    if not index.exists():
        return
    with index.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                row = json.loads(line)
                if isinstance(row, dict) and all(k in row for k in ("at", "id")):
                    yield row
            except ValueError:
                continue


def record(args):
    payload = redact(json.load(sys.stdin))
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object")
    base = blackbox_base().resolve()
    folder = base / "incidents"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    index = base / "index.jsonl"
    summary = clean(str(payload.get("summary") or payload.get("reason") or args.kind))
    with (base / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = datetime.now(timezone.utc)
        if args.dedupe_seconds > 0:
            for row in reversed(list(history(index))):
                if not row.get("file"):
                    continue
                if (row.get("kind"), row.get("state"), row.get("summary")) != (
                        args.kind, args.state, summary):
                    continue
                elapsed = (now - datetime.fromisoformat(row["at"])).total_seconds()
                if 0 <= elapsed < args.dedupe_seconds and Path(row["file"]).parent == folder and Path(row["file"]).is_file():
                    return dict(ok=True, file=row["file"], id=row["id"], duplicate=True)
        ident = args.id or uuid.uuid4().hex
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        suffix = uuid.uuid4().hex[:12]
        label = re.sub(r"[^a-zA-Z0-9_-]", "_", f"{args.kind[:48]}-{ident[:80]}")
        path = folder / f"{stamp}-{label}-{suffix}.json"
        row = dict(at=now.isoformat(), kind=args.kind, id=ident, state=args.state,
                   file=str(path), summary=summary)
        atomic(path, json.dumps(dict(payload, **row)) + "\n")
        previous = index.read_text(encoding="utf-8") if index.exists() else ""
        try:
            atomic(index, previous.rstrip("\n") + ("\n" if previous else "") + json.dumps(row) + "\n")
        except OSError:
            path.unlink()
            raise
        return dict(ok=True, file=str(path), id=ident)


def non_negative(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return value


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    write = commands.add_parser("record")
    write.add_argument("--kind", default="incident", type=clean)
    write.add_argument("--id", type=clean)
    write.add_argument("--state", default="failed", type=clean)
    write.add_argument("--dedupe-seconds", type=int, default=0)
    last = commands.add_parser("last")
    last.add_argument("--n", type=non_negative, default=10)
    show = commands.add_parser("show")
    show.add_argument("id")
    for command in (write, last, show, commands.add_parser("path")):
        command.add_argument("--json", action="store_true")
    args = parser.parse_args()
    base = blackbox_base().resolve()
    if args.action == "path":
        print(base)
        return
    if args.action == "record":
        data = record(args)
    else:
        rows = list(history(base / "index.jsonl"))
        if args.action == "last":
            data = rows[::-1][:max(0, args.n)]
        else:
            row = next((r for r in reversed(rows) if r["id"] == args.id), None)
            if not row or not row.get("file"):
                parser.error("incident not found")
            path = Path(row["file"]).resolve()
            if path.parent != base / "incidents":
                parser.error("invalid incident path")
            data = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps(data, indent=None if args.json else 2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"blackbox: {exc}")
