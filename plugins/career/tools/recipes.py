"""Personal recipe choices and workspace page readers; saving is always explicit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import yaml

from runtime import HOME, PERSON_BY, Refused, locked, now, read_json, slug, write_json, write_text

CONFIRMED = ('applied', 'under_review', 'interview', 'offer', 'rejected', 'closed')
CHOICES = ('yes', 'no', 'ask')


def confirmed(rec):
    return rec.get('status') in CONFIRMED and bool((rec.get('submission') or {}).get('confirmed_at'))


def choice_key(workflow, rec):
    return hashlib.sha256(json.dumps([rec.get('company'), workflow.proof_site(rec)], ensure_ascii=False).encode()).hexdigest()


def choices(root):
    rows = read_json(Path(root) / 'data/recipe-choices.json', {})
    if not isinstance(rows, dict) or any(not isinstance(row, dict) or row.get('value') not in CHOICES for row in rows.values()):
        raise Refused('BAD_RECIPE_CHOICE', 'Recipe choices must contain yes, no or ask decisions.')
    return rows


def offer(workflow, rec):
    if not confirmed(rec) or read_json(workflow.root / 'settings.json', {}).get('recipes') == 'Disabled':
        return None
    saved = choices(workflow.root).get(choice_key(workflow, rec), {}).get('value', 'ask')
    if saved != 'ask' or workflow.company(rec).get('page_script') or rec.get('page_script'):
        return None
    return dict(key=choice_key(workflow, rec), choice='ask', choices=list(CHOICES),
                question=f"Save a reusable page recipe for {rec['company']}?", creation_authorized=False)


def set_choice(workflow, rec, value, by):
    if by not in PERSON_BY:
        raise Refused('PERSON_APPROVAL', 'Only the person may choose whether to save a recipe.')
    if value not in CHOICES:
        raise Refused('BAD_RECIPE_CHOICE', 'Choose yes, no or ask.')
    with locked(workflow.root / '.recipe-choices'):
        rows = choices(workflow.root)
        row = dict(value=value, by=by, at=now())
        rows[choice_key(workflow, rec)] = row
        write_json(workflow.root / 'data/recipe-choices.json', rows)
    return row


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def validate(workflow, rec, learning):
    if not isinstance(learning, dict) or set(learning) - {'steps', 'confirmation_pattern', 'page_script'}:
        raise Refused('BAD_RECIPE', 'Supply learned steps, confirmation evidence and a page reader.')
    if (not isinstance(learning.get('steps', []), list) or
            any(not isinstance(step, str) for step in learning.get('steps', [])) or
            not isinstance(learning.get('confirmation_pattern', ''), str)):
        raise Refused('BAD_RECIPE', 'Use step-name strings and a confirmation-pattern string.')
    source = learning.get('page_script', '(async (hashFiles, catalog, core) => core)')
    if not isinstance(source, str) or not source.strip():
        raise Refused('BAD_RECIPE', 'A page reader must be a JavaScript function expression.')
    source = source.strip().removesuffix(';')
    # Compile without granting filesystem/process access or executing browser reads.
    checker = """const vm=require('node:vm'); let source='';
