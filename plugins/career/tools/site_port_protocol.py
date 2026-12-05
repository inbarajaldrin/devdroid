"""Validate detached site ports and their exact source provenance before staging."""
from __future__ import annotations

import ast
import hashlib
from pathlib import Path

from runtime import Refused
from site_adapters import identifier


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _module(name):
    if not isinstance(name,str):
        raise Refused('ADAPTER_PORT_FORMAT','Port source modules must be local Python filenames.')
    name=name.removesuffix('.py')
    if not name.isidentifier():
        raise Refused('ADAPTER_PORT_FORMAT','Port source modules must be local Python filenames.')
    return name


def prepare_port(source,site,variant,rendered):
    """Return checked files/metadata; publication remains the caller's transaction."""
    identifier(site);identifier(variant)
    if not isinstance(rendered,dict) or not isinstance(rendered.get('files'),dict):
        raise Refused('ADAPTER_PORT_FORMAT','A detached port needs files and command metadata.')
    command=rendered.get('command')
    pending=rendered.get('pending',[])
    if not isinstance(pending,list):
        raise Refused('ADAPTER_PORT_FORMAT','Port pending evidence must be a list.')
    if command is None:
        if rendered['files'] or rendered.get('replacements') or rendered.get('proof'):
            raise Refused('ADAPTER_PORT_FORMAT','An unavailable port cannot publish files or replacement proofs.')
        return dict(site=site,variant=variant,files={},command=None,pending=pending,source_files={},proof=[],replacements={})
    if not isinstance(rendered.get('replacements',{}),dict):
        raise Refused('ADAPTER_PORT_FORMAT','Port replacements must name exact source symbols.')
    if (not isinstance(command,dict) or command.get('browser') is not False or
            command.get('transport')!='public' or command.get('site',site)!=site or
            not isinstance(command.get('help'),str) or not command['help'].strip()):
        raise Refused('ADAPTER_PORT_FORMAT','Detached data ports must use public, browser-free commands with help.')
    identifier(command.get('name'))
    if not rendered['files']:
        raise Refused('ADAPTER_PORT_FORMAT','An executable port must publish its command files.')
    files={}
    for name,text in rendered['files'].items():
        path=Path(name) if isinstance(name,str) else None
        if (path is None or path.is_absolute() or not path.parts or any(part in ('.','..') for part in path.parts) or
                not isinstance(text,str) or '\0' in text):
            raise Refused('ADAPTER_PORT_FORMAT','Port files must be UTF-8 text at adapter-relative paths.')
        if path.suffix=='.py':
            try:compile(text,name,'exec')
            except SyntaxError as error:raise Refused('ADAPTER_PORT_FORMAT','A generated Python helper does not compile.') from error
        files[name]=text
    source_files={}
    modules=rendered.get('source_modules')
    if not isinstance(modules,list) or not modules:
        raise Refused('ADAPTER_PORT_FORMAT','An executable port must declare its source modules.')
    for name in modules:
        module=_module(name)
        for path,text in source.closure(module).items():
            source_files[path]=_sha(text.encode())
    proofs=rendered.get('proof',[])
    if not isinstance(proofs,list):
        raise Refused('ADAPTER_PORT_FORMAT','Port proofs must be fixture references or exact symbol evidence.')
    exact={}
    for proof in proofs:
        if isinstance(proof,str):continue
        if not isinstance(proof,dict) or proof.get('status')!='verified' or not proof.get('proof'):
            raise Refused('ADAPTER_PORT_PROOF','A symbol replacement needs exact executable fixture evidence.')
        module=_module(proof.get('source'))
        node=next((node for node in source.module(module)['tree'].body
                   if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and node.name==proof.get('symbol')),None)
        if node is None or proof.get('source_sha256')!=_sha(ast.unparse(node).encode()):
            raise Refused('ADAPTER_PORT_PROOF','A port symbol differs from its tested source fingerprint.')
        if module+'.py' not in source_files:
            raise Refused('ADAPTER_PORT_PROOF','A port proof must include its raw source dependency.')
        exact[module+'.py',node.name]=dict(proof)
    replacements={}
    for name,symbols in rendered.get('replacements',{}).items():
        path=_module(name)+'.py'
        if not isinstance(symbols,list) or any((path,symbol) not in exact for symbol in symbols):
            raise Refused('ADAPTER_PORT_PROOF','Every retired source symbol needs its own matching tested proof.')
        replacements[path]=list(symbols)
    notes=rendered.get('notes',[name for name in files if name.endswith('.md')])
    if not isinstance(notes,list) or any(name not in files for name in notes):
        raise Refused('ADAPTER_PORT_FORMAT','Port notes must name emitted text files.')
    hashes={name:_sha(text.encode()) for name,text in sorted(files.items())}
    return dict(site=site,variant=variant,files=files,file_hashes=hashes,command=dict(command),notes=notes,
        dependencies=rendered.get('dependencies',[]),context_schema=rendered.get('context_schema'),
        field_resolver=rendered.get('field_resolver'),source_files=source_files,proof=proofs,
        entry_resolver=rendered.get('entry_resolver'),entry_rules=rendered.get('entry_rules',[]),normalizations=rendered.get('normalizations',[]),
        field_rules=rendered.get('field_rules',[]),replacements=replacements,pending=pending)
