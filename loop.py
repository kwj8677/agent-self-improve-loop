"""Local instruction evolution with a trusted, command-based gate."""
import argparse
import fcntl
import json
import hashlib
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile


def redact(value):
    value = re.sub(r'(?i)(authorization|password|passwd|token|secret|api[_-]?key)["\x27]*\s*[:=]\s*.*', r'\1=[MASKED]', value)
    return re.sub(r'(?i)\b(?:bearer\s+|gh[pousr]_|github_pat_|sk-)[\w.-]+', '[MASKED]', value)


def atomic(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(stream.name, mode)
    os.replace(stream.name, path)


def invoke(command, root, payload, timeout):
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / 'project'
        if root.resolve() in copy.resolve().parents:
            raise ValueError('Choose TMPDIR outside the project')
        shutil.copytree(root, copy, ignore=shutil.ignore_patterns('.loop', '.git', '*.bak'),
                        symlinks=True)
        for item in copy.rglob('*'):
            if item.is_symlink():
                item.unlink()
        (copy / target.name).write_bytes(payload['text'].encode())
        return subprocess.run(shlex.split(command), cwd=copy, input=json.dumps(payload),
                              capture_output=True, encoding='utf8', timeout=timeout)


def grade(config, content):
    if len(content.encode()) > config['limit']:
        return False, None, 'byte limit exceeded'
    try:
        result = invoke(config['grader'], target.parent, {'text': content}, config['timeout'])
        data = json.loads(result.stdout.splitlines()[-1])
        score = data['score']
        if type(score) not in (int, float) or not math.isfinite(score):
            raise ValueError
        if type(data['pass']) is not bool or not isinstance(data['reason'], str):
            raise ValueError
        passed = result.returncode == 0 and data['pass']
        return passed, score, redact(f'exit={result.returncode} ' + data['reason'])
    except subprocess.TimeoutExpired:
        return False, None, 'grader timeout'
    except (ValueError, TypeError, IndexError, KeyError, OverflowError, OSError):
        return False, None, 'invalid grader output or command'


def record(event, **fields):
    row = dict(event=event, **fields)
    with journal.open('a') as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    print(json.dumps(row, ensure_ascii=False))


def winner(rows):
    best = {}
    for row in rows:
        if row['event'] == 'eval':
            best[row['version']] = row
    return max(best.values(), key=lambda row: (row['passed'], row['score']
               if row['score'] is not None else -math.inf, -row['bytes']), default=None)


def run(args):
    if args.action == 'init':
        if state.exists() or not target.is_file():
            raise ValueError('Need an existing file and a fresh directory state')
        state.mkdir(mode=0o700)
        atomic(state / 'v0', target.read_bytes())
        atomic(state / 'config', json.dumps(vars(args)).encode())
        record('init', version='v0')
        return
    config = json.loads((state / 'config').read_text())
    if config['file'] != target.name:
        raise ValueError('Wrong target')
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    best = winner(rows)
    if args.action == 'status':
        for row in rows:
            print(json.dumps(row, ensure_ascii=False))
        print(json.dumps({'leader': best and best['version']}))
        return
    if args.action == 'promote':
        if not best or not best['passed']:
            raise ValueError('No passing winner')
        original = target.read_bytes()
        if original != (state / 'v0').read_bytes():
            raise ValueError('Target changed since init')
        candidate = (state / best['version']).read_bytes()
        if hashlib.sha256(candidate).hexdigest() != best["digest"]:
            raise ValueError("Candidate changed")
        passed, score, reason = grade(config, candidate.decode())
        if not passed or score != best['score']:
            record('blocked', version=best['version'], reason=reason, score=score)
            raise ValueError('Recheck failed or score changed')
        with target.with_name(target.name + '.bak').open('xb') as backup:
            backup.write(original)
            backup.flush()
            os.fsync(backup.fileno())
        atomic(target, candidate, target.stat().st_mode & 0o777)
        record('promote', version=best['version'])
        return
    for _ in range(getattr(args, 'rounds', 1)):
        version = 'v0'
        parent = None
        if args.action == 'mutate':
            if not best or not config['mutator']:
                raise ValueError('Evaluate first and configure a mutator')
            parent = best['version']
            version = 'v' + str(1 + max(int(r['version'][1:]) for r in rows))
            payload = dict(text=(state / parent).read_text(), history=rows[-10:],
                           limit=config['limit'], goal='Fix failures and compress instructions')
            try:
                result = invoke(config['mutator'], target.parent, payload, config['timeout'])
                if result.returncode or not result.stdout.strip():
                    raise ValueError
                atomic(state / version, result.stdout.encode())
            except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                record('error', version=version, parent=parent,
                       reason='mutator timeout' if isinstance(error, subprocess.TimeoutExpired)
                       else 'mutator failed')
                raise ValueError('Mutation failed') from error
        content = (state / version).read_bytes().decode()
        passed, score, reason = grade(config, content)
        record('eval', version=version, parent=parent, passed=passed,
               digest=hashlib.sha256(content.encode()).hexdigest(), score=score, bytes=len(content.encode()), reason=reason)
        rows.append(json.loads(journal.read_text().splitlines()[-1]))
        best = winner(rows)
    return int(not passed)


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('Expected positive integer')
    return number


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version='%(prog)s 1.0.0')
    commands = parser.add_subparsers(dest='action', required=True)
    for name in ('init', 'eval', 'mutate', 'status', 'promote'):
        command = commands.add_parser(name)
        command.add_argument('file', type=Path)
        if name == 'init':
            command.add_argument('--grader', required=True)
            command.add_argument('--mutator')
            command.add_argument('--limit', type=positive, default=11264)
            command.add_argument('--timeout', type=positive, default=10)
        if name == 'mutate':
            command.add_argument('--rounds', type=positive, default=1)
    options = parser.parse_args()
    target = options.file.absolute()
    options.file = target.name
    state = target.parent / '.loop'
    journal = state / 'history.jsonl'
    try:
        if (target.parent / ".loop.lock").is_symlink() or target.name.endswith(".bak") or target.name == ".git" or target.is_symlink() or state.is_symlink() or target.name in ('.loop', '.loop.lock'):
            raise ValueError('Unsafe path')
        with (target.parent / '.loop.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            raise SystemExit(run(options))
    except (ValueError, OSError, KeyError) as exc:
        parser.error(redact(str(exc)))
