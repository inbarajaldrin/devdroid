"""Render a recognized anonymous JobSpy search into a user-owned public adapter.

Only the recorded search kernel and normalization closure are ported. Original
session modules and their initializers are never imported or executed. Runtime
Python and python-jobspy are explicit adapter dependencies, never installed here.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json

_NORMALIZERS = {
    'clean': '4e670fcb7cb9d2a751394fb42b2c6b64508bd95a1898ba959c87e29c64d144b6',
    'to_date': '5c17211ee2e45f2fc857518c35a98b0cf5e5e252df6e7e2edd78ad666be6aac6',
    'norm': 'd7301589ff75f1acddb4354768e2f1804681f5defee6b3da6f2bed04b3ae7af4',
    'company_name': '767e482c0f9806ca5906b0f5212f47e4ddd934dd3b09e45e32940a69ee011d8f',
    'linkedin_canon': 'f692cee9df27926da4abd46400468e1d606ec415f0a80cecd065ab1f0602f29e',
    'is_decoy_jk': '3171d779a0aeccf50e59036f0f9fcb42f02bc52aca35e681b949c88ea2d07b0d',
    'indeed_canon': '826a540637c033531c8a555782eae81c973e06e4e716dc31f54d73d89574201c',
    'normalize_jobspy': '2f181993bca77809ea101b14d2207b5f74c29926ada1cddf310ce46bbeeebef3',
}
_JOBSPY_CODE = '''
import json, sys
from jobspy import scrape_jobs
a = json.loads(sys.stdin.read())
df = scrape_jobs(site_name=[a["site"]], search_term=a["query"], location=a["location"] or None,
                 results_wanted=a["results"], hours_old=a["hours_old"], country_indeed="USA",
                 linkedin_fetch_description=a["description"], description_format="markdown", verbose=0)
print(df.to_json(orient="records", date_format="iso"))
'''
_CONSTANTS = ('UUID', 'LINKEDIN_VIEW', 'INDEED_VIEW', 'HEX_RUN')


def _function(node):
    node = copy.deepcopy(node)
    if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str):
        node.body.pop(0)
    node.returns = None
    for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg):
        if arg is not None:
            arg.annotation = None
    return node


def _syntax(node):
    """Stable AST evidence across Python's ast.dump empty-field formatting changes."""
    if isinstance(node, ast.AST):
        return [type(node).__name__, {name: _syntax(value) for name, value in ast.iter_fields(node)
                if value is not None and not (isinstance(value, list) and not value)}]
    return [_syntax(value) for value in node] if isinstance(node, list) else node


def _literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int)) and not isinstance(node.value, bool):
        return copy.deepcopy(node)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left, right = _literal(node.left), _literal(node.right)
        if not isinstance(left.value, str) or type(right.value) is not int or not 0 <= right.value <= 256:
            raise ValueError('Unsupported literal repetition')
        return ast.Constant(value=left.value * right.value)
    raise ValueError('Unsupported literal constant')


