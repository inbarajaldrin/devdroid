"""Derive data-only Workday entry bindings from source AST and current page evidence."""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from runtime import Refused


CONTEXT_SCHEMA = dict(version=1, required=['profile', 'answers'],
    authority='Data snapshot only; no browser, authentication or submission authority.',
    properties=dict(profile='object; chosen runtime work_history and education', answers='object; explicit saved answers',
                    material='optional object; explicit jobs data',
                    entry_sources='optional object; work_history: profile chooses the runtime profile over different material jobs'),
    coverage='Only current fields with exact reference identity and observed repeater membership are bound; each page group must explicitly certify observed_complete:true.')

# Canonical AST of the reviewed Workday function whose work/education branches
# fill inline without an entry Save. A different AST needs its own proof.
_WORKDAY_INLINE_AST_SHA256 = '8450a6d6120db7635fed988db2d7414962926b6c538bef2188762dc84ce74630'
_WORKDAY_PAGE_KIND_AST_SHA256 = '3c9c5547c3947bbf88bb91687c4b3543bf1bf006b1d47a5dbdf2695fc69580f2'


def _inline_completion(function):
    from site_schema_reads import _fingerprint
    if _fingerprint(function) != _WORKDAY_INLINE_AST_SHA256:
        return None
    for node in ast.walk(function):
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else node.value if isinstance(node, ast.Constant) else None
        if isinstance(name, str) and 'save' in name.lower():
            return None
    digest = hashlib.sha256(ast.unparse(function).encode()).hexdigest()
    return dict(mode='inline', evidence='Workday apply_workday.py:fill_my_experience AST sha256:' + digest +
        ' has no entry Save in any branch; inline completion requires full native readback of every bound field by the core planner.')


def _expected_steps(source, rules):
    from site_schema_reads import _fingerprint
    module=source.module('apply_workday')
    function=next((n for n in module['tree'].body if isinstance(n,ast.FunctionDef) and n.name=='page_kind'),None)
    fillers=module['values'].get('FILLERS')
    if function is None or _fingerprint(function)!=_WORKDAY_PAGE_KIND_AST_SHA256 or not isinstance(fillers,ast.Dict):
        return None
    linked=any(isinstance(k,ast.Constant) and k.value=='my_experience' and isinstance(v,ast.Name) and v.id=='fill_my_experience'
               for k,v in zip(fillers.keys,fillers.values))
    if not linked:
        return None
    try:
        ordered=source.constant('apply_workday','STEP_KINDS')
    except (KeyError,ValueError,TypeError):
        return None
    if not isinstance(ordered,list) or not all(isinstance(row,list) and len(row)==2 and all(isinstance(v,str) for v in row) for row in ordered):
        return None
    return dict(version=1,field='step.label',ordered=[dict(pattern=rx,flags='i',kind=kind) for rx,kind in ordered],kinds=['my_experience'],
        aids=[r['aid'] for r in rules],evidence=dict(source='apply_workday.py',symbol='page_kind',
        source_sha256=hashlib.sha256(ast.unparse(function).encode()).hexdigest()))


def _subscript(node, variable):
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == variable:
        return node.slice.value if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str) else None


def _rules(function):
    """Extract literal source aids and their adjacent entry expressions, never run a driver."""
    rules = []
    required_tests = set()
    for loop in ast.walk(function):
        if (isinstance(loop,ast.For) and isinstance(loop.target,ast.Tuple) and
                [getattr(n,'id',None) for n in loop.target.elts]==['i','j'] and
                isinstance(loop.iter,ast.Call) and isinstance(loop.iter.func,ast.Name) and loop.iter.func.id=='enumerate' and
                loop.iter.args and ast.unparse(loop.iter.args[0])=='jobs[:have]'):
            for statement in loop.body:
                if (isinstance(statement,ast.If) and isinstance(statement.test,ast.BoolOp) and isinstance(statement.test.op,ast.And) and
                        _subscript(statement.test.values[0],'j')=='current'):
                    required_tests.add(id(statement))
    def add(aid, path, item_path, expression, **extra):
        if not isinstance(aid, str) or not isinstance(item_path, str):
            raise ValueError('nonliteral entry binding')
        rules.append(dict(aid=aid, profile_path=path, item_path=item_path,
                          source_expression=ast.unparse(expression), **extra))
    for node in ast.walk(function):
        if isinstance(node, ast.For) and isinstance(node.iter, (ast.Tuple, ast.List)):
            names = [n.id if isinstance(n, ast.Name) else None for n in node.target.elts] if isinstance(node.target, ast.Tuple) else []
            if names[:3] == ['aid', 'name', 'val']:
                for row in node.iter.elts:
                    aid, expression = ast.literal_eval(row.elts[0]), row.elts[2]
                    key = _subscript(expression, 'j')
                    extra = {}
                    if isinstance(expression, ast.IfExp) and ast.unparse(expression) == "None if j['current'] else j['end']":
                        key, extra = 'end', {'when': {'path': 'current', 'equals': False}}
                    if key:
                        add(aid, 'work_history', 'employer' if key == 'company' else key, expression, **extra)
            if names == ['aid', 'name', 'k']:
                for row in node.iter.elts:
                    key = ast.literal_eval(row.elts[2])
                    add(ast.literal_eval(row.elts[0]), 'education', key, ast.parse('str(e[k])[:4]', mode='eval').body, transform='year')
        if isinstance(node, ast.If):
            # These source branches pair a single value guard with literal by(aid,i).
            key = next((_subscript(n, 'e') for n in ast.walk(node.test) if _subscript(n, 'e')), None)
            current = any(_subscript(n, 'j') == 'current' for n in ast.walk(node.test))
            calls = [n for n in ast.walk(node.test) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'by']
            for call in calls:
                if key in ('degree', 'field', 'gpa'):
                    add(ast.literal_eval(call.args[0]), 'education', key, ast.parse("e[%r]" % key, mode='eval').body)
                elif current:
                    add(ast.literal_eval(call.args[0]), 'work_history', 'current', ast.parse("j['current']", mode='eval').body,
                        when={'path':'current', 'equals':True}, source_required=id(node) in required_tests)
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'school' for t in node.targets):
            for call in ast.walk(node.value):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == 'by':
                    add(ast.literal_eval(call.args[0]), 'education', 'school', ast.parse("e['school']", mode='eval').body)
    keys = {(r['profile_path'], r['item_path']) for r in rules}
    expected = {('work_history', k) for k in ('title','employer','description','current','start','end')} | {
        ('education', k) for k in ('school','degree','field','gpa','start','end')}
    if keys != expected or len({r['aid'] for r in rules}) != len(rules):
        raise ValueError('Source entry branches need a supported exact mapping')
    # A changed condition must be reviewed, rather than silently keep its former meaning.
    expressions = {ast.unparse(n) for n in ast.walk(function)}
    for expected_expression in ("sum((1 for k in jobs[:i] if not k['current']))", "None if j['current'] else j['end']", "str(e[k])[:4]",
                                "A.find_answer(ctx.get('answers'), 'Field of Study') if i == 0 else None"):
        if expected_expression not in expressions:
            raise ValueError('Source conditional entry semantics changed: ' + expected_expression)
    return rules


