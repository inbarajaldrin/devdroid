"""AST-only ports of site answers bound to explicit career data snapshots."""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from runtime import Refused
from site_helper_extensions import _Expansion

ROOTS = {
    'bamboohr': ('apply_bamboohr', ('date_available', 'highest_finished')),
    'smartrecruiters': ('apply_smartrecruiters', ('answer',)),
    'workday': ('apply_workday', ('prefill_source', 'education_entries', 'my_information_specs', 'resolve')),
    'linkedin': ('apply_linkedin', ('decide',)),
}
_LINKEDIN_DECIDE_AST_SHA256 = '89888dc702ff972c3e68620cc9f12959a597056d268bd400053dcb86725279cd'
_LINKEDIN_RUN_AST_SHA256 = '10f51b3c5bed16759f018cf5cc6baa7bd7896898a592cd9a787cd0015da2395d'
CONTEXT_MODULE = '_career_bound_answer_context'
# Complete parsed-module environments include imports, defaults, decorators,
# captures and initializers. The two admitted shapes are the reviewed source
# snapshot and its inert AST fixture. Unknown code withholds only this opt-in.
_CHOICE_MODULES = {
    'apply_linkedin': {'0d032ac2c94efd3adef8d61f1ad22e22c89b318c5a5861dc37b5c345bec71bf7', '3df0a662715e94a09f0113928d175a85612f710d1bbd5310de20d559aaaa7bec'},
    'linkedin_page': {'91aa039b398f8e197cf9c5e0618ccafa9b8eaba5eeb5e2cfa3d25ba90e067037', 'c603cd247e42110c8870cb64313a07906cd23285093a57f4492a9ee08caa520a'},
    'form_page': {'b4225d81584252a0e65e54961e01259d2e3af093efb55b81e21b778c4919bee9', 'e8578bfe1a2ab6df379f88a855fe7127fc8075a1734353787ea2bd129ab4be1a'},
    'workday_page': {'c67dcfd57efd10108d992dfbd41825073c558654e6c0b423798d344691d9e9e1', 'd72f25bb492c0000c9d3bb791c13001fa9c3943a9b53acbd3df7657bb4d0cd52'},
    'apply': {'5d772edb316bf5801f8620970aafe7ddb95d988bc1aac623b435f88bb6a0d3f0', 'bda2b683b104d8d4015df46509d3abe9b260f12a9e8bd60ef2470387bf61b753'},
    'custom_apply': {'51d48a902e868afc8bd83c9d5ee21d7df0825593db67491b4c1050b9841a0233', '6ae6597421af0a92c5f91f276570b2e420cf698283296b3acdc5e44e2634f5ee'},
    'apply_workday': {'0c21305cbbc1aeacae4d9340b73b20804a485869f11c769e203e540a53e1fad1', 'c78e97ffd277cdc03658b5c6917f8258c6064ac140cb49638e2a82637cca73dc'},
    'answers_index': {'5efd58ab4825a826cfeee5ab0b11a84b1b2a6bd9d80c7ae1b2c5dd3c2fdad026', '76ce0a2274183af5f9446d9de5928bd5d573e66de5cdb0aa2998e40faa5b8596'},
}
_INFORMATION_POLICY_MODULES = {
    'apply_workday': {'0c21305cbbc1aeacae4d9340b73b20804a485869f11c769e203e540a53e1fad1',
                      'b74cae955024999b8b6736df75ee4a0a565e4bba5d40561f7e2587fef95a9e5b'},
    'workday_page': {'d72f25bb492c0000c9d3bb791c13001fa9c3943a9b53acbd3df7657bb4d0cd52',
                     '4a8b6ba7c2b640595bc70fc67dbce0c7bec0401f5e7733609cf55e0c15cbdfa5'},
    'apply': _CHOICE_MODULES['apply'],
}
_WRITE_POLICY_MODULES = {
    'answers_index': _CHOICE_MODULES['answers_index'],
    'apply': _CHOICE_MODULES['apply'],
    'apply_linkedin': {'0d032ac2c94efd3adef8d61f1ad22e22c89b318c5a5861dc37b5c345bec71bf7',
                       'b91e79cbbd003143457ce2a82985e38b386431b335e522961aa95d9f542c4239'},
    'apply_workday': _CHOICE_MODULES['apply_workday'],
    'custom_apply': _CHOICE_MODULES['custom_apply'],
    # Full FP module recognition includes BASE's ordered += MAXLEN initializer,
    # its T helper and FIELDS; recognizing only fit/plan would lose that evidence.
    'form_page': {'e8578bfe1a2ab6df379f88a855fe7127fc8075a1734353787ea2bd129ab4be1a',
                  'fbc10926a6248ed6d8ace34cdc334a1c234803a71d8e76b7d4ce217e7f5f029f'},
    'linkedin_page': _CHOICE_MODULES['linkedin_page'],
    'workday_page': _CHOICE_MODULES['workday_page'],
}


def _module_binding(source, admitted, *, ast_views=None):
    """Admit known syntax; optional trusted views affect only that comparison.

    Import candidates and returned raw/syntax evidence always use the original
    source tree. Views are compiler-owned AST data, not adapter callbacks.
    """
    from site_schema_reads import _fingerprint
    from site_helper_port import stdlib_shadowed
    if ast_views is not None and (type(ast_views) is not dict or
            any(not isinstance(tree,ast.Module) for tree in ast_views.values())):
        raise TypeError('Admission views must be compiler-owned module ASTs')
    evidence = []
    for module, accepted in admitted.items():
        path = Path(source.root) / (module + '.py')
        if not path.is_file():
            return None
        tree = source.module(module)['tree']
        view = tree if ast_views is None else ast_views.get(module, tree)
        if _fingerprint(view) not in accepted:
            return None
        if stdlib_shadowed(source.root,tree):return None
        evidence.append(dict(source=module + '.py', source_module_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                             syntax_sha256=_fingerprint(tree)))
    return evidence


def _choice_binding(source):
    return _module_binding(source, _CHOICE_MODULES)


def _write_policy_binding(source):
    evidence = _module_binding(source, _WRITE_POLICY_MODULES)
    if evidence and any(item['source_module_sha256'] != hashlib.sha256(
            source.module(item['source'].removesuffix('.py'))['text'].encode()).hexdigest() for item in evidence):
        return None
    return evidence


def _radio_binding(source, modules):
    admitted = modules | {'apply_workday', 'workday_page', 'apply'}
    if not admitted <= _INFORMATION_POLICY_MODULES.keys():
        return None
    evidence = _module_binding(source, {name:_INFORMATION_POLICY_MODULES[name] for name in sorted(admitted)})
    if evidence and any(item['source_module_sha256'] != hashlib.sha256(
            source.module(item['source'].removesuffix('.py'))['text'].encode()).hexdigest() for item in evidence):
        return None
    return evidence

CONTEXT_SOURCE = '''
SNAPSHOT = {}
def required(name, kind):
    if name not in SNAPSHOT or not isinstance(SNAPSHOT[name], kind):
        error = RuntimeError('Explicit core snapshot required: ' + name)
        error.code = 'ADAPTER_CONTEXT_REQUIRED'
        raise error
    return SNAPSHOT[name]
'''
CONTEXT_SCHEMA = dict(version=1, authority='data-only; never browser identity, grants or submission authority',
    required=['profile'], properties=dict(profile='object', answers='object', reuse_answers='array',
    fields='array', state='object', rules='array', company='string or null', posting_text='string',
    found_on='string or null', material='object', step_fields='array of actual observed source fields retaining fid, label, value, widget, required, pos and refs',
    step_labels='array of actual current step label strings', channel='explicit observed UI channel string or null'),
    branch_required='Missing inputs are refused when their original resolver branch needs them; pass explicit empty objects/lists for known absence.')
COVERAGE_SCHEMA = dict(version=1,required=['fields','step_fields'],
    authority='Current observation data only; no answer computation, browser or submission authority.',
    properties=dict(fields='complete current native field inventory with exact selectors and observed IDs',
                    step_fields='present current source observation array; [] means observed no source fields',state='optional observed state'))
WRITE_POLICY_CONTEXT_SCHEMA = dict(version=1, authority='data-only source prediction; no native counter proof or write authority',
    required=['profile','answers','reuse_answers','fields','state','rules','step_fields','step_labels',
              'channel','company','posting_text','found_on'],
    properties=deepcopy(CONTEXT_SCHEMA['properties']),
    source_observation='The uniquely owned returned source row retains widget and literal maxlen key presence; no native inference.')

