"""Detach and expand static local Python helper closures before the purity gate.

Source modules are parsed data. No source module, initializer, or expression is
executed here. The caller must pass the resulting tree to port_helpers and keep
its rejection decisions; this expansion does not certify a helper as pure.
"""
from __future__ import annotations

import ast
import copy
import hashlib
from pathlib import Path


class _StaticUnknown(Exception):
    pass


_MUTATING = {'append', 'extend', 'insert', 'pop', 'remove', 'clear', 'update', 'setdefault',
             'add', 'discard', 'sort', 'reverse', 'difference_update', 'intersection_update'}
_RE_FLAGS = {'A', 'ASCII', 'I', 'IGNORECASE', 'L', 'LOCALE', 'M', 'MULTILINE',
             'S', 'DOTALL', 'U', 'UNICODE', 'X', 'VERBOSE', 'NOFLAG'}


def _names(node):
    return {part.id for part in ast.walk(node) if isinstance(part, ast.Name)} | {
        part.arg for part in ast.walk(node) if isinstance(part, ast.arg)} | {
        part.name for part in ast.walk(node) if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def _target_names(node):
    return {part.id for part in ast.walk(node) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)}


class _Locals(ast.NodeVisitor):
    """Python function bindings, excluding separate nested and comprehension scopes."""
    def __init__(self):
        self.names = set()
        self.counts = {}

    def bind(self, name):
        self.names.add(name)
        self.counts[name] = self.counts.get(name, 0) + 1

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id)

    def visit_FunctionDef(self, node):
        self.bind(node.name)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_ListComp(self, node):
        # Comprehension iteration variables do not bind their containing function.
        for part in ast.walk(node):
            if isinstance(part, ast.NamedExpr):
                self.visit(part.target)

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def visit_Import(self, node):
        for item in node.names:
            self.bind(item.asname or item.name.split('.')[0])

    def visit_ImportFrom(self, node):
        for item in node.names:
            self.bind(item.asname or item.name)

    def visit_ExceptHandler(self, node):
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)