def render_public_search(source, site):
    """Return public adapter files and dependency/proof metadata for this source."""
    from runtime import Refused
    if site not in ('linkedin', 'indeed'):
        raise Refused('ADAPTER_PLATFORM_PORT_REQUIRED', 'Only the observed LinkedIn and Indeed anonymous search paths have a port.')
    data = source.module('session')
    try:
        kernel = source.constant('session', 'JOBSPY_CODE')
        if not isinstance(kernel, str) or ast.dump(ast.parse(kernel)) != ast.dump(ast.parse(_JOBSPY_CODE)):
            raise ValueError('Changed search kernel')
        functions = {}
        bindings = {}
        for node in data['tree'].body:
            if isinstance(node, ast.Import):
                bindings.update((item.asname or item.name.split('.')[0], item.name) for item in node.names)
            elif isinstance(node, ast.ImportFrom) and not node.level:
                bindings.update((item.asname or item.name, str(node.module) + '.' + item.name) for item in node.names)
            elif isinstance(node, ast.FunctionDef) and node.name in _NORMALIZERS:
                if node.name in functions:
                    raise ValueError('Redefined normalizer')
                detached = _function(node)
                digest = hashlib.sha256(json.dumps(_syntax(detached), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                if digest != _NORMALIZERS[node.name]:
                    raise ValueError('Changed normalization behavior')
                functions[node.name] = detached
        if set(functions) != set(_NORMALIZERS) or any(name in data['values'] for name in _NORMALIZERS):
            raise ValueError('Missing or overwritten normalization helpers')
        expected = {'re': 're', 'htmllib': 'html', 'datetime': 'datetime.datetime', 'timezone': 'datetime.timezone'}
        if any(bindings.get(name) != value or name in data['values'] for name, value in expected.items()):
            raise ValueError('Changed normalization imports')
        constants = []
        for name in _CONSTANTS:
            value = copy.deepcopy(data['values'][name])
            if name == 'UUID':
                if (not isinstance(value, ast.Call) or ast.unparse(value.func) != 're.compile' or
                        len(value.args) != 1 or value.keywords or not isinstance(value.args[0], ast.Constant) or
                        not isinstance(value.args[0].value, str)):
                    raise ValueError('Changed company normalization regex')
            else:
                value = _literal(value)
                if not isinstance(value.value, str):
                    raise ValueError('Normalization constants must be strings')
            constants.append(ast.Assign(targets=[ast.Name(id=name, ctx=ast.Store())], value=value))
    except (KeyError, TypeError, ValueError, SyntaxError) as error:
        raise Refused('ADAPTER_PLATFORM_PORT_REQUIRED', 'The anonymous source behavior changed; preserve it pending an explicit tested port.') from error
    normalized = ast.fix_missing_locations(ast.Module(body=constants + list(functions.values()), type_ignores=[]))
    backend = ('"""Anonymous public search; install the declared adapter dependency first."""\n'
               'import contextlib, html as htmllib, json, re, sys\nfrom datetime import datetime, timezone\n'
               'SITE = ' + repr(site) + '\n' + ast.unparse(normalized) + '\n' + _RUNTIME)
    description = 'Anonymous public ' + site + ' search through the declared python-jobspy dependency; no login or browser.'
    config = dict(site=site, name='anonymous-search', browser=False, access='read', description=description,
        args=[dict(name='query', positional=True, required=True, help='Original search term, passed unchanged'),
              dict(name='location', type='string', default='United States', help='Location; empty means no location filter'),
              dict(name='limit', type='int', default=25, help='Results requested per query'),
              dict(name='description', type='bool', default=False, help='Fetch LinkedIn descriptions'),
              dict(name='hours-old', type='int', default=168, help='Original posting age in hours')],
        columns=['title', 'url', 'company', 'location', 'posted', 'direct'])
    javascript = (_JAVASCRIPT.replace('__CONFIG__', json.dumps(config))
                  .replace('__SITE__', json.dumps(site)))
    files = {'anonymous-search.js': javascript, 'anonymous-search.py': backend,
             'requirements-public-search.txt': 'python-jobspy\n',
             'PUBLIC_SEARCH.md': _SETUP}
    return dict(files=files, command=dict(name='anonymous-search', site=site, browser=False, transport='public', help=description),
                dependencies=[{'package': 'python-jobspy', 'import': 'jobspy'}], source_modules=['session'],
                proof=['test_site_public_search.py::test_anonymous_search_runs_through_public_runner_without_accounts',
                       'test_site_public_search.py::test_original_query_and_result_contract_is_preserved'])


_RUNTIME = '''
class PublicSearchError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def search(request):
    if (not isinstance(request, dict) or request.get('site') != SITE or
            not isinstance(request.get('query'), str) or not isinstance(request.get('location'), str) or
            type(request.get('results')) is not int or type(request.get('hours_old')) is not int or
            type(request.get('description')) is not bool):
        raise PublicSearchError('ADAPTER_PUBLIC_SEARCH_INPUT')
    try:
        from jobspy import scrape_jobs
    except ImportError as error:
        raise PublicSearchError('ADAPTER_PUBLIC_DEPENDENCY_REQUIRED') from error
    try:
        with contextlib.redirect_stdout(sys.stderr):
            frame = scrape_jobs(site_name=[request['site']], search_term=request['query'], location=request['location'] or None,
                results_wanted=request['results'], hours_old=request['hours_old'], country_indeed='USA',
                linkedin_fetch_description=request['description'], description_format='markdown', verbose=0)
            rows = json.loads(frame.to_json(orient='records', date_format='iso'))
    except Exception as error:
        code = 'ADAPTER_PUBLIC_SEARCH_BLOCKED' if re.search('429|403|blocked|captcha|rate', str(error), re.I) else 'ADAPTER_PUBLIC_SEARCH_FAILED'
        raise PublicSearchError(code) from error
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise PublicSearchError('ADAPTER_PUBLIC_SEARCH_OUTPUT')
    try:
        return normalize_jobspy(rows)
    except (TypeError, ValueError, OverflowError, OSError) as error:
        raise PublicSearchError('ADAPTER_PUBLIC_SEARCH_OUTPUT') from error


if __name__ == '__main__':
    try:
        result = search(json.load(sys.stdin))
        print(json.dumps({'ok': True, 'data': result}, ensure_ascii=False))
    except PublicSearchError as error:
        print(json.dumps({'ok': False, 'code': error.code}))
        sys.exit(1)
    except (ValueError, TypeError):
        print(json.dumps({'ok': False, 'code': 'ADAPTER_PUBLIC_SEARCH_INPUT'}))
        sys.exit(1)
'''

_JAVASCRIPT = '''import {cli} from '@jackwener/opencli/registry';
import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const failure=code=>Object.assign(Error('Anonymous search refused; inspect its declared input and dependency setup.'),{code});
cli({...__CONFIG__,func:async(args)=>{
  const directory=path.dirname(fileURLToPath(import.meta.url));
  const python=process.env.CAREER_PUBLIC_SEARCH_PYTHON ?? path.join(directory,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
  try { if(!python || !fs.statSync(python).isFile())throw failure('ADAPTER_PUBLIC_PYTHON_REQUIRED'); }
  catch { throw failure('ADAPTER_PUBLIC_PYTHON_REQUIRED'); }
  const request={site:__SITE__,query:args.query,location:args.location,results:args.limit,hours_old:args['hours-old'],description:args.description};
  const result=spawnSync(python,['-I',path.join(directory,'anonymous-search.py')],
    {input:JSON.stringify(request),encoding:'utf8',timeout:600000,maxBuffer:8388608});
  let receipt;
  try {receipt=JSON.parse(result.stdout);}catch {throw failure('ADAPTER_PUBLIC_SEARCH_FAILED');}
  if(result.error || result.status!==0 || receipt.ok!==true){
    const accepted=new Set(['ADAPTER_PUBLIC_DEPENDENCY_REQUIRED','ADAPTER_PUBLIC_SEARCH_INPUT','ADAPTER_PUBLIC_SEARCH_BLOCKED','ADAPTER_PUBLIC_SEARCH_FAILED','ADAPTER_PUBLIC_SEARCH_OUTPUT']);
    throw failure(accepted.has(receipt.code)?receipt.code:'ADAPTER_PUBLIC_SEARCH_FAILED');
  }
  if(!Array.isArray(receipt.data))throw failure('ADAPTER_PUBLIC_SEARCH_OUTPUT');
  return receipt.data;
}});
'''

_SETUP = '''# Anonymous public search

This user adapter preserves the imported anonymous LinkedIn/Indeed search. It
requires python-jobspy and no sign-in account, browser or profile.

Choose an interpreter and install requirements-public-search.txt yourself in
this adapter's .venv environment, or set CAREER_PUBLIC_SEARCH_PYTHON to the full
path of an existing interpreter where python-jobspy is installed. On Windows the
local interpreter is .venv/Scripts/python.exe; elsewhere it is .venv/bin/python.
Invocation never installs packages, invokes pip/uv, pins another Python runtime,
or falls back to an account or a browser.

Run `opencli SITE anonymous-search "search term" --location "United States"
--limit 25 --hours-old 168 --description false` with SITE matching this adapter.
The query is passed unchanged; an empty location becomes None for JobSpy.
Results preserve title, url, company, location, posted and direct. Import source
hashes and executable fixture proofs are recorded by the migration receipt.
'''
