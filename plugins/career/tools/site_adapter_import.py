"""Statically convert harness site knowledge into user OpenCLI adapters.

Source modules are parsed, never imported. Remaining Python definitions and
their local dependency closure are retained as inert migration evidence, with
explicit pending entries; they are never presented as runnable adapters.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

from runtime import Refused
from site_adapters import OPENCLI_VERSION, identifier, inside
from site_helper_port import port_helpers

ARROW = re.compile(r'^\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _sources(root):
    files = set(root.glob('apply_*.py')) | set(root.glob('*_page.py'))
    files = {p for p in files if not p.name.startswith('test_')}
    if (root / 'apply.py').is_file():
        files.add(root / 'apply.py')
    files |= set((root / 'opencli_adapters').rglob('*.js'))
    return sorted(files)


def plan_import(source_tools):
    root = Path(source_tools).resolve()
    files = []
    for file in _sources(root):
        relative = str(file.relative_to(root))
        inside(root, relative)
        files.append(dict(path=relative, sha256=digest(file.read_bytes()), kind='opencli' if file.suffix == '.js' else 'python'))
    return dict(version=1, opencli=OPENCLI_VERSION, files=files)


class Source:
    def __init__(self, root):
        self.root, self.modules, self.stack = root, {}, set()

    def module(self, name):
        identifier(name.replace('_', '-'))
        if name not in self.modules:
            file = inside(self.root, name + '.py')
            text = file.read_text()
            try:
                tree = ast.parse(text)
            except SyntaxError as error:
                raise Refused('ADAPTER_SOURCE', 'A source module has invalid Python syntax.') from error
            values, imports = {}, {}
            for node in tree.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if isinstance(target, ast.Name):
                            values[target.id] = node.value
                elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and isinstance(node.op, ast.Add):
                    if node.target.id in values:
                        values[node.target.id] = ast.BinOp(left=values[node.target.id], op=ast.Add(), right=node.value)
                elif isinstance(node, ast.Import):
                    imports.update((v.asname or v.name, v.name) for v in node.names)
            self.modules[name] = dict(text=text, tree=tree, values=values, imports=imports)
        return self.modules[name]

    def constant(self, module, name):
        key = (module, name)
        if key in self.stack:
            raise ValueError('Cyclic constant')
        self.stack.add(key)
        try:
            return self.value(module, self.module(module)['values'][name])
        finally:
            self.stack.remove(key)

    def value(self, module, node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return self.constant(module, node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.value(module, node.left) + self.value(module, node.right)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            imported = self.module(module)['imports'][node.value.id]
            return self.constant(imported, node.attr)
        raise ValueError('Constant needs runtime execution')

    def closure(self, name, seen=None):
        """All local Python imports, including imports inside helper functions."""
        seen = set() if seen is None else seen
        if name in seen:
            return {}
        seen.add(name)
        module = self.module(name)
        result = {name + '.py': module['text']}
        for node in ast.walk(module['tree']):
            names = [v.name for v in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
            for imported in names:
                if re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9]*', imported) and (self.root / (imported + '.py')).is_file():
                    result.update(self.closure(imported, seen))
        return result


def _redact_paths(text, root):
    # Inert evidence remains useful after the old harness is gone.
    return text.replace(str(root.parent.parent), '${SOURCE_WORKSPACE}').replace(str(root), '${SOURCE_TOOLS}')


def _page_parts(source, module):
    values = source.module(module)['values']
    scripts = {}
    for name in values:
        try:
            value = source.constant(module, name)
        except (KeyError, ValueError, TypeError, FileNotFoundError):
            continue
        if isinstance(value, str):
            scripts[name] = value
    if 'STATE' in scripts:
        site_js = ''.join(v for k, v in scripts.items() if k.endswith('_JS'))
        if 'PRELUDE' in scripts:
            prelude = scripts['PRELUDE']
        else:
            try:
                prelude = source.constant('form_page', 'BASE')
            except (KeyError, ValueError, FileNotFoundError):
                prelude = ''
        # Preserve lexical closure exactly: BASE/PRELUDE + site helpers + STATE.
        return prelude + site_js, scripts['STATE'], scripts
    if 'FIELDS' in scripts:
        return '', '() => {' + scripts['FIELDS'] + '\n}', scripts
    return '', None, scripts


def _page_program(source, module):
    prelude, state, scripts = _page_parts(source, module)
    if not state:
        return None
    fields = scripts.get('FIELDS')
    if not fields and prelude:
        try:
            fields = source.constant('form_page', 'FIELDS')
        except (KeyError, ValueError, FileNotFoundError):
            pass
    field_call = '('+fields+')()' if fields and ARROW.match(fields) else 'Array.isArray(state) ? state : []'
    site = module.removesuffix('_page').replace('_','-')
    return ('(() => {' + prelude + '\nconst state = (' + state + ')();\n'
            'return {platform:'+json.dumps(site)+',state,fields:'+field_call+'};})')


def _extension(observation):
    return '''(async (hashFiles=true, catalog={}, core={}) => {
      const observation = await (OBSERVATION)();
      return __CAREER_NORMALIZE_SITE_STATE__(core, observation);
    })'''.replace('OBSERVATION', observation)


def _domain(source, module):
    # Domain is supplied by migration from the user's company/site configuration.
    # Literal HTTPS URLs provide a suggestion only, never a guessed routing origin.
    urls = re.findall(r'https://([a-z0-9.-]+)', source.module(module)['text'])
    return list(dict.fromkeys(urls))


def _javascript(site, domain, program, helpers=None):
    return """import {cli} from '@jackwener/opencli/registry';