process.stdin.setEncoding('utf8');process.stdin.on('data',s=>source+=s);process.stdin.on('end',()=>{
try {const fn=new vm.Script('('+source+'\\n)').runInNewContext(Object.create(null),
  {timeout:1000,contextCodeGeneration:{strings:false,wasm:false}});
if(typeof fn!=='function')throw Error('Expected function');}catch {process.exitCode=1;}});"""
    try:
        checked = subprocess.run(['node', '-e', checker], input=source, text=True, capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refused('BAD_RECIPE', 'The JavaScript function check could not complete.') from error
    if checked.returncode:
        raise Refused('BAD_RECIPE', 'The page reader must compile to a JavaScript function expression.')
    fill = workflow.fill(rec['id']) or {}
    rows = fill.get('rows')
    if not isinstance(rows, list) or not rows:
        raise Refused('BAD_RECIPE', 'A confirmed, named-field fill is required to learn structure.')
    fields = []
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get('name'), str) or
                not isinstance(row.get('type'), str) or not isinstance(row.get('write'), dict) or
                row['write'].get('command') not in ('fill', 'type', 'select', 'check', 'uncheck', 'upload', 'toggle-options', 'inspect-choice') or
                not isinstance(row.get('compare'), dict) or row['compare'].get('mode') not in ('exact', 'digits')):
            raise Refused('BAD_RECIPE', 'Learn only named fields with declared actions and comparisons.')
        fields.append(dict(name=row['name'], type=row['type'],
                           write={key: row['write'][key] for key in ('command', 'option') if key in row['write']},
                           compare={'mode': row['compare']['mode']}))
    learned = dict(fields=fields, **{key: value for key, value in learning.items() if key != 'page_script'})
    # Recipes contain structure, never a copy of the person's profile or filled answers.
    private = list(strings(workflow.profile())) + [str(row.get('value') or '') for row in rows]
    material = workflow.material(rec)
    private.extend(strings(material.get('resume', '')))
    text = json.dumps(learned, ensure_ascii=False) + '\n' + source
    def contains_private(value):
        value = value.strip()
        if not value or value.casefold() in ('yes', 'no', 'true', 'false'):
            return False
        return value in text if len(value) >= 4 else json.dumps(value, ensure_ascii=False) in text or ("'" + value + "'") in text
    if (any(contains_private(value) for value in private) or
            re.search(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|https?://[^\s/]+:[^\s/]+@', text, re.I)):
        raise Refused('RECIPE_PERSONAL_DATA', 'Remove personal values and credentials from the recipe; read live values through core.')
    return source, learned


def save(workflow, rec, system=None, learning=None, choice=None, by='agent'):
    if not confirmed(rec):
        raise Refused('LEARN_FIRST', 'Save a recipe after a confirmed application.')
    if choice is not None:
        decision = set_choice(workflow, rec, choice, by)
        rec.pop('recipeOffer', None)
        recipe_offer = offer(workflow, rec)
        if recipe_offer:
            rec['recipeOffer'] = recipe_offer
        workflow.save(rec)
        if choice != 'yes' or system is None:
            return dict(choice=decision['value'], loaded=False, recipeOffer=recipe_offer)
    if choices(workflow.root).get(choice_key(workflow, rec), {}).get('value') != 'yes':
        raise Refused('RECIPE_CHOICE_REQUIRED', 'Ask the person to choose yes before creating a personal recipe.')
    system = slug(system)
    path = workflow.root / 'recipes' / system
    if not path.resolve().is_relative_to(workflow.root):
        raise Refused('BAD_RECIPE', 'Personal recipes must stay inside the workspace.')
    if path.exists():
        raise Refused('RECIPE_EXISTS', 'Review and edit your existing page script in place.')
    source, learned = validate(workflow, rec, learning if learning is not None else {})
    relative = str((path / 'page.js').relative_to(workflow.root))
    with locked(workflow.root, blocking=False):
        # Recheck under the same lock used for company/record attachment.
        if path.exists():
            raise Refused('RECIPE_EXISTS', 'Review and edit your existing page script in place.')
        company_path = workflow.root / 'companies.yml'
        companies = yaml.safe_load(company_path.read_text()) if company_path.is_file() else {'companies': []}
        if (not isinstance(companies, dict) or not isinstance(companies.get('companies'), list) or
                any(not isinstance(company, dict) for company in companies['companies'])):
            raise Refused('BAD_RECIPE', 'companies.yml must contain a companies list.')
        company = next((item for item in companies['companies'] if item.get('name') == rec.get('company')), None)
        if company is None:
            company = dict(name=rec['company'], login=workflow.proof_site(rec), enabled=False)
            companies['companies'].append(company)
        if company.get('page_script') or rec.get('page_script'):
            raise Refused('RECIPE_EXISTS', 'Review the attached page script before replacing it.')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=path.parent, prefix='.recipe-') as temporary:
            staged = Path(temporary)
            write_json(staged / 'learning.json', learned)
            write_text(staged / 'page.js', source)
            os.replace(staged, path)
        company['page_script'] = relative
        write_text(company_path, yaml.safe_dump(companies, sort_keys=False, allow_unicode=True))
        rec = workflow.record(rec['id'])
        rec['page_script'] = relative
        rec.pop('recipeOffer', None)
        workflow.invalidate(rec)
        workflow.save(rec)
    return dict(path=str(path / 'page.js'), loaded=True, syntax_verified=True, choice='yes')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=HOME)
    parser.add_argument('posting')
    parser.add_argument('--choice', choices=CHOICES, required=True, help="The person's explicit decision")
    args = parser.parse_args(argv)
    from workflow import Workflow
    result = Workflow(args.home).dispatch('recipe', args.posting, choice=args.choice, by='terminal-person')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Refused as error:
        print(json.dumps({'ok': False, 'code': error.code, 'error': str(error)}))
        raise SystemExit(2)
