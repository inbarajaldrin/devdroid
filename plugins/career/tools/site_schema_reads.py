"""Recognized public schema reads rendered as account-free OpenCLI commands.

Source is inspected as AST data only. Changed definitions remain pending; no
source initializer, network reader, browser code or credential access is run.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json

from site_adapters import identifier
from site_helper_port import BUILTINS, _import_paths, stdlib_shadowed
from site_helper_extensions import _Locals


_HASHES = {'apply_lever': {'_Node': '14f85e4603ae1fe83703224e06095bfbf11b3c1376eba8d121666147f52b879d',
                 '_Tree': '79f709e45fcd89d3abd927510e583b79c8b518de111d43178384475ba9597c24',
                 'public_fields': '52dfbc7a66f80271306c0a1033821b37859ae6daba726ecfcf2a03f2a05cf2c3',
                 'fetch_form': '22bdf327a0e35d56d275e58524db1a23d0e6bb9c0f78aba4789af84ce5816de7'},
 'lever_page': {'application_url': '157f6c0dfc0ea932e3be91225e82c6ddf25f26af9b39c6fab5d4dfa9c8dbd796'},
 'workable_page': {'API': '396929ef30ad698c5e4bf53111b08cef70dff6258c4496c2bc6ba1a5f4afffe6',
                   'api_fields': '82e4097f23cba365a6443c124dfa04d4da49d723044a92e7df8ad0c006b665c4'},
 'apply_smartrecruiters': {'oneclick_url': 'c9e65e77e2e1c55db5ef07bd03a80fdc3337913a498fdd7b257aeb64b4c43b38'},
 'apply': {'OPTION_KINDS': '087f42e38ee22360351b2545c75a3823cd2e2950ac0fdd167169574acc0bb73d',
           'norm_label': '2a30525978cd354537842637af2e1fdc91deb7bf6c92567a133cc0cb27976b6b',
           'GH_API': '8d9265b9469b1857927924032d62f8afbda47672dc17450a7fe87a5d836746b4',
           'GH_KIND': '5e7698b4beb4c4e320ada353fd5b647eac632e371ac1d671e644347fcf642894',
           'GH_SKIP': 'bebbb651bbef56af682acbd2b1b305811efa4717107c8e619a1c1c97eab7a755',
           'GH_EEO_LABEL': '934fec3d72bb5a9235012546f795297c288e877307d9dd145daafe450c0a6570',
           'fetch_greenhouse_schema': 'b80522eabab3c555e24aa11bdbd61a224891d02b342067dc355e7274bf2e1d82',
           'greenhouse_fields': 'a042af97a53a45df2f5502b3879ea6073a4e60f2b19559a12a44081a3b289425',
           'merge_greenhouse_fields': 'c47768a70e9acb8160b9f18f60b2f4da79385a8ea694a7b86c04cb8d4f3d0257',
           'ASHBY_GRAPHQL': 'd980bb77b5acd412cdc0e25284f9487c3e26136ab695a487875c63929757e2e1',
           'ASHBY_QUERY': '75be444d607fccca98f507bc68ea758f6e0c00a87d8fc171f4b99388d1265c1f',
           'ASHBY_URL_RX': '2d1386970cb9b3bbab3edc2142c5e1e3822db4d2f4ceb6fb80755e4291b05ef8',
           'fetch_ashby_form': '56a8c9db06dbde8764f64a7bc00b659230519cd2d5284fb8260bbcd8b67ca52e'}}
_SITES = {
    'lever': {'apply_lever': ['_Node', '_Tree', 'public_fields', 'fetch_form'], 'lever_page': ['application_url']},
    'workable': {'workable_page': ['API', 'api_fields']},
    'smartrecruiters': {'apply_smartrecruiters': ['oneclick_url']},
    'greenhouse': {'apply': ['GH_API', 'GH_KIND', 'GH_SKIP', 'GH_EEO_LABEL', 'OPTION_KINDS', 'norm_label',
                           'fetch_greenhouse_schema', 'greenhouse_fields', 'merge_greenhouse_fields']},
    'ashby': {'apply': ['ASHBY_GRAPHQL', 'ASHBY_QUERY', 'ASHBY_URL_RX', 'fetch_ashby_form']}
}

# Normalized definitions need these additional, independently recognized data
# helpers. Their absence never disables the original raw read entrances.
_CORE = {
    'lever': {},
    'greenhouse': {'apply': {'parse_greenhouse': '9225d13783d0592163ad874e643ab354068ead1428c8f2fed3b18a10ee388b99'}},
    'ashby': {'apply': {'ashby_fields': '41beeed716c790a8929df31a413970de7fec09a0d46c6baf008ce50a74e97d18',
                        'ashby_prefill': '1dbcb5bf11761bf632ac2ede1f3f6932f7fad91f03bb46a2193956ceaeb3fb14'}},
    'workable': {'workable_page': {'shortcode': 'b71cc43c3d701a5d23ba19840c75d44b2923ab8ae8079b18d81bbb77ddd1eec9'}}
}

_POLICY_HASHES = {
    'greenhouse_board_for': '76be9b7c353e54349b51bec79c2c2058fefe5ebec09f156d345a3b4a57f9a069',
    'greenhouse_prefill': '6a650f6bf655e7d49f7128424ddadab563975fcc47b8b9766ee2a884dff94d31',
    'ashby_prefill': _CORE['ashby']['apply']['ashby_prefill'],
    'form_definition': '42363983807f5dc0f5640e596f5293a31c06269ddc835dc9b50c95017f0da23e',
    'required_gaps': '1985ad83ba3c633496b7e449227000e0f6576dac7000fc5abf692401f6032946',
    'definition_blockers': '30097f4b872b74ac28dfcdb586e404115dcf959d8753dd59475f40b2eba6f9cd',
    'norm_label': _HASHES['apply']['norm_label'],
    'prepare': '1f5ddc3d47d45f1da1244934e9c696eb28284af62e3c9c8acd876a980732ca8a'
}
_CURRENT_GREENHOUSE_PREFILL = 'd9cde103ed9e5ac24788bdc505a3376694801f4471c881afff158b4337ca19c0'
_POLICY_SHARED = ['form_definition', 'definition_blockers', 'required_gaps', 'norm_label']
_POLICY_SOURCES = {
    'greenhouse': {'apply': [*_POLICY_SHARED, 'greenhouse_prefill', 'greenhouse_board_for']},
    'ashby': {'apply': [*_POLICY_SHARED, 'ashby_prefill']},
    'workable': {'apply': _POLICY_SHARED, 'apply_workable': ['prepare']}
}
_POLICIES = {
    'greenhouse': dict(version=1, prefill=dict(match='key-then-unique-label', key_source='id',
        metadata=['required', 'empty-label-hint', 'empty-option-hints'], api_only='report',
        url='record-or-current', unavailable='native-only'), definition_fallback='record'),
    'ashby': dict(version=1, prefill=dict(match='key-only', key_source='field_path',
        metadata=['required', 'empty-label-hint', 'ats-type-hint'], api_only='unknown',
        url='current', unavailable='native-only'), definition_fallback='resolved-application'),
    'workable': dict(version=1, prefill=dict(match='key-only', key_source='native_name',
        metadata=['required'], api_only='report', url='current', unavailable='native-only'),
        definition_fallback='none')
}

_BOARD_HASHES = dict(greenhouse_board_for=_POLICY_HASHES['greenhouse_board_for'],
    norm='03a9ff24d8e13de0e029bdc904d4284112ad4e2c747ca666459a446b02ad2855')


def _regex_bindings(tree, selected):
    """Check the shared regex objects used by this exact detached closure.

    Import aliases use the helper compiler's canonical paths. A module/function
    escape cannot establish unchanged bindings, including through containers or
    defaults. Uncalled function bodies are unrelated; active local calls and
    captures are inspected as AST, never invoked.
    """
    members={n.attr for node in selected for n in ast.walk(node)
             if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id=='re'}
    if not members:return True
    reserved={'re'}|{n.id for node in selected for n in ast.walk(node) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}&BUILTINS
    eager_annotations=not any(isinstance(node,ast.ImportFrom) and node.module=='__future__' and
        any(alias.name=='annotations' for alias in node.names) for node in tree.body)
    flags={'I','IGNORECASE','A','ASCII','L','LOCALE','M','MULTILINE','S','DOTALL','X','VERBOSE','U','UNICODE','NOFLAG','T','TEMPLATE','DEBUG'}
    methods={'compile','sub','subn','search','match','fullmatch','findall','finditer','split','escape'}
    class Bindings(ast.NodeVisitor):
        def __init__(self):
            self.paths={'re':'re'};self.active=set();self.module=True;self.class_scope=False;self.safe=True
            self.functions={n.name:n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
            def imports(node):
                if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):return
                self.paths.update(_import_paths(node))
                for child in ast.iter_child_nodes(node):imports(child)
            imports(tree)
            self.parents={child:parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        def relevant(self,path):
            return path=='re' or path and path.startswith('re.')
        def visit_Import(self,node):
            canonical=_import_paths(node)
            for alias in node.names:
                if alias.name=='*':self.safe=False
                name=alias.asname or alias.name.split('.')[0]
                if name in reserved and self.module and not (name=='re' and canonical.get(name)=='re'):self.safe=False
                if self.class_scope and self.relevant(canonical.get(name)):self.safe=False
                self.paths.pop(name,None)
            self.paths.update(canonical)
        visit_ImportFrom=visit_Import
        def visit_Name(self,node):
            if isinstance(node.ctx,(ast.Store,ast.Del)):
                if node.id in reserved and self.module:self.safe=False
                self.paths.pop(node.id,None)
                return
            path=self.paths.get(node.id)
            if self.relevant(path):
                parent=self.parents.get(node)
                if path=='re':
                    if not isinstance(parent,ast.Attribute) or parent.value is not node:
                        self.safe=False;return
                    if isinstance(parent.ctx,(ast.Store,ast.Del)):
                        if parent.attr in members or parent.attr not in methods|flags:self.safe=False
                        return
                    if parent.attr in flags:return
                    call=self.parents.get(parent)
                    if parent.attr not in methods or not isinstance(call,ast.Call) or call.func is not parent:self.safe=False
                elif path.split('.')[1] not in flags:
                    if not isinstance(parent,ast.Call) or parent.func is not node:self.safe=False
            elif node.id in self.functions:
                self.inspect_function(self.functions[node.id])
        def visit_FunctionDef(self,node):
            args=(*node.args.posonlyargs,*node.args.args,*node.args.kwonlyargs,node.args.vararg,node.args.kwarg)
            for value in [*node.decorator_list,*node.args.defaults,*[v for v in node.args.kw_defaults if v is not None],
                          *([a.annotation for a in args if a is not None and a.annotation is not None] if eager_annotations else []),
                          *([node.returns] if eager_annotations and node.returns is not None else [])]:
                self.visit(value)
            if node.name in reserved and self.module:self.safe=False
            self.paths.pop(node.name,None);self.functions[node.name]=node
        visit_AsyncFunctionDef=visit_FunctionDef
        def inspect_function(self,node):
            if id(node) in self.active:return
            self.active.add(id(node));old=self.paths,self.functions,self.module,self.class_scope
            locals_=_Locals()
            for statement in node.body:locals_.visit(statement)
            args={a.arg for a in (*node.args.posonlyargs,*node.args.args,*node.args.kwonlyargs)}
            args.update(a.arg for a in (node.args.vararg,node.args.kwarg) if a)
            self.paths={k:v for k,v in self.paths.items() if k not in locals_.names|args}
            self.functions=dict(self.functions);self.module=False;self.class_scope=False
            for statement in node.body:self.visit(statement)
            self.paths,self.functions,self.module,self.class_scope=old;self.active.remove(id(node))
        def visit_ClassDef(self,node):
            for value in [*node.decorator_list,*node.bases,*node.keywords]:self.visit(value)
            old=self.paths,self.functions,self.module,self.class_scope
            self.paths=dict(self.paths);self.functions=dict(self.functions);self.module=False;self.class_scope=True
            for statement in node.body:self.visit(statement)
            self.paths,self.functions,self.module,self.class_scope=old
            if node.name in reserved and self.module:self.safe=False
        def visit_Call(self,node):
            if isinstance(node.func,ast.Name) and node.func.id in ('globals','locals','vars','eval','exec','__import__'):
                self.safe=False
            self.generic_visit(node)
        def visit_Global(self,node):
            if set(node.names)&reserved:self.safe=False
        visit_Nonlocal=visit_Global
        def visit_If(self,node):
            if (isinstance(node.test,ast.Compare) and isinstance(node.test.left,ast.Name) and node.test.left.id=='__name__' and
                    len(node.test.ops)==1 and isinstance(node.test.ops[0],ast.Eq) and
                    len(node.test.comparators)==1 and isinstance(node.test.comparators[0],ast.Constant) and node.test.comparators[0].value=='__main__'):
                for statement in node.orelse:self.visit(statement)
            else:self.generic_visit(node)
    bindings=Bindings();bindings.visit(tree)
    return bindings.safe


def _schema_bindings(source,module,selected):
    tree=source.module(module)['tree']
    implicit=('re',) if any(isinstance(node,ast.Name) and node.id=='re'
        for selected_node in selected for node in ast.walk(selected_node)) else ()
    return not stdlib_shadowed(source.root,tree,implicit=implicit) and _regex_bindings(tree,selected)


def _board_closure(tree,*,root):
    definitions=_definitions(tree)
    selected={name:definitions.get(name) for name in _BOARD_HASHES}
    try:
        if any(node is None or _fingerprint(node)!=_BOARD_HASHES[name] for name,node in selected.items()):return None
    except (ValueError,TypeError):return None
    if stdlib_shadowed(root,tree,implicit=('re',)) or not _regex_bindings(tree,selected.values()):return None
    watched={'norm','greenhouse_board_for','str'}
    flags={'I','IGNORECASE','A','ASCII','L','LOCALE','M','MULTILINE','S','DOTALL','X','VERBOSE','U','UNICODE','NOFLAG','T','TEMPLATE','DEBUG'}
    methods={'compile','sub','search','match','fullmatch','findall','finditer','split','escape'}
    for node in tree.body:
        if node in selected.values():continue
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            if node.name in watched:return None
            continue
        parents={child:parent for parent in ast.walk(node) for child in ast.iter_child_nodes(parent)}
        for part in ast.walk(node):
            if isinstance(part,ast.Name) and part.id in watched and isinstance(part.ctx,(ast.Store,ast.Del)):return None
            if isinstance(part,(ast.Attribute,ast.Subscript)) and isinstance(part.ctx,(ast.Store,ast.Del)) and any(
                    isinstance(value,ast.Name) and value.id in watched for value in ast.walk(part)):return None
            if isinstance(part,ast.Name) and part.id=='re' and isinstance(part.ctx,ast.Load):
                member=parents.get(part)
                if not isinstance(member,ast.Attribute) or member.value is not part:return None
                if member.attr in flags:continue
                call=parents.get(member)
                if member.attr not in methods or not isinstance(call,ast.Call) or call.func is not member:return None
            if isinstance(part,ast.Name) and part.id in ('norm','greenhouse_board_for') and isinstance(part.ctx,ast.Load):
                call=parents.get(part)
                if not isinstance(call,ast.Call) or call.func is not part:return None
            if isinstance(part,(ast.Import,ast.ImportFrom)):
                for item in part.names:
                    if item.name=='*':return None
                    bound=item.asname or item.name.split('.')[0]
                    if bound in watched and not (isinstance(part,ast.Import) and item.name=='re' and bound=='re'):return None
            if isinstance(part,ast.Call) and any(isinstance(arg,ast.Name) and arg.id in watched for arg in part.args):return None
    return selected

_CONTEXT_SCHEMA = dict(type='object', required=['url'], additionalProperties=False, properties={
    'url': dict(type='string', description='Current form URL, or the caller-selected primary URL for an explicit phase.'),
    'record_url': dict(type='string', description='Resolved-record fallback without phase; RAW record URL for explicit Greenhouse definition fallback. No workspace lookup.'),
    'phase': dict(type='string', enum=['prefill', 'definition'], description='Explicit source phase; url is the primary URL selected by the caller for that phase.'),
    'application_url': dict(type='string', description='Already resolved application URL, used only for the explicit definition phase Ashby fallback.'),
    'board': dict(type='string', description='Explicit Greenhouse board token for custom-domain gh_jid URLs.'),
    'page_fields': dict(type='array', items=dict(type='object'), description='Optional observed page fields for the legacy Greenhouse/Ashby merge; never write authority.')})


def _syntax(node):
    """Structural recognition, independent of unparser quotes and optional AST fields."""
    if isinstance(node, ast.AST):
        return [type(node).__name__, {name: _syntax(value) for name, value in ast.iter_fields(node)
                if value is not None and not (isinstance(value, list) and not value)}]
    return [_syntax(value) for value in node] if isinstance(node, list) else node


def _fingerprint(node):
    return hashlib.sha256(json.dumps(_syntax(node), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _definitions(tree):
    result = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            result[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    result[target.id] = node
    return result


def render_site_reads(source, site):
    """Return a statically matched schema command and symbol-specific proof.

    ``source`` implements Source.module/constant from site_adapter_import. Files
    are relative to the adapter layer. Unknown sites have no command; missing or
    changed known definitions leave a pending entry and retire no symbols.
    """
    identifier(site)
    output = dict(files={}, command=None, source_modules=[], proof=[], replacements={}, pending=[])
    if site not in _SITES:
        return output
    nodes = {}
    for module, names in _SITES[site].items():
        try:
            definitions = _definitions(source.module(module)['tree'])
        except FileNotFoundError:
            output['pending'].append(dict(site=site, source=module+'.py', definitions=names,
                reason='The public schema source is missing.'))
            continue
        output['source_modules'].append(module+'.py')
        for name in names:
            node = definitions.get(name)
            try:
                fingerprint = _fingerprint(node) if node else None
            except (TypeError, ValueError):
                fingerprint = None
            if fingerprint != _HASHES[module][name]:
                output['pending'].append(dict(site=site, source=module+'.py', definitions=[name],
                    reason='The public schema definition differs from its recognized executable port.'))
            else:
                nodes[module, name] = node
    if output['pending']:
        return output
    for module in _SITES[site]:
        selected=[node for (owner,_),node in nodes.items() if owner==module]
        if not _schema_bindings(source,module,selected):
            output['pending'].append(dict(site=site,source=module+'.py',definitions=list(_SITES[site][module]),
                reason='The schema closure has modified, escaped or locally shadowed standard-library bindings.'))
    if output['pending']:
        return output
    core_nodes = {}
    core_ready = site in _CORE
    for module, names in _CORE.get(site, {}).items():
        definitions = _definitions(source.module(module)['tree'])
        for name, expected in names.items():
            node = definitions.get(name)
            try:
                matched = node is not None and _fingerprint(node) == expected
            except (TypeError, ValueError):
                matched = False
            if not matched:
                core_ready = False
            else:
                core_nodes[module, name] = node
    core_ready = core_ready and all(_schema_bindings(source,module,
        [node for (owner,_),node in core_nodes.items() if owner==module]) for module in _CORE.get(site,{}))
    if core_ready:
        # ashby_prefill also includes fetching and logging. Its recognized merge
        # branch is used here, but the whole helper remains pending for the core.
        nodes.update({key: node for key, node in core_nodes.items() if key[1] != 'ashby_prefill'})
        output['schema_resolver'] = dict(version=1, enabled=True, company='source-read',
            arguments=['--helper', 'core-schema'], context_schema=_CONTEXT_SCHEMA)
    policy_nodes = {}
    policy_ready = core_ready and site in _POLICIES
    for module, names in _POLICY_SOURCES.get(site, {}).items():
        try:
            definitions = _definitions(source.module(module)['tree'])
        except FileNotFoundError:
            policy_ready = False
            continue
        if module+'.py' not in output['source_modules']:
            output['source_modules'].append(module+'.py')
        for name in names:
            node = definitions.get(name)
            try:
                accepted = {_POLICY_HASHES[name]}
                if site == 'greenhouse' and name == 'greenhouse_prefill':
                    accepted.add(_CURRENT_GREENHOUSE_PREFILL)
                matched = node is not None and _fingerprint(node) in accepted
            except (TypeError, ValueError):
                matched = False
            if not matched:
                policy_ready = False
            else:
                policy_nodes[module, name] = node
    policy_ready = policy_ready and all(_schema_bindings(source,module,
        [node for (owner,_),node in policy_nodes.items() if owner==module]) for module in _POLICY_SOURCES.get(site,{}))
    policy = dict(_POLICIES[site], definition_key_transform=dict(op='strip-suffix', suffix='[]')) if policy_ready else None
    if policy is not None and site == 'greenhouse' and _fingerprint(policy_nodes['apply', 'greenhouse_prefill']) == _CURRENT_GREENHOUSE_PREFILL:
        policy['prefill'] = dict(policy['prefill'], url='current', fallback='record')
    if policy is not None:
        output['schema_resolver']['policy'] = json.loads(json.dumps(policy))
        if site == 'workable':
            context_schema=copy.deepcopy(_CONTEXT_SCHEMA)
            prepared_row={'type':'object','required':['id','required'],'additionalProperties':True,
                'properties':{'id':{'type':'string','minLength':1},'required':{'type':'boolean'},
                    'label':{'type':'string'},'options':{'type':'array','items':{'type':'string'}},'type':{'type':['string','null']}}}
            prepared_ctx={'type':'object','additionalProperties':True,
                'description':'Preserved finite-JSON context; supplied api_fields require normalized rows with unique string IDs.',
                'properties':{'live':{},'api_fields':{'oneOf':[{'type':'null'},{'type':'array','items':prepared_row}]}}}
            context_schema['properties']['prepare']={'type':'object','required':['version','ctx'],'additionalProperties':False,
                'description':'Explicit DATA preparation only; no native readiness, completeness or authority.',
                'properties':{'version':{'type':'integer','const':1},'ctx':prepared_ctx}}
            context_schema['allOf']=[{'if':{'required':['prepare']},'then':{'required':['phase'],'properties':{'phase':{'const':'prefill'}}}}]
            output['schema_resolver']['context_schema']=context_schema
    board_nodes=_board_closure(source.module('apply')['tree'],root=source.root) if site=='greenhouse' else None
    values = {}
    for (module, name), node in nodes.items():
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            values[name] = source.constant(module, name)
        else:
            output['replacements'].setdefault(module+'.py', []).append(name)
            output['proof'].append(dict(source=module+'.py', symbol=name,
                source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(), status='verified',
                proof=['test_site_schema_reads.py::'+('test_core_schema_normalizes_the_public_definition' if
                    (module, name) in core_nodes else 'test_public_source_schema_command')+'['+site+']']))
    if policy is not None:
        for (module, name), node in policy_nodes.items():
            if (module, name) in nodes:
                continue  # Its existing pure-helper proof already covers this dependency.
            output['proof'].append(dict(source=module+'.py', symbol=name,
                source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(), status='verified',
                scope='schema-policy-metadata', subset='schema-policy-metadata',
                proof=['test_site_schema_reads.py::test_source_policy_is_gated_nonretiring_data['+site+']']))
    # Sort sets read as static lists so generated files do not depend on hash seeds.
    for name in ('GH_SKIP', 'OPTION_KINDS'):
        if name in values:
            values[name] = sorted(values[name])
    constants = 'const CONFIG = '+json.dumps(values, ensure_ascii=True)+';\n'
    constants += 'const CORE_SITE = '+json.dumps(site)+'; const CORE_READY = '+json.dumps(core_ready)+';\n'
    constants += 'const SCHEMA_POLICY = '+json.dumps(policy)+';\n'
    constants += 'const BOARD_READY = '+json.dumps(board_nodes is not None)+';\n'
    metadata = dict(site=site, name='source-schema', browser=False, access='read', navigateBefore=False,
        description='Read the observed public application schema without an account.', args=[
            dict(name='public-core', type='string', required=True, help='Shared publicFetch module URL'),
            dict(name='helper', type='string', default='schema', help='Original source helper name, schema, or normalized core-schema'),
            dict(name='input', type='string', default='{}', help='JSON arguments for the public schema read')])
    imports = "import {cli} from '@jackwener/opencli/registry';\n"
    if site == 'lever' or core_ready or board_nodes:
        imports += "import {spawnSync} from 'node:child_process';\nimport {fileURLToPath} from 'node:url';\n"
    script = imports+constants+_COMMON+_PROGRAMS[site]+_NORMALIZED
    script += '\ncli({...'+json.dumps(metadata)+''',func:async(args)=>{
      const input=JSON.parse(args.input);
      if(!input || typeof input!=='object' || Array.isArray(input))throw Error('Supply a JSON argument object');
      if(args.helper==='greenhouse_board_for') {
        if(!BOARD_READY)throw Object.assign(Error('The company lookup closure is not recognized'),{code:'ADAPTER_CONTEXT_REQUIRED'});
        return companyBoard(args.input);
      }
      const {publicFetch}=await import(args['public-core']);
      if(typeof publicFetch!=='function')throw Error('The public core must export publicFetch');
      return args.helper==='core-schema'?coreSchema(input,publicFetch):run(args.helper,input,publicFetch);
    }});\n'''
    notes = ('# Public application schema\n\n'
        'Run `source-schema --helper schema --input JSON` through OpenCLI. The caller supplies '
        '`--public-core` from the installed public request core. No account or browser is used. '
        'Only the observed endpoint and request shape are supported. A schema is discovery evidence; '
        'the current browser read must still verify the actual form before filling or submission.\n')
    notes += ('\n`--helper core-schema --input {"url":"https://…"}` returns a normalized definition. '
        '`record_url` is an explicit resolved-record fallback: Ashby retries it after a failed current read; '
        'Greenhouse uses it only when the current URL contains no board/job reference. Custom Greenhouse '
        'URLs need an explicit `board`. No company or user configuration is read. '
        '`available` includes all definition fields, including required fields absent from the page; '
        '`unavailable` and `unsupported` have `fields:null`. A successfully read empty definition has '
        '`fields:[]`. SmartRecruiters one-click routing is not a form definition. '
        'Optional `page_fields` returns the Greenhouse/Ashby legacy merge on a copy, preserving native '
        'values and locators; missing Ashby fields remain `kind:"unknown"`. API fields/options have no '
        'native write proof. The caller owns current field binding, required-gap checks and final gates.\n')
    notes += ('\nAn optional source-gated `schema_resolver.policy` describes DATA advisories only. '
        'With explicit `phase:"prefill"` or `phase:"definition"`, the caller selects `url`: '
        'The older Greenhouse prefill gate uses raw record URL or current native URL; the current '
        'varargs gate uses current URL and declares prefill.fallback:"record" for reference parsing. '
        'Ashby and Workable prefill use '
        'the current native URL. Definition uses saved fill URL or an already resolved application URL. '
        'Prefill reference fallback occurs only when its source policy declares it, before one fetch; '
        'a valid reference HTTP failure never retries the record. Definition Greenhouse parses the primary URL then RAW `record_url` '
        'before a single fetch; Ashby retries explicit `application_url` after a failed primary fetch. '
        'Workable has no fallback. Without phase, the existing `record_url` behavior is unchanged. '
        'A phase without recognized policy returns unsupported and never fetches. '
        'Policy key sources are actual DOM id, field_path, or native_name; an aid or accessible name '
        'does not prove a native key. Definition/coverage alone may apply `definition_key_transform`: '
        'strip exactly ONE terminal literal [] from STRING comparable keys on both sides. '
        'Keep raw keys/locators, reject normalized collisions, and never apply it to prefill or legacy merges. '
        'Empty-label/option/type hints never replace native names, '
        'options, types or controls. Ashby unknown inventory includes optional definitions; it is '
        'separate from required-field coverage. Native-only prefill on unavailable definition remains '
        'pending/noncomplete until a fresh definition and exact bindings are verified. '
        'Board alias lookup, native option probing/replanning, Workable supplied-context/live-fetch '
        'scheduling and group/data-ui association, and Ashby Date writers are not ported by this policy. '
        'Metadata proof carries both scope and subset; no high wrapper is retired.\n')
    if site == 'workable' and policy is not None:
        notes += ('\nWorkable prefill accepts opt-in `prepare:{version:1,ctx:{...}}` on core-schema. '
            'This returns the supplied context after the source assignments, with assigned_keys (assignments even '
            'when equal), deterministic api_required IDs encoded as an unordered-set, and supplied/public-fetch/none '
            'definition provenance. Missing/null schema fetches only with Python-truthy live; supplied [] never fetches. '
            'No-live missing/null remains unavailable with fields:null. Context must be losslessly representable '
            'finite JSON; normalized supplied rows require unique string IDs and boolean required flags. '
            'Unsupported shapes hold before fetch. Caller data is not browser readiness or completion. '
            'This opt-in does not change ordinary core-schema calls or retire whole prepare.\n')
        original=policy_nodes['apply_workable','prepare']
        output['proof'].append(dict(source='apply_workable.py',symbol='prepare',status='verified',
            source_sha256=hashlib.sha256(ast.unparse(original).encode()).hexdigest(),
            scope='workable-preparation-context',subset='normalized finite-JSON DATA context assignments and public-fetch scheduling only',
            proof=['test_workable_preparation.py::test_public_context_presence_supplied_empty_and_nonempty',
                   'test_workable_preparation.py::test_original_python_live_truthiness_and_exact_fetch',
                   'test_workable_preparation.py::test_actual_public_adapter_to_schema_consumer_requiredness']))
    output['files'] = {'source-schema.js': script, 'source-schema-notes.md': notes}
    if site == 'lever':
        parser = 'import json\nimport re\nimport sys\nfrom html.parser import HTMLParser\n\n'
        parser += '\n\n'.join(ast.unparse(nodes['apply_lever', name]) for name in ('_Node', '_Tree', 'public_fields'))
        parser += '''\n\nif __name__ == '__main__':
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict) or not isinstance(payload.get('page_html'), str):
        raise ValueError('Supply page_html as a string')
    print(json.dumps(public_fields(payload['page_html']), ensure_ascii=False))
'''
        output['files']['source-schema-parser.py'] = parser
    elif core_ready:
        name = {'greenhouse': 'parse_greenhouse', 'ashby': 'ashby_fields', 'workable': 'shortcode'}[site]
        module = 'workable_page' if site == 'workable' else 'apply'
        parser = 'import json\nimport re\nimport sys\n\n'+ast.unparse(nodes[module, name])
        call = {'greenhouse': "parse_greenhouse(payload['url'], payload.get('board'))",
                'ashby': "ashby_fields(payload['job'])", 'workable': "shortcode(payload['url'])"}[site]
        parser += "\n\nif __name__ == '__main__':\n    payload = json.load(sys.stdin)\n    print(json.dumps("+call+", ensure_ascii=False))\n"
        output['files']['source-schema-parser.py'] = parser
    if board_nodes:
        helper=copy.deepcopy(board_nodes['greenhouse_board_for'])
        class SnapshotImport(ast.NodeTransformer):
            def visit_Import(self,node):
                return ast.copy_location(ast.Assign(targets=[ast.Name(id='yaml',ctx=ast.Store())],value=ast.Name(id='_snapshot_yaml',ctx=ast.Load())),node)
        helper=ast.fix_missing_locations(SnapshotImport().visit(helper))
        program='from __future__ import annotations\nimport json\nimport re\nimport sys\n\n'
        program+=_COMPANY_SNAPSHOT+'\n'+ast.unparse(board_nodes['norm'])+'\n\n'+ast.unparse(helper)+'\n'+_COMPANY_MAIN
        output['files']['source-schema-company.py']=program
        output['replacements'].setdefault('apply.py',[]).append('greenhouse_board_for')
        for name,node in board_nodes.items():
            proof=dict(source='apply.py',symbol=name,source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(),
                status='verified',proof=['test_site_schema_reads.py::test_company_board_snapshot_through_actual_public_cli'])
            if name!='greenhouse_board_for':proof.update(scope='dependency',subset='normalization for greenhouse_board_for')
            output['proof'].append(proof)
        output['files']['source-schema-notes.md']+=('\n`--helper greenhouse_board_for --input {"company":"Name","companies":[]}` '
            'runs the recognized ordered company lookup on explicit DATA. `companies:null` means a known absent file; '
            'omission is missing context for a nonempty company. Empty company does not read the snapshot. '
            'Only normalized name equality, exact ATS, truthy board and original Python string conversion select a board. '
            'No YAML, original module, credentials or host filesystem is read. This helper does not retire prefill workflows.\n')
    output['notes'] = ['source-schema-notes.md']
    output['command'] = dict(name='source-schema', site=site, browser=False, access='read', transport='public',
        help=metadata['description'], public_core=True)
    return output


_COMMON = r'''
const object=value=>value!==null && typeof value==='object' && !Array.isArray(value);
const truth=value=>Array.isArray(value)?value.length>0:object(value)?Object.keys(value).length>0:!!value;
const pystr=value=>value===null?'None':value===true?'True':value===false?'False':String(value);
const fail=message=>{throw Object.assign(Error(message),{code:'ADAPTER_SCHEMA_INPUT'});};
const string=(value,name)=>typeof value==='string'?value:fail('Supply '+name+' as a string');
const quote=value=>encodeURIComponent(value).replace(/[!'()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase()).replace(/%2F/gi,'/');
async function request(fetch,url,init,timeout){
  const response=await fetch(url,{...init,signal:AbortSignal.timeout(timeout)});
  if(!response.ok)throw Error('Public schema HTTP '+response.status);
  return response;
}
function detached(payload){
  const result=spawnSync('python3',['-I',fileURLToPath(new URL('./source-schema-parser.py',import.meta.url))],
    {input:JSON.stringify(payload),encoding:'utf8',timeout:10000,maxBuffer:8*1024*1024});
  if(result.error||result.status!==0)throw Object.assign(Error('The detached public form parser refused its input'),{code:'ADAPTER_SCHEMA_PARSE'});
  return JSON.parse(result.stdout);
}
function companyBoard(payload){
  const result=spawnSync('python3',['-I',fileURLToPath(new URL('./source-schema-company.py',import.meta.url))],
    {input:payload,encoding:'utf8',timeout:10000,maxBuffer:8*1024*1024});
  if(result.error||result.status!==0)throw Object.assign(Error('The detached company lookup refused its input'),{code:'ADAPTER_SCHEMA_PARSE'});
  const value=JSON.parse(result.stdout);
  if(value.ok!==true)throw Object.assign(Error(value.error.message),{code:value.error.code});
  return value.data;
}
'''

_COMPANY_SNAPSHOT = '''
SNAPSHOT = {}

class ContextError(RuntimeError):
    code = 'ADAPTER_CONTEXT_REQUIRED'

def inventory():
    if 'companies' not in SNAPSHOT:
        raise ContextError('Supply the explicit companies snapshot or null for a known absent file.')
    value = SNAPSHOT['companies']
    if value is not None and (not isinstance(value, list) or any(not isinstance(row, dict) for row in value)):
        raise ContextError('Companies must be an explicit list of objects or null.')
    return value

class CompaniesFile:
    def is_file(self):
        return inventory() is not None

    def read_text(self):
        return json.dumps({'companies': inventory()})

class SnapshotYaml:
    safe_load = staticmethod(json.loads)

_snapshot_yaml = SnapshotYaml()
COMPANIES_PATH = CompaniesFile()
Path = CompaniesFile
'''

_COMPANY_MAIN = '''
if __name__ == '__main__':
    try:
        SNAPSHOT = json.load(sys.stdin)
        if not isinstance(SNAPSHOT, dict) or set(SNAPSHOT) - {'company', 'companies'} or 'company' not in SNAPSHOT:
            raise ContextError('Supply only the explicit company and companies data.')
        company = SNAPSHOT['company']
        if company is not None and not isinstance(company, str):
            raise ContextError('Company must be a string or null.')
        print(json.dumps({'ok': True, 'data': greenhouse_board_for(company)}))
    except ContextError as error:
        print(json.dumps({'ok': False, 'error': {'code': error.code, 'message': str(error)}}))
'''

_LEVER = r'''
function application_url(url){
  const match=(url||'').match(/https?:\/\/(jobs\.(?:eu\.)?lever\.co)\/([^/?#]+)\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/i);
  return match?`https://${match[1]}/${match[2]}/${match[3]}/apply`:null;
}
function public_fields(html){
  return detached({page_html:html});
}
async function fetch_form(target,fetch){
  const url=application_url(target);if(!url)return null;
  try{return await (await request(fetch,url,{headers:{'User-Agent':'Mozilla/5.0 career-harness/apply_lever.py'}},15000)).text();}catch{return null;}
}
async function run(helper,input,fetch){
  if(helper==='application_url')return application_url(string(input.url,'url'));
  if(helper==='public_fields')return public_fields(string(input.page_html,'page_html'));
  if(!['schema','fetch_form'].includes(helper))return fail('Unknown schema helper');
  const html=await fetch_form(string(input.target??input.url,'target'),fetch);
  return helper==='fetch_form'?html:html===null?null:{html,fields:public_fields(html)};
}
'''

_WORKABLE = r'''
async function api_fields(input,fetch,strict=false){
  let data=input.data;
  if(data===null||data===undefined){
    const sc=string(input.sc,'sc');if(!/^[A-Za-z0-9_-]+$/.test(sc))return fail('Supply the observed job shortcode');
    try{data=await (await request(fetch,CONFIG.API.replace('{sc}',sc),{headers:{Accept:'application/json','User-Agent':'career-harness/apply_workable.py'}},8000)).json();}catch{return null;}
  }
  if(strict&&(!Array.isArray(data)||data.some(section=>!object(section)||!Array.isArray(section.fields))))throw Error('Incomplete public form definition');
  const out=[];
  for(const section of data||[])for(const field of section.fields||[]){
    let options=(truth(field.options)?field.options:field.choices||[]).filter(object).map(option=>pystr(option.name||option.label||option.body||option.value||'').trim());
    if(field.type==='boolean'&&!options.length)options=['Yes','No'];
    out.push({id:field.id??null,label:(field.label||'').trim(),required:truth(field.required),type:field.type??null,section:section.name||'',options:options.filter(Boolean),group:field.type==='group'?(field.fields||[]).map(item=>item.id??null):null});
  }
  return out;
}
async function run(helper,input,fetch){
  if(helper==='shortcode'&&CORE_READY)return detached({url:string(input.url,'url')});
  if(!['schema','api_fields'].includes(helper))return fail('Unknown schema helper');return api_fields(input,fetch);
}
function preparationJSON(value){
  if(value===null||typeof value==='string'||typeof value==='boolean')return;
  if(typeof value==='number'&&Number.isFinite(value)&&(!Number.isInteger(value)||Number.isSafeInteger(value)))return;
  if(Array.isArray(value)){value.forEach(preparationJSON);return;}
  if(object(value)){Object.values(value).forEach(preparationJSON);return;}
  throw Object.assign(Error('Preparation needs finite, losslessly representable JSON data'),{code:'ADAPTER_SCHEMA_PREPARE'});
}
function preparationFields(value){
  const ids=new Set();
  if(!Array.isArray(value))throw Object.assign(Error('Supply a normalized API field array'),{code:'ADAPTER_SCHEMA_PREPARE'});
  for(const field of value){
    if(!object(field)||typeof field.id!=='string'||!field.id||typeof field.required!=='boolean'||ids.has(field.id)||
      field.label!==undefined&&typeof field.label!=='string'||
      field.options!==undefined&&(!Array.isArray(field.options)||field.options.some(option=>typeof option!=='string'))||
      field.type!==undefined&&field.type!==null&&typeof field.type!=='string')
      throw Object.assign(Error('Supply normalized API rows with unique string IDs and boolean required flags'),{code:'ADAPTER_SCHEMA_PREPARE'});
    ids.add(field.id);
  }
}
async function prepareWorkable(input,fetch){
  const packet=input.prepare;
  if(!CORE_READY||!SCHEMA_POLICY||input.phase!=='prefill'||!object(packet)||
      Object.keys(packet).sort().join(',')!=='ctx,version'||packet.version!==1||!object(packet.ctx))
    throw Object.assign(Error('Workable preparation requires recognized prefill source and version-one context'),{code:'ADAPTER_SCHEMA_PREPARE'});
  preparationJSON(packet.ctx);
  const ctx=structuredClone(packet.ctx),assigned=['api_required'],attempts=[];
  if(Object.hasOwn(ctx,'api_fields')&&ctx.api_fields!==null)preparationFields(ctx.api_fields);
  let origin=ctx.api_fields!==undefined&&ctx.api_fields!==null?'caller-supplied':'none';
  if((ctx.api_fields===undefined||ctx.api_fields===null)&&truth(ctx.live)){
    assigned.unshift('api_fields');
    const sc=detached({url:input.url});
    ctx.api_fields=null;
    if(sc){
      origin='public-fetch';
      const readFetch=async(url,init={})=>{
        const row={url:String(url),method:init.method||'GET'};attempts.push(row);
        try{const response=await fetch(url,init);row.status=response.status;return response;}
        catch(error){row.error='transport';throw error;}
      };
      ctx.api_fields=await api_fields({sc},readFetch,true);
    }
  }
  if(ctx.api_fields!==undefined&&ctx.api_fields!==null)preparationFields(ctx.api_fields);
  ctx.api_required=[...new Set((ctx.api_fields||[]).filter(field=>field.required).map(field=>field.id))].sort();
  const available=ctx.api_fields!==undefined&&ctx.api_fields!==null;
  const fields=available?ctx.api_fields.map(field=>definitionField(field,field.id,field.label||field.id,field.options||[],field.type)):null;
  return {status:available?'available':'unavailable',fields,
    source:{site:'workable',helper:'core-schema',definition:'api_fields',preparation:'apply_workable.prepare'},
    evidence:{definition_only:true,phase:'prefill',attempts,preparation:{definition_origin:origin}},
    prepare:{version:1,ctx,assigned_keys:assigned,api_required_encoding:'unordered-set'}};
}
'''

_SMARTRECRUITERS = r'''
async function oneclick_url(url,fetch){
  let match=(url||'').match(/jobs\.smartrecruiters\.com\/oneclick-ui\/company\/[^/]+\/publication\/[0-9a-f-]{36}/);
  if(match)return 'https://'+match[0];
  match=(url||'').match(/jobs\.smartrecruiters\.com\/([^/?#]+)\/(\d+)/);if(!match)return null;
  const response=await request(fetch,`https://api.smartrecruiters.com/v1/companies/${match[1]}/postings/${match[2]}`,{headers:{'User-Agent':'career-harness/apply_smartrecruiters.py'}},15000);
  const uuid=(await response.json()).uuid;
  return truth(uuid)?`https://jobs.smartrecruiters.com/oneclick-ui/company/${match[1]}/publication/${uuid}`:null;
}
async function run(helper,input,fetch){if(!['schema','oneclick_url'].includes(helper))return fail('Unknown schema helper');return oneclick_url(string(input.url,'url'),fetch);}
'''

_GREENHOUSE = r'''
const norm_label=value=>pystr(value||'').replace(/\u00a0/g,' ').toLowerCase().replace(/\(required\)|\(optional\)|\*/g,' ').replace(/\s+/g,' ').trim();
function greenhouse_fields(data){
  const out=[];
  function add(name,label,type,required,values){
    if(!truth(name)||CONFIG.GH_SKIP.includes(name)||type==='input_hidden'||out.some(field=>field.key===name))return;
    let kind=CONFIG.GH_KIND[type||'']||'text';if(kind==='text'&&name==='email')kind='email';else if(kind==='text'&&name==='phone')kind='tel';
    let options=values.map(value=>pystr(value).trim()).filter(Boolean).map(label=>({label,selector:null,nth:null}));
    if(type==='boolean'&&!options.length)options=['Yes','No'].map(label=>({label,selector:null,nth:null}));
    out.push({key:name,label:(label||'').replace(/\s*\*+\s*$/,'').trim(),kind,required:truth(required),selector:'#'+name,options,value:'',section:'',options_source:options.length?'api':null,multi:(type||'').includes('multi')});
  }
  for(const question of data.questions||[])for(const field of question.fields||[])add(field.name,question.label,field.type,question.required,(field.values||[]).map(value=>value.label??null));
  for(const block of data.compliance||[])for(const question of block.questions||[])for(const field of question.fields||[])add(field.name,CONFIG.GH_EEO_LABEL[field.name]??question.label,field.type,question.required,(field.values||[]).map(value=>value.label??null));
  const demographic=data.demographic_questions||{};
  for(const question of (object(demographic)?demographic.questions:demographic)||[])add('demographic_'+pystr(question.id??null),question.label,'multi_value_single_select',question.required,(question.answer_options||[]).map(answer=>answer.label??null));
  return out;
}
function merge_greenhouse_fields(page,fields,audit=null){
  const byKey=new Map(fields.map(field=>[field.key,field])),byLabel=new Map(fields.filter(field=>truth(field.label)).map(field=>[norm_label(field.label),field])),used=new Set();let count=0;
  for(const field of page){
    const api=byKey.get(field.key)||byLabel.get(norm_label(field.label));if(!api)continue;
    used.add(api.key);field.required=truth(field.required)||api.required;if(!truth(field.label))field.label=api.label;
    if(!truth(field.options)&&truth(api.options)&&CONFIG.OPTION_KINDS.includes(field.kind)){field.options=api.options.map(option=>({...option}));field.options_source='api';count++;}
  }
  const missing=fields.filter(field=>!used.has(field.key));if(audit)audit.api_only_keys=missing.map(field=>field.key);
  return {matched:used.size,options_from_api:count,api_only:missing.map(field=>field.label||field.key)};
}
async function fetch_greenhouse_schema(input,fetch){
  const url=CONFIG.GH_API.replace('{token}',quote(string(input.token,'token'))).replace('{job}',quote(string(input.job_id,'job_id')));
  try{const data=await (await request(fetch,url,{headers:{Accept:'application/json','User-Agent':'career-harness/apply.py'}},8000)).json();return object(data)&&truth(data.questions)?data:null;}catch{return null;}
}
async function run(helper,input,fetch){
  if(helper==='parse_greenhouse'&&CORE_READY)return detached({url:string(input.url,'url'),board:input.board});
  if(helper==='norm_label')return norm_label(input.s);
  if(helper==='greenhouse_fields')return greenhouse_fields(input.data);
  if(helper==='merge_greenhouse_fields')return merge_greenhouse_fields(input.page_fields,input.gh);
  if(!['schema','fetch_greenhouse_schema'].includes(helper))return fail('Unknown schema helper');
  const schema=await fetch_greenhouse_schema(input,fetch);if(helper==='fetch_greenhouse_schema'||schema===null)return schema;
  const fields=greenhouse_fields(schema),result={schema,fields};
  if(input.page_fields){result.merge=merge_greenhouse_fields(input.page_fields,fields);result.page_fields=input.page_fields;}
  return result;
}
'''

_ASHBY = r'''
async function fetch_ashby_form(url,fetch){
  const match=new RegExp('^(?:'+CONFIG.ASHBY_URL_RX.pattern+')',CONFIG.ASHBY_URL_RX.flags).exec(url||'');if(!match)return null;
  const body=JSON.stringify({operationName:'ApiJobPosting',query:CONFIG.ASHBY_QUERY,variables:{organizationHostedJobsPageName:match[1],jobPostingId:match[2]}});
  try{
    const data=await (await request(fetch,CONFIG.ASHBY_GRAPHQL,{method:'POST',body,headers:{'Content-Type':'application/json','User-Agent':'career-harness/apply.py'}},10000)).json();
    const job=(object(data)?data.data:null)?.jobPosting;return object(job)&&truth(job.applicationForm)?job:null;
  }catch{return null;}
}
async function run(helper,input,fetch){
  if(helper==='ashby_fields'&&CORE_READY)return detached({job:input.job});
  if(!['schema','fetch_ashby_form'].includes(helper))return fail('Unknown schema helper');return fetch_ashby_form(string(input.url,'url'),fetch);
}
'''

_PROGRAMS = dict(lever=_LEVER, workable=_WORKABLE, smartrecruiters=_SMARTRECRUITERS,
                 greenhouse=_GREENHOUSE, ashby=_ASHBY)


_NORMALIZED = r'''
function definitionField(field,key,label,options,type){
  if(typeof key!=='string'||!key||typeof label!=='string'||typeof field.required!=='boolean'||
      !Array.isArray(options)||options.some(option=>typeof option!=='string'))throw Error('Incomplete public field definition');
  const value={key,label,required:field.required,options};
  if(type!==undefined&&type!==null){if(typeof type!=='string')throw Error('Invalid ATS type');value.ats_type=type;}
  return value;
}
function mergeAshby(page,defined){
  const byKey=new Map(page.map(field=>[field.key,field])),missing=[];
  for(const definition of defined){
    const field=byKey.get(definition.key);
    if(truth(field)){
      field.required=truth(field.required)||definition.required;
      field.label=field.label||definition.label;field.ats_type=definition.type??null;
    }else{page.push({...definition,kind:'unknown'});missing.push(definition.key);}
  }
  return {api_only_keys:missing};
}
async function coreSchema(input,fetch){
  const allowed=['url','record_url','board','page_fields','phase','application_url',...(CORE_SITE==='workable'?['prepare']:[])];
  if(Object.keys(input).some(key=>!allowed.includes(key)))return fail('Unknown core-schema input');
  const url=string(input.url,'url');
  for(const key of ['record_url','board','application_url'])if(Object.hasOwn(input,key))string(input[key],key);
  const phase=Object.hasOwn(input,'phase')?input.phase:null;
  if(Object.hasOwn(input,'phase')&&!['prefill','definition'].includes(phase))return fail('Choose prefill or definition as the explicit phase');
  if(!phase&&Object.hasOwn(input,'application_url'))return fail('application_url requires an explicit phase');
  if(CORE_SITE==='workable'&&Object.hasOwn(input,'prepare'))return prepareWorkable(input,fetch);
  const hasPage=Object.hasOwn(input,'page_fields');
  if(hasPage&&(!Array.isArray(input.page_fields)||input.page_fields.some(field=>!object(field))))return fail('Supply page_fields as an array of objects');
  const source={site:CORE_SITE,helper:'core-schema'},evidence={definition_only:true,attempts:[],...(phase?{phase}:{})};
  const result=(status,fields=null,reason=null)=>({status,fields,source,evidence:{...evidence,...(reason?{reason}:{})}});
  if(CORE_SITE==='smartrecruiters')return result('unsupported',null,'The one-click helper resolves routing, not a form definition.');
  if(!CORE_READY)return result('unsupported',null,'The normalized definition parser or merge closure is not recognized.');
  if(phase&&!SCHEMA_POLICY)return result('unsupported',null,'The explicit source phase has no recognized policy closure.');
  const readFetch=async(target,init={})=>{
    const attempt={url:String(target),method:init.method||'GET'};evidence.attempts.push(attempt);
    try{const response=await fetch(target,init);attempt.status=response.status;return response;}
    catch(error){attempt.error='transport';throw error;}
  };
  try{
    let defined,fields,merge=null,apiOnly=null;
    const page=hasPage?structuredClone(input.page_fields):null;
    if(CORE_SITE==='greenhouse'){
      const ref=detached({url,board:input.board})||
        ((phase!=='prefill'||SCHEMA_POLICY?.prefill.fallback==='record')&&input.record_url?detached({url:input.record_url,board:input.board}):null);
      if(!ref)return result('unavailable',null,'The URLs and explicit board contain no Greenhouse job reference.');
      source.definition='greenhouse_fields';
      const data=await fetch_greenhouse_schema({token:ref[0],job_id:ref[1]},readFetch);
      if(data===null||!Array.isArray(data.questions))return result('unavailable',null,'The public question list could not be read.');
      defined=greenhouse_fields(data);
      fields=defined.map(field=>definitionField(field,field.key,field.label,field.options.map(option=>option.label)));
      if(hasPage){const audit={};merge=merge_greenhouse_fields(page,defined,audit);apiOnly=audit.api_only_keys;}
    }else if(CORE_SITE==='ashby'){
      source.definition='ashby_fields';
      const fallback=phase==='definition'?input.application_url:phase==='prefill'?null:input.record_url;
      const job=await fetch_ashby_form(url,readFetch)||
        (fallback?await fetch_ashby_form(fallback,readFetch):null);
      if(!job||!object(job.applicationForm)||!Array.isArray(job.applicationForm.sections))return result('unavailable',null,'The public application definition could not be read.');
      for(const section of job.applicationForm.sections)if(!object(section)||!Array.isArray(section.fieldEntries))throw Error('Incomplete form section');
      defined=detached({job});
      fields=defined.map(field=>definitionField(field,field.key,field.label,field.options.map(option=>option.label),field.type));
      if(hasPage){const audit=mergeAshby(page,defined);apiOnly=audit.api_only_keys;merge={api_only:defined.filter(field=>apiOnly.includes(field.key)).map(field=>field.label)};}
    }else if(CORE_SITE==='lever'){
      source.definition='public_fields';
      const html=await fetch_form(url,readFetch);
      if(!html)return result('unavailable',null,'The public application page could not be read.');
      defined=public_fields(html);
      fields=defined.map(field=>definitionField(field,field.aid,field.label,field.options.map(option=>option.text),field.widget));
    }else if(CORE_SITE==='workable'){
      source.definition='api_fields';
      const sc=detached({url});
      if(!sc)return result('unavailable',null,'The URL contains no Workable job shortcode.');
      defined=await api_fields({sc},readFetch,true);
      if(defined===null)return result('unavailable',null,'The public application definition could not be read.');
      fields=defined.map(field=>definitionField(field,field.id,field.label||field.id,field.options,field.type));
    }
    const out={...result('available',fields),api_only:apiOnly===null?null:fields.filter(field=>apiOnly.includes(field.key))};
    if(hasPage&&merge!==null){out.page_fields=page;out.merge=merge;}
    return out;
  }catch(error){return result('unavailable',null,'The public definition was unavailable or could not be parsed completely.');}
}
'''