const site = SITE, domain = DOMAIN, observation = OBSERVATION, helpers = HELPERS;
cli({site, name:'form', domain, browser:true, access:'read', navigateBefore:false,
  description:'Read application state; career supplies the shared core form reader.',
  args:[{name:'core-reader',type:'string',help:'Shared career native_reader_source expression'},
    {name:'normalizer',type:'string',help:'Shared career site-state normalizer expression'},
    {name:'helper',type:'string',help:'Read a named site helper'},
    {name:'input',type:'string',default:'null',help:'JSON argument for the read helper'}],
  func:async(page,args)=>{
    if(args.helper){
      if(!Object.hasOwn(helpers,args.helper))throw Error('ADAPTER_HELPER_MISSING');
      return page.evaluate('('+helpers[args.helper]+')('+JSON.stringify(JSON.parse(args.input))+')');
    }
    const core=args['core-reader'] ? await page.evaluate('('+args['core-reader']+')()') : {};
    const site=await page.evaluate('('+observation+')()');
    if(args.normalizer)return page.evaluate('('+args.normalizer+')('+JSON.stringify(core)+','+JSON.stringify(site)+')');
    return {...core,site_state:site.state,site_fields:site.fields};
  }});
cli({site,name:'formfill',domain,browser:true,access:'write',navigateBefore:false,
  description:'Fill one observed text field through OpenCLI; sign-in checks site grants.',
  args:[{name:'selector',type:'string',required:true,help:'Observed field selector'},
    {name:'value',type:'string',required:true,help:'Value supplied by the career engine'}],
  func:async(page,args)=>page.fillText(args.selector,args.value)});
cli({site,name:'submit',domain,browser:true,access:'write',navigateBefore:false,
  description:'Final action requires the career engine current-request ledger and guarded browser hook.',
  args:[],func:async()=>{throw Object.assign(Error('Use the career engine current-request submit hook'),{code:'CURRENT_REQUEST_REQUIRED'});}});