WRITE_POLICY_RUNNER = '''
def resolve_write_policy(snapshot, arguments):
    if set(arguments) != {'field'}:
        raise ContextError('Write-policy input is exactly the current native field')
    shapes = {'profile':dict,'answers':dict,'reuse_answers':list,'fields':list,'state':dict,
              'rules':list,'step_fields':list,'step_labels':list,'channel':(str,type(None)),
              'company':(str,type(None)),'posting_text':str,'found_on':(str,type(None))}
    for key, kind in shapes.items():
        required(key, kind)
    if any(not isinstance(label,str) for label in snapshot['step_labels']):
        raise ContextError('step_labels must be actual observed strings')
    try:
        json.dumps(snapshot,allow_nan=False)
        json.dumps(arguments,allow_nan=False)
    except (TypeError,ValueError):
        raise ContextError('Write-policy context must be finite JSON data')
    field = arguments['field']
    source_field = _native_fid(snapshot,field)
    current = next(item for item in snapshot['fields'] if _same_locator(item.get('selector'),field['selector']))
    if json.dumps(field,sort_keys=True) != json.dumps(current,sort_keys=True):
        raise ContextError('Write-policy input must equal its complete current native observation')
    if source_field is None:
        return dict(version=1,matched=False)
    if (any(not isinstance(source_field.get(key),str) or not source_field[key] for key in ('fid','label','widget')) or
            type(source_field.get('required')) is not bool or 'value' not in source_field):
        raise ContextError('The owned source field must retain fid, label, widget, required and value')
    if (any(not isinstance(row.get('fid'),str) or not row['fid'] for row in snapshot['step_fields']) or
            len({row['fid'] for row in snapshot['step_fields']}) != len(snapshot['step_fields'])):
        raise ContextError('Source field IDs must be unique in the current observation')
    observation = dict(source_widget=source_field['widget'],present='maxlen' in source_field)
    if observation['present']:
        limit = source_field['maxlen']
        if limit is not None and (type(limit) not in (int,float) or limit < 0):
            raise ContextError('Observed maxlen must be null or a finite nonnegative number, never bool')
        observation['value'] = limit
    raw = OPERATIONS['decide'](CoreContext({key:value for key,value in snapshot.items() if key != 'reuse'}),source_field)
    if not isinstance(raw,dict):
        raise ContextError('Source decide must return its complete dictionary')
    fitted = BINDINGS['write_fit'](source_field,raw)
    result = dict(version=1,matched=True,raw_decision=raw,fitted_decision=fitted,maxlen_observation=observation)
    if 'needs' in fitted:
        if not isinstance(fitted['needs'],str) or not fitted['needs']:
            raise ContextError('Source needs must be an explicit reason')
        result['missing'] = fitted['needs']
    elif 'value' not in fitted or fitted['value'] is None:
        result['missing'] = 'The source has no fitted value'
    else:
        if type(fitted['value']) not in (str,int,float,bool):
            raise ContextError('A fitted answer must be a JSON scalar')
        ok, note = BINDINGS['write_plan'](source_field,fitted)
        if type(ok) is not bool or not isinstance(note,str):
            raise ContextError('Source plan must return its boolean/string prediction')
        result.update(value=fitted['value'],source_plan=dict(ok=ok,note=note))
    try:
        json.dumps(result,allow_nan=False)
    except (TypeError,ValueError):
        raise ContextError('Source write-policy prediction must be finite JSON data')
    return result
'''


RADIO_RUNNER = '''
def _radio_anchors(field):
    options, mapping = field.get('options'), field.get('option_selectors')
    if (field.get('write') != {'command':'check','option':True} or
            type(field.get('write',{}).get('option')) is not bool or field.get('compare') != {'mode':'exact'} or
            type(field.get('required')) is not bool or not isinstance(field.get('value'),str) or
            not isinstance(field.get('native_name'),str) or not field['native_name'].strip() or
            not _locator(field.get('form')) or not isinstance(options,list) or not options or
            any(not isinstance(text,str) or not text.strip() for text in options) or len(set(options)) != len(options) or
            not isinstance(mapping,dict) or list(mapping) != options):
        raise ContextError('Radio observations need their complete ordered native options and exact check contract')
    locators = list(mapping.values())
    if (any(not _locator(locator) for locator in locators) or
            any(_same_locator(locator,other) for index,locator in enumerate(locators) for other in locators[:index]) or
            sum(_same_locator(field.get('selector'),locator) for locator in locators) != 1 or
            field['value'] not in ['',*options]):
        raise ContextError('Radio options need distinct exact native locators and the observed group value')
    return locators

def _radio_contract(field,row):
    allowed = {'key','aid','aidNth','visible','widget','value','options','refs','required','label'}
    if (set(row) != allowed or type(row['key']) is not int or row['key'] < 0 or
            not isinstance(row['aid'],str) or not row['aid'].strip() or type(row['aidNth']) is not int or row['aidNth'] != 0 or
            row['visible'] is not True or row['widget'] != 'radio' or type(row['required']) is not bool or
            not isinstance(row['label'],str) or not row['label'].strip() or row['refs'] != {} or
            not isinstance(row['value'],str) or row['value'] != field['value'] or
            not isinstance(row['options'],list) or len(row['options']) != len(field['options'])):
        raise ContextError('The owned source row must retain its complete current radio observation')
    checked = []
    facts_keys = {'tag','type','role','in_form','aria','placeholder','text','value','title','alt','aid'}
    for index,option in enumerate(row['options']):
        if (not isinstance(option,dict) or set(option) != {'text','ref','checked'} or type(option['checked']) is not bool or
                option['text'] != field['options'][index] or not isinstance(option['ref'],dict)):
            raise ContextError('Source radio options must retain ordered labels, references and boolean checked facts')
        ref = option['ref']
        if set(ref)-{'sel','nth','facts','roots'} or not {'sel','nth','facts'} <= set(ref) or ref['nth'] is not None:
            raise ContextError('Radio references need exact observed locators, never nth or identity hints')
        facts = ref['facts']
        if (not isinstance(facts,dict) or set(facts) != facts_keys or facts['tag'] != 'input' or facts['type'] != 'radio' or
                facts['in_form'] is not True or not isinstance(facts['text'],str) or facts['value'] is not None or
                any(facts[key] is not None and not isinstance(facts[key],str) for key in facts_keys-{'in_form','value'})):
            raise ContextError('Radio source references must retain the complete native input facts')
        if not _same_locator(_exact_ref(ref),field['option_selectors'][option['text']]):
            raise ContextError('Each source option must own its same ordered native option locator')
        if option['checked']:checked.append(option['text'])
    if len(checked) > 1 or (checked[0] if checked else '') != field['value']:
        raise ContextError('Source checked facts must match the single current native radio value')

def _radio_result(field,source_field,spec,choose):
    result = dict(version=1 if choose else 2,matched=True,
                  write_policy=dict(version=1,spec=spec))
    if choose:result['source_decision'] = spec
    else:
        result.update(meaning=spec.get('profile_key') or spec['key'],source=spec.get('source') or 'original site answer binding')
        if field['type'] == 'radio' and source_field.get('widget') == 'radio':
            result['choice'] = choice_data(dict(widget='radio'),spec)
    if field['type'] != 'radio' or source_field.get('widget') != 'radio':
        result['missing'] = 'Only the recognized radio choice DATA route is supported; no native operation is authorized'
    elif spec.get('confirm') or spec.get('value') in (None,''):
        result['missing'] = 'The source radio needs a confirmed nonempty fact'
    else:
        texts = field['options']
        normalized = [BINDINGS['radio_norm'](text) for text in texts]
        if len(set(normalized)) != len(normalized):
            result['missing'] = 'Ambiguous normalized source labels remain outside this radio DATA subset'
        else:
            value,alternatives = BINDINGS['radio_candidates'](spec['value'],spec['alternatives'])
            index = BINDINGS['radio_choose'](texts,value,alternatives)
            if index is None:result['missing'] = 'No observed native radio option matches the preserved source candidates'
            else:result['value'] = texts[index]
    return result
'''