RUNNER = r'''
class ContextError(RuntimeError):
    code = 'ADAPTER_CONTEXT_REQUIRED'

def key(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))

def locator(value):
    return isinstance(value, str) and bool(value.strip()) or isinstance(value, dict) and isinstance(value.get('selector'), str) and bool(value['selector'].strip()) and isinstance(value.get('roots'), list)

def ref_selector(ref):
    if isinstance(ref, dict):
        facts = ref.get('facts')
        # Identity hints are not root-scoped locators. The core must observe a
        # complete native locator before these legacy variants can be bound.
        hints = ('id', 'root', 'root_id', 'root_path')
        if any(name in ref for name in hints) or isinstance(facts, dict) and any(name in facts for name in (*hints, 'roots')):
            return None
        if 'sel' in ref and 'roots' in ref:
            return None
        if ref.get('nth') is not None:
            return None
    if locator(ref):
        return ref
    if not isinstance(ref, dict) or ref.get('nth') is not None:
        return None
    return ref.get('sel') if locator(ref.get('sel')) else None

def controls(field):
    parts = (field.get('write') or {}).get('parts') or []
    if parts:
        return [part.get('selector') for part in parts]
    search = (field.get('choice') or {}).get('search_selector')
    return [search or field.get('selector')]

def raw(value):
    return value.get('value') if isinstance(value, dict) else value

def expected_page(page):
    if EXPECTED_STEPS is None:
        return False
    import re
    step=page.get('step')
    label=step.get('label','') if isinstance(step,dict) else step if isinstance(step,str) else ''
    for row in EXPECTED_STEPS['ordered']:
        if re.search(row['pattern'],label,re.I):
            return row['kind'] in EXPECTED_STEPS['kinds']
    return any(field.get('aid') in EXPECTED_STEPS['aids'] for field in page['site_fields']+page['fields'])

def resolve_entries(context, arguments):
    profile, answers, page = context.get('profile'), context.get('answers'), arguments.get('page')
    if not isinstance(profile, dict) or not isinstance(answers, dict):
        raise ContextError('Explicit profile and answers objects required')
    if any(name in context and not isinstance(context[name],dict) for name in ('material','entry_sources')):
        raise ContextError('material and entry_sources must be explicit objects')
    if not isinstance(page, dict) or any(not isinstance(page.get(k), list) for k in ('fields','site_fields','repeaters')):
        raise ContextError('input.page needs current fields, site_fields and repeaters')
    result = dict(version=1, groups=[], holds=[])
    def hold(reason, code='ADAPTER_ENTRY_HOLD', **facts):
        result['holds'].append(dict(code=code, reason=reason, **facts))
    fields, rows, repeaters = page['fields'], page['site_fields'], page['repeaters']
    if any(not isinstance(v, dict) for values in (fields, rows, repeaters) for v in values):
        raise ContextError('Page collections must contain objects')
    rules = {r['aid']:r for r in RULES}
    if not repeaters and expected_page(page):
        hold('Expected source experience step has no completely observed entry groups',code='ADAPTER_ENTRY_EXPECTED_GROUPS')
        return result
    bound = {}
    for row in rows:
        rule = rules.get(row.get('aid'))
        if not rule or row.get('visible') is False:
            continue
        refs = row.get('refs')
        if not isinstance(refs, dict):
            hold('Source field lacks exact current references', aid=row.get('aid')); continue
        observed = [r for name,r in refs.items() if r is not None and name in ('input','box','button','search','month','day','year')]
        selectors = [ref_selector(ref) for ref in observed]
        if not selectors or any(s is None for s in selectors):
            hold('References need exact native locators; legacy id/root hints and global nth cannot certify ownership',
                 code='ADAPTER_ENTRY_REFERENCE_UNSUPPORTED', aid=row.get('aid')); continue
        matches = [f for f in fields if {key(s) for s in selectors} == {key(s) for s in controls(f)}]
        if len(matches) != 1:
            hold('Source references do not identify one complete native field', aid=row.get('aid')); continue
        field = matches[0]
        if not locator(field.get('selector')):
            hold('Native field has no exact selector', aid=row.get('aid')); continue
        identity = key(field['selector'])
        if identity in bound:
            hold('Multiple source fields claim one native field', selector=field['selector'])
            bound[identity] = None
        else:
            bound[identity] = (field, rule)
    candidates = []
    all_entries = []
    for group in repeaters:
        entries = group.get('entries')
        if group.get('collapsed') or group.get('unreadable'):
            hold('Expected entry group is collapsed or unreadable',selector=group.get('selector')); continue
        if group.get('observed_complete') is not True:
            hold('Repeater needs explicit current observed_complete certification', selector=group.get('selector')); continue
        if not locator(group.get('selector')) or not isinstance(entries, list) or not entries or any(not isinstance(e,dict) for e in entries):
            hold('Repeater requires current explicit entries'); continue
        for entry in entries:
            all_entries.append((group,entry))
    owners = {}
    for identity, binding in bound.items():
        if binding is None:
            continue
        field, rule = binding
        selected = []
        for group,entry in all_entries:
            members = entry.get('field_selectors')
            if not isinstance(members, list):
                continue
            member_keys = {key(s) for s in members}
            if {key(s) for s in controls(field)} <= member_keys:
                selected.append((group,entry))
        if len(selected) != 1:
            hold('Field needs one observed group and entry owner', selector=field['selector']); continue
        owners[identity] = selected[0]
    paths_seen = set()
    for group in repeaters:
        entries = group.get('entries') or []
        relevant = [(identity,bound[identity]) for identity,(g,e) in owners.items() if g is group]
        if not relevant:
            if entries:
                hold('Repeater has no source-backed current entry mapping', selector=group.get('selector'))
            continue
        paths = {binding[1]['profile_path'] for _,binding in relevant}
        if len(paths) != 1:
            hold('One repeater mixes source entry types', selector=group['selector']); continue
        path = next(iter(paths))
        items = profile.get(path)
        if not isinstance(items, list):
            hold('Chosen profile needs explicit entry data', profile_path=path); continue
        if path in paths_seen:
            hold('Multiple repeaters claim one profile collection', profile_path=path); continue
        paths_seen.add(path)
        if any(not isinstance(i,dict) for i in items):
            hold('Chosen profile entries must be explicit objects', profile_path=path); continue
        required_facts = [r for r in RULES if r['profile_path']==path and r.get('source_required')]
        unknown = False
        for index,item in enumerate(items):
            for rule in required_facts:
                supplied=item.get(rule['item_path'])
                if isinstance(raw(supplied),bool) and not (isinstance(supplied,dict) and supplied.get('confirm')):
                    continue
                facts=dict(profile_key=path+'.'+str(index)+'.'+rule['item_path'],type='checkbox',profile_fact=True,
                    profile_path=path,item_index=index,group_selector=group['selector'],
                    source=dict(source='apply_workday.py',symbol='fill_my_experience',source_expression=rule['source_expression']))
                if index<len(entries):
                    entry=entries[index]
                    known=[binding for identity,binding in relevant if owners[identity][1] is entry and
                           (binding[1]['item_path']==rule['item_path'] or (binding[1].get('when')or{}).get('path')==rule['item_path'])]
                    if known:
                        field,binding=next((pair for pair in known if pair[1]['item_path']==rule['item_path']),known[0])
                        facts.update(selector=field['selector'],entry_selector=entry['selector'],field=field,
                            binding=dict(selector=field['selector'],item_path=binding['item_path'],**({'when':binding['when']} if 'when' in binding else {})))
                hold('The source work loop requires a confirmed current boolean before any entry action',code='ADAPTER_ENTRY_FACT_REQUIRED',**facts)
                unknown=True
        if unknown:
            continue
        if len(entries)>len(items):
            hold('Current entries do not completely cover the chosen profile', selector=group['selector'], profile_path=path); continue
        if len({key(e.get('selector')) for e in entries}) != len(entries) or any(not locator(e.get('selector')) for e in entries):
            hold('Entry selectors must be exact and distinct', selector=group['selector']); continue
        plan = dict(selector=group['selector'], profile_path=path, observed_complete=True, entries=[])
        problems_before = len(result['holds'])
        jobs = (context.get('material') or {}).get('jobs')
        if path == 'work_history' and jobs is not None:
            normalized = [dict(j, employer=j.get('company')) if isinstance(j,dict) else j for j in jobs] if isinstance(jobs,list) else None
            chosen = (context.get('entry_sources') or {}).get(path)
            comparable = ('title','employer','description','current','start','end')
            if normalized is None or len(normalized) != len(items) or any(not isinstance(j,dict) or any(raw(j.get(k)) != raw(i.get(k)) for k in comparable) for j,i in zip(normalized or [],items)):
                if chosen != 'profile':
                    hold('Material jobs differ from profile; choose a source explicitly', profile_path=path)
        for index,(entry,item) in enumerate(zip(entries,items)):
            members = entry.get('field_selectors')
            selected = [binding for identity,binding in relevant if owners[identity][1] is entry]
            covered = [s for field,rule in selected for s in controls(field)]
            if not isinstance(members,list) or not members or len({key(s) for s in members}) != len(members) or {key(s) for s in members} != {key(s) for s in covered}:
                hold('Entry control coverage is incomplete or ambiguous', selector=entry['selector']); continue
            if len({rule['item_path'] for field,rule in selected}) != len(selected):
                hold('Multiple controls claim one source entry value', selector=entry['selector']); continue
            if not any(rule['item_path'] == ('title' if path == 'work_history' else 'school') for field,rule in selected):
                hold('Entry lacks its source anchor', selector=entry['selector']); continue
            planned = dict(selector=entry['selector'], item_index=index, fields=[])
            for field,rule in selected:
                item_path = rule['item_path']
                value = raw(item.get(item_path))
                condition = rule.get('when')
                binding = dict(selector=field['selector'], item_path=item_path, **({'when':condition} if condition else {}))
                # Coverage describes observed ownership even while a value is
                # missing or its exact source predicate is currently false.
                planned['fields'].append(binding)
                def missing_fact(reason, fact_path, fact_type):
                    hold(reason, code='ADAPTER_ENTRY_FACT_REQUIRED',
                         profile_key=path+'.'+str(index)+'.'+fact_path, type=fact_type,
                         selector=field['selector'],
                         group_selector=group['selector'], entry_selector=entry['selector'],
                         profile_path=path, item_index=index, binding=binding, field=field)
                if condition:
                    supplied = item.get(condition['path'])
                    fact = raw(supplied)
                    if not isinstance(fact, bool) or isinstance(supplied,dict) and supplied.get('confirm'):
                        missing_fact('Source branch requires an explicit confirmed current boolean', condition['path'], 'checkbox'); continue
                    if fact != condition['equals']:
                        inactive_value = field.get('value')
                        known_false_controller = (item_path == condition['path'] and condition['equals'] is True and fact is False and
                            field.get('type') == 'checkbox' and (field.get('write') or {}).get('command') == 'check' and inactive_value == 'No')
                        empty = inactive_value in ('', None) or known_false_controller
                        if not empty:
                            hold('Observed value differs from the inactive source branch; no clearing rule is proven',
                                 code='ADAPTER_ENTRY_BRANCH_MISMATCH', selector=field['selector'],
                                 profile_key=path+'.'+str(index)+'.'+condition['path'], type='checkbox', binding=binding, field=field,
                                 profile_path=path,item_index=index,group_selector=group['selector'],entry_selector=entry['selector'])
                        continue
                if path == 'work_history' and item_path == 'employer' and 'company' in item and raw(item['company']) != value:
                    hold('Canonical employer conflicts with source company', selector=field['selector']); continue
                supplied = item.get(item_path)
                if value is None or value == '' or isinstance(supplied,dict) and supplied.get('confirm'):
                    missing_fact('Observed entry field needs a confirmed profile fact', item_path, field.get('type') or 'text'); continue
                if rule.get('transform') == 'year' and str(value) != str(value)[:4]:
                    hold('Source year projection needs explicit projected material', selector=field['selector']); continue
                if path == 'education' and item_path == 'gpa' and raw(item.get('gpa_scale')) not in (None,'','4','4.0'):
                    hold('Source GPA scale projection needs explicit projected material', selector=field['selector']); continue
                if path == 'education' and item_path == 'field' and index == 0 and answers:
                    # Source answer matching must be preserved before emitting an item-path-only plan.
                    override = find_answer(answers, 'Field of Study')
                    if override and override != value:
                        hold('Saved Field of Study overrides the profile; explicit projection required', selector=field['selector']); continue
            save = entry.get('save_control')
            if 'save_control' not in entry:
                hold('Entry completion needs an explicit current Save observation',
                     code='ADAPTER_ENTRY_COMPLETION_UNPROVEN', selector=entry['selector'])
            elif save is not None:
                if not isinstance(save,dict) or not locator(save.get('selector')):
                    hold('Entry Save lacks its current control contract', selector=entry['selector'])
                else:
                    planned['save'] = save
            elif INLINE_COMPLETION is not None:
                planned['completion'] = INLINE_COMPLETION
            else:
                hold('Inline completion lacks exact known Workday source proof',
                     code='ADAPTER_ENTRY_COMPLETION_UNPROVEN', selector=entry['selector'])
            plan['entries'].append(planned)
        if len(result['holds']) == problems_before:
            candidates.append(plan)
    # Any unresolved source field could be an omitted required part of a group.
    if not result['holds']:
        result['groups'] = candidates
    return result

def run(payload):
    if not isinstance(payload,dict) or not isinstance(payload.get('context'),dict) or not isinstance(payload.get('arguments'),dict):
        raise ContextError('Explicit context and input objects required')
    if payload.get('operation','resolve-entries') != 'resolve-entries':
        error = ValueError('Unknown entry operation'); error.code='ADAPTER_OPERATION'; raise error
    return resolve_entries(payload['context'],payload['arguments'])

if __name__ == '__main__':
    import sys
    try:
        print(json.dumps({'ok':True,'data':run(json.load(sys.stdin))}, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok':False,'code':getattr(error,'code','ADAPTER_ENTRY_FAILED'),
                          'error':str(error) if getattr(error,'code',None) else 'Entry snapshot could not be resolved'}))
        raise SystemExit(2)
'''


