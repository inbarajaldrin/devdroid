"""Detach observed Workday material helpers onto explicit in-memory snapshots."""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json


OPERATIONS = ('parse_exp_tex', 'work_history', 'prefer_profile_description', 'cv_inputs', 'skills_from_tex')
_HASHES = {
    'MONTHS': 'f41d62605a1e37bc46d3ebd9f5976535ced8d960aed37c4109c1ba25fe9f950b',
    'latex_text': 'cb09e1fcc185aa0741c179152dfdb86c8332582d6e98ad1e34a1ae7b6b9383e9',
    'parse_month_year': 'bbec6410c3a2da36d2a4572eb7089263a657947cf4fa2202f36c956cf2bc23f8',
    'parse_exp_tex': 'c1339e56f86549014c28faa05da93e10f68ff4e7a7abe7444aad8af834807855',
    'work_history': '221580fd241ed3bddaf192497f9c559f815cd44af329cadf9fb6401c1d05d76e',
    'prefer_profile_description': '79111fb743a1628cc0563dfc6ba39b257ad21a398e5c4af5df239f13fb1fa1dd',
    'cv_inputs': '4392ac14af95384d8b67b36f8b59b0bc782ac2a0dc87c5505b2d68b47a82d698',
    'skills_from_tex': 'c05cc7d4c867ac5021e9d1a86f611912983badfb5ac045b8c2d2a1dc412c47ab'
}
CONTEXT_SCHEMA = dict(version=1, required=['profile', 'material'],
    authority='data only; never browser identity, credentials, grants or submission authority',
    properties=dict(profile='object', material=dict(required=['texts', 'complete'], complete=True,
        texts='object mapping canonical relative POSIX keys to exact text', driver='logical driver key; branch-required',
        skills='logical fallback skills key; branch-required')),
    branch_required='Driver and fallback skills keys are required only when the original branch resolves them. '
        'work_history always reads driver inputs before selecting explicit paths. An absent inventory key exists=False; '
        'a required read without supplied text is ADAPTER_CONTEXT_REQUIRED.')


def _syntax(node):
    if isinstance(node, ast.AST):
        return [type(node).__name__, {name: _syntax(value) for name, value in ast.iter_fields(node)
                if value is not None and not (isinstance(value, list) and not value)}]
    return [_syntax(value) for value in node] if isinstance(node, list) else node


