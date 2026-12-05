"""Synthetic configured transport: no tools, network, or personal files."""
import argparse
import json
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--model', required=True)
parser.add_argument('--effort', required=True)
args = parser.parse_args()
assert args.model == 'fixture-model' and args.effort == 'high'
context = json.loads(sys.stdin.read().rsplit('\n', 1)[-1])
text = context['material']['texts']['source.txt']
if context['operation'] == 'cv-profile':
    quote = next(line for line in text.splitlines() if 'robot simulation' in line)
    print(json.dumps({'proposals':[{'path':'work_history.0.summary','value':quote,
        'evidence':[{'quote':quote,'source_sha256':context['source']['sha256']}]}]}))
else:
    scope = context.get('posting', {})
    if context['strategy']['name'] != 'as-is':
        if scope.get('title'):
            text += '\nTarget: '+scope['title']
        elif scope.get('role_key'):
            text += '\nRole version: '+scope['role_key']
    print(json.dumps({'value':text, 'evidence':[context['source']['text'].strip()]}))