def _command(site):
    config = dict(site=site, name='entry-bindings', browser=False, access='read',
        description='Bind observed entry fields to an explicit chosen profile snapshot.',
        args=[dict(name='helper',type='string',default='resolve-entries'),dict(name='context',type='string'),
              dict(name='input',type='string',default='{}')])
    return ("import {cli} from '@jackwener/opencli/registry';\nimport {spawnSync} from 'node:child_process';\n"
        "import {fileURLToPath} from 'node:url';\ncli({..." + json.dumps(config) + ",func:async(args)=>{\n"
        "let context,input;try{context=JSON.parse(args.context);input=JSON.parse(args.input||'{}');}catch{throw Object.assign(Error('Explicit snapshot JSON required'),{code:'ADAPTER_CONTEXT_REQUIRED'});}\n"
        "const reply=spawnSync('python3',['-I',fileURLToPath(new URL('./entry-bindings.py',import.meta.url))],"
        "{input:JSON.stringify({operation:args.helper,context,arguments:input}),encoding:'utf8',timeout:10000,maxBuffer:1048576});\n"
        "let result;try{result=JSON.parse(reply.stdout);}catch{throw Object.assign(Error('Entry binding protocol failed'),{code:'ADAPTER_ENTRY_FAILED'});}\n"
        "if(reply.error||reply.status!==0||result.ok!==true)throw Object.assign(Error(result.error||'Entry binding failed'),{code:result.code||'ADAPTER_ENTRY_FAILED'});\n"
        "return result.data;}});\n")


