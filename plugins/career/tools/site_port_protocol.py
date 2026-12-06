"""Validate detached site ports and their exact source provenance before staging."""
from __future__ import annotations

import ast
import hashlib
import re
import json
import subprocess
from pathlib import Path

from runtime import Refused
from site_adapters import identifier, validate_observer_descriptor, validate_stored_file_binding


def javascript_knowledge(text,mode):
    from integrations import script
    entry=script('SIGN_IN_SCRIPT','scripts/sign-in.mjs','.devdroid/browser/runtime/scripts/sign-in.mjs')
    try:
        result=subprocess.run(['node',str(Path(__file__).with_name('site-feed-knowledge.mjs')),entry,mode],
            input=text,capture_output=True,text=True,timeout=15)
    except subprocess.TimeoutExpired as error:
        raise Refused('ADAPTER_SOURCE_METADATA','The trusted syntax reader timed out; no target source was executed.') from error
    if result.returncode:
        raise Refused('ADAPTER_SOURCE_METADATA','Read adapter declarations with the installed OpenCLI syntax parser; source code was not executed.')
    return json.loads(result.stdout)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _module(name):
    if not isinstance(name,str):
        raise Refused('ADAPTER_PORT_FORMAT','Port source modules must be local Python filenames.')
    name=name.removesuffix('.py')
    if not name.isidentifier():
        raise Refused('ADAPTER_PORT_FORMAT','Port source modules must be local Python filenames.')
    return name


def validate_port_artifacts(artifacts, *, commands=None):
    """Validate emitted text and optional CLI declarations without executing it.

    Migration provenance and symbol retirement are validated separately.
    Supplying commands also requires their complete static JavaScript closure.
    """
    if not isinstance(artifacts,dict):
        raise Refused('ADAPTER_PORT_FORMAT','Port artifacts must be a text file map.')
    files={}
    for name,text in artifacts.items():
        path=Path(name) if isinstance(name,str) else None
        if (path is None or path.is_absolute() or not path.parts or any(part in ('.','..') for part in path.parts) or
                not isinstance(text,str) or '\0' in text):
            raise Refused('ADAPTER_PORT_FORMAT','Port files must be UTF-8 text at adapter-relative paths.')
        try:text.encode('utf-8')
        except UnicodeEncodeError as error:raise Refused('ADAPTER_PORT_FORMAT','Port files must be UTF-8 text.') from error
        if path.suffix=='.py':
            try:compile(text,name,'exec')
            except SyntaxError as error:raise Refused('ADAPTER_PORT_FORMAT','A generated Python helper does not compile.') from error
        files[name]=text
    if commands is not None:
        if (not isinstance(commands,dict) or any(not isinstance(spec,dict) or
                not {'site','name','browser','access'}<=set(spec) for spec in commands.values())):
            raise Refused('ADAPTER_PORT_FORMAT','Artifact commands need exact CLI declaration metadata.')
        declarations=[]
        for name,text in files.items():
            if Path(name).suffix not in ('.js','.mjs'):continue
            declarations.extend(javascript_knowledge(text,'commands'))
            parsed=javascript_knowledge(text,'imports')
            if parsed['dynamic']:
                raise Refused('ADAPTER_PORT_FORMAT','Browser port dependencies must be static adapter-local imports.')
            for dependency in parsed['imports']:
                if dependency.startswith('.'):
                    path=Path(name).parent/dependency
                    if any(part=='..' for part in path.parts) or str(path) not in files:
                        raise Refused('ADAPTER_PORT_FORMAT','A browser port dependency is missing from its emitted files.')
                elif not dependency.startswith(('@jackwener/opencli/','node:')):
                    raise Refused('ADAPTER_PORT_FORMAT','A browser port dependency is not an OpenCLI or standard library import.')
        for spec in commands.values():
            matching=[row for row in declarations if row.get('site')==spec['site'] and row.get('name')==spec['name']]
            if len(matching)!=1 or any(matching[0].get(key)!=spec.get(key) for key in ('domain','browser','access')):
                raise Refused('ADAPTER_PORT_FORMAT','Browser port metadata must match exactly one emitted CLI declaration.')
    return files


