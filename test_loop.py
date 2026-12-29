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