def render_entry_bindings(source, site):
    """Render source-derived field meanings; source browser code is inert evidence only."""
    result = dict(files={},command=None,source_modules=[],proof=[],replacements={},pending=[],context_schema=deepcopy(CONTEXT_SCHEMA))
    if site != 'workday':
        return result
    if not hasattr(source,'module'):
        from site_adapter_import import Source
        source = Source(Path(source))
    module = source.module('apply_workday')
    function = next((n for n in module['tree'].body if isinstance(n,ast.FunctionDef) and n.name == 'fill_my_experience'),None)
    if function is None:
        result['pending'] = [dict(source='apply_workday.py',symbol='fill_my_experience',reason='Source entry function is absent')]
        return result
    try:
        rules = _rules(function)
    except (ValueError,TypeError,AttributeError,IndexError) as error:
        result['pending'] = [dict(source='apply_workday.py',symbol='fill_my_experience',reason=str(error))]
        return result
    # Use the actual pure saved-answer matcher, not a second interpretation of its precedence.
    from site_helper_extensions import _Expansion
    from site_answer_bindings import _verify
    expansion = _Expansion(source,'apply')
    expansion.reference('apply','find_answer')
    tree = ast.fix_missing_locations(ast.Module(body=[*expansion.imports.values(),*expansion.constants.values(),
        *[n for n in expansion.functions.values() if n is not None]],type_ignores=[]))
    _verify(tree,expansion)
    expected=_expected_steps(source,rules)
    code = ('from __future__ import annotations\nimport json\n' + ast.unparse(tree) + '\nRULES = ' + repr(rules) +
            '\nINLINE_COMPLETION = ' + repr(_inline_completion(function)) + '\nEXPECTED_STEPS = ' + repr(expected) + '\n' + RUNNER)
    proof = dict(source='apply_workday.py',symbol='fill_my_experience',
        source_sha256=hashlib.sha256(ast.unparse(function).encode()).hexdigest(),status='verified',
        subset='current observed entry field bindings',
        proof=['test_site_entry_bindings.py::test_entry_bindings_through_public_opencli',
               'test_site_entry_bindings.py::test_ambiguous_or_incomplete_observations_hold'])
    result.update(files={'entry-bindings.py':code,'entry-bindings.js':_command(site)},
        command=dict(name='entry-bindings',site=site,browser=False,transport='public',help='Bind current observed Workday entry fields to the chosen profile snapshot.'),
        source_modules=sorted({'apply_workday.py',*[name+'.py' for name,_ in (*expansion.functions,*expansion.constants)]}),proof=[proof],
        entry_rules=rules, normalizations=[dict(source_key='company',profile_path='work_history',item_path='employer',
            provenance='apply_workday.fill_my_experience j[company]; explicit canonical work_history employer mapping',conflict='hold')],
        entry_resolver=dict(company='entry-bindings',arguments=['--helper','resolve-entries'],context_schema=deepcopy(CONTEXT_SCHEMA),version=1,enabled=True))
    if expected is not None:
        result['entry_resolver']['expected_steps']=expected
    return result


