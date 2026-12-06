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


def _import_paths(node):
    if not _imports(node):
        return {}
    if isinstance(node, ast.Import):
        return {item.asname or item.name.split('.')[0]: item.name if item.asname else item.name.split('.')[0]
                for item in node.names}
    return {item.asname or item.name: node.module+'.'+item.name for item in node.names}


def _qualified(node, imports):
    if isinstance(node, ast.Name):
        return imports.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _qualified(node.value, imports)
        return base+'.'+node.attr if base else None
    return None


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
