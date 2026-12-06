"""Extract pure site parsers with their static dependency closure.

Only functions whose globals resolve to other accepted functions, literal
constants, and a small standard-library surface are emitted. Browser drivers,
filesystem operations, network operations and module initialization stay out.
"""
from __future__ import annotations

import ast
import copy

SAFE_IMPORTS = {'re', 'json', 'hashlib', 'difflib', 'urllib.parse', 'datetime', 'math'}
BUILTINS = {'str', 'int', 'float', 'bool', 'list', 'dict', 'set', 'tuple', 'len', 'range', 'enumerate',
            'zip', 'sorted', 'min', 'max', 'sum', 'abs', 'round', 'all', 'any', 'isinstance', 'next',
            'iter', 'map', 'filter', 'reversed', 'ord', 'chr', 'ValueError', 'TypeError', 'KeyError',
            'IndexError', 'Exception', 'RuntimeError', 'StopIteration'}
METHODS = {'get', 'items', 'keys', 'values', 'append', 'extend', 'add', 'update', 'setdefault', 'pop',
           'copy', 'strip', 'lstrip', 'rstrip', 'lower', 'upper', 'casefold', 'title', 'capitalize',
           'split', 'rsplit', 'splitlines', 'partition', 'join', 'replace', 'startswith', 'endswith', 'find', 'rfind',
           'count', 'index', 'isdigit', 'isalpha', 'isalnum', 'isspace', 'removeprefix', 'removesuffix',
           'format', 'format_map', 'sort', 'reverse', 'discard', 'difference', 'intersection', 'union',
           'match', 'fullmatch', 'search', 'sub', 'findall', 'finditer', 'group', 'groups', 'groupdict',
           'compile', 'escape', 'parse_qs', 'urlparse', 'urlsplit', 'unquote', 'quote', 'urlencode',
           'dumps', 'loads', 'sha256', 'hexdigest', 'encode', 'decode', 'get_close_matches', 'ratio'}


def stdlib_shadowed(root, tree, *, implicit=()):
    """Inspect importable local stdlib candidates without resolving or loading them.

    Source, sourceless, extension and package paths share the same check. Links
    are candidates even when dangling. ``implicit`` names explicit dependencies
    of a detached closure that a partial source fixture may omit importing.
    """
    from importlib.machinery import all_suffixes
    from pathlib import Path
    import sys
    names=list(implicit)
    for node in ast.walk(tree):
        names.extend([alias.name for alias in node.names] if isinstance(node,ast.Import) else
                     [node.module] if isinstance(node,ast.ImportFrom) and not node.level and node.module else [])
    seen=set()
    for name in names:
        top=name.split('.')[0]
        if top not in sys.stdlib_module_names or top in seen:continue
        seen.add(top)
        for suffix in all_suffixes():
            for candidate in (Path(root)/(top+suffix),Path(root)/top/('__init__'+suffix)):
                if candidate.exists() or candidate.is_symlink():return True
    return False


def _imports(node):
    if isinstance(node, ast.Import):
        if all(v.name in SAFE_IMPORTS for v in node.names):
            return {v.asname or v.name.split('.')[0] for v in node.names}
    if isinstance(node, ast.ImportFrom) and not node.level and node.module in SAFE_IMPORTS:
        if all(v.name != '*' and not v.name.startswith('_') for v in node.names):
            return {v.asname or v.name for v in node.names}
    return None


def _import_paths(node, *, canonical=False):
    # Metadata inspection does not grant emitted-import permission.
    if not canonical and not _imports(node):
        return {}
    if isinstance(node, ast.Import):
        return {item.asname or item.name.split('.')[0]: item.name if item.asname else item.name.split('.')[0]
                for item in node.names}
    if isinstance(node, ast.ImportFrom) and not node.level and node.module:
        return {item.asname or item.name: node.module+'.'+item.name for item in node.names}
    return {}


def _qualified(node, imports):
    if isinstance(node, ast.Name):
        return imports.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _qualified(node.value, imports)
        return base+'.'+node.attr if base else None
    return None