# Whole parsed environments bind the inert fixture and reviewed e413 source.
# Browser functions are evidence only; only pval -> pget -> pnode is emitted.
_LINK_MODULES = {
    'apply_workday': {'0c21305cbbc1aeacae4d9340b73b20804a485869f11c769e203e540a53e1fad1',
                      '839d9277d8fad8e2a0edb24a8397449f0c110de748a7080e99672dfd89543d18'},
    'apply': {'bda2b683b104d8d4015df46509d3abe9b260f12a9e8bd60ef2470387bf61b753',
              'bd7ba8615ec45ce5bb1f3b5c20111322e3808d2b1835ab5e2f67b9b35dc18eb7'},
    'workday_page': {'d72f25bb492c0000c9d3bb791c13001fa9c3943a9b53acbd3df7657bb4d0cd52',
                     '55b53a5fd26972e7b7f34cbc2e5a9e028473ebb1c4d9cd531fbdf8b95f17d64c'},
}

_LINK_RUNNER = r'''
def resolve_links(context, arguments):
    from copy import deepcopy
    profile, page = context.get('profile'), arguments.get('page')
    effective = context.get('effective', {})
    if not isinstance(profile, dict) or not isinstance(page, dict) or not isinstance(effective, dict):
        raise ContextError('Explicit profile, page and effective-value objects required')
    if set(effective) - set(POLICY['paths']):
        raise ContextError('Effective values must retain original source paths')
    selected = deepcopy(profile)
    for path, value in effective.items():
        parent, name = path.split('.')
        if not isinstance(selected.get(parent, {}), dict):
            raise ContextError('The source profile parent must be an object')
        selected.setdefault(parent, {})[name] = value
    sources = []
    for label, path in zip(POLICY['order'], POLICY['paths']):
        value, meta = pval(selected, path)
        sources.append(dict(id=label.lower(), label=label, source_ref=path, value=value, meta=meta))
    fields, rows, groups = page.get('fields'), page.get('site_fields'), page.get('repeaters')
    adds = arguments.get('adds')
    if (any(not isinstance(value, list) for value in (fields, rows, groups, adds)) or
            any(not isinstance(row, dict) for row in fields + rows + groups) or
            any(not isinstance(add, dict) or not isinstance(add.get('ctx'), str) or
                not isinstance(add.get('ref'), dict) for add in adds)):
        raise ContextError('Complete current native/source inventories and observed Add data required')
    result = dict(version=1, kind='ordered-scalars', sources=sources, dedicated=[], rows=[], groups=[],
                  eligible=False, holds=[], evidence=EVIDENCE,
                  list_state=('open' if arguments['options']['options'] else 'closed')
                    if isinstance(arguments.get('options'),dict) and isinstance(arguments['options'].get('options'),list) else 'unknown')
    def hold(reason):
        result['holds'].append(dict(code='ADAPTER_LINK_OBSERVATION', reason=reason))
    def native(row):
        selector = ref_selector((row.get('refs') or {}).get('input'))
        matches = [field for field in fields if field.get('selector') == selector] if isinstance(selector,str) else []
        if len(matches) != 1:
            hold('Link input needs a unique document-root native reference; nth/root guesses are unsupported')
            return None
        if not isinstance(row.get('value'),str) or row['value'] != matches[0].get('value') or row.get('visible') is False:
            hold('Source FIELD value and native readback must agree in the same current observation')
            return None
        return selector
    dedicated = [row for row in rows if row.get('aid') == POLICY['dedicated_aid']]
    if len(dedicated) > 1:
        hold('Multiple dedicated fields are outside this bounded contract')
    elif dedicated:
        selector = native(dedicated[0])
        if selector is not None:
            result['dedicated'].append(dict(source_id=POLICY['order'][0].lower(), selector=selector))
    for row in rows:
        if row.get('aid') not in POLICY['url_aids']:
            continue
        selector = native(row)
        if selector is None:
            continue
        owners = [(group, entry) for group in groups for entry in group.get('entries', [])
                  if selector in entry.get('field_selectors', [])]
        if len(owners) != 1:
            hold('Every URL row needs exact observed repeater ownership')
            continue
        group, entry = owners[0]
        result['rows'].append(dict(selector=selector, group_selector=group.get('selector'),
                                   entry_selector=entry.get('selector')))
    eligible_adds = [add for add in adds if any(word in add['ctx'] for word in POLICY['entry_contexts'])]
    result['eligible'] = bool(result['rows'] or eligible_adds)
    matching_adds = [add for add in adds if any(word in add['ctx'] for word in POLICY['add_contexts'])]
    chosen = ref_selector(matching_adds[0]['ref']) if matching_adds else None
    targets = {row['group_selector'] for row in result['rows']}
    if chosen is not None and result['eligible']:
        targets.update(group.get('selector') for group in groups
                       if (group.get('add_control') or {}).get('selector') == chosen)
    if len(targets) > 1:
        hold('This bounded projection requires one exact URL group')
    for selector in targets:
        matches = [group for group in groups if group.get('selector') == selector]
        if len(matches) != 1:
            hold('The URL group is ambiguous')
            continue
        group = matches[0]
        result['groups'].append(dict(selector=selector, observed_complete=group.get('observed_complete'),
            completion=dict(mode='inline', evidence=EVIDENCE['inline']),
            add_selector=chosen if (group.get('add_control') or {}).get('selector') == chosen else None))
    if result['holds']:
        return result
    return result


def run_links(payload):
    if payload.get('operation', 'resolve-links') != 'resolve-links':
        error = ValueError('Unknown link operation'); error.code='ADAPTER_OPERATION'; raise error
    return resolve_links(payload['context'], payload['arguments'])

if __name__ == '__main__':
    import sys
    try:
        print(json.dumps({'ok':True,'data':run_links(json.load(sys.stdin))}, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok':False,'code':getattr(error,'code','ADAPTER_LINK_FAILED'),
                          'error':str(error) if getattr(error,'code',None) else 'Link snapshot could not be resolved'}))
        raise SystemExit(2)
'''