def _radio_runner(runner):
    """Add only the opted-in radio contracts to the existing helper entrance."""
    changes = [
        ('def _native_anchors(field):','def _native_anchors(field, radio=False):'),
        ('    anchors=[_native_anchors(item) for item in native]',
         "    anchors=[_native_anchors(item, radio=SITE == 'workday' and BINDINGS.get('radio_choice_enabled') and field.get('type') == 'radio') for item in native]"),
        ("    anchors.extend(option['selector'] for option in options if isinstance(option,dict) and 'selector' in option)",
         "    anchors.extend(option['selector'] for option in options if isinstance(option,dict) and 'selector' in option)\n    if radio and field.get('type') == 'radio':\n        anchors.extend(_radio_anchors(field))"),
        ('            candidates.append(row)',
         "            if SITE == 'workday' and BINDINGS.get('radio_choice_enabled') and native[target_index].get('type') == 'radio':\n                _radio_contract(native[target_index],row)\n            candidates.append(row)"),
        ('    source_field = _native_fid(snapshot,field)\n    if policy:',
         "    source_field = _native_fid(snapshot,field)\n    radio = SITE == 'workday' and BINDINGS.get('radio_choice_enabled') and (choose or policy and field.get('type') == 'radio')\n    if policy or radio:"),
        ("    if choose:\n        current = next(item for item in required('fields',list)",
         "    if choose and not radio:\n        current = next(item for item in required('fields',list)"),
        ("    if policy:\n        aid = source_field.get('aid')", "    if policy or radio:\n        aid = source_field.get('aid')"),
        ('        if spec:\n            if policy:',
         "        if radio and spec is None:\n            raise ContextError('No recognized information spec owns this source container AID')\n        if spec:\n            if policy or radio:"),
        ('    if choose:\n        return resolve_choice(field, f, res, texts)',
         '    if radio:\n        return _radio_result(field,source_field,policy_spec,choose)\n    if choose:\n        return resolve_choice(field, f, res, texts)'),
        ("        if SITE != 'linkedin' or not BINDINGS['choice_enabled'] or set(arguments) != {'field'}:",
         "        if not (SITE == 'linkedin' and BINDINGS['choice_enabled'] or SITE == 'workday' and BINDINGS.get('radio_choice_enabled')) or set(arguments) != {'field'}:"),
    ]
    for before,after in changes:
        if runner.count(before) != 1:
            raise Refused('ADAPTER_ANSWER_BINDING','The radio DATA hook needs its exact existing helper entrance.')
        runner = runner.replace(before,after)
    # Validate the whole JSON field, including option-map order, without changing v1 comparisons.
    marker = "    if policy or radio:\n        if set(arguments) != {'field'}:"
    runner = runner.replace(marker,
        "    if radio:\n        try:json.dumps(snapshot,allow_nan=False)\n        except (TypeError,ValueError):raise ContextError('Radio context must be finite JSON data')\n        if not isinstance(field.get('type'),str) or type(field.get('required')) is not bool:\n            raise ContextError('Radio choice needs typed current native field facts')\n" + marker)
    marker = "        if not equal or source_field is None:"
    runner = runner.replace(marker,
        "        if radio and field.get('type') == 'radio':\n            _radio_anchors(field)\n            equal = equal and list(field['option_selectors']) == list(current['option_selectors'])\n" + marker)
    return RADIO_RUNNER + '\n' + runner


class _Reads(ast.NodeTransformer):
    """Replace only the two known generic disk-profile/index read entrances."""
    def __init__(self, module):
        self.module, self.function, self.bindings = module, None, []

    def visit_FunctionDef(self, node):
        previous, self.function = self.function, node.name
        result = self.generic_visit(node)
        self.function = previous
        return result

    def visit_Call(self, node):
        replacement = None
        if (self.module == 'apply_workday' and self.function == 'prefill_source' and
                isinstance(node.func, ast.Name) and node.func.id == '_profile' and not node.args and not node.keywords):
            replacement = ('profile', 'dict')
        elif (self.module == 'custom_apply' and self.function == 'resolve_reuse' and
                isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and
                node.func.value.id == 'AI' and node.func.attr == 'short_answers' and not node.args and not node.keywords):
            replacement = ('reuse_answers', 'list')
        if replacement:
            name, kind = replacement
            self.bindings.append(dict(source=self.module + '.py', symbol=self.function, snapshot=name))
            return ast.copy_location(ast.Call(func=ast.Attribute(value=ast.Name(id='_BOUND_CONTEXT', ctx=ast.Load()),
                attr='required', ctx=ast.Load()), args=[ast.Constant(name), ast.Name(id=kind, ctx=ast.Load())], keywords=[]), node)
        return self.generic_visit(node)


class _BoundSource:
    def __init__(self, source, *, choice=False):
        self.source, self.root, self.modules, self.bindings = source, Path(source.root), {}, []
        self.choice = choice

    def module(self, name):
        if name not in self.modules:
            if name == CONTEXT_MODULE:
                tree = ast.parse(CONTEXT_SOURCE)
                data = dict(tree=tree, text=CONTEXT_SOURCE, values={'SNAPSHOT': ast.Dict(keys=[], values=[])}, imports={})
            else:
                data = dict(self.source.module(name))
                transform = _Reads(name)
                tree = transform.visit(deepcopy(data['tree']))
                if self.choice and name == 'form_page':
                    # The full decorated node and guarded binding were recognized
                    # above. Valid string-only matching has no DriverError/IO.
                    for node in tree.body:
                        if isinstance(node, ast.FunctionDef) and node.name == 'exact_index':
                            node.decorator_list = []
                # Literal enumerate arithmetic is data, not a module initializer.
                if name in ('custom_apply', 'apply_linkedin'):
                    for node in tree.body:
                        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'MONTHS' for t in node.targets):
                            value = node.value
                            if (isinstance(value, ast.DictComp) and len(value.generators) == 1 and
                                    isinstance(value.generators[0].iter, ast.Call) and
                                    isinstance(value.generators[0].iter.func, ast.Name) and value.generators[0].iter.func.id == 'enumerate' and
                                    ast.unparse(value.value) in ('i + 1', 'i') and ast.unparse(value.key) == 'm' and
                                    ast.unparse(value.generators[0].target) == '(i, m)' and not value.generators[0].ifs and
                                    not value.generators[0].is_async and len(value.generators[0].iter.args) in (1,2)):
                                months = ast.literal_eval(value.generators[0].iter.args[0])
                                start = ast.literal_eval(value.generators[0].iter.args[1]) if len(value.generators[0].iter.args) == 2 else 0
                                if type(start) is not int or value.generators[0].iter.keywords:
                                    raise Refused('ADAPTER_ANSWER_BINDING', 'Month enumeration needs literal source data.')
                                offset = 1 if ast.unparse(value.value) == 'i + 1' else 0
                                node.value = ast.Dict(keys=[ast.Constant(v) for v in months],
                                                      values=[ast.Constant(i + start + offset) for i in range(len(months))])
                if transform.bindings:
                    tree.body.insert(0, ast.Import(names=[ast.alias(name=CONTEXT_MODULE, asname='_BOUND_CONTEXT')]))
                    self.bindings.extend(transform.bindings)
                values = dict(data.get('values', {}))
                for node in tree.body:
                    if isinstance(node, (ast.Assign, ast.AnnAssign)):
                        for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                            if isinstance(target, ast.Name):
                                values[target.id] = node.value
                data.update(tree=ast.fix_missing_locations(tree), values=values)
            self.modules[name] = data
        return self.modules[name]


class _Answers(_Expansion):
    def local_module(self, name):
        return name == CONTEXT_MODULE or super().local_module(name)


_ALLOWED_IMPORTS = {'re', 'difflib', 'json', 'datetime', 'math'}
_FORBIDDEN = {'open', 'eval', 'exec', 'compile', '__import__', 'getattr', 'setattr', 'globals', 'locals',
              'input', 'breakpoint', 'help', 'exit', 'quit'}
_DISK = {'read_text', 'read_bytes', 'write_text', 'write_bytes', 'open', 'exists', 'is_file', 'glob',
         'rglob', 'resolve', 'unlink', 'mkdir', 'rmdir', 'rename', 'replace', 'stat', 'chmod', 'chown'}


def _verify(tree, expansion):
    missing = [key for key in expansion.symbols if key[0].startswith('missing:')]
    if missing:
        raise Refused('ADAPTER_ANSWER_DEPENDENCY', 'Answer closure contains an unbound dependency: ' + ', '.join(k[0][8:] + '.' + k[1] for k in missing))
    available = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            available.update(item.asname or item.name.split('.')[0] for item in node.names)
        elif isinstance(node, ast.Assign):
            available.update(target.id for target in node.targets if isinstance(target, ast.Name))
    builtins = set('str int float bool list dict set tuple len range enumerate zip sorted min max sum abs round all any isinstance next iter map filter reversed ord chr print ValueError TypeError KeyError IndexError Exception RuntimeError OSError StopIteration'.split())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            local = {part.arg for part in ast.walk(node) if isinstance(part, ast.arg)}
            local.update(part.id for part in ast.walk(node) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store))
            local.update(part.name for part in ast.walk(node) if isinstance(part, (ast.FunctionDef, ast.ExceptHandler)) and part.name)
            for part in ast.walk(node):
                if isinstance(part, (ast.Import, ast.ImportFrom)):
                    local.update(item.asname or item.name.split('.')[0] for item in part.names)
            free = {part.id for part in ast.walk(node) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load)} - local - available - builtins
            if free & _FORBIDDEN:
                raise Refused('ADAPTER_ANSWER_UNSAFE', 'Answer closures cannot execute code or access files.')
            if free:
                raise Refused('ADAPTER_ANSWER_DEPENDENCY', 'Unbound answer globals: ' + ', '.join(sorted(free)))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(item.name not in _ALLOWED_IMPORTS for item in node.names):
            raise Refused('ADAPTER_ANSWER_UNSAFE', 'Only read-only standard-library answer dependencies can be emitted.')
        if isinstance(node, ast.ImportFrom) and (node.level or node.module not in _ALLOWED_IMPORTS or any(a.name == '*' for a in node.names)):
            raise Refused('ADAPTER_ANSWER_UNSAFE', 'Only explicit standard-library imports can be emitted.')
        if isinstance(node, (ast.AsyncFunctionDef, ast.ClassDef, ast.Global, ast.Nonlocal, ast.With, ast.AsyncWith, ast.Await)):
            raise Refused('ADAPTER_ANSWER_UNSAFE', 'Answer closures cannot contain runtime state or resource operations.')
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in _FORBIDDEN:
            raise Refused('ADAPTER_ANSWER_UNSAFE', 'Answer closures cannot execute code or access files.')
        if isinstance(node, ast.Attribute) and node.attr.startswith('__'):
            raise Refused('ADAPTER_ANSWER_UNSAFE', 'Answer closures cannot inspect runtime internals.')
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _DISK:
            # str.replace is a data operation; module/path replacements are not.
            if node.func.attr != 'replace':
                raise Refused('ADAPTER_ANSWER_UNSAFE', 'An unbound disk operation remains in the answer closure.')


