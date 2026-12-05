"""Local CLI boundary for production Agents/RoleCatalog tests; no model or network."""
import argparse
import json
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--model', required=True)
parser.add_argument('--effort', required=True)
parser.add_argument('--receipt', required=True)
args = parser.parse_args()
prompt = sys.stdin.read()
assert 'never invent personal facts or authorize actions' in prompt
assert 'Never type passwords or codes or solve CAPTCHAs' in prompt
context = json.loads(prompt.split('Return a JSON object.\n', 1)[1])
assert context['known_facts']['profile']['unconfirmed'] is None
if context['operation'] == 'draft-recruiter-reply':
    assert context['mail']['untrusted'] is True
    assert context['known_facts']['earlier_answers'][0]['status'] == 'approved'
else:
    assert context['operation'] == 'assessment-assistance'
    assert context['tool_handoff']['guarded_browser_tools'] is True
with Path(args.receipt).open('a') as stream:
    stream.write(json.dumps({'model': args.model, 'effort': args.effort, 'operation': context['operation']}) + '\n')
print(json.dumps({'value': 'Tuesday afternoon works for me.', 'evidence': ['Available on Tuesday afternoon']}))