def _link_context(source, *, reader=False):
    from site_adapter_import import Source
    from site_answer_bindings import _module_binding, _verify
    from site_helper_extensions import _Expansion
    from site_helper_port import stdlib_shadowed
    # A supplied Source may have cached ASTs. Bind the actual current files.
    source = Source(Path(getattr(source, 'root', source)), expected=getattr(source, 'expected', None))
    admitted = {name:set(values) for name,values in _LINK_MODULES.items()}
    if reader:
        admitted['workday_page'].add(_LINK_READER_ENV)
    binding = _module_binding(source, admitted)
    if binding is None or any(stdlib_shadowed(source.root, source.module(name)['tree'], implicit=('json','sys','copy'))
                              for name in _LINK_MODULES):
        return None
    function = next(n for n in source.module('apply_workday')['tree'].body
                    if isinstance(n, ast.FunctionDef) and n.name == 'fill_links')
    first = function.body[1].value
    order = source.value('apply_workday', first.generators[0].iter)
    prefix = first.elt.elts[1].value.args[1].values[0].value
    url_aids = next(source.value('apply_workday', n.value) for n in function.body if isinstance(n, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == 'url_aids' for t in n.targets))
    dedicated = next(n.comparators[0].value for n in ast.walk(function) if isinstance(n, ast.Compare)
                     and isinstance(n.comparators[0], ast.Constant) and n.comparators[0].value == 'formField-linkedInAccount')
    contexts = [n.left.value for n in ast.walk(function) if isinstance(n, ast.Compare)
                and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str) and
                isinstance(n.ops[0], ast.In) and isinstance(n.comparators[0], ast.Subscript) and
                ast.unparse(n.comparators[0]) == "a['ctx']"]
    add = next(n for n in ast.walk(function) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'WP.add_block')
    policy = dict(order=order, paths=[prefix + label.lower() for label in order], dedicated_aid=dedicated,
                  url_aids=url_aids, entry_contexts=contexts, add_contexts=source.value('apply_workday', add.args[1]))
    expansion = _Expansion(source, 'apply_workday')
    expansion.reference('apply_workday', 'pval')
    tree = ast.fix_missing_locations(ast.Module(body=[*expansion.imports.values(), *expansion.constants.values(),
        *[node for node in expansion.functions.values() if node is not None]], type_ignores=[]))
    _verify(tree, expansion)
    sha = hashlib.sha256(ast.unparse(function).encode()).hexdigest()
    evidence = dict(source='apply_workday.py', symbol='fill_links', source_sha256=sha, modules=binding,
                    inline='fill_links closure sha256:' + sha + '; set_text/Add with no entry Save; require full native readback')
    return source, binding, policy, tree, evidence, admitted


def render_link_bindings(source, site):
    """Opt-in public DATA projection; never installs a Workflow consumer."""
    result = dict(files={}, command=None, proof=[], replacements={}, pending=[])
    if site != 'workday':
        return result
    from site_adapter_import import Source
    from site_answer_bindings import _module_binding
    context = _link_context(source)
    if context is None:
        result['pending'] = [dict(source='apply_workday.py', symbol='fill_links', reason='Unrecognized current source closure or shadowed standard library')]
        return result
    source, binding, policy, tree, evidence, _ = context
    code = ('from __future__ import annotations\nimport json\n' + ast.unparse(tree) +
            '\nPOLICY = ' + repr(policy) + '\nEVIDENCE = ' + repr(evidence) + '\n' +
            RUNNER.split('def resolve_entries(', 1)[0] + _LINK_RUNNER)
    # The same public command transport; only its data operation/file names differ.
    command = _command(site).replace('entry-bindings', 'link-bindings').replace('resolve-entries', 'resolve-links')
    if _module_binding(Source(source.root, expected=source.expected), _LINK_MODULES) != binding:
        raise Refused('ADAPTER_SOURCE_CHANGED', 'The link source changed during its data projection build.')
    result.update(files={'link-bindings.py':code, 'link-bindings.js':command},
        command=dict(name='link-bindings', site=site, browser=False, transport='public',
                     help='Project observed ordered scalar links; data only, no Workflow dispatch.'),
        policy=policy, proof=[dict(evidence, status='verified', subset='ordered scalar DATA only; no native/whole-helper retirement')])
    return result


# Separate inert reader environment adds the exact original STATE. The old
# DATA-only environment deliberately has no STATE and remains independently bound.
_LINK_READER_ENV = 'b566f630e2dbe717fa9e27d43479ae6b48a3a10b1bc1c41ef130f8d66885abe6'
_LINK_READER_LITERALS = {
    'PRELUDE':'e55e5bddc452a8016e991155a3a1b24520de9adf260a33e00afd4f53102e506e',
    'STATE':'ac0a52a75a385f63722b9fd1fe69f1cb23f039238b21a580eeafa79fcfac92a7',
    'FIELDS':'8d8f9f783c37fb155f67a7ebd8e6a0e255a5c587d742d364a1dbabc1d1f3d226',
    'READ':'393acfef00d31f0c97beb85102d8fd74c96b597683652d1ecd39c93d7e6c4d5d',
    'ADDS':'bc9175d92ca5cb2a0ea3b01e52df647e24b8e927b82c2bb9bf6e487ad62497f1',
    'OPTIONS':'97952da87d9dfa36e6acc9a8f1045008acc0ae9caef62e724765b296c4aa4ccf',
    'HEADING':'96c71258e4434698016efb9ce741cd75f906fbf12b5c3cfafef1c1bb1ecb9626',
}