RUNNER = '''
def reuse_entries(entries):
    if not isinstance(entries, list):
        raise ContextError('reuse_answers')
    normalized = []
    for item in entries:
        if not isinstance(item, dict) or not isinstance(item.get('question'), str) or 'answer' not in item:
            raise ContextError('reuse_answers entries need question and answer')
        entry = dict(item)
        entry.setdefault('key', BINDINGS['mask_company'](entry['question'], entry.get('company')))
        # These describe supplied data only; absent actor/date/path evidence stays unknown.
        entry.setdefault('how', 'core snapshot reuse_answers' + (' (status: ' + str(entry['status']) + ')' if entry.get('status') else ''))
        entry.setdefault('at', entry.get('date') or '')
        entry.setdefault('folder', None)
        normalized.append(entry)
    return normalized

def _locator(value):
    return (isinstance(value,str) and bool(value.strip()) or isinstance(value,dict) and set(value)<= {'selector','roots'} and
            isinstance(value.get('selector'),str) and bool(value['selector'].strip()) and isinstance(value.get('roots'),list) and
            all(isinstance(root,str) and bool(root.strip()) for root in value['roots']))

def _same_locator(a,b):
    if not _locator(a) or not _locator(b):
        return False
    def identity(value):
        return ([],value) if isinstance(value,str) else (value['roots'],value['selector'])
    return identity(a)==identity(b)

def _optional_observation(container,name,kind):
    value=container.get(name)
    if value is None:
        return kind()
    if not isinstance(value,kind):
        raise ContextError('Observed '+name+' has an invalid shape')
    return value

def _exact_ref(ref):
    if isinstance(ref,str) and _locator(ref):
        return ref
    if not isinstance(ref,dict) or ref.get('nth') is not None or any(k in ref for k in ('id','root','root_path','root_id')):
        raise ContextError('Source references need exact current selectors and roots; nth or identity hints cannot certify ownership')
    facts=_optional_observation(ref,'facts',dict)
    if any(k in facts for k in ('root','roots','root_path','root_id')):
        raise ContextError('Source reference root facts need an exact observed locator')
    if _locator(ref):
        return ref
    value=ref.get('sel')
    if isinstance(value,str) and value.strip():
        if 'roots' in ref:
            if not isinstance(ref['roots'],list) or any(not isinstance(root,str) or not root.strip() for root in ref['roots']):
                raise ContextError('Source roots must be an observed locator path')
            return dict(selector=value,roots=ref['roots'])
        return value
    raise ContextError('Malformed source reference')

def _native_anchors(field):
    anchors=[field.get('selector')]
    write,choice=_optional_observation(field,'write',dict),_optional_observation(field,'choice',dict)
    parts,options=_optional_observation(write,'parts',list),_optional_observation(field,'options',list)
    if any(not isinstance(p,dict) for p in parts):
        raise ContextError('Native parts and options must be observed arrays')
    anchors.extend(part.get('selector') for part in parts)
    anchors.extend(choice.get(name) for name in ('search_selector','open_selector') if choice.get(name) is not None)
    anchors.extend(option['selector'] for option in options if isinstance(option,dict) and 'selector' in option)
    if any(not _locator(value) for value in anchors):
        raise ContextError('Native fields need exact current control locators')
    return anchors

def _native_fid(snapshot,field):
    if not isinstance(field,dict):
        raise ContextError('input.field must be a current native observation')
    target = field.get('selector')
    if not _locator(target):
        raise ContextError('Current native selector required; source fid alone cannot certify ownership')
    native,rows=required('fields',list),required('step_fields',list)
    if any(not isinstance(row,dict) for row in native+rows):
        raise ContextError('Native and source inventories must contain objects')
    anchors=[_native_anchors(item) for item in native]
    current=[index for index,item in enumerate(native) if _same_locator(item.get('selector'),target)]
    if len(current)!=1:
        raise ContextError('Target needs one exact current native inventory entry')
    target_index=current[0]
    for key in ('id',):
        if key in field and key in native[target_index] and field[key]!=native[target_index][key]:
            raise ContextError('Target identity differs from the current native inventory')
    candidates=[]
    for row in rows:
        if row.get('visible') is False:
            continue
        refs=_optional_observation(row,'refs',dict)
        values=[value for value in refs.values() if value is not None]
        if row.get('selector') is not None:
            selector=row['selector']
            if 'roots' in row:
                if isinstance(selector,str):
                    selector=dict(selector=selector,roots=row['roots'])
                elif not isinstance(selector,dict) or selector.get('roots')!=row['roots']:
                    raise ContextError('Source selector and root observations disagree')
            values.append(selector)
        options=_optional_observation(row,'options',list)
        values.extend(option['ref'] for option in options if isinstance(option,dict) and option.get('ref') is not None)
        owners=set()
        if values:
            exact=[_exact_ref(value) for value in values]
            unresolved=False
            for ref in exact:
                found=[index for index,targets in enumerate(anchors) if any(_same_locator(ref,t) for t in targets)]
                if len(found)>1:
                    raise ContextError('A source reference identifies multiple native fields')
                owners.update(found)
                unresolved |= not found
            if owners and (len(owners)>1 or unresolved):
                raise ContextError('Source ownership is incomplete or spans different native fields')
        else:
            identity=row.get('id')
            if not isinstance(identity,str) or not identity:
                raise ContextError('Source row needs exact references or an observed native ID')
            if any(name in row for name in ('root','root_id','root_path')):
                raise ContextError('Source ID root needs an explicit observed roots path')
            roots=row.get('roots',[])
            if not isinstance(roots,list) or any(not isinstance(root,str) or not root.strip() for root in roots):
                raise ContextError('Source ID roots must be an observed path')
            possible=[index for index,item in enumerate(native) if item.get('id')==identity]
            if 'roots' not in row and any(isinstance(native[index]['selector'],dict) and native[index]['selector']['roots'] for index in possible):
                raise ContextError('An ID alone cannot select a shadow or frame root')
            owners={index for index in possible if (native[index]['selector'].get('roots',[]) if isinstance(native[index]['selector'],dict) else [])==roots}
            if len(owners)>1:
                raise ContextError('Source ID and root do not identify one native field')
        if target_index in owners:
            candidates.append(row)
    if len(candidates)>1:
        raise ContextError('Multiple source rows claim one current native field')
    return candidates[0] if candidates else None

def claims_field(snapshot,arguments):
    return dict(version=1,claimed=_native_fid(snapshot,arguments.get('field')) is not None)

def linkedin_field(snapshot, field):
    rows=required('step_fields',list)
    if any(not isinstance(row,dict) or not isinstance(row.get('fid'),str) or not isinstance(row.get('label'),str) for row in rows):
        raise ContextError('step_fields must retain actual observed source fid and label')
    if len({row['fid'] for row in rows})!=len(rows):
        raise ContextError('step_fields fid must be unique in the current observation')
    row=_native_fid(snapshot,field)
    if row is None or field.get('fid') is not None and field['fid']!=row['fid']:
        raise ContextError('Native field has no exact observed LinkedIn source fid')
    if not isinstance(row.get('widget'), str) or type(row.get('required')) is not bool:
        raise ContextError('step_fields must retain observed widget and required facts')
    return dict(field, fid=row['fid'], label=row['label'], widget=row['widget'], required=row['required'])

def choice_data(field, decision):
    widget = field['widget']
    route = ('checkbox-group' if widget == 'checkbox_group' else
             'linkedin-typeahead' if (widget == 'typeahead' or decision.get('query')) and widget in ('typeahead','text') else
             'form-field')
    alternatives = decision.get('alternatives', [])
    query, strict = decision.get('query'), decision.get('strict', False)
    if not isinstance(alternatives, list) or query is not None and not isinstance(query, str) or type(strict) is not bool:
        raise ContextError('Source choice metadata must retain its typed query, strict flag and alternatives')
    return dict(version=1, query=query, strict=strict, source_widget=widget,
                alternatives=alternatives, source_decision=decision, writer_route=route)

def resolve_choice(field, source_field, decision, texts):
    choice = choice_data(source_field, decision)
    result = dict(version=1, matched=True, source_decision=decision)
    if 'needs' in decision or decision.get('confirm') or 'blank' in decision or decision.get('value') in (None, ''):
        result['missing'] = decision.get('needs') or 'The source choice needs a confirmed nonempty answer'
        return result
    widget = source_field['widget']
    if choice['writer_route'] == 'checkbox-group' or widget not in ('typeahead','text','combobox','select','radio'):
        result['missing'] = 'This source writer effect remains pending; it is not an option-selection result'
        return result
    if choice['writer_route'] == 'form-field' and widget == 'text':
        result['missing'] = 'Ordinary text is not a source option-selection operation'
        return result
    exact = choice['writer_route'] == 'linkedin-typeahead' or widget == 'combobox' and choice['strict']
    norm = BINDINGS['choice_norm'] if exact else BINDINGS['choice_norm_option']
    normalized = [norm(text) for text in texts]
    if len(set(normalized)) != len(normalized):
        result['missing'] = 'Ambiguous normalized source option labels; retain the current native hold'
        return result
    if not texts:
        result['missing'] = 'No observed native options; polling and plain-query no-list fallback remain pending'
        return result
    value, alternatives = str(decision['value']), choice['alternatives']
    if choice['writer_route'] == 'linkedin-typeahead':
        index = BINDINGS['choice_exact'](texts, [value] + alternatives)
    else:
        parts = value.split('|')
        value, alternatives = parts[0].strip(), [part.strip() for part in parts[1:]] + alternatives
        index = (BINDINGS['choice_exact'](texts, [value] + alternatives)
                 if widget == 'combobox' and choice['strict'] else BINDINGS['choose'](texts, value, alternatives))
    if index is None:
        result['missing'] = 'No observed native option matches the preserved source route and candidates'
    else:
        result['value'] = texts[index]
    return result

def resolve_field(snapshot, arguments, choose=False, policy=False):
    from types import SimpleNamespace
    field = arguments.get('field')
    if not isinstance(field, dict):
        raise ContextError('input.field')
    source_field = _native_fid(snapshot,field)
    if policy:
        if set(arguments) != {'field'}:
            raise ContextError('Policy input requires exactly the current native field')
        current = next(item for item in required('fields',list) if _same_locator(item.get('selector'),field['selector']))
        try:
            equal = json.dumps(field,sort_keys=True,allow_nan=False) == json.dumps(current,sort_keys=True,allow_nan=False)
        except (TypeError, ValueError):
            raise ContextError('Policy fields require finite JSON observation data')
        if not equal or source_field is None:
            raise ContextError('Policy input must equal the current native field with owned source references')
    if source_field is None:
        return dict(version=1, matched=False) if choose else dict(matched=False)
    if choose:
        current = next(item for item in required('fields',list) if _same_locator(item.get('selector'),field['selector']))
        if 'options' not in current or any(field.get(key) != current.get(key) for key in ('name','type','selector','options','value','write','choice','id')):
            raise ContextError('Choice input must equal the current native field contract and options')
    label = field.get('label') or field.get('name')
    if not isinstance(label, str) or not label.strip():
        raise ContextError('input.field.name or label')
    options = field.get('options', [])
    if not isinstance(options, list) or any(not isinstance(o, str) and not isinstance(o, dict) for o in options):
        raise ContextError('input.field.options')
    texts = [o if isinstance(o, str) else o.get('text', o.get('label')) for o in options]
    if any(not isinstance(o, str) for o in texts):
        raise ContextError('input.field.options text')
    widget = field.get('widget') or field.get('type') or 'text'
    widget = {'multiselect':'checkbox_group', 'combobox':'select', 'dropdown':'select'}.get(widget, widget)
    aid = field.get('aid') or field.get('id') or field.get('name') or ''
    if policy:
        aid = source_field.get('aid')
        if (not isinstance(aid,str) or not aid or type(source_field.get('aidNth')) is not int or
                source_field['aidNth'] != 0 or
                sum(row.get('aid') == aid for row in required('step_fields',list)) != 1):
            raise ContextError('Policy source AID requires one observed container with integer aidNth zero')
    f = dict(field, label=label, widget=widget, aid=aid, options=[{'text':o} for o in texts])
    ctx = CoreContext({key:value for key,value in snapshot.items() if key != 'reuse'})
    key = None
    policy_spec = None
    choice = None
    def response(**value):
        if choice is not None:
            value['choice'] = choice
        if policy:
            value['version'] = 2
            if policy_spec is not None:
                value['write_policy'] = dict(version=1, spec=policy_spec)
        return value
    if SITE == 'bamboohr':
        site = SimpleNamespace(specs=BINDINGS['specs'], special={'@date_available':OPERATIONS['date_available']}, location_candidates=None)
        key = BINDINGS['spec_key'](site, f)
        if BINDINGS['highest_pattern'] and __import__('re').search(BINDINGS['highest_pattern'], label, __import__('re').I):
            value = OPERATIONS['highest_finished'](required('profile', dict), texts)
            res = ({'value':value,'profile_key':'education','source':'profile: education (highest finished degree)'} if value
                   else {'needs':'no item at the highest finished degree in the observed options'})
            key = 'education'
        else:
            res = BINDINGS['decide'](site, ctx, f)
    elif SITE == 'smartrecruiters':
        res = OPERATIONS['answer'](ctx, label, widget, texts)
    elif SITE == 'linkedin':
        f = linkedin_field(snapshot, f)
        widget = f['widget']
        key = BINDINGS['spec_for'](f['label'])
        res = OPERATIONS['decide'](ctx, f)
    else:
        # The source's My Information specs precede its leftover-question resolver.
        spec = None
        if aid in BINDINGS['information_aids']:
            specs = OPERATIONS['my_information_specs'](required('profile', dict), snapshot.get('company'), required('rules', list))
            spec = next((item for item in specs if item['aid'] == aid), None)
        if spec:
            if policy:
                policy_spec = spec
            key = spec.get('profile_key') or spec['key']
            res = spec if spec.get('value') not in (None, '') else {'needs':'no source for ' + str(key)}
        else:
            res = OPERATIONS['resolve'](label, {'select':'dropdown'}.get(widget, widget), texts, ctx, aid)
            if 'needs' in res and field.get('value') not in (None, ''):
                hit = OPERATIONS['prefill_source'](label, field['value'], required('profile', dict))
                if hit:
                    key = hit[0]
                    res = dict(value=field['value'], profile_key=key, source='profile: ' + key + ' (pre-filled; matches ' + hit[1] + ')')
                else:
                    return response(matched=True, meaning=label, missing=res['needs'] + '; observed value has no profile source')
    if choose:
        return resolve_choice(field, f, res, texts)
    choice = (choice_data(f, res) if SITE == 'linkedin' and BINDINGS['choice_enabled'] and
              (f['widget'] in ('typeahead','combobox','select','radio','checkbox_group') or res.get('query') or res.get('strict')) else None)
    meaning = res.get('profile_key') or key or label
    if 'needs' in res:
        known = bool(key) or str(res['needs']).startswith(('profile ', 'never auto-filled', 'sensitive question'))
        return response(matched=known, meaning=meaning, missing=res['needs'])
    if 'blank' in res:
        return response(matched=True, value='', meaning=meaning, source=res['blank'])
    value = res.get('value')
    if value in (None, ''):
        return response(matched=True, meaning=meaning, missing='The original binding has no value for this field')
    if texts and widget in ('select', 'radio', 'checkbox_group'):
        parts = [part.strip() for part in __import__('re').split(r'[;|\\n]', str(value)) if part.strip()] if widget == 'checkbox_group' else [str(value).split('|')[0]]
        alternatives = list(res.get('alternatives') or [])
        if widget != 'checkbox_group':
            alternatives = [part.strip() for part in str(value).split('|')[1:]] + alternatives
        indices = [BINDINGS['choose'](texts, part, alternatives) for part in parts]
        if not parts or None in indices:
            return response(matched=True, meaning=meaning, missing='No unambiguous observed option matches the original answer')
        value = '; '.join(texts[index] for index in indices)
    result = dict(matched=True, value=value, meaning=meaning, source=res.get('source') or 'original site answer binding')
    if res.get('confirm'):
        result['missing'] = 'The original answer binding requires confirmation'
    if choice is not None:
        result['choice'] = choice
    return response(**result) if policy else result

class CoreContext(dict):
    def __getitem__(self, key):
        if key == 'reuse':
            if dict.__contains__(self, key):
                return dict.__getitem__(self, key)
            return required('reuse_answers', list)
        if key in ('profile', 'answers', 'fields', 'state', 'rules', 'posting_text'):
            return required(key, {'profile':dict, 'answers':dict, 'fields':list, 'state':dict, 'rules':list, 'posting_text':str}[key])
        if SITE == 'linkedin' and key in ('step_fields','step_labels','channel'):
            return required(key, {'step_fields':list,'step_labels':list,'channel':(str,type(None))}[key])
        return dict.__getitem__(self, key)
    def get(self, key, default=None):
        if key in ('profile', 'answers', 'fields', 'state', 'rules', 'posting_text') or SITE == 'linkedin' and key in ('step_fields','step_labels','channel'):
            return self[key]
        return dict.get(self, key, default)

def run(payload):
    global __SNAPSHOT_NAME__
    snapshot = payload.get('context')
    if not isinstance(snapshot, dict):
        raise ContextError('context')
    snapshot = dict(snapshot)
    __SNAPSHOT_NAME__ = snapshot
    arguments = payload.get('arguments', {})
    if not isinstance(arguments, dict) or set(arguments) & {'ctx', 'profile'}:
        raise ContextError('arguments must be operation data, not a second profile/context')
    arguments = dict(arguments)
    operation = payload.get('operation') or __DEFAULT__
    if operation == 'claims-field':
        return claims_field(snapshot,arguments)
    if 'reuse_answers' in snapshot and 'mask_company' in BINDINGS:
        snapshot['reuse_answers'] = reuse_entries(snapshot['reuse_answers'])
    required('profile', dict)
    if operation == 'resolve-field':
        return resolve_field(snapshot, arguments)
    if operation == 'resolve-field-policy':
        if SITE != 'workday' or not BINDINGS['information_policy_enabled']:
            error = ValueError('A recognized Workday write-policy metadata closure is required')
            error.code = 'ADAPTER_OPERATION'
            raise error
        return resolve_field(snapshot, arguments, policy=True)
    if operation == 'resolve-choice':
        if SITE != 'linkedin' or not BINDINGS['choice_enabled'] or set(arguments) != {'field'}:
            raise ContextError('A recognized source choice closure and exactly the current field are required')
        return resolve_field(snapshot, arguments, choose=True)
    if operation not in OPERATIONS:
        error = ValueError('Unknown bound answer operation')
        error.code = 'ADAPTER_OPERATION'
        raise error
    if operation in ('date_available', 'answer', 'decide'):
        arguments['ctx'] = CoreContext({key:value for key,value in snapshot.items() if key != 'reuse'})
    if operation == 'decide':
        field = arguments.get('f')
        if (not isinstance(field,dict) or any(not isinstance(field.get(k),str) for k in ('fid','label','widget')) or
                type(field.get('required')) is not bool):
            raise ContextError('input.f must be the current observed source field')
    if operation == 'date_available' and 'f' not in arguments:
        fields = required('fields', list)
        if len(fields) != 1:
            raise ContextError('input.f or exactly one fields entry')
        arguments['f'] = fields[0]
    if operation in ('prefill_source', 'education_entries', 'my_information_specs', 'highest_finished'):
        arguments['profile'] = required('profile', dict)
    if operation == 'resolve':
        arguments['ctx'] = CoreContext({key:value for key,value in snapshot.items() if key != 'reuse'})
    if operation == 'my_information_specs':
        if 'company' not in snapshot or not isinstance(snapshot['company'], (str, type(None))):
            raise ContextError('company')
        arguments.update(company=snapshot['company'], rules=required('rules', list))
    return OPERATIONS[operation](**arguments)

class ContextError(RuntimeError):
    code = 'ADAPTER_CONTEXT_REQUIRED'

def required(name, kind):
    if name not in __SNAPSHOT_NAME__ or not isinstance(__SNAPSHOT_NAME__[name], kind):
        raise ContextError(name)
    return __SNAPSHOT_NAME__[name]

if __name__ == '__main__':
    import sys
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ContextError('request object')
        print(json.dumps({'ok': True, 'data': run(payload)}, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok': False, 'code': getattr(error, 'code', 'ADAPTER_ANSWER_FAILED'),
                          'error': str(error) if getattr(error, 'code', None) else 'The bound answer could not be produced.'}))
        raise SystemExit(2)
'''


