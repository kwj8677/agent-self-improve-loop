import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from loop import redact


class CLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / 'rules'
        self.file.write_text('old')
        self.script = self.root / 'check.py'
        self.script.write_text("""from pathlib import Path
p = Path('rules')
ok = p.read_text() == 'new'
p.write_text('destroyed')
print('diagnostic')
print('{"pass": true, "score": 4, "reason": "password=dummy"}')
raise SystemExit(int(not ok))
""")
        self.call('init', '--grader', 'python3 check.py', '--mutator',
                  'python3 -c "print(\'new\', end=\'\')"', '--limit', '4', '--timeout', '1')

    def call(self, action, *args, code=0):
        result = subprocess.run([sys.executable, 'loop.py', action, self.file, *args],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def test_isolation_and_rejection(self):
        self.call('eval', code=1)
        self.call('promote', code=2)
        self.assertEqual(self.file.read_text(), 'old')
        self.assertFalse(self.file.with_suffix('.bak').exists())

    def test_backup(self):
        self.call('eval', code=1)
        self.call('mutate')
        self.call('promote')
        self.assertEqual(self.file.read_text(), 'new')
        self.assertEqual(self.file.with_suffix('.bak').read_text(), 'old')

    def test_mask(self):
        self.call('eval', code=1)
        history = self.call('status')
        self.assertIn('[MASKED]', history)
        self.assertNotIn('dummy', history)
        for key in ('Authorization: Bearer', 'token=', 'api_key:'):
            self.assertNotIn('dummy', redact(key + ' dummy'))

    def test_timeout(self):
        self.script.write_text('import time; time.sleep(3)')
        self.assertIn('timeout', self.call('eval', code=1))

    def test_cap(self):
        self.call('eval', code=1)
        (self.root / '.loop/v0').write_text('한글')
        self.assertIn('byte limit', self.call('eval', code=1))

    def test_recheck(self):
        self.call('eval', code=1)
        self.call('mutate')
        self.script.write_text('print("{}")')
        self.call('promote', code=2)
        self.assertEqual(self.file.read_text(), 'old')

    def test_invalid(self):
        for raw in ['oops', '{}', '{"pass":true,"score":1}'] + [
            '{"pass":' + flag + ',"score":' + score + ',"reason":"x"}'
            for flag, score in [('1','1'), ('true','NaN'), ('true','Infinity'), ('true','"1"')]]:
            self.script.write_text(f'print({raw!r})')
            self.assertIn('invalid grader', self.call('eval', code=1))

    def configure(self, **changes):
        path = self.root / '.loop/config'
        path.write_text(json.dumps(dict(json.loads(path.read_text()), **changes)))

    def test_mutator_errors(self):
        self.call('eval', code=1)
        for body in ['exit(2)', 'print()', 'import time; time.sleep(3)']:
            self.configure(mutator=f'python3 -c "{body}"')
            self.assertIn('error', self.call('mutate', code=2))

    def test_unicode(self):
        self.call('eval', code=1)
        self.configure(mutator="echo 한글")
        self.script.write_text('raise Exception')
        row = json.loads(self.call('mutate', code=1))
        self.assertEqual(row['bytes'], 7)
        self.assertIn('limit', row['reason'])

    def test_duplicate(self):
        self.call('init', '--grader', 'false', code=2)

    def ready(self):
        self.call('eval', code=1)
        self.call('mutate')

    def test_drift(self):
        self.ready()
        self.file.write_text('edit')
        self.call('promote', code=2)
        self.assertEqual(self.file.read_text(), 'edit')

    def test_digest(self):
        self.ready()
        (self.root / '.loop/v1').write_text('edit')
        self.call('promote', code=2)
        self.assertEqual(self.file.read_text(), 'old')

    def test_existing(self):
        self.ready()
        backup = self.root / 'rules.bak'
        backup.write_text('keep')
        self.call('promote', code=2)
        self.assertEqual(backup.read_text(), 'keep')

    def test_paths(self):
        for name in ['.loop.lock', 'x.bak', 'link']:
            self.file = self.root / name
            if name == 'link':
                self.file.symlink_to('rules')
            self.call('status', code=2)

    def test_selection(self):
        self.configure(mutator='python3 next.py')
        (self.root / 'next.py').write_text("""import json, sys
n = len(json.load(sys.stdin)['history'])
print(['','','aaa','bb','c','dddd'][n], end='')
""")
        self.script.write_text("""import json, sys
s = json.load(sys.stdin)['text']
print(json.dumps({'pass': s != 'old', 'score': {'old':99,'aaa':1,'bb':2,'c':2,'dddd':1}[s], 'reason':'ok'}))
""")
        self.call('eval', code=1)
        self.call('mutate', '--rounds', '4')
        self.assertEqual(json.loads(self.call('status').splitlines()[-1]), {'leader':'v3'})

    def test_video(self):
        import os
        stub = self.root / 'ffmpeg'
        for body, reason, code in [('exit 0','motion',0), ('echo freeze_start: >&2','freeze detected',0),
                                   ('exit 3','decode error',3)]:
            stub.write_text('#!/bin/sh\n' + body)
            stub.chmod(0o700)
            result = subprocess.run([sys.executable, 'examples/freezedetect/grade.py','demo'],
                                    env=dict(os.environ, PATH=str(self.root)), capture_output=True)
            self.assertEqual(result.returncode, code)
            row = json.loads(result.stdout)
            self.assertEqual(row['reason'], reason)
            self.assertEqual(row['pass'], reason == 'motion')