class _Expansion:
    def __init__(self, source, module):
        self.source, self.root_module = source, module
        self.modules, self.functions, self.constants, self.imports = {}, {}, {}, {}
        self.symbols, self.used, self.static_stack = {}, set(), set()
        pending, seen = [module], set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            tree = self.load(current)['tree']
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    pending.extend(binding[1] for binding in self.import_bindings(node).values()
                                   if binding[0] in ('module', 'symbol'))

    def local_module(self, name):
        return name.isidentifier() and (Path(self.source.root) / (name + '.py')).is_file()

    def import_bindings(self, node):
        bindings = {}
        if isinstance(node, ast.Import):
            for item in node.names:
                alias = item.asname or item.name.split('.')[0]
                if self.local_module(item.name):
                    bindings[alias] = ('module', item.name)
                else:
                    # The existing gate alone decides whether this stdlib/import is allowed.
                    bindings[alias] = ('import', item.name, None, bool(item.asname))
        elif isinstance(node, ast.ImportFrom) and not node.level:
            for item in node.names:
                alias = item.asname or item.name
                if item.name == '*':
                    continue
                if self.local_module(node.module or ''):
                    bindings[alias] = ('symbol', node.module, item.name)
                else:
                    bindings[alias] = ('import', node.module, item.name, True)
        return bindings

    def load(self, module):
        if module not in self.modules:
            data = self.source.module(module)
            tree = copy.deepcopy(data['tree'])
            self.used.update(_names(tree))
            bindings, functions, constants, tainted = {}, {}, copy.deepcopy(data.get('values', {})), set()
            counts = {}
            for node in tree.body:
                imported = self.import_bindings(node)
                if imported:
                    bindings.update(imported)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if node.name in bindings:tainted.add(node.name)
                    bindings[node.name] = ('symbol', module, node.name)
                    functions[node.name] = node
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if isinstance(target, ast.Name):
                            counts[target.id] = counts.get(target.id, 0) + 1
                            alias = bindings.get(node.value.id) if isinstance(node.value, ast.Name) else None
                            if (isinstance(node.value,ast.Attribute) and isinstance(node.value.value,ast.Name) and
                                    (owner:=bindings.get(node.value.value.id)) and owner[0]=='module'):
                                alias=('symbol',owner[1],node.value.attr)
                            if target.id in functions:tainted.add(target.id)
                            bindings[target.id] = alias if alias and alias[0] in ('module', 'import', 'symbol') else ('symbol', module, target.id)
                            constants.setdefault(target.id, copy.deepcopy(node.value))
                        else:
                            tainted.update(part.id for part in ast.walk(target) if isinstance(part, ast.Name))
                elif isinstance(node, ast.AugAssign):
                    if isinstance(node.target, ast.Name):
                        tainted.add(node.target.id)
                # Mutating a static global during initialization cannot be replayed as a literal.
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    for part in ast.walk(node):
                        if isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute) and part.func.attr in _MUTATING:
                            if isinstance(part.func.value, ast.Name):
                                tainted.add(part.func.value.id)
            tainted.update(name for name, count in counts.items() if count > 1)
            self.modules[module] = dict(tree=tree, bindings=bindings, functions=functions, constants=constants, tainted=tainted)
        return self.modules[module]

    def fresh(self, key):
        if key not in self.symbols:
            module, name = key
            tag = hashlib.sha256(module.encode()).hexdigest()[:10]
            candidate = '_career_' + tag + '_' + name
            while candidate in self.used:
                candidate += '_'
            self.used.add(candidate)
            self.symbols[key] = candidate
        return self.symbols[key]

    def imported(self, binding):
        _, module, name, explicit_alias = binding
        key = ('import:' + module, name or '')
        alias = self.fresh(key)
        if key not in self.imports:
            if name:
                self.imports[key] = ast.ImportFrom(module=module, names=[ast.alias(name=name, asname=alias)], level=0)
            else:
                self.imports[key] = ast.Import(names=[ast.alias(name=module, asname=alias)])
        return ast.Name(id=self.symbols[key], ctx=ast.Load())

    def regex_function(self, module, node):
        bindings = self.load(module)['bindings']
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.attr == 'compile':
            return bindings.get(node.value.id, ())[:3] == ('import', 're', None)
        return isinstance(node, ast.Name) and bindings.get(node.id, ())[:3] == ('import', 're', 'compile')

    def static(self, module, node):
        """Materialize literal expressions and literal enumerate tables without eval."""
        if isinstance(node, ast.Constant):
            return copy.deepcopy(node)
        if isinstance(node, ast.Name):
            binding = self.load(module)['bindings'].get(node.id)
            if binding and binding[0] == 'symbol':
                return self.static_symbol(binding[1], binding[2])
            raise _StaticUnknown()
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            binding = self.load(module)['bindings'].get(node.value.id)
            if binding and binding[0] == 'module':
                return self.static_symbol(binding[1], node.attr)
            if binding and binding[:3] == ('import', 're', None) and node.attr in _RE_FLAGS:
                return ast.Attribute(value=ast.Name(id='re', ctx=ast.Load()), attr=node.attr, ctx=ast.Load())
            raise _StaticUnknown()
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return type(node)(elts=[self.static(module, value) for value in node.elts], **({} if isinstance(node, ast.Set) else {'ctx': ast.Load()}))
        if isinstance(node, ast.Dict) and all(key is not None for key in node.keys):
            return ast.Dict(keys=[self.static(module, key) for key in node.keys], values=[self.static(module, value) for value in node.values])
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            result = ast.UnaryOp(op=copy.deepcopy(node.op), operand=self.static(module, node.operand))
            ast.literal_eval(result)
            return result
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return ast.BinOp(left=self.static(module, node.left), op=ast.BitOr(), right=self.static(module, node.right))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.static(module, node.left), self.static(module, node.right)
            if isinstance(left, (ast.List, ast.Tuple)) and type(left) is type(right):
                return type(left)(elts=left.elts + right.elts, ctx=ast.Load())
            a, b = ast.literal_eval(left), ast.literal_eval(right)
            if type(a) is not type(b) or not isinstance(a, (str, bytes, int, float)):
                raise _StaticUnknown()
            return ast.Constant(value=a + b)
        if isinstance(node, ast.Call) and self.regex_function(module, node.func):
            if any(item.arg is None for item in node.keywords):
                raise _StaticUnknown()
            return ast.Call(func=ast.Attribute(value=ast.Name(id='re', ctx=ast.Load()), attr='compile', ctx=ast.Load()),
                            args=[self.static(module, value) for value in node.args],
                            keywords=[ast.keyword(arg=item.arg, value=self.static(module, item.value)) for item in node.keywords if item.arg is not None])
        if isinstance(node, ast.DictComp) and len(node.generators) == 1:
            gen = node.generators[0]
            if (gen.ifs or gen.is_async or not isinstance(gen.target, ast.Tuple) or len(gen.target.elts) != 2 or
                    not all(isinstance(value, ast.Name) for value in gen.target.elts) or
                    not isinstance(gen.iter, ast.Call) or not isinstance(gen.iter.func, ast.Name) or gen.iter.func.id != 'enumerate' or
                    self.load(module)['bindings'].get('enumerate') is not None or gen.iter.keywords or len(gen.iter.args) not in (1, 2)):
                raise _StaticUnknown()
            index, item = (value.id for value in gen.target.elts)
            if not (isinstance(node.key, ast.Name) and node.key.id == item and isinstance(node.value, ast.Name) and node.value.id == index):
                raise _StaticUnknown()
            values = ast.literal_eval(self.static(module, gen.iter.args[0]))
            start = ast.literal_eval(self.static(module, gen.iter.args[1])) if len(gen.iter.args) == 2 else 0
            if not isinstance(values, (tuple, list)) or len(values) > 4096 or any(not isinstance(value, str) for value in values) or type(start) is not int:
                raise _StaticUnknown()
            return ast.Dict(keys=[ast.Constant(value=value) for value in values], values=[ast.Constant(value=start + i) for i in range(len(values))])
        raise _StaticUnknown()

    def static_symbol(self, module, name):
        key = (module, name)
        info = self.load(module)
        if key in self.static_stack or name in info['tainted'] or name not in info['constants']:
            raise _StaticUnknown()
        self.static_stack.add(key)
        try:
            return self.static(module, info['constants'][name])
        finally:
            self.static_stack.remove(key)

    def reference(self, module, name, *, composite=False):
        info = self.load(module)
        if name in info['tainted']:return self.missing(module,name)
        node = info['functions'].get(name)
        if isinstance(node, ast.FunctionDef):
            key = (module, name)
            result = name if module == self.root_module else self.fresh(key)
            if key not in self.functions:
                self.functions[key] = None
                transformed = _Rewrite(self, module).visit(copy.deepcopy(node))
                transformed.name = result
                # Defaults may reference helpers: dependencies must be defined first.
                self.functions.pop(key)
                self.functions[key] = transformed
            return ast.Name(id=result, ctx=ast.Load())
        value = None
        try:
            value = self.static_symbol(module, name)
            ast.literal_eval(value)
        except (ValueError, TypeError):
            if value is None or isinstance(value, (ast.Dict, ast.List, ast.Tuple, ast.Set)) and not composite:
                return self.missing(module, name)
            return _RegexImports(self).visit(value)
        except _StaticUnknown:
            return self.missing(module, name)
        key = (module, name)
        alias = self.fresh(key)
        self.constants[key] = ast.Assign(targets=[ast.Name(id=alias, ctx=ast.Store())], value=value)
        return ast.Name(id=alias, ctx=ast.Load())

    def missing(self, module, name):
        return ast.Name(id=self.fresh(('missing:' + module, name)), ctx=ast.Load())


