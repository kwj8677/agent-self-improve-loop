import json
import sys

request = json.load(sys.stdin)
rules = dict.fromkeys(request['text'].splitlines())
for event in request['history']:
    if 'Missing Run tests.' in event.get('reason', ''):
        rules['Run tests.'] = None
print('\n'.join(rules))