_LINK_OBSERVATION = r'''(observation => {
  const fail=()=>{throw Object.assign(Error('The source links observation is incomplete or collides with existing data'),{code:'ADAPTER_LINK_OBSERVATION'});};
  if(!observation || !observation.state || Array.isArray(observation.state) ||
      !Array.isArray(observation.fields))fail();
  const existing=observation.state.entry_observations;
  if(existing!==undefined && (!existing || typeof existing!=='object' || Array.isArray(existing) || 'links' in existing))fail();
  const adds=(__ADDS__)(),options=(__OPTIONS__)();
  if(!Array.isArray(adds) || !options || !Array.isArray(options.options))fail();
  return {...observation,state:{...observation.state,entry_observations:{...(existing || {}),
    links:{version:1,adds,options,evidence:__EVIDENCE__,holds:[]}}}};
})'''

_LINK_READER = r'''((page,observation,helpers) => {
  __PRELUDE__
  const evidence=__EVIDENCE__,policy=__POLICY__;
  const state=page?.site_state;
  // Only the new carrier and proven observation annotations may change.
  const output={...page,site_state:state && typeof state==='object'?{...state}:state};
  const carrier=state?.entry_observations?.links;
  const capture=carrier && typeof carrier==='object'?{...carrier}:{version:1};
  capture.holds=Array.isArray(carrier?.holds)?[...carrier.holds]:[];
  const install=()=>{
    if(output.site_state && typeof output.site_state==='object' && !Array.isArray(output.site_state))
      output.site_state.entry_observations={...(state.entry_observations || {}),links:capture};
    return output;
  };
  const need=(condition,reason)=>{if(!condition)throw Error(reason);};
  try {
    need(state && typeof state==='object' && !Array.isArray(state),'Missing source state');
    need(carrier?.version===1 && Array.isArray(carrier.adds) && Array.isArray(carrier.options?.options) &&
      JSON.stringify(carrier.evidence)===JSON.stringify(evidence) && Array.isArray(carrier.holds) &&
      carrier.holds.length===0,'Missing or changed raw source capture');
    need(Array.isArray(page.fields) && Array.isArray(page.controls) && Array.isArray(page.repeaters) &&
      Array.isArray(observation.fields),'Missing complete given inventories');
    need(page.url===state.url && page.url===location.href && page.text===document.body.innerText,
      'The given page URL/body text does not match its source DOM observation');
    need(!page.challenge && !page.signed_out && !page.blocked && !page.confirmation &&
      !(page.unknown || []).length && !(page.unreadable || []).length,'Native safety observation remains held');
    const safety=[...page.fields,...(page.safety_fields || [])];
    need(safety.every(field=>field && !field.human_only && field.type!=='password'), 'Personal/authentication controls remain held');
    need(page.repeaters.length===1,'One existing native collection group is required; absent/mixed groups are unsupported');
    const dom=(__ROOT__)(document),structured=(__STRUCTURED__),observe=(__OBSERVER__);
    const known=[...new Set([...page.fields.map(f=>f.selector),...page.repeaters.flatMap(g=>[
      g.selector,g.add_control?.selector,...(g.entries || []).flatMap(e=>[e.selector,...(e.field_selectors || [])])])])];
    need(known.every(value=>typeof value==='string' && value),'Document-root selectors are required');
    const exact=selector=>{
      const node=dom.resolve(selector);
      need(dom.root(node)===document,'A collection reference crossed its document root');
      return node;
    };
    const native=new Map(page.fields.map(field=>[field.selector,field]));
    need(native.size===page.fields.length && new Set(page.fields.map(f=>f.name)).size===page.fields.length,'Native field identities are ambiguous');
    const selector=node=>{
      const refs=known.filter(value=>exact(value)===node);
      return refs.length===1?refs[0]:dom.locator(node);
    };
    const discovered=structured({root:document,queryAll:dom.all,visible:VIS,selector,
      label:node=>node.getAttribute('aria-label') || LABEL_FOR(node) || T(node),
      humanOnly:node=>node.type==='password' || node.getAttribute('autocomplete')==='one-time-code'}).repeaters;
    need(discovered.length===1,'Current DOM discovery has absent/mixed groups');
    const given=page.repeaters[0],actual=discovered[0];
    const scope=exact(given.selector);
    const forms=dom.all('form').filter(VIS);
    need(forms.length===1 && dom.contains(forms[0],scope),'The collection has no unique current native form');
    const visibleWithin=(surface,control)=>{
      const proof=observe({surface_selector:surface,control_selector:control,blocking_selectors:[]});
      need(proof?.surface?.visible===true && proof?.control?.visible===true && proof.control.contained===true,
        'The shared native observation cannot see the bounded control');
      need(!dom.closest(exact(control),'[inert],[aria-hidden=true],[aria-disabled=true]'),
        'The bounded control has an inactive native ancestor');
    };
    need(typeof given.name==='string' && given.name && !given.collapsed && !given.unreadable &&
      typeof actual.selector==='string' && actual.selector===given.selector && actual.name===given.name,
      'Given group does not match native DOM discovery');
    need(Array.isArray(given.entries) && given.entries.length>0 && given.entries.length===actual.entries.length &&
      new Set(given.entries.map(e=>e.selector)).size===given.entries.length &&
      new Set(given.entries.map(e=>e.name)).size===given.entries.length,'Given entry identities are absent or ambiguous');
    const ref=reference=>{
      need(reference && typeof reference.sel==='string' && reference.nth==null &&
        Object.keys(reference).every(key=>['sel','nth','facts'].includes(key)),'Source nth/root references are unsupported');
      const node=exact(reference.sel),facts=reference.facts || {};
      need(typeof facts==='object' && !Array.isArray(facts) &&
        !['id','root','roots','root_id','root_path'].some(key=>key in facts) &&
        (!facts.tag || facts.tag===node.localName) && (facts.type==null || facts.type===node.getAttribute('type')) &&
        (facts.role==null || facts.role===node.getAttribute('role')) &&
        (!facts.aid || facts.aid===node.id || facts.aid===node.getAttribute('data-automation-id')),'Source reference facts changed');
      return node;
    };
    const urls=observation.fields.filter(field=>policy.url_aids.includes(field.aid));
    const owned=new Set();
    for(let index=0;index<given.entries.length;index++) {
      const entry=given.entries[index],live=actual.entries[index];
      need(typeof entry.selector==='string' && entry.selector===live.selector && entry.name===live.name &&
        typeof entry.name==='string' && entry.name && dom.contains(scope,exact(entry.selector)) &&
        Object.hasOwn(entry,'save_control') && entry.save_control===null && live.save_control===null,
        'An existing row lacks exact inline/no-Save ownership');
      need(Array.isArray(entry.field_selectors) && entry.field_selectors.length===1 &&
        JSON.stringify(entry.field_selectors)===JSON.stringify(live.field_selectors),'The whole scalar row is not represented');
      const key=entry.field_selectors[0],field=native.get(key),node=exact(key);
      visibleWithin(entry.selector,key);
      need(!owned.has(key) && field && dom.contains(exact(entry.selector),node) &&
        ['text','textarea','url'].includes(field.type) && !field.disabled && !field.readonly &&
        node.localName===(field.type==='textarea'?'textarea':'input') && node.type===field.type &&
        JSON.stringify(field.write)==='{"command":"fill"}' && JSON.stringify(field.compare)==='{"mode":"exact"}' &&
        typeof field.form==='string' && exact(field.form)===forms[0] && node.form===forms[0] &&
        !node.matches(':disabled') && !node.readOnly && !node.hasAttribute('inert') && VIS(node),
        'The native scalar field contract is unsupported');
      const matches=urls.filter(row=>ref(row.refs?.input)===node);
      need(matches.length===1 && matches[0].value===field.value && node.value===field.value,
        'Source/native/DOM values or ownership disagree');
      owned.add(key);
    }
    need(owned.size===urls.length,'Every physical URL row must be retained exactly once');
    const adds=carrier.adds.filter(add=>typeof add?.ctx==='string' && policy.add_contexts.some(word=>add.ctx.includes(word)));
    const add=given.add_control,button=exact(add?.selector);
    visibleWithin(given.selector,add.selector);
    need(add && actual.add_control?.selector===add.selector && adds.length>0 && ref(adds[0].ref)===button &&
      dom.contains(scope,button) && button.matches('button[type=button],input[type=button]') &&
      typeof add.form==='string' && exact(add.form)===forms[0] && button.form===forms[0] &&
      !button.matches(':disabled') && button.getAttribute('aria-disabled')!=='true' && !button.hasAttribute('formaction') &&
      !button.hasAttribute('inert') && VIS(button) && add.type==='button' && add.enabled===true &&
      add.tag===button.localName && actual.add_control.tag===add.tag &&
      !add.final && !add.submitting && T(button)===add.visible_name &&
      (button.getAttribute('aria-label') || T(button))===add.accessible_name && add.name===actual.add_control.name,
      'The source Add is not the exact bounded native non-final control');
    const actions=dom.all('button,input[type=button],input[type=submit],a[href]',scope).filter(VIS);
    need(actions.length===1 && actions[0]===button,'The collection contains another unsupported action');
    const controls=page.controls.filter(control=>control.selector===add.selector);
    need(controls.length===1 && controls[0].type==='button' && controls[0].enabled===true &&
      controls[0].tag===add.tag && controls[0].name===add.name && controls[0].form===add.form &&
      controls[0].visible_name===add.visible_name && controls[0].accessible_name===add.accessible_name,
      'The complete native control inventory disagrees about Add');
    output.repeaters=page.repeaters.map(group=>({...group,observed_complete:true,
      add_control:{...group.add_control,non_submitting:true,evidence:evidence.inline}}));
    capture.attestation={group_selector:given.selector,entry_selectors:given.entries.map(e=>e.selector),
      completion:{mode:'inline',evidence:evidence.inline}};
  } catch(error) {
    capture.holds.push({code:'ADAPTER_LINK_OBSERVATION',reason:'Unsupported or changed source/native collection observation'});
  }
  return install();
})'''