def _prepare_port(source,site,variant,rendered,*,browser=False):
    """Return checked files/metadata; publication remains the caller's transaction."""
    identifier(site);identifier(variant)
    if not isinstance(rendered,dict) or not isinstance(rendered.get('files'),dict):
        raise Refused('ADAPTER_PORT_FORMAT','A detached port needs files and command metadata.')
    command=rendered.get('command')
    commands=rendered.get('commands',{}) if browser else {}
    if browser and not isinstance(commands,dict):
        raise Refused('ADAPTER_PORT_FORMAT','Browser ports require an operation map.')
    pending=rendered.get('pending',[])
    if not isinstance(pending,list):
        raise Refused('ADAPTER_PORT_FORMAT','Port pending evidence must be a list.')
    if command is None and not commands:
        if rendered['files'] or rendered.get('replacements') or rendered.get('proof'):
            raise Refused('ADAPTER_PORT_FORMAT','An unavailable port cannot publish files or replacement proofs.')
        return dict(site=site,variant=variant,files={},command=None,commands={},pending=pending,source_files={},proof=[],replacements={})
    if not isinstance(rendered.get('replacements',{}),dict):
        raise Refused('ADAPTER_PORT_FORMAT','Port replacements must name exact source symbols.')
    if browser:
        if command is not None or not commands:
            raise Refused('ADAPTER_PORT_FORMAT','Browser ports declare only a nonempty read/fill operation map.')
        for operation,spec in commands.items():
            if (operation not in ('form','formfill') or not isinstance(spec,dict) or spec.get('browser') is not True or
                    spec.get('transport')!='sign-in' or spec.get('site')!=site or
                    spec.get('access')!=('read' if operation=='form' else 'write') or
                    not isinstance(spec.get('domain'),str) or not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+',spec['domain']) or
                    not isinstance(spec.get('help'),str) or not spec['help'].strip()):
                raise Refused('ADAPTER_PORT_FORMAT','Browser ports need exact declared domains and read/fill operations under sign-in.')
            identifier(spec.get('name'))
    elif (not isinstance(command,dict) or command.get('browser') is not False or
            command.get('transport')!='public' or command.get('site',site)!=site or
            not isinstance(command.get('help'),str) or not command['help'].strip()):
        raise Refused('ADAPTER_PORT_FORMAT','Detached data ports must use public, browser-free commands with help.')
    if not browser:identifier(command.get('name'))
    if not rendered['files']:
        raise Refused('ADAPTER_PORT_FORMAT','An executable port must publish its command files.')
    files=validate_port_artifacts(rendered['files'],commands=commands if browser else None)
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
        if 'subset' in proof:
            if not isinstance(proof['subset'],str) or not proof['subset'].strip():
                raise Refused('ADAPTER_PORT_PROOF','Partial symbol evidence must name its proved subset.')
        elif proof.get('scope','whole-symbol')=='whole-symbol':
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
    material=rendered.get('material_resolver')
    if material is not None:
        if (browser or not isinstance(material,dict) or
                set(material)!={'version','enabled','adapter','company','arguments','operations','context_schema'} or
                type(material['version']) is not int or material['version']!=1 or material['enabled'] is not True or
                material['adapter']!=site or material['company']!=variant or
                material['arguments']!=['--helper','select-material'] or not isinstance(material['operations'],list) or
                not material['operations'] or any(value not in ('resume','portfolio') for value in material['operations']) or
                len(material['operations'])!=len(set(material['operations'])) or
                not isinstance(material['context_schema'],dict) or command.get('access')!='read'):
            raise Refused('ADAPTER_PORT_FORMAT','Material selection is an explicit public data reference, never source or browser authority.')
        validate_port_artifacts(files,commands={'detail':dict(command,site=site)})
    material_readset=rendered.get('material_readset')
    if material_readset is not None:
        if (material is None or not isinstance(material_readset,dict) or
                set(material_readset)!={'path','sha256'} or
                material_readset.get('path') not in hashes or
                material_readset.get('sha256')!=hashes[material_readset['path']]):
            raise Refused('ADAPTER_PORT_FORMAT','The material readset must reference an exact emitted artifact.')
    stage_plan=rendered.get('material_stage_plan')
    if stage_plan is not None:
        if (material is None or not isinstance(stage_plan,dict) or set(stage_plan)!={'path','sha256'} or
                not isinstance(stage_plan.get('path'),str) or stage_plan['path'] not in hashes or
                stage_plan.get('sha256')!=hashes[stage_plan['path']]):
            raise Refused('ADAPTER_PORT_FORMAT','The stage prediction capability needs its exact emitted artifact.')
        try:stage=json.loads(files[stage_plan['path']])
        except (ValueError,TypeError):raise Refused('ADAPTER_PORT_FORMAT','The stage capability must be JSON data.')
        stage_keys={'version','helper','arguments','operations','scope','input_schema','context_schema','sources'}
        if (not isinstance(stage,dict) or type(stage.get('version')) is not int or stage['version'] not in (1,2,3) or
                set(stage)!=stage_keys|({'readset'} if stage['version']>=2 else set())|({'tracking'} if stage['version']==3 else set()) or stage['helper']!='plan-material' or
                stage['arguments']!=['--helper','plan-material'] or stage['scope']!='material-stage-effect-plan' or
                stage['operations']!=['stage_for_submission','pick_submission_resume'] or
                not isinstance(stage['input_schema'],dict) or not isinstance(stage['context_schema'],dict) or
                not isinstance(stage['sources'],list) or not stage['sources']):
            raise Refused('ADAPTER_PORT_FORMAT','Stage capabilities describe pure data predictions, never host authority.')
        if stage['version']>=2:
            readset=stage['readset']
            if (not isinstance(readset,dict) or set(readset)!={'version','operations','canonical_roots','destination','record_fields'} or
                    readset.get('version')!=1 or readset.get('canonical_roots')!=['career'] or
                    readset.get('destination')!={'anchor':'input.adir','depth':1} or
                    readset.get('record_fields')!=['id','company','materials.resume_pdf','materials.resume_source'] or
                    not isinstance(readset.get('operations'),dict) or set(readset['operations'])!=set(stage['operations'])):
                raise Refused('ADAPTER_PORT_FORMAT','The stage host requires an explicit source-owned operation readset.')
        if stage['version']==3:
            from site_material_stage import valid_tracking
            if not valid_tracking(stage['tracking']):raise Refused('ADAPTER_PORT_FORMAT','Native staging needs its exact provenance tracking contract.')
        expected_stage={'stage_for_submission','pick_submission_resume','app_dir','slug','rel_career','resolve_path','pick_resume','submission_name'}
        if (len(stage['sources'])!=len(expected_stage) or any(not isinstance(symbol,dict) or
                set(symbol)!={'source','symbol','source_sha256'} or
                any(not isinstance(symbol[key],str) for key in ('source','symbol','source_sha256')) for symbol in stage['sources']) or
                {(symbol['source'],symbol['symbol']) for symbol in stage['sources']}!={('apply.py',name) for name in expected_stage}):
            raise Refused('ADAPTER_PORT_PROOF','Stage prediction metadata needs its full source closure.')
        for symbol in stage['sources']:
            if not any(all(proof.get(key)==symbol.get(key) for key in ('source','symbol','source_sha256'))
                    for proof in proofs if isinstance(proof,dict)):
                raise Refused('ADAPTER_PORT_PROOF','Stage capabilities need their exact scoped source fingerprints.')
    observer=rendered.get('observer_descriptor')
    observer_spec=None
    if observer is not None:
        if not browser or not isinstance(observer,dict):
            raise Refused('ADAPTER_PORT_FORMAT','Saved-file observers belong to declared browser ports.')
        observer=validate_observer_descriptor(observer,observer.get('sha256'),site=site)
        artifact='stored-file-observer.json'
        if (files.get(artifact)!=json.dumps(observer,sort_keys=True,separators=(',',':'))+'\n' or
                any(spec['domain']!=observer['domain'] for spec in commands.values())):
            raise Refused('ADAPTER_PORT_FORMAT','The observer artifact and declared browser domains must match its validated descriptor.')
        observer_spec=dict(path=artifact,sha256=hashes[artifact])
    binding=validate_stored_file_binding(rendered.get('stored_file_binding'),observer)
    if binding is not None and not browser:
        raise Refused('ADAPTER_PORT_FORMAT','Saved-file role data belongs to an observed browser port.')
    return dict(site=site,variant=variant,files=files,file_hashes=hashes,command=dict(command) if command else None,commands=commands,notes=notes,
        dependencies=rendered.get('dependencies',[]),context_schema=rendered.get('context_schema'),
        field_resolver=rendered.get('field_resolver'),schema_resolver=rendered.get('schema_resolver'),material_resolver=material,material_readset=material_readset,material_stage_plan=stage_plan,source_files=source_files,proof=proofs,
        entry_resolver=rendered.get('entry_resolver'),entry_rules=rendered.get('entry_rules',[]),normalizations=rendered.get('normalizations',[]),
        observer_descriptor=observer,observer_spec=observer_spec,stored_file_binding=binding,
        field_rules=rendered.get('field_rules',[]),replacements=replacements,pending=pending)


def prepare_port(source,site,variant,rendered):
    """Validate a public data port; it can never acquire browser authority."""
    return _prepare_port(source,site,variant,rendered)


def prepare_browser_port(source,site,variant,rendered):
    """Validate a source-proven browser port with exact sign-in routing."""
    return _prepare_port(source,site,variant,rendered,browser=True)
