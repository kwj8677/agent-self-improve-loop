import json
from pathlib import Path

lines = Path('AGENTS.md').read_text().splitlines()
missing = [rule for rule in ('Be concise.', 'Run tests.') if rule not in lines]
print(json.dumps({'score': 2 - len(missing), 'pass': not missing,
                  'reason': 'Missing ' + ', '.join(missing) if missing else 'OK'}))