""".replace('SITE', json.dumps(site)).replace('DOMAIN', json.dumps(domain)).replace('OBSERVATION', json.dumps(program)).replace('HELPERS', json.dumps(helpers or {}))


def assert_complete(receipt):
    if not receipt.get('complete') or receipt.get('pending'):
        raise Refused('ADAPTER_PORT_REQUIRED', 'Site helpers still require executable replacements; migration must not switch over.')
    return receipt


def _data_command(site, domain, command, module, helpers):
    config = dict(site=site, domain=domain, name=command, browser=True, access='read', navigateBefore=False,
                  description='Pure site data helpers: ' + ', '.join(helpers),
                  args=[dict(name='helper', type='string', required=True, choices=helpers, help='Site helper name'),
                        dict(name='input', type='string', default='{}', help='JSON keyword arguments')])
    return ("import {cli} from '@jackwener/opencli/registry';\n"
            "import {spawnSync} from 'node:child_process';\nimport {fileURLToPath} from 'node:url';\n"
            'cli({...'+json.dumps(config)+',func:async(page,args)=>{\n'
            'const result=spawnSync("python3",["-I",fileURLToPath(new URL('+json.dumps('./'+module)+',import.meta.url))],'
            '{input:JSON.stringify({helper:args.helper,arguments:JSON.parse(args.input)}),encoding:"utf8",timeout:10000,maxBuffer:1048576});\n'
            'if(result.error || result.status!==0)throw Object.assign(Error("Site data helper failed"),{code:"ADAPTER_HELPER_FAILED"});\n'
            'return JSON.parse(result.stdout);}});\n')


def convert(source_tools, destination_clis, *, domains=None):
    """Create adapters in an empty staging root; never overwrite user code.

    ``domains`` maps site names to verified sign-in hostnames. Missing domains
    produce a pending entry rather than a command routed to an invented host.
    Receipt ``complete`` is false whenever Python behaviour needs a manual port.
    Every source file and its dependency closure is preserved as inert JSON.
    """
    root, destination = Path(source_tools).resolve(), Path(destination_clis).resolve()
    if destination == root or destination.is_relative_to(root) or root.is_relative_to(destination):
        raise Refused('ADAPTER_DESTINATION', 'Stage adapters outside the source tools tree.')
    domains = {} if domains is None else domains
    if not isinstance(domains, dict) or any(not isinstance(value, str) or not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+', value) for value in domains.values()):
        raise Refused('ADAPTER_DOMAIN', 'Supply verified site hostnames without schemes, ports or paths.')
    plan = plan_import(root)
    source = Source(root)
    output, sites, pending, replacements = {}, {}, [], {}

    def put(site, relative, text):
        identifier(site)
        path = site + '/' + relative
        inside(destination, path)
        if path in output and output[path] != text:
            raise Refused('ADAPTER_CONFLICT', 'Two sources produce different adapter files.')
        output[path] = text

    def port_data(site, module, selected=None):
        state = sites.setdefault(site, dict(commands={}, sources=[]))
        ported = port_helpers(source.module(module)['tree'], selected=selected)
        domain = domains.get(site)
        if ported['helpers'] and domain:
            stem = module.replace('_', '-')
            put(site, stem+'-helpers.py', ported['source'])
            put(site, stem+'-data.js', _data_command(site, domain, 'data-'+stem, stem+'-helpers.py', ported['helpers']))
            state.setdefault('data_helpers', {})[stem] = ported['helpers']
            state['commands'].setdefault('detail', dict(name='data-'+stem, help='Site data helpers: '+', '.join(ported['helpers'])))
        return ported

    for row in plan['files']:
        relative = Path(row['path'])
        if row['kind'] == 'opencli':
            if len(relative.parts) < 3:
                raise Refused('ADAPTER_SOURCE', 'OpenCLI site modules must live in a site directory.')
            site = identifier(relative.parts[1])
            text = inside(root, str(relative)).read_text()
            # Preserve local module layout and its complete static JS import closure.
            _copy_js(root / 'opencli_adapters' / site, relative.relative_to(Path('opencli_adapters') / site), site, put)
            sites.setdefault(site, dict(commands={}, sources=[]))['sources'].append(row['path'])
            for command in re.findall(r'\bname\s*:\s*[\'"]([a-z][a-z0-9-]*)[\'"]', text):
                canonical = 'detail' if command == 'job' else command
                if canonical in ('search', 'detail'):
                    sites[site]['commands'][canonical] = dict(name=command, help='Read site data through its preserved OpenCLI command.')
            continue
        module = relative.stem
        if module in ('form_page', 'render_page'):
            replacements[row['path']] = dict(form='reader_source.native_reader_source', browser='integrations.OpenCLIBrowser')
            continue
        if module == 'apply':
            for site, function in (('ashby', 'ashby_fields'), ('greenhouse', 'parse_greenhouse')):
                if function not in {n.name for n in source.module(module)['tree'].body if isinstance(n, ast.FunctionDef)}:
                    continue
                ported = port_data(site, module, [function])
                state = sites[site]
                state['sources'].append(row['path'])
                put(site, 'migration/apply.json', json.dumps(dict(version=1, entry='apply.py',
                    modules={name:_redact_paths(text, root) for name,text in source.closure(module).items()}), ensure_ascii=False, indent=2)+'\n')
                if function not in ported['helpers']:
                    pending.append(dict(site=site, source=row['path'], reason='Site data parser needs a port', definitions=[function]))
                if domains.get(site):
                    program = '(() => ({platform:'+json.dumps(site)+',state:{},fields:[]}))'
                    extension = _extension(program)+'\n'
                    put(site, 'page-reader.js', extension)
                    state['reader'] = dict(path='page-reader.js', sha256=digest(extension.encode()), normalizer='site-state-v1')
                    put(site, 'career-form.js', _javascript(site, domains[site], program))
                    state['commands'].update(form=dict(name='form', help='Read through the shared career native form reader.', core_reader=True, normalizer=True),
                        formfill=dict(name='formfill', help='Fill an observed field through OpenCLI under the site fill grant.'),
                        submit=dict(name='submit', help='Final action through the engine current-request guard.'))
                else:
                    pending.append(dict(site=site, source=row['path'], reason='Missing verified domain'))
            replacements[row['path']] = dict(READ_JS='reader_source.native_reader_source',
                browser='integrations.OpenCLIBrowser', application_state='workflow.Workflow')
            other = [n.name for n in source.module(module)['tree'].body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name not in ('parse_greenhouse','ashby_fields')]
            if other:
                pending.append(dict(site='shared', source=row['path'], reason='Verify remaining helpers against shared core replacements', definitions=other))
            continue
        site = identifier(module.removeprefix('apply_').removesuffix('_page').replace('_', '-'))
        state = sites.setdefault(site, dict(commands={}, sources=[]))
        state['sources'].append(row['path'])
        doc = ast.get_docstring(source.module(module)['tree']) or ''
        if doc:
            state.setdefault('cautions', []).append(_redact_paths(doc, root)[:1500])
        closure = source.closure(module)
        evidence = {name: _redact_paths(text, root) for name, text in closure.items()}
        put(site, 'migration/' + module + '.json', json.dumps(dict(version=1, entry=relative.name, modules=evidence), ensure_ascii=False, indent=2) + '\n')
        definitions = [n.name for n in source.module(module)['tree'].body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        ported = port_data(site, module)
        unresolved = [name for name in definitions if name not in ported['helpers']]
        if unresolved:
            pending.append(dict(site=site, source=row['path'], reason='Python helpers require a port onto the shared career engine', definitions=unresolved))
        if ported['helpers'] and not domains.get(site):
            pending.append(dict(site=site, source=row['path'], reason='Missing verified domain for site data helpers', definitions=ported['helpers']))
        if module.endswith('_page'):
            program = _page_program(source, module)
            domain = domains.get(site)
            if program and domain:
                if not isinstance(domain, str) or not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+', domain):
                    raise Refused('ADAPTER_DOMAIN', 'Supply a verified site hostname without a scheme, port or path.')
                extension = _extension(program) + '\n'
                put(site, 'page-reader.js', extension)
                state['reader'] = dict(path='page-reader.js', sha256=digest(extension.encode()), normalizer='site-state-v1')
                prelude, _, scripts = _page_parts(source, module)
                read_names = ('STATE', 'FIELDS', 'READ', 'CHIP_DELETES', 'OPTIONS', 'FILES', 'MENU', 'MENU_VALUE', 'DIALOG_TEXT')
                helpers = {name.lower().replace('_', '-'): '((arg) => {' + prelude + '\nreturn (' + scripts[name] + ')(arg);})'
                           for name in read_names if name in scripts and ARROW.match(scripts[name])}
                put(site, 'career-form.js', _javascript(site, domain, program, helpers))
                state['commands']['form'] = dict(name='form', help='Shared core fields plus the site-specific observed state.', core_reader=True, normalizer=True)
                state['commands']['formfill'] = dict(name='formfill', help='Fill an observed field using OpenCLI under the site fill grant.')
                state['commands']['submit'] = dict(name='submit', help='Submit only through the engine current-request ledger and guarded browser hook.')
            else:
                pending.append(dict(site=site, source=row['path'], reason='Missing verified domain' if not domain else 'No supported static state reader', domain_suggestions=_domain(source, module)))

    for site, state in sites.items():
        notes = ('# ' + site + '\n\nSite commands use the jobs sign-in login and its site permissions. '
                 'A fill grant never authorizes submission; submit goes through the career current-request guard.\n\n'
                 'Migration evidence is inert JSON, not executable code. Check the migration receipt for helpers that still need a port.\n')
        if state.get('data_helpers'):
            notes += '\nData helpers: ' + '; '.join(name+': '+', '.join(helpers) for name, helpers in state['data_helpers'].items())+'\n'
        if state.get('cautions'):
            notes += '\n'+ '\n\n'.join(state['cautions'])+'\n'
        put(site, 'NOTES.md', notes)
        put(site, 'career.json', json.dumps(dict(version=1, opencli=OPENCLI_VERSION, site=site,
            platform=dict(version=1, commands=state['commands'], notes=['NOTES.md'], **({'reader': state['reader']} if 'reader' in state else {})), companies={}, applications={}), indent=2) + '\n')
        put(site, 'package.json', '{"type":"module","private":true}\n')
    # Validate every target before writing any output; staging is the updater's transaction.
    for relative in output:
        if (destination / relative).exists():
            raise Refused('ADAPTER_EXISTS', 'An adapter file already exists; preserve user changes and choose an empty staging directory.')
    for relative, text in output.items():
        target = inside(destination, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    mapping = {row['path']: [name for name in sorted(output) if name.split('/')[0] in
               [site for site, state in sites.items() if row['path'] in state['sources']]] for row in plan['files']}
    return dict(version=1, opencli=OPENCLI_VERSION, source=plan, sites=sites, mapping=mapping, core_replacements=replacements, pending=pending, complete=not pending,
                files={relative: digest(text.encode()) for relative, text in sorted(output.items())})


def _copy_js(base, relative, site, put, seen=None):
    seen = set() if seen is None else seen
    path = inside(base, str(relative))
    key = str(path.relative_to(base.resolve()))
    if key in seen:
        return
    seen.add(key)
    text = path.read_text()
    text = _redact_paths(text, base.parent.parent)
    text = text.replace('/opt/homebrew/lib/node_modules/@jackwener/opencli', '@jackwener/opencli')
    # Package exports remain OpenCLI's public imports; relative imports stay site-local.
    # Match declarations, not prose or browser-script strings containing "from".
    # This preserves the public adapter format's static ESM dependency graph.
    imports = re.findall(r'(?m)^[ \t]*import\s+(?:[\w$*{},\s]+?\s+from\s*)?[\'"]([^\'"]+)[\'"]', text)
    imports += re.findall(r'(?m)^[ \t]*export\s+(?:\*|\{[\w$,\s]+\})\s+from\s*[\'"]([^\'"]+)[\'"]', text)
    # A dynamic dependency cannot be silently omitted from a portable closure.
    if re.search(r'(?m)^[ \t]*(?:const\s+\w+\s*=\s*(?:await\s+)?)?import\s*\(', text):
        raise Refused('ADAPTER_DEPENDENCY', 'Port dynamic imports to explicit static site dependencies before migration.')
    for imported in imports:
        if imported.startswith('.'):
            dependency = inside(base, str(Path(key).parent / imported))
            _copy_js(base, dependency.relative_to(base.resolve()), site, put, seen)
        elif not imported.startswith('@jackwener/opencli/') and not imported.startswith('node:'):
            raise Refused('ADAPTER_DEPENDENCY', 'Declare and port non-OpenCLI package dependencies before converting this site.')
    put(site, key, text)
