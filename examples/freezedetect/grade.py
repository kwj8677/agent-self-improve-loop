"""Reject freezes lasting at least two seconds."""
import json
import shutil
import subprocess
import sys

if len(sys.argv) == 1 or not shutil.which('ffmpeg'):
    print('SKIP: install ffmpeg and supply a video path')
    print(json.dumps(dict(score=0, reason='unavailable', **{'pass': False})))
    sys.exit(1)

run = subprocess.run(['ffmpeg', '-nostdin', '-i', sys.argv[1], '-an', '-vf',
                      'freezedetect=n=-60dB:d=2', '-f', 'null', '-'],
                     capture_output=True, text=True)
ok = run.returncode == 0 and 'freeze_start:' not in run.stderr
print(json.dumps({'pass': ok, 'score': int(ok),
                  'reason': 'decode error' if run.returncode else
                  ('motion' if ok else 'freeze detected')}))
sys.exit(run.returncode)