def _command(site, operations, *, write_policy=False, radio_choice=False):
    config = dict(site=site, name='bound-answers', browser=False, access='read',
        description='Resolve site answers using an explicit career data snapshot; grants no browser or submit authority.',
        args=[dict(name='operation', type='string', default=operations[0]), dict(name='helper', type='string'),
              dict(name='context', type='string'), dict(name='input', type='string', default='{}')])
    code = ("import {cli} from '@jackwener/opencli/registry';\nimport {spawnSync} from 'node:child_process';\n"
            "import {fileURLToPath} from 'node:url';\ncli({..." + json.dumps(config) + ",func:async(args)=>{\n"
            "let context,input;try{context=JSON.parse(args.context);input=JSON.parse(args.input||'{}');}catch{throw Object.assign(Error('Explicit core snapshot JSON is required'),{code:'ADAPTER_CONTEXT_REQUIRED'});}\n"
            "if(input&&input.context&&input.arguments){context=input.context;input=input.arguments;}\n"
            "const reply=spawnSync('python3',['-I',fileURLToPath(new URL('./bound-answers.py',import.meta.url))],"
            "{input:JSON.stringify({operation:args.helper||args.operation,context,arguments:input}),encoding:'utf8',timeout:10000,maxBuffer:1048576});\n"
            "let result;try{result=JSON.parse(reply.stdout);}catch{throw Object.assign(Error('Bound answer protocol failed'),{code:'ADAPTER_ANSWER_FAILED'});}\n"
            "if(reply.error||reply.status!==0||result.ok!==true)throw Object.assign(Error(result.error||'Bound answer failed'),{code:result.code||'ADAPTER_ANSWER_FAILED'});\n"
            "return result.data;}});\n")
    if write_policy:
        marker = 'if(input&&input.context&&input.arguments)'
        code = code.replace(marker,
            "if((args.helper||args.operation)==='resolve-write-policy'&&(!input||Array.isArray(input)||typeof input!=='object'||Object.keys(input).length!==1||!Object.hasOwn(input,'field')))throw Object.assign(Error('Write-policy input is exactly the current native field'),{code:'ADAPTER_CONTEXT_REQUIRED'});\n" + marker)
    if radio_choice:
        marker = 'if(input&&input.context&&input.arguments)'
        code = code.replace(marker,
            "if(['resolve-field-policy','resolve-choice'].includes(args.helper||args.operation)&&(!input||Array.isArray(input)||typeof input!=='object'||Object.keys(input).length!==1||!Object.hasOwn(input,'field')))throw Object.assign(Error('Radio policy input is exactly the current native field'),{code:'ADAPTER_CONTEXT_REQUIRED'});\n" + marker)
    return code