def link_reader_parts(source, site):
    """Return opt-in read-only composition parts, never activation or an action."""
    result = dict(observation_transform=None, reader_extension=None, evidence=[], pending=[])
    if site != 'workday':
        return result
    context = _link_context(source, reader=True)
    if context is None:
        result['pending'] = [dict(source='workday_page.py', reason='Unrecognized current links reader closure')]
        return result
    source, binding, policy, _, evidence, admitted = context
    from site_adapter_import import _page_parts, Source
    from site_answer_bindings import _module_binding
    from root_actions import root_source
    from dismiss_controls import observer_source
    try:
        scripts = {name:source.constant('workday_page', name) for name in _LINK_READER_LITERALS}
        prelude, state, actual = _page_parts(source,'workday_page')
        if (any(not isinstance(value,str) or hashlib.sha256(value.encode()).hexdigest()!=_LINK_READER_LITERALS[name]
                for name,value in scripts.items()) or prelude!=scripts['PRELUDE'] or state!=scripts['STATE'] or
                actual.get('FIELDS')!=scripts['FIELDS']):
            raise ValueError('Reader literal binding changed')
    except (KeyError, ValueError, TypeError, FileNotFoundError):
        result['pending'] = [dict(source='workday_page.py', reason='Exact STATE/PRELUDE/reader literal closure required')]
        return result
    root = root_source()
    observer = observer_source()
    structured = Path(__file__).with_name('structured-page.js').read_text().strip()
    evidence = dict(evidence, reader_literals=dict(_LINK_READER_LITERALS), shared={
        'dom-roots.js':hashlib.sha256(root.encode()).hexdigest(),
        'structured-page.js':hashlib.sha256(structured.encode()).hexdigest(),
        'dismiss_controls.observer_source':hashlib.sha256(observer.encode()).hexdigest()})
    transform = _LINK_OBSERVATION.replace('__ADDS__',scripts['ADDS']).replace('__OPTIONS__',scripts['OPTIONS']).replace('__EVIDENCE__',json.dumps(evidence))
    extension = (_LINK_READER.replace('__PRELUDE__',scripts['PRELUDE']).replace('__ROOT__',root)
        .replace('__STRUCTURED__',structured).replace('__OBSERVER__',observer)
        .replace('__POLICY__',json.dumps(policy)).replace('__EVIDENCE__',json.dumps(evidence)))
    if _module_binding(Source(source.root,expected=source.expected),admitted)!=binding:
        raise Refused('ADAPTER_SOURCE_CHANGED','The links reader source changed during composition.')
    result.update(observation_transform=transform, reader_extension=extension, evidence=[evidence])
    return result