def _fingerprint(node):
    return hashlib.sha256(json.dumps(_syntax(node), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def render_material_bindings(source, site):
    """Return a data-only adapter, or pending evidence for an unrecognized source.

    Original modules and initializers are never imported. Only matched function
    ASTs and a statically interpreted month table enter the detached program.
    """
    result = dict(files={}, command=None, source_modules=[], proof=[], replacements={}, pending=[],
        context_schema=deepcopy(CONTEXT_SCHEMA))
    if site != 'workday':
        return result
    try:
        data = source.module('apply_workday')
    except FileNotFoundError:
        result['pending'].append(dict(site=site, source='apply_workday.py', definitions=list(OPERATIONS),
            reason='The material helper source is missing.'))
        return result
    result['source_modules'] = ['apply_workday.py']
    selected = {}
    for node in data['tree'].body:
        name = node.name if isinstance(node, ast.FunctionDef) else None
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            name = next((target.id for target in targets if isinstance(target, ast.Name) and target.id in _HASHES), None)
        if name in _HASHES:
            try:
                matched = name not in selected and _fingerprint(node) == _HASHES[name]
            except (TypeError, ValueError):
                matched = False
            if not matched:
                result['pending'].append(dict(site=site, source='apply_workday.py', definitions=[name],
                    reason='The material helper differs from its recognized snapshot port.'))
            selected[name] = node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and name != 'MONTHS':
            if any(isinstance(part, ast.Name) and part.id == 'MONTHS' and isinstance(part.ctx, (ast.Store, ast.Del)) or
                   isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name) and part.value.id == 'MONTHS'
                   for part in ast.walk(node)):
                result['pending'].append(dict(site=site, source='apply_workday.py', definitions=['MONTHS'],
                    reason='The month table is changed outside its recognized static declaration.'))
    for name in _HASHES.keys() - selected.keys():
        result['pending'].append(dict(site=site, source='apply_workday.py', definitions=[name],
            reason='The material helper closure is missing.'))
    if result['pending']:
        return result
    # The matched literal enumerate expression is interpreted as data, not run.
    months = ast.literal_eval(selected['MONTHS'].value.generators[0].iter.args[0])
    functions = [node for node in data['tree'].body if isinstance(node, ast.FunctionDef) and node.name in selected]
    program = ('from __future__ import annotations\nimport json\nimport re\nimport sys\n\n'+_MEMORY+
        '\nMONTHS = '+repr({month:index for index, month in enumerate(months, 1)})+'\n\n'+
        '\n\n'.join(ast.unparse(node) for node in functions)+'\n\n'+_RUNNER)
    config = dict(site=site, name='material-data', browser=False, access='read',
        description='Read material-derived data from an explicit complete text snapshot; no filesystem or account.',
        args=[dict(name='helper', type='string', required=True, help='Original material helper name'),
              dict(name='input', type='string', default='{}', help='JSON helper keyword arguments'),
              dict(name='context', type='string', help='Explicit profile and complete material text inventory')])
    javascript = _JAVASCRIPT.replace('__CONFIG__', json.dumps(config))
    notes = '''# Material data snapshot

Run material-data --helper OP --input JSON --context JSON through public OpenCLI.
The context supplies profile and material: {texts: {relative_key: exact_text},
driver: relative_key, skills: relative_key, complete: true}. Driver and fallback
skills pointers are needed only when the original helper branch resolves them.
work_history still reads driver inputs before choosing explicit paths.

Keys are relative POSIX paths inside one logical root. No host filesystem is
read, and no source module or initializer is loaded. Absent keys may fail an
exists check; a required text read with no supplied content refuses. CV ordering,
profile descriptions and intentional empty descriptions retain the source rules.
This snapshot is data and grants no account, browser or submission authority.
'''
    result['files'] = {'material-data.py': program, 'material-data.js': javascript, 'MATERIAL_DATA.md': notes}
    result['notes'] = ['MATERIAL_DATA.md']
    result['command'] = dict(name='material-data', site=site, browser=False, access='read', transport='public',
        help=config['description'], context_schema=deepcopy(CONTEXT_SCHEMA))
    result['replacements'] = {'apply_workday.py': list(OPERATIONS)}
    result['proof'] = [dict(source='apply_workday.py', symbol=node.name,
        source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(), status='verified',
        proof=['test_site_material_bindings.py::test_material_helpers_through_public_opencli']) for node in functions]
    return result


_MEMORY = '''
SNAPSHOT = {}

class ContextError(RuntimeError):
    code = 'ADAPTER_CONTEXT_REQUIRED'

def normalize(value):
    if not isinstance(value, str) or value.startswith('/') or '\\\\' in value or '\\x00' in value or re.match(r'^[A-Za-z]:', value):
        raise ContextError('Material paths must be relative POSIX keys inside the logical root.')
    parts = []
    for part in value.split('/'):
        if part in ('', '.'):
            continue
        if part == '..':
            if not parts:
                raise ContextError('Material path traversal outside the logical root is not allowed.')
            parts.pop()
        else:
            parts.append(part)
    return '/'.join(parts)

def material_key(field):
    value = SNAPSHOT['material'].get(field)
    if not isinstance(value, str) or not value or normalize(value) != value:
        raise ContextError('Explicit material.' + field + ' logical key is required.')
    return value

class DefaultPath:
    def __init__(self, field):
        self.field = field

class MemoryPath:
    def __init__(self, value=''):
        if isinstance(value, MemoryPath):
            self.key = value.key
        else:
            self.key = normalize(material_key(value.field) if isinstance(value, DefaultPath) else value)

    def __str__(self):
        return self.key or '.'

    def __truediv__(self, other):
        other = str(other) if isinstance(other, MemoryPath) else other
        if not isinstance(other, str) or other.startswith('/') or '\\\\' in other or re.match(r'^[A-Za-z]:', other):
            raise ContextError('Material joins require relative POSIX paths.')
        return MemoryPath((self.key + '/' if self.key else '') + other)

    @property
    def name(self):
        return self.key.rsplit('/', 1)[-1] if self.key else ''

    @property
    def parent(self):
        return MemoryPath(self.key.rsplit('/', 1)[0] if '/' in self.key else '')

    def resolve(self):
        return self

    def with_suffix(self, suffix):
        if not self.name or not isinstance(suffix, str) or suffix and (not suffix.startswith('.') or suffix == '.' or '/' in suffix or '\\\\' in suffix):
            raise ContextError('Material suffix requires a named logical path and a valid suffix.')
        name = self.name
        dot = name.rfind('.')
        stem = name[:dot] if 0 < dot < len(name)-1 else name
        return self.parent / (stem + suffix)

    def exists(self):
        return self.key in SNAPSHOT['material']['texts']

    def read_text(self):
        if self.key not in SNAPSHOT['material']['texts']:
            raise ContextError('Required material text was not supplied: ' + str(self))
        return SNAPSHOT['material']['texts'][self.key]

class RelativeMaterial:
    @staticmethod
    def rel_career(path):
        return str(MemoryPath(path).resolve())

Path = MemoryPath
A = RelativeMaterial
CV_DRIVER = DefaultPath('driver')
SKILLS_TEX = DefaultPath('skills')
'''

_RUNNER = '''
OPERATIONS = {name: globals()[name] for name in ('parse_exp_tex', 'work_history', 'prefer_profile_description', 'cv_inputs', 'skills_from_tex')}

def run(payload):
    global SNAPSHOT
    if not isinstance(payload, dict) or not isinstance(payload.get('context'), dict):
        raise ContextError('Explicit context object is required.')
    SNAPSHOT = payload['context']
    if not isinstance(SNAPSHOT.get('profile'), dict):
        raise ContextError('Explicit profile object is required; use {} for known absence.')
    material = SNAPSHOT.get('material')
    if not isinstance(material, dict) or material.get('complete') is not True or not isinstance(material.get('texts'), dict):
        raise ContextError('Explicit complete material.texts inventory is required.')
    for key, text in material['texts'].items():
        if not isinstance(key, str) or not key or normalize(key) != key or not isinstance(text, str):
            raise ContextError('Material texts require canonical relative POSIX keys and string contents.')
    helper = payload.get('helper')
    if helper not in OPERATIONS:
        raise ContextError('Choose an original material helper.')
    arguments = payload.get('arguments', {})
    if not isinstance(arguments, dict):
        raise ContextError('Helper keyword arguments must be an object.')
    arguments = dict(arguments)
    if helper in ('work_history', 'prefer_profile_description') and 'profile' not in arguments:
        arguments['profile'] = SNAPSHOT['profile']
    return OPERATIONS[helper](**arguments)

def serializable(value):
    if isinstance(value, MemoryPath):
        return str(value)
    raise TypeError('The material helper returned an unsupported data value.')

if __name__ == '__main__':
    try:
        data = run(json.load(sys.stdin))
        print(json.dumps({'ok': True, 'data': data}, ensure_ascii=False, default=serializable))
    except Exception as error:
        print(json.dumps({'ok': False, 'code': getattr(error, 'code', 'ADAPTER_MATERIAL_FAILED'),
            'error': str(error) if isinstance(error, ContextError) else 'The material data could not be read.'}))
        raise SystemExit(2)
'''

_JAVASCRIPT = '''import {cli} from '@jackwener/opencli/registry';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
cli({...__CONFIG__,func:async(args)=>{
  let context,input;
  try{context=JSON.parse(args.context);input=JSON.parse(args.input||'{}');}
  catch{throw Object.assign(Error('Explicit material context JSON is required'),{code:'ADAPTER_CONTEXT_REQUIRED'});}
  const reply=spawnSync('python3',['-I',fileURLToPath(new URL('./material-data.py',import.meta.url))],
    {input:JSON.stringify({helper:args.helper,context,arguments:input}),encoding:'utf8',timeout:10000,maxBuffer:8*1024*1024});
  let result;
  try{result=JSON.parse(reply.stdout);}
  catch{throw Object.assign(Error('Material data protocol failed'),{code:'ADAPTER_MATERIAL_FAILED'});}
  if(reply.error||reply.status!==0||result.ok!==true)throw Object.assign(Error(result.error||'Material data refused'),{code:result.code||'ADAPTER_MATERIAL_FAILED'});
  return result.data;
}});
'''