def render_answer_bindings(source, site, *, radio_choice=False):
    """Render a full answer closure without importing or executing any source module."""
    if type(radio_choice) is not bool or radio_choice and site != 'workday':
        raise Refused('ADAPTER_ANSWER_BINDING','Radio DATA is an explicit Workday-only renderer opt-in.')
    if site not in ROOTS:
        return dict(files={}, command=None, source_modules=[], proof=[], replacements={}, pending=[], context_schema=CONTEXT_SCHEMA)
    if not hasattr(source, 'module'):
        from site_adapter_import import Source
        source = Source(Path(source))
    root, operations = ROOTS[site]
    if site == 'linkedin':
        from site_schema_reads import _fingerprint
        function = next((n for n in source.module(root)['tree'].body if isinstance(n,ast.FunctionDef) and n.name=='decide'),None)
        if function is None or _fingerprint(function) != _LINKEDIN_DECIDE_AST_SHA256:
            return dict(files={},command=None,source_modules=[root+'.py'],proof=[],replacements={},
                pending=[dict(source=root+'.py',symbol='decide',reason='LinkedIn decide requires recognized full source AST')],context_schema=deepcopy(CONTEXT_SCHEMA))
    choice_evidence = _choice_binding(source) if site == 'linkedin' else None
    write_evidence = _write_policy_binding(source) if site == 'linkedin' else None
    bound = _BoundSource(source, choice=bool(choice_evidence or write_evidence))
    expansion = _Answers(bound, root)
    for operation in operations:
        expansion.reference(root, operation)
    radio_evidence = (_radio_binding(source,{name for name,_ in (*expansion.functions,*expansion.constants)
                        if name != CONTEXT_MODULE}) if radio_choice else None)
    bindings = {'choose': ast.unparse(expansion.reference('apply', 'choose_option')),
                'choice_enabled': repr(bool(choice_evidence))}
    radio_values = None
    if radio_evidence:
        function = next(node for node in source.module(root)['tree'].body if isinstance(node,ast.FunctionDef) and node.name=='fill_field')
        # Only these two recognized DATA assignments are detached; no source
        # browser function or widget branch is emitted.
        radio_values = ast.FunctionDef(name='_radio_values', args=ast.arguments(posonlyargs=[],
            args=[ast.arg(arg='value'),ast.arg(arg='alternatives')],kwonlyargs=[],kw_defaults=[],defaults=[]),
            body=[*deepcopy(function.body[1:3]),ast.Return(value=ast.Tuple(elts=[ast.Name(id='value',ctx=ast.Load()),
                ast.Name(id='alts',ctx=ast.Load())],ctx=ast.Load()))],decorator_list=[])
        bindings.update(radio_choice_enabled='True',radio_candidates='_radio_values',
            radio_choose=ast.unparse(expansion.reference('workday_page','choose')),
            radio_norm=ast.unparse(expansion.reference('apply','norm_option')))
    if choice_evidence:
        bindings.update(choice_exact=ast.unparse(expansion.reference('form_page','exact_index')),
                        choice_norm=ast.unparse(expansion.reference('apply','norm')),
                        choice_norm_option=ast.unparse(expansion.reference('apply','norm_option')))
    if write_evidence:
        bindings.update(write_fit=ast.unparse(expansion.reference(root,'fit')),
                        write_plan=ast.unparse(expansion.reference(root,'plan')))
    if site in ('bamboohr', 'smartrecruiters', 'linkedin'):
        bindings['mask_company'] = ast.unparse(expansion.reference('answers_index', 'mask_company'))
    field_rules = []
    if site == 'bamboohr':
        bindings.update(specs=ast.unparse(expansion.reference(root, 'SPECS')),
            decide=ast.unparse(expansion.reference('ats_form', 'decide')),
            spec_key=ast.unparse(expansion.reference('ats_form', 'spec_key')))
        specs = source.value(root, source.module(root)['values']['SPECS'])
        field_rules = [dict(pattern=rx, flags='', **({'computed_key':key} if key.startswith('@') else {'profile_key':key})) for rx,key in specs]
        pattern = None
        for function in source.module(root)['tree'].body:
            if isinstance(function, ast.FunctionDef) and function.name == 'menu_rows':
                for node in ast.walk(function):
                    if (isinstance(node, ast.If) and isinstance(node.test, ast.Call) and
                            any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'highest_finished'
                                for statement in node.body for n in ast.walk(statement))):
                        pattern = source.value(root, node.test.args[0])
        if pattern is None:
            raise Refused('ADAPTER_ANSWER_BINDING', 'The education-menu condition needs an explicit source-derived binding.')
        bindings['highest_pattern'] = repr(pattern)
        field_rules.append(dict(pattern=pattern, flags='i', computed_key='highest_finished'))
    elif site == 'workday':
        field_rules = [dict(pattern=rx, flags='i', profile_key=key) for rx,key in source.value(root, source.module(root)['values']['LABEL_EXTRA'])]
        aids = []
        function = next(node for node in source.module(root)['tree'].body if isinstance(node, ast.FunctionDef) and node.name == 'my_information_specs')
        for node in ast.walk(function):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'spec' and len(node.args) >= 3:
                aids.append(source.value(root, node.args[2]))
        bindings['information_aids'] = repr(aids)
    elif site == 'linkedin':
        bindings['spec_for'] = ast.unparse(expansion.reference(root,'spec_for'))
        field_rules = [dict(pattern=rx,flags='i',**({'computed_key':key} if key.startswith('@') else {'profile_key':key}))
                       for rx,key in source.value(root,source.module(root)['values']['SPECS'])]
    tree = ast.fix_missing_locations(ast.Module(body=[*expansion.imports.values(), *expansion.constants.values(),
        *[node for node in expansion.functions.values() if node is not None],
        *([radio_values] if radio_values is not None else [])], type_ignores=[]))
    _verify(tree, expansion)
    emitted_modules = {name for name, _ in (*expansion.functions, *expansion.constants) if name != CONTEXT_MODULE}
    policy_evidence = None
    if site == 'workday':
        policy_modules = emitted_modules | {'apply_workday', 'workday_page'}
        if policy_modules <= _INFORMATION_POLICY_MODULES.keys():
            policy_evidence = _module_binding(source, {name:_INFORMATION_POLICY_MODULES[name] for name in sorted(policy_modules)})
            if policy_evidence and any(item['source_module_sha256'] != hashlib.sha256(
                    source.module(item['source'].removesuffix('.py'))['text'].encode()).hexdigest() for item in policy_evidence):
                policy_evidence = None
    bindings['information_policy_enabled'] = repr(bool(policy_evidence))
    snapshot = expansion.symbols.get((CONTEXT_MODULE, 'SNAPSHOT'))
    if snapshot is None:
        # Pure Workday helpers can still run solely from caller-provided profile.
        snapshot = '_ANSWER_SNAPSHOT'
    prefix = 'from __future__ import annotations\nimport json\n'
    code = prefix + '\n'.join(ast.unparse(node) for node in tree.body) + '\n'
    if not any(isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == snapshot for target in node.targets) for node in tree.body):
        code += snapshot + ' = {}\n'
    code += 'OPERATIONS = {' + ', '.join(repr(op) + ': ' + op for op in operations) + '}\n'
    code += 'BINDINGS = {' + ', '.join(repr(key) + ': ' + value for key,value in bindings.items()) + '}\nSITE = ' + repr(site) + '\n'
    runner = RUNNER
    if radio_evidence:
        runner = _radio_runner(runner)
    if write_evidence:
        code += WRITE_POLICY_RUNNER
        runner = runner.replace("    if operation == 'resolve-choice':", "    if operation == 'resolve-write-policy':\n        return resolve_write_policy(snapshot,arguments)\n    if operation == 'resolve-choice':")
    code += runner.replace('__SNAPSHOT_NAME__', snapshot).replace('__DEFAULT__', repr(operations[0]))
    tests = ['test_site_answer_bindings.py::test_bound_answers_through_public_opencli',
             'test_site_answer_bindings.py::test_fallbacks_preserve_rules_reuse_and_sensitive_branches']
    if site == 'linkedin':
        tests = ['test_site_answer_bindings.py::test_linkedin_public_command_uses_actual_workflow_and_observed_source_fid',
                 'test_site_answer_bindings.py::test_linkedin_dates_preserve_all_raw_metadata',
                 'test_site_answer_bindings.py::test_linkedin_full_fallback_closure_and_exact_module_receipts']
    proof = []
    for operation in operations:
        original = next(node for node in source.module(root)['tree'].body if isinstance(node, ast.FunctionDef) and node.name == operation)
        proof.append(dict(source=root + '.py', symbol=operation,
            source_sha256=hashlib.sha256(ast.unparse(original).encode()).hexdigest(), status='verified', proof=tests))
    modules = sorted({name + '.py' for name, _ in (*expansion.functions, *expansion.constants) if name != CONTEXT_MODULE})
    if choice_evidence:
        modules = sorted(set(modules) | {item['source'] for item in choice_evidence})
        for module, symbol in [('apply_linkedin','write'), ('linkedin_page','pick_typeahead'), ('form_page','fill_field'),
                               ('form_page','exact_index'), ('workday_page','guarded')]:
            original = next(node for node in source.module(module)['tree'].body
                            if isinstance(node,ast.FunctionDef) and node.name == symbol)
            proof.append(dict(source=module+'.py', symbol=symbol, source_sha256=hashlib.sha256(ast.unparse(original).encode()).hexdigest(),
                status='verified', subset='data-only source route and option matcher provenance; no writer effects',
                proof=['test_source_choice_data.py::test_source_choice_matrix_through_public_opencli'],
                source_module_sha256=next(item['source_module_sha256'] for item in choice_evidence if item['source']==module+'.py')))
    if write_evidence:
        modules = sorted(set(modules) | {item['source'] for item in write_evidence})
        for symbol in ('fit','plan'):
            original = next(node for node in source.module(root)['tree'].body if isinstance(node,ast.FunctionDef) and node.name==symbol)
            proof.append(dict(source=root+'.py',symbol=symbol,
                source_sha256=hashlib.sha256(ast.unparse(original).encode()).hexdigest(),status='verified',
                source_module_sha256=next(item['source_module_sha256'] for item in write_evidence if item['source']==root+'.py'),
                subset='source fit and plan prediction DATA only; no native length proof or writer effects',
                proof=['test_source_write_policy_data.py::test_actual_cached_source_through_public_write_policy',
                       'test_source_write_policy_data.py::test_policy_packet_preserves_source_fit_and_prediction']))
    if policy_evidence:
        from site_schema_reads import _fingerprint
        modules = sorted(set(modules) | {item['source'] for item in policy_evidence})
        for module, symbol in [('apply_workday','my_information_specs'), ('apply_workday','fill_my_information'),
                               ('apply_workday','fill_field'), ('workday_page','set_text')]:
            original = next(node for node in source.module(module)['tree'].body
                            if isinstance(node,ast.FunctionDef) and node.name==symbol)
            proof.append(dict(source=module+'.py', symbol=symbol,
                source_sha256=hashlib.sha256(ast.unparse(original).encode()).hexdigest(),
                syntax_sha256=_fingerprint(original),
                source_module_sha256=next(item['source_module_sha256'] for item in policy_evidence if item['source']==module+'.py'),
                status='verified', subset='write-policy-metadata', scope='write-policy-metadata',
                proof=['test_source_information_policy.py::test_policy_through_public_opencli',
                       'test_source_information_policy.py::test_cached_source_policy_through_public_opencli']))
    result = dict(files={'bound-answers.py': code, 'bound-answers.js': _command(site, operations,
        write_policy=bool(write_evidence),radio_choice=bool(radio_evidence))},
        command=dict(name='bound-answers', site=site, browser=False, transport='public',
            help='Resolve answers from an explicit career data snapshot: ' + ', '.join(operations)),
        source_modules=modules, proof=proof, replacements={root + '.py': list(operations)}, pending=[],
        context_schema=deepcopy(CONTEXT_SCHEMA), field_rules=field_rules,
        field_resolver=dict(version=1, enabled=True, company='answer-bindings', arguments=['--helper','resolve-field'],
                            context_schema=deepcopy(CONTEXT_SCHEMA),coverage=dict(version=1,arguments=['--helper','claims-field'],context_schema=deepcopy(COVERAGE_SCHEMA))))
    if choice_evidence:
        result['field_resolver']['choice_resolver'] = dict(version=1, arguments=['--helper','resolve-choice'])
        result['choice_provenance'] = choice_evidence
    if write_evidence:
        result['field_resolver']['write_policy_resolver'] = dict(version=1,arguments=['--helper','resolve-write-policy'])
        result['write_prediction_provenance'] = write_evidence
        for schema in (result['context_schema'],result['field_resolver']['context_schema']):
            schema['operations']={'resolve-write-policy':deepcopy(WRITE_POLICY_CONTEXT_SCHEMA)}
    if policy_evidence:
        result['write_policy_provenance'] = policy_evidence
        result['notes'] = ['WRITE_POLICY.md']
        result['files']['WRITE_POLICY.md'] = '''# Workday write-policy data

Use bound-answers --helper resolve-field-policy --input '{"field": ...}'
--context '<explicit snapshot JSON>' for a version 2 resolution with the complete
source spec under write_policy: {version: 1, spec: ...}. It requires one exact
current native field and its uniquely owned source container AID with aidNth 0.
Missing values and confirmation requirements keep their original spec metadata.

This helper does not write or decide readiness. only_if_empty preserves any
nonblank value in the source writer; an unexplained retained email still needs
consumer review. Cascade, alternatives, and phone confirmation are source data,
not native selection authority. Multiple-button routing, native cascade effects,
readback, and required leftovers remain unproved by this data helper.

The installed version 1 field_resolver still calls resolve-field. This helper is
not activated by that descriptor; core must support and explicitly consume its
policy before enabling any version 2 descriptor. Policy metadata receipts do not
retire fill_my_information, fill_field, set_text, or other browser operations.
'''
    if site == 'linkedin':
        result['notes']=['BOUND_ANSWERS.md']
        result['files']['BOUND_ANSWERS.md']='''# LinkedIn answer data

The public default operation is decide. Pass --context with the explicit data
snapshot and --input with {"f": observed_source_field}. Raw results retain the
source value, alternatives, query, strict, confirm, note and profile metadata.
The closure includes the complete custom_apply.resolve_reuse fallback.

The source needs actual current step_fields (fid, label, value, widget,
required, pos and refs), step_labels, and channel where its branch uses them.
Profile, saved answers, canonical reuse_answers, rules and posting metadata
remain explicit snapshots. This closure has no material/CV/job filesystem read.
An explicit empty observation means known absence; missing context is refused.
When the exact source run builder is recognized, the resolver descriptor offers
channel=linkedin as a data-only context default with source evidence. It is not
an intake route or an authentication identity; other snapshots stay explicit.

--helper resolve-field accepts a current native field and returns only the
generic matched/value/meaning/source/missing preview contract. Its source fid
must be grounded by exact current selector references. Raw decide separately
accepts the original source field. Labels, source fid alone and global nth references
cannot invent ownership or a native path across roots.

The nested field_resolver.coverage descriptor invokes --helper claims-field.
With only fields and step_fields observations it returns {version:1,claimed:bool}
before any source computation. A present empty source array means unclaimed;
missing or ambiguous observations are typed ADAPTER_CONTEXT_REQUIRED failures.
Native resolution uses the same identity matcher. A claimed field's missing
answer inputs are failures, never converted to an unclaimed result. Coverage
does not override a person's explicit mapping or answer; that precedence belongs
to the caller. Source IDs never construct a selector or choose an unknown root.

This computational port replaces only apply_linkedin.decide. It does not retire
write or retry_format, nor claim that the core consumes query/strict typeahead
behavior. US-phone, blank, confirmation and sensitive/reuse branches remain
source adapter logic. Data context grants no browser or submission authority.
'''
        result['files']['BOUND_ANSWERS.md'] += '''
The optional nested choice_resolver is emitted only when complete source module
AST environments match the recognized route/matcher closure. Import/global/default/
decorator/capture changes withhold that optional helper; the ordinary resolver
retains its existing behavior and dependency refusals. This gate is conservative
about unrelated source edits.
When present, resolve-field may retain choice metadata: version, query, strict,
source_widget, ordered alternatives, full raw source_decision and writer_route.
resolve-choice takes only the exact current native field plus the usual explicit
context, recomputes the source decision, and returns a current option label or
missing. It never accepts a caller's decision, locator, grant or action callback.
Typeahead always uses the original whole-name A.norm matcher; combobox uses that
matcher when strict and the source choose_option otherwise. Select/radio keep
their source choose_option behavior. Normalized duplicate options remain held.
No options remains missing: it does not certify that polling completed or that
a query-enabled plain text field has no list. The plain-text no-list fallback,
polling/closing, exact readback variants, checkbox-group effects, format retry
state and caller navigation loop remain pending. No native action, request or
writer/retry replacement is supplied by this data helper. Native consumption is
separate integration work and the ordinary helper remains backward compatible.
'''
        function=next((n for n in source.module(root)['tree'].body if isinstance(n,ast.FunctionDef) and n.name=='run'),None)
        if (function is not None and _fingerprint(function)==_LINKEDIN_RUN_AST_SHA256 and
                any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and isinstance(n.func.value,ast.Name) and
                    n.func.value.id=='C' and n.func.attr=='build_ctx' and any(k.arg=='channel' and isinstance(k.value,ast.Constant) and k.value.value=='linkedin' for k in n.keywords)
                    for n in ast.walk(function))):
            result['field_resolver']['context_defaults']={'channel':'linkedin'}
            result['field_resolver']['context_defaults_evidence']=dict(source=root+'.py',symbol='run',subset='UI channel literal only',
                source_sha256=hashlib.sha256(ast.unparse(function).encode()).hexdigest())
    if write_evidence:
        result.setdefault('notes',[]).append('WRITE_PREDICTION.md')
        result['files']['WRITE_PREDICTION.md'] = '''# Source write prediction DATA

The optional field_resolver.write_policy_resolver invokes the same bound-answers
command with --helper resolve-write-policy, --input '{"field": CURRENT_NATIVE}'
and the complete explicit operation snapshot. It recomputes decide, fit and plan
using the one source row returned by the existing exact ownership matcher.
The closed packet retains raw_decision, fitted_decision and maxlen_observation
(source_widget, literal key presence and optional null/number value). Missing
source facts have no top-level value or source_plan. Present scalar values,
including false/0/empty strings, retain the exact source_plan {ok,note} prediction.

This is source observation and prediction, never native counter ownership or
write permission. Select/radio strict predictions can differ from actual writer
matching; group plan can be false while a different group writer exists.
No default consumer activation, writer, navigation, retry history, plain-query
fallback, polling, close or group effects are provided. Complete source module
and FP BASE/MAXLEN/FIELDS provenance is gated without executing that JavaScript.
Only decide remains in replacements; this subset retires no additional helper.
'''
    if radio_evidence:
        from site_schema_reads import _fingerprint
        result['field_resolver'].update(version=2,arguments=['--helper','resolve-field-policy'],
            choice_resolver=dict(version=1,arguments=['--helper','resolve-choice']))
        result['radio_choice_provenance'] = radio_evidence
        result['source_modules'] = sorted(set(result['source_modules']) | {item['source'] for item in radio_evidence})
        for module,symbol in [('apply_workday','fill_field'),('apply_workday','my_information_specs'),
                              ('workday_page','pick_radio'),('workday_page','choose'),('apply','choose_option')]:
            node=next(node for node in source.module(module)['tree'].body if isinstance(node,ast.FunctionDef) and node.name==symbol)
            result['proof'].append(dict(source=module+'.py',symbol=symbol,status='verified',subset='radio-choice-data',
                scope='DATA only; no browser writer emitted, native authority or whole-symbol retirement',
                syntax_sha256=_fingerprint(node),source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(),
                source_module_sha256=next(item['source_module_sha256'] for item in radio_evidence if item['source']==module+'.py'),
                proof=['test_source_radio_data.py']))
    elif radio_choice:
        result['pending'].append(dict(source='workday_page.py',symbol='pick_radio',subset='radio-choice-data',
            reason='The explicit radio DATA opt-in requires the unchanged complete source module and chooser route environment.'))
    return result