def canonical_environment_bound(tree, selected, *, families=('re',)):
    """Check visible imported-object initialization without executing it.

    The default regex profile retains the schema guard's member-specific rules.
    Expanded profiles admit literal data, the checked root layout and plain
    helper type annotations; opaque initializers return False. A caller may then
    require an exact known full-module environment, not interpret unknown code.
    Canonical import paths here are metadata, never emitted-import permission.
    """
    from site_helper_extensions import _Locals
    import sys
    families=frozenset(families)
    if not families or families-{'re','pathlib.Path','shutil','datetime.datetime'}:return False
    extended=families!=frozenset({'re'})
    roots={name.split('.')[0] for name in families}
    if extended:roots.add('builtins')
    selected=list(selected)
    declarations={id(node) for node in selected}
    members={n.attr for node in selected for n in ast.walk(node)
             if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id=='re'}
    if not members and not extended:return True
    reserved={'re'}|{n.id for node in selected for n in ast.walk(node) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}&BUILTINS
    if extended:reserved |= {'Path','__file__'} | ({'shutil'} if 'shutil' in families else set()) | ({'datetime'} if 'datetime.datetime' in families else set())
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
                self.paths.update(_import_paths(node,canonical=extended))
                for child in ast.iter_child_nodes(node):imports(child)
            imports(tree)
            self.parents={child:parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
            self.local_names=set()
            self.helper_captures=set()
            self.layout=set()
            if extended:
                expected=ast.dump(ast.parse('Path(__file__).resolve().parent',mode='eval').body)
                for node in tree.body:
                    if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id=='HERE' and ast.dump(node.value)==expected:
                        self.layout.update(ast.walk(node.value))
        def relevant(self,path):
            return (path=='re' or path and path.startswith('re.')) if not extended else bool(path and path.split('.')[0] in roots)
        def literal_path(self,node):
            if not isinstance(node,ast.Call) or _qualified(node.func,self.paths)!='pathlib.Path' or not node.args or node.keywords:return False
            try:return all(isinstance(ast.literal_eval(arg),str) for arg in node.args)
            except (TypeError,ValueError):return False
        def unrelated_target(self,node):
            path=self.paths.get(node.value.id) if isinstance(node,ast.Attribute) and isinstance(node.value,ast.Name) else None
            return bool(path and '.' not in path and path in sys.stdlib_module_names and not self.relevant(path))
        def visit_Import(self,node):
            canonical=_import_paths(node,canonical=extended)
            for alias in node.names:
                if alias.name=='*':self.safe=False
                name=alias.asname or alias.name.split('.')[0]
                expected={'re':'re','Path':'pathlib.Path','shutil':'shutil','datetime':'datetime.datetime'} if extended else {'re':'re'}
                if name in reserved and self.module and not (name in expected and canonical.get(name)==expected[name]):self.safe=False
                if self.class_scope and self.relevant(canonical.get(name)):self.safe=False
                self.paths.pop(name,None)
                if extended:self.functions.pop(name,None)
                if extended:self.helper_captures.discard(name)
            self.paths.update(canonical)
        visit_ImportFrom=visit_Import
        def visit_Name(self,node):
            if isinstance(node.ctx,(ast.Store,ast.Del)):
                if node.id in reserved and self.module:self.safe=False
                self.paths.pop(node.id,None)
                if extended:self.functions.pop(node.id,None)
                if extended:self.helper_captures.discard(node.id)
                return
            path=self.paths.get(node.id)
            if self.relevant(path):
                parent=self.parents.get(node)
                if extended and path.split('.')[0]!='re':
                    if node in self.layout:return
                    if self.literal_path(parent) and parent.func is node:return
                    annotation=node
                    while annotation in self.parents and isinstance(self.parents[annotation],(ast.BinOp,ast.Subscript,ast.Tuple,ast.List)):
                        annotation=self.parents[annotation]
                    owner=self.parents.get(annotation)
                    typed=isinstance(owner,ast.arg) and owner.annotation is annotation or isinstance(owner,(ast.FunctionDef,ast.AsyncFunctionDef)) and owner.returns is annotation
                    declaration=owner
                    while declaration is not None and not isinstance(declaration,(ast.FunctionDef,ast.AsyncFunctionDef)):
                        declaration=self.parents.get(declaration)
                    if path=='pathlib.Path' and typed and id(declaration) in declarations:return
                    self.safe=False;return
                if path=='re':
                    if not isinstance(parent,ast.Attribute) or parent.value is not node:
                        self.safe=False;return
                    if isinstance(parent.ctx,(ast.Store,ast.Del)):
                        if extended or parent.attr in members or parent.attr not in methods|flags:self.safe=False
                        return
                    if parent.attr in flags:return
                    call=self.parents.get(parent)
                    if parent.attr not in methods or not isinstance(call,ast.Call) or call.func is not parent:self.safe=False
                elif path.split('.')[1] not in flags:
                    if not isinstance(parent,ast.Call) or parent.func is not node:self.safe=False
            elif node.id in self.functions:
                parent=self.parents.get(node)
                if not extended or isinstance(parent,ast.Call) and parent.func is node:
                    self.inspect_function(self.functions[node.id])
        def visit_Assign(self,node):
            capture=False
            if extended and self.module:
                name=node.targets[0].id if len(node.targets)==1 and isinstance(node.targets[0],ast.Name) else None
                layouts={'HERE':'Path(__file__).resolve().parent','HARNESS':'HERE.parent','CAREER':'HARNESS.parent',
                         'FLAVORS':"CAREER/'base'/'cv'/'flavors'",'APPLICATIONS':"CAREER/'applications'"}
                layout=name in layouts and ast.dump(node.value)==ast.dump(ast.parse(layouts[name],mode='eval').body)
                try:ast.literal_eval(node.value);literal=True
                except (TypeError,ValueError):literal=False
                refs=[part for part in ast.walk(node.value) if isinstance(part,ast.Name)]
                capture=bool(refs) and all(part.id in self.functions or part.id in self.helper_captures for part in refs) and not any(isinstance(part,(ast.Call,ast.Lambda,ast.NamedExpr)) for part in ast.walk(node.value))
                unrelated=all(self.unrelated_target(target) for target in node.targets)
                if not (layout or literal or capture or isinstance(node.value,ast.Lambda) or self.literal_path(node.value) or unrelated):self.safe=False
            self.generic_visit(node)
            if capture:self.helper_captures.update(target.id for target in node.targets if isinstance(target,ast.Name))
        def visit_AnnAssign(self,node):
            if extended and self.module:
                if node.value is not None:
                    proxy=ast.Assign(targets=[node.target],value=node.value)
                    self.visit_Assign(proxy)
                if eager_annotations:self.visit(node.annotation)
            else:self.generic_visit(node)
        def visit_FunctionDef(self,node):
            if extended and node.decorator_list:self.safe=False
            args=(*node.args.posonlyargs,*node.args.args,*node.args.kwonlyargs,node.args.vararg,node.args.kwarg)
            for value in [*node.decorator_list,*node.args.defaults,*[v for v in node.args.kw_defaults if v is not None],
                          *([a.annotation for a in args if a is not None and a.annotation is not None] if eager_annotations else []),
                          *([node.returns] if eager_annotations and node.returns is not None else [])]:
                self.visit(value)
            if node.name in reserved and self.module:self.safe=False
            self.paths.pop(node.name,None);self.functions[node.name]=node
            if extended:self.helper_captures.discard(node.name)
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_Lambda(self,node):
            if not extended:self.generic_visit(node);return
            for value in [*node.args.defaults,*[item for item in node.args.kw_defaults if item is not None]]:self.visit(value)
        def inspect_function(self,node):
            if id(node) in self.active:return
            self.active.add(id(node));old=self.paths,self.functions,self.module,self.class_scope
            prior_scope=self.local_names,self.helper_captures
            self.helper_captures=set(self.helper_captures)
            locals_=_Locals()
            for statement in node.body:locals_.visit(statement)
            args={a.arg for a in (*node.args.posonlyargs,*node.args.args,*node.args.kwonlyargs)}
            args.update(a.arg for a in (node.args.vararg,node.args.kwarg) if a)
            self.local_names=locals_.names|args
            self.paths={k:v for k,v in self.paths.items() if k not in locals_.names|args}
            self.functions=dict(self.functions);self.module=False;self.class_scope=False
            for statement in node.body:self.visit(statement)
            self.paths,self.functions,self.module,self.class_scope=old;self.local_names,self.helper_captures=prior_scope;self.active.remove(id(node))
        def visit_ClassDef(self,node):
            if extended and (node.decorator_list or node.bases or node.keywords):self.safe=False
            for value in [*node.decorator_list,*node.bases,*node.keywords]:self.visit(value)
            old=self.paths,self.functions,self.module,self.class_scope
            captures=self.helper_captures;self.helper_captures=set(captures)
            self.paths=dict(self.paths);self.functions=dict(self.functions);self.module=False;self.class_scope=True
            for statement in node.body:self.visit(statement)
            self.paths,self.functions,self.module,self.class_scope=old
            self.helper_captures=captures
            if extended:self.functions.pop(node.name,None)
            if extended:self.helper_captures.discard(node.name)
            if extended:self.paths.pop(node.name,None)
            if node.name in reserved and self.module:self.safe=False
        def visit_Attribute(self,node):
            if extended and node.attr.startswith('__'):
                function_code=(node.attr=='__code__' and isinstance(node.value,ast.Name) and
                    (node.value.id in self.functions or node.value.id in self.helper_captures))
                if not function_code:self.safe=False
            elif extended and isinstance(node.ctx,(ast.Store,ast.Del)) and not self.unrelated_target(node):self.safe=False
            self.generic_visit(node)
        def visit_Subscript(self,node):
            if extended and isinstance(node.ctx,(ast.Store,ast.Del)):self.safe=False
            self.generic_visit(node)
        def visit_Call(self,node):
            if isinstance(node.func,ast.Name) and node.func.id in ('globals','locals','vars','eval','exec','__import__'):
                self.safe=False
            if extended and node not in self.layout:
                path=_qualified(node.func,self.paths)
                def literal(value):
                    try:ast.literal_eval(value);return True
                    except (TypeError,ValueError):return _qualified(value,self.paths) in {'re.'+flag for flag in flags}
                data=all(literal(arg) for arg in node.args) and all(kw.arg is not None and literal(kw.value) for kw in node.keywords)
                known=(path is not None and path.startswith('re.') and data) or (
                    isinstance(node.func,ast.Name) and node.func.id in BUILTINS|{'AssertionError'} and node.func.id not in self.local_names and data)
                known=known or self.literal_path(node)
                if not known:self.safe=False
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


def port_helpers(tree, selected=None):
    imports, globals_, functions = [], set(), {}
    import_paths = {}
    constants = {}
    for node in tree.body:
        names = _imports(node)
        if names:
            imports.append(node)
            globals_.update(names)
            import_paths.update(_import_paths(node))
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                ast.literal_eval(node.value)
            except (ValueError, TypeError):
                # Compiled regexes are immutable site knowledge, not module effects.
                if not (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) and
                        isinstance(node.value.func.value, ast.Name) and node.value.func.value.id == 're' and node.value.func.attr == 'compile'):
                    continue
                if any(isinstance(n, ast.Call) for arg in node.value.args for n in ast.walk(arg)):
                    continue
            constants[node.targets[0].id] = node
        elif isinstance(node, ast.FunctionDef) and not node.decorator_list:
            functions[node.name] = copy.deepcopy(node)
    available = set(functions)
    free = {}
    for name, node in functions.items():
        node.returns = None
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            arg.annotation = None
        if node.args.vararg:
            node.args.vararg.annotation = None
        if node.args.kwarg:
            node.args.kwarg.annotation = None
        args = {v.arg for v in ast.walk(node) if isinstance(v, ast.arg)}
        local = args | {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        local |= {n.name for n in ast.walk(node) if isinstance(n, ast.ExceptHandler) and n.name}
        local |= {n.name for n in ast.walk(node) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n is not node}
        safe = True
        paths = {key: value for key, value in import_paths.items() if key not in local}
        for inner in ast.walk(node):
            if isinstance(inner, (ast.Import, ast.ImportFrom)):
                paths.update(_import_paths(inner))
        for inner in ast.walk(node):
            if isinstance(inner, (ast.Import, ast.ImportFrom)):
                imported = _imports(inner)
                if imported is None:
                    safe = False
                else:
                    local.update(imported)
            if isinstance(inner, (ast.Global, ast.Nonlocal, ast.With, ast.AsyncWith, ast.Yield, ast.YieldFrom, ast.Await)):
                safe = False
            if isinstance(inner, ast.Attribute) and inner.attr.startswith('__'):
                safe = False
            if isinstance(inner, ast.Call):
                if (isinstance(inner.func, ast.Attribute) and inner.func.attr not in METHODS and
                        _qualified(inner.func, paths) not in {'difflib.SequenceMatcher', 'datetime.date.today'}):
                    safe = False
                elif not isinstance(inner.func, (ast.Name, ast.Attribute)):
                    safe = False
        dependencies = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} - local
        free[name] = dependencies - BUILTINS - globals_ - set(constants)
        if not safe:
            available.discard(name)
    # Reject callers whose local helper dependency could not be ported.
    while True:
        accepted = {name for name in available if free[name] <= available}
        if accepted == available:
            break
        available = accepted
    if selected is not None:
        needed_functions = set(selected) & available
        while True:
            expanded = needed_functions | {dependency for name in needed_functions for dependency in free[name]}
            if expanded == needed_functions:
                break
            needed_functions = expanded
        available = needed_functions
    # Include only constants required by emitted functions, with recursive closure.
    needed = set()
    for name in available:
        needed |= {n.id for n in ast.walk(functions[name]) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} & set(constants)
    while True:
        expanded = needed | {n.id for name in needed for n in ast.walk(constants[name]) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} & set(constants)
        if expanded == needed:
            break
        needed = expanded
    nodes = imports + [node for name, node in constants.items() if name in needed] + [node for name, node in functions.items() if name in available]
    visible = available if selected is None else available & set(selected)
    code = 'from __future__ import annotations\n' + '\n'.join(ast.unparse(node) for node in nodes)
    code += '\n\nif __name__ == "__main__":\n'
    code += '    import sys, json\n    payload = json.load(sys.stdin)\n'
    code += '    allowed = ' + repr(sorted(visible)) + '\n'
    code += '    if payload["helper"] not in allowed: raise ValueError("ADAPTER_HELPER_MISSING")\n'
    code += '    print(json.dumps(globals()[payload["helper"]](**payload.get("arguments", {}))))\n'
    return dict(source=code + '\n', helpers=sorted(visible), pending=sorted(set(functions) - available))