class _RegexImports(ast.NodeTransformer):
    def __init__(self, expansion):
        self.expansion = expansion

    def visit_Name(self, node):
        return self.expansion.imported(('import', 're', None, True)) if node.id == 're' else node


class _Rewrite(ast.NodeTransformer):
    def __init__(self, expansion, module):
        self.expansion, self.module, self.scopes = expansion, module, []

    def binding(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                binding = scope[name]
                break
        else:
            info=self.expansion.load(self.module)
            binding = ('unknown',self.module,name) if name in info['tainted'] else info['bindings'].get(name)
        seen = set()
        while binding and binding[0] == 'symbol':
            if binding in seen:
                return ('unknown', self.module, 'cyclic_alias')
            seen.add(binding)
            info=self.expansion.load(binding[1])
            if binding[2] in info['tainted']:return ('unknown',binding[1],binding[2])
            target = info['bindings'].get(binding[2])
            if target is None or target == binding:
                break
            binding = target
        return binding

    def expression_binding(self, node):
        if isinstance(node, ast.Name):
            return self.binding(node.id)
        if isinstance(node, ast.Attribute):
            owner = self.expression_binding(node.value)
            if owner and owner[0] == 'module':
                info=self.expansion.load(owner[1])
                if node.attr in info['tainted']:return ('unknown',owner[1],node.attr)
                target = info['bindings'].get(node.attr)
                return target or ('symbol', owner[1], node.attr)
        return None

    def resolve(self, binding, fallback):
        if not binding:
            return fallback
        if binding[0] == 'symbol':
            return self.expansion.reference(binding[1], binding[2])
        if binding[0] == 'import':
            if '.' in binding[1] and not binding[3] and binding[2] is None:
                return self.expansion.missing(self.module, 'package_object')
            return self.expansion.imported(binding)
        return self.expansion.missing(binding[1], 'module_object')

    def visit_Name(self, node):
        return self.resolve(self.binding(node.id), node) if isinstance(node.ctx, ast.Load) else node

    def visit_Attribute(self, node):
        if isinstance(node.value, ast.Name):
            owner = self.binding(node.value.id)
            if (owner and owner[0] == 'import' and owner[2] is None and not owner[3]
                    and owner[1].count('.') == 1 and node.attr == owner[1].split('.')[1]):
                return ast.copy_location(self.expansion.imported(owner), node)
        binding = self.expression_binding(node)
        if binding:
            return ast.copy_location(self.resolve(binding, node), node)
        return self.generic_visit(node)

    def visit_Subscript(self, node):
        binding = self.expression_binding(node.value)
        if binding and binding[0] == 'symbol':
            node.value = (self.expansion.reference(binding[1], binding[2], composite=True)
                          if isinstance(node.ctx, ast.Load) else self.expansion.missing(binding[1], binding[2]))
        else:
            node.value = self.visit(node.value)
        node.slice = self.visit(node.slice)
        return node

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.attr in _MUTATING:
            binding = self.binding(node.func.value.id)
            if binding and binding[0] == 'symbol' and binding[2] in self.expansion.load(binding[1])['constants']:
                node.func.value = self.expansion.missing(binding[1], binding[2])
        return self.generic_visit(node)

    def visit_FunctionDef(self, node):
        node.returns = None
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg):
            if arg is not None:
                arg.annotation = None
        node.args.defaults = [self.visit(value) for value in node.args.defaults]
        node.args.kw_defaults = [self.visit(value) if value is not None else None for value in node.args.kw_defaults]
        node.decorator_list = [self.visit(value) for value in node.decorator_list]
        locals_ = _Locals()
        for statement in node.body:
            locals_.visit(statement)
        args = {arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg) if arg is not None}
        scope = dict.fromkeys(locals_.names | args)
        self.scopes.append(scope)
        removed = set()
        prior_loads = set()
        for statement in node.body:
            bindings = self.expansion.import_bindings(statement)
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Name):
                binding = self.binding(statement.value.id)
                if binding and binding[0] == 'module':
                    bindings[statement.targets[0].id] = binding
            if bindings and all(name not in args and name not in prior_loads and locals_.counts.get(name) == 1 for name in bindings):
                scope.update(bindings)
                removed.add(id(statement))
            prior_loads.update(part.id for part in ast.walk(statement) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load))
        node.body = [self.visit(statement) for statement in node.body if id(statement) not in removed]
        self.scopes.pop()
        if not node.body:
            node.body = [ast.Pass()]
        return node

    def visit_Lambda(self, node):
        args = node.args
        args.defaults = [self.visit(value) for value in args.defaults]
        args.kw_defaults = [self.visit(value) if value is not None else None for value in args.kw_defaults]
        self.scopes.append(dict.fromkeys(arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg) if arg is not None))
        node.body = self.visit(node.body)
        self.scopes.pop()
        return node

    def comprehension(self, node):
        scope = {}
        self.scopes.append(scope)
        for gen in node.generators:
            gen.iter = self.visit(gen.iter)
            scope.update(dict.fromkeys(_target_names(gen.target)))
            gen.ifs = [self.visit(value) for value in gen.ifs]
        if isinstance(node, ast.DictComp):
            node.key, node.value = self.visit(node.key), self.visit(node.value)
        else:
            node.elt = self.visit(node.elt)
        self.scopes.pop()
        return node

    visit_ListComp = comprehension
    visit_SetComp = comprehension
    visit_DictComp = comprehension
    visit_GeneratorExp = comprehension


def helper_tree(source, module) -> ast.Module:
    """Return detached closure AST; callers must apply the existing purity gate.

    ``source`` supplies root and module(name) -> {tree, text, values, imports}.
    Original module FunctionDef names stay public. Imported helper names are
    prefixed internal dependencies, and unsupported references remain unresolved
    so they cannot turn an impure transitive closure into an accepted helper.
    """
    expansion = _Expansion(source, module)
    for node in expansion.load(module)['tree'].body:
        if isinstance(node, ast.FunctionDef):
            expansion.reference(module, node.name)
    tree = ast.Module(body=[*expansion.imports.values(), *expansion.constants.values(),
                            *[node for node in expansion.functions.values() if node is not None]], type_ignores=[])
    return ast.fix_missing_locations(tree)
