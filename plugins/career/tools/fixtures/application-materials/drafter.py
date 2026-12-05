"""Disposable agent CLI fixture: data in, literal document text out, no tools."""
import argparse
import json
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--model', required=True)
parser.add_argument('--effort', required=True)
args = parser.parse_args()
context = json.loads(sys.stdin.read().rsplit('\n', 1)[-1])
assert args.model == 'fixture-model' and args.effort == 'high'
assert context['strategy']['name'] == 'per-application'
assert context['material']['complete'] is True
text = context['source']['text']
assert context['material']['texts']['source.txt'] == text
print(json.dumps({'value':text+'\nTarget: '+context['posting']['title'], 'evidence':[text.strip()]}))
