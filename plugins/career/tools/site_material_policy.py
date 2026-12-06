"""Detach recognized material selection into an explicit inventory data command.

The returned descriptor belongs to application-routing/material-policy. It is
not a same-site resolver and makes no copy, refresh, upload or approval claim.
Only the admitted snapshot is visible to the generated source functions.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
from pathlib import Path

from site_schema_reads import _fingerprint
from site_helper_extensions import _MUTATING
from site_helper_port import canonical_environment_bound, stdlib_shadowed
from site_answer_bindings import _module_binding
from site_material_stage import HASHES as _STAGE_HELPERS
from site_adapters import inside
from runtime import Refused


_HASHES = {
    'resolve_path':'7857ea1dad20564f7e5f56e7abfb3ce1824ceb975ddd78d3f87a4646699d73da',
    'pick_resume':'2f7031bf17b3a6504f9805ff3a39b0f839066043013bffda7fd2b27caa215e29',
    'submission_name':'475216984024dac7a936cbcf86860bb2ab3ffccbc55d6028a312eca1ca756ff5',
    'portfolio_pdf':'717dd149aaec1eb14d2a58276c3349fa8d416b64bc263e7a63f1d780c3468e32',
}
# Full environments cover opaque initializers, without interpreting them. Only
# the two already validated naming literals have value-neutral admission views.
_ENVIRONMENTS = {'apply': {
    'f0c1b8bc91698870fbd8302522fa9b59a6c290ff264f436558005392c380cf08',
    'd856e8d1dbd5689eea593cce9be5642cdfa54ae71f86db9ca60bdd495ad48315',
    '3babc3a1dedf7ae4edb7b516eae5fd643e9610a82b9dada97b054919775dd6ab',
}}
_DESCRIPTION = 'Select a material from an explicit complete inventory; no filesystem or upload actions.'
_CONTEXT_SCHEMA = dict(type='object',required=['filesystem'],additionalProperties=False,properties={
    'filesystem':dict(type='object',required=['version','complete','roots','entries'],
        additionalProperties=False,properties={
            'version':dict(const=1),'complete':dict(const=True),
            'roots':dict(type='object',required=['career','harness','cwd','home'],additionalProperties=False,
                properties={name:dict(type='string') for name in ('career','harness','cwd','home')}),
            'entries':dict(type='array',items=dict(type='object',additionalProperties=False,
                required=['path','canonical','logical_path','mtime','size','sha256'],properties={
                    'path':dict(type='string'),'canonical':dict(type='string'),'logical_path':dict(type='string'),
                    'mtime':dict(type='number'),'size':dict(type='integer',minimum=0),
                    'sha256':dict(type='string',pattern='^[0-9a-f]{64}$')})),
            'glob_observations':dict(type='array',items=dict(type='object',additionalProperties=False,
                required=['root','pattern','paths'],properties={'root':dict(type='string'),'pattern':dict(type='string'),
                    'paths':dict(type='array',items=dict(type='string'))}))},
        description='Complete admitted virtual roots and ordered file metadata; glob observations are required only when read.')})
_FS_V1=_CONTEXT_SCHEMA['properties']['filesystem']
_FS_V2=copy.deepcopy(_FS_V1)
_FS_V2['required']=['version','readset_sha256','roots','entries','lookup_observations']
_FS_V2['properties'].pop('complete')
_FS_V2['properties']['version']={'const':2}
_FS_V2['properties']['readset_sha256']=dict(type='string',pattern='^[0-9a-f]{64}$')
_FS_V2['properties']['lookup_observations']=dict(type='array',items=dict(type='object',additionalProperties=False,
    required=['path','kind'],properties={'path':dict(type='string'),'kind':dict(enum=['absent','directory'])}))
_FS_V2['properties']['glob_observations']['items']['required'].append('complete')
_FS_V2['properties']['glob_observations']['items']['properties']['complete']={'const':True}
_FS_V2['description']='Exact query observations only; missing observations request data, never establish root-wide absence.'
_CONTEXT_SCHEMA['properties']['filesystem']={'oneOf':[_FS_V1,_FS_V2]}


_RUNTIME = r'''
import json, sys, re, math, hashlib, dis
from pathlib import PurePosixPath
from types import SimpleNamespace
PLAN=None

class ContextRequired(Exception):
    pass

class ObservationRequired(Exception):
    def __init__(self,request):self.request=request

def need(message):
    raise ContextRequired(message)

def data_digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def absolute(value, name):
    if not isinstance(value,str) or not value or '\\' in value or '\0' in value:
        need(name+' needs an explicit virtual POSIX path')
    path=PurePosixPath(value)
    if not path.is_absolute() or str(path)!=value:
        need(name+' needs an exact absolute virtual path')
    return path

class Inventory:
    def __init__(self,value):
        if not isinstance(value,dict) or type(value.get('version')) is not int or value['version'] not in (1,2):
            need('Supply a supported explicit filesystem snapshot version')
        self.version=value['version'];self.trace=[]
        allowed={'version','roots','entries','glob_observations'}|({'complete'} if self.version==1 else {'readset_sha256','lookup_observations'})
        if set(value)-allowed:need('The filesystem snapshot contains unsupported fields')
        if self.version==1 and value.get('complete') is not True:need('Supply a complete version 1 filesystem inventory')
        if self.version==2 and value.get('readset_sha256')!=READSET_SHA:need('Use this command\'s exact source-owned readset digest')
        roots=value.get('roots')
        if not isinstance(roots,dict) or set(roots)!={'career','harness','cwd','home'}:
            need('Supply every explicit legacy virtual root')
        self.roots={name:absolute(path,'root '+name) for name,path in roots.items()}
        if any(str(path)=='/' or '..' in path.parts for path in self.roots.values()):
            need('Admitted virtual roots must be canonical scoped directories')
        if self.roots['harness'].parent!=self.roots['career']:
            need('The recognized source CAREER is HARNESS.parent')
        rows=value.get('entries')
        if not isinstance(rows,list):need('Supply ordered observed file entries')
        self.entries={};canonical={};logical={}
        for row in rows:
            if not isinstance(row,dict) or set(row)!={'path','canonical','logical_path','mtime','size','sha256'}:
                need('Every file needs exact path/canonical/logical/mtime/size/sha256 metadata')
            path=absolute(row['path'],'file path');resolved=absolute(row['canonical'],'canonical file')
            if ('..' in resolved.parts or self.version==1 and not self.admitted(resolved) or
                resolved in self.roots.values() or path in self.roots.values()):
                need('Canonical files must stay inside admitted directory roots')
            key=row['logical_path']
            if (not isinstance(key,str) or not key or '\\' in key or '\0' in key or PurePosixPath(key).is_absolute() or
                any(part in ('','.','..') for part in key.split('/'))):need('Supply an exact owned logical file key')
            if (type(row['size']) is not int or row['size']<0 or type(row['mtime']) not in (int,float) or
                not math.isfinite(row['mtime']) or not isinstance(row['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',row['sha256'])):
                need('File size, finite mtime and SHA-256 must be explicitly observed')
            identity=(key,row['size'],row['sha256'],row['mtime'])
            if str(path) in self.entries or canonical.get(str(resolved),identity)!=identity or logical.get(key,str(resolved))!=str(resolved):
                need('File aliases and canonical identities must be unambiguous')
            canonical[str(resolved)]=identity;logical[key]=str(resolved)
            self.entries[str(path)]=dict(row)
        self.canonical={}
        for row in self.entries.values():self.canonical[row['canonical']]=row
        self.negatives={}
        if self.version==2:
            observations=value.get('lookup_observations')
            if not isinstance(observations,list):need('Supply exact lookup observations, including an empty list when none exist')
            for observation in observations:
                if (not isinstance(observation,dict) or set(observation)!={'path','kind'} or
                    observation['kind'] not in ('absent','directory')):need('Negative lookup observations need an exact path and native non-file kind')
                path=str(absolute(observation['path'],'lookup observation'))
                if path in self.negatives or path in self.entries or path in self.canonical:
                    need('Positive and negative observations cannot conflict or repeat')
                self.negatives[path]=observation['kind']
        self.globs=value.get('glob_observations')

    def admitted(self,path):
        return any(path.is_relative_to(root) for root in self.roots.values())

    def record(self,op,path,state,**extra):
        if self.version==2:self.trace.append(dict(op=op,path=str(path),state=state,**extra))

    def demand(self,op,path,**extra):
        self.record(op,path,'unobserved',**extra)
        raise ObservationRequired(dict(op=op,path=str(path),**extra))

    def row(self,path,op='is_file'):
        key=str(path)
        row=self.entries.get(key) or self.canonical.get(key)
        if row is not None:
            self.record(op,path,'file',canonical=row['canonical']);return row
        if self.version==2:
            if key in self.negatives:
                self.record(op,path,self.negatives[key]);return None
            self.demand('is_file',path)
        if '..' in path.parts or not self.admitted(path):need('This path resolution was not observed in the complete admitted inventory')
        return None

    def glob(self,root,pattern):
        if self.globs is None and self.version==2:self.demand('rglob',root,pattern=pattern)
        if not isinstance(self.globs,list):need('Supply the observed glob only when the source fallback reads it')
        found=[]
        for observation in self.globs:
            expected={'root','pattern','paths'}|({'complete'} if self.version==2 else set())
            if not isinstance(observation,dict) or set(observation)!=expected:
                need('Glob observations need exact root, pattern and ordered paths')
            if self.version==2 and observation['complete'] is not True:need('A supplied glob observation must cover its complete exact query')
            if observation['root']==str(root) and observation['pattern']==pattern:found.append(observation)
        if not found and self.version==2:self.demand('rglob',root,pattern=pattern)
        if len(found)!=1 or not isinstance(found[0]['paths'],list):need('This exact ordered glob observation is missing or ambiguous')
        paths=found[0]['paths']
        if len(paths)!=len(set(paths)):need('An observed glob cannot repeat a file')
        result=[]
        for value in paths:
            path=absolute(value,'glob file')
            if not path.is_relative_to(root) or str(path) not in self.entries or not path.match(pattern):
                need('Glob paths must be exact admitted matching file entries under their observed root')
            result.append(MemoryPath(value))
        self.record('rglob',root,'observed',pattern=pattern,paths=list(paths))
        return result

class MemoryPath:
    def __init__(self,value):
        if isinstance(value,MemoryPath):self.path=value.path
        elif isinstance(value,(str,PurePosixPath)):self.path=PurePosixPath(value)
        else:need('Source path arguments must be explicit strings')
    def __str__(self):return str(self.path)
    def __hash__(self):return hash(self.path)
    def __eq__(self,other):return isinstance(other,MemoryPath) and self.path==other.path
    def __truediv__(self,other):return MemoryPath(self.path/(other.path if isinstance(other,MemoryPath) else other))
    @property
    def name(self):return self.path.name
    @property
    def parent(self):return MemoryPath(self.path.parent)
    @classmethod
    def cwd(cls):return cls(FS.roots['cwd'])
    def is_absolute(self):return self.path.is_absolute()
    def expanduser(self):
        value=str(self.path)
        if value=='~' or value.startswith('~/'):return MemoryPath(FS.roots['home']/value[2:])
        if value.startswith('~'):need('The referenced user home was not explicitly observed')
        return self
    def absolute(self):return self.path if self.path.is_absolute() else FS.roots['cwd']/self.path
    def is_file(self):
        if PLAN is None:return FS.row(self.absolute(),'is_file') is not None
        kind=PLAN.kind(self);FS.record('is_file',self.absolute(),'predicted' if str(self.absolute()) in PLAN.overlay else 'observed',kind=kind)
        return kind=='file'
    def resolve(self):
        if PLAN is not None:return PLAN.resolve(self)
        row=FS.row(self.absolute(),'resolve')
        if row is None:need('Canonical resolution requires an explicitly observed file')
        return MemoryPath(row['canonical'])
    def stat(self):
        row=FS.row(self.absolute(),'stat')
        if row is None:need('File mtime was not observed')
        return SimpleNamespace(st_mtime=row['mtime'])
    def rglob(self,pattern):return FS.glob(self.absolute(),pattern)
    def read_bytes(self):
        if PLAN is None:need('Byte tokens belong only to the declared stage prediction helper')
        return PLAN.content(self)
    def mkdir(self,parents=False,exist_ok=False):
        if PLAN is None:need('Directory predictions belong only to the declared stage helper')
        return PLAN.mkdir(self,parents,exist_ok)
    def relative_to(self,other):return MemoryPath(self.path.relative_to(MemoryPath(other).path))

Path=MemoryPath
'''

_DISPATCH = r'''
class _RecordReads(dict):
    def __init__(self,value,reads,prefix='record',negative_reads=None):
        super().__init__(value);self.reads=reads;self.prefix=prefix;self.negative_reads=negative_reads
    def get(self,key,default=None):
        value=super().get(key,default)
        if self.prefix=='record' and key=='materials' and 'record.materials' not in self.reads:
            self.reads.append('record.materials')
        if self.prefix=='record' and key=='materials' and not value and self.negative_reads is not None:
            frame=sys._getframe(1)
            offsets=next((offsets for code,offsets in EMPTY_MATERIAL_CALLS if code is frame.f_code),None)
            if offsets is None or frame.f_lasti not in offsets:
                need('Empty material reads require an exact recognized source code/call offset')
            for ref in offsets[frame.f_lasti]:
                if ref not in self.negative_reads:self.negative_reads.append(ref)
        if self.prefix=='record.materials':
            ref=self.prefix+'.'+str(key)
            if ref not in self.reads:self.reads.append(ref)
        if self.prefix=='record' and key=='materials' and isinstance(value,dict):
            return _RecordReads(value,self.reads,'record.materials',self.negative_reads)
        return value

def _bind_material_read_calls():
    global EMPTY_MATERIAL_CALLS
    EMPTY_MATERIAL_CALLS=[]
    for name,sites in EMPTY_MATERIAL_READS.items():
        function=globals()[name];code=function.__code__;offsets={}
        for instruction in dis.get_instructions(function,show_caches=True):
            if 'CALL' not in instruction.opname and instruction.opname!='CACHE':continue
            pos=instruction.positions
            for site in sites:
                if (pos.lineno is not None and
                    (pos.lineno-code.co_firstlineno+1,pos.col_offset,pos.end_lineno-code.co_firstlineno+1,pos.end_col_offset)==tuple(site['position'])):
                    offsets[instruction.offset]=site['fields']
        EMPTY_MATERIAL_CALLS.append((code,offsets))

def run(payload):
    global FS, CAREER, HARNESS, FLAVORS, PLAN
    if payload.get('helper')=='plan-material':
        if not STAGE_AVAILABLE:need('ADAPTER_MATERIAL_STAGE_UNSUPPORTED: the full source stage closure is not recognized')
        return stage_run(payload)
    PLAN=None
    if payload.get('helper','select-material')!='select-material':need('Use the declared select-material helper')
    context=json.loads(payload.get('context','{}'));args=json.loads(payload.get('input','{}'))
    if not isinstance(context,dict) or set(context)!={'filesystem'}:need('Supply the explicit filesystem context only')
    if (not isinstance(args,dict) or set(args)-{'kind','resume_arg','record','generic','resume'} or
        not isinstance(args.get('record'),dict) or type(args.get('generic',False)) is not bool):
        need('Supply the exact legacy record and material selection inputs')
    kind=args.get('kind','resume')
    if kind not in OPERATIONS:raise ContextRequired('ADAPTER_MATERIAL_POLICY_UNSUPPORTED: this source operation is not recognized')
    for key in ('resume_arg','resume'):
        if args.get(key) is not None and not isinstance(args[key],str):need(key+' must be a string or null')
    FS=Inventory(context['filesystem']);CAREER=Path(FS.roots['career']);HARNESS=Path(FS.roots['harness'])
    FLAVORS=CAREER/'base'/'cv'/'flavors'
    record=args['record']
    if record.get('materials') is not None and not isinstance(record['materials'],dict):need('Legacy materials must be an object when present')
    company=record.get('company')
    if company is not None and not isinstance(company,str):need('Legacy company must be a string or null')
    record_reads=[];negative_reads=[];record=_RecordReads(record,record_reads,negative_reads=negative_reads)
    try:
        if kind=='resume':path,how=pick_resume(args.get('resume_arg'),record)
        else:
            resume=args.get('resume')
            if resume is not None and not Path(resume).is_file():need('The explicit resume comparison path was not observed')
            path=portfolio_pdf(record,Path(resume) if resume is not None else None)
            how='materials.portfolio_pdf' if path else 'no admissible portfolio in the explicit source inventory'
        row=FS.row(path.absolute(),'selected-entry') if path else None
    except ObservationRequired as demand:
        return dict(version=1,status='needs-observation',kind=kind,requests=[demand.request],
            inventory_digest=data_digest(dict(context=context,input=args)),read_trace=list(FS.trace),source=SOURCES[kind],
            record_reads=list(record_reads),
            record_negative_reads=list(negative_reads),
            pending_effects=['stage-copy','submission-source-refresh'])
    name=submission_name(kind,None if args.get('generic',False) else company) if row else None
    result=dict(version=1,status='selected' if row else 'unavailable',kind=kind,
        logical_path=row['logical_path'] if row else None,how=how,submission_name=name,
        sha256=row['sha256'] if row else None,size=row['size'] if row else None,
        inventory_digest=data_digest(dict(context=context,input=args)),source=SOURCES[kind],
        record_reads=list(record_reads),
        record_negative_reads=list(negative_reads),
        pending_effects=['stage-copy','submission-source-refresh'])
    if FS.version==2:result['read_trace']=list(FS.trace)
    return result

if __name__=='__main__':
    try:
        result=run(json.load(sys.stdin))
        print(json.dumps(dict(data=result),allow_nan=False))
    except Exception as error:
        code=('ADAPTER_MATERIAL_STAGE_UNSUPPORTED' if str(error).startswith('ADAPTER_MATERIAL_STAGE_UNSUPPORTED:') else
              'ADAPTER_MATERIAL_POLICY_UNSUPPORTED' if str(error).startswith('ADAPTER_MATERIAL_POLICY_UNSUPPORTED:') else 'ADAPTER_CONTEXT_REQUIRED')
        print(json.dumps(dict(error=dict(code=code,message=str(error)))))
        sys.exit(1)
'''


def _helper_bindings(tree,*,helpers=None,extra_globals=()):
    """The virtual path replacement requires the original static global bindings."""
    globals_={'re','Path','HERE','HARNESS','CAREER','FLAVORS','SUBMIT_PERSON','SUBMIT_KINDS'}
    globals_=globals_|set(extra_globals)
    helpers=set(_HASHES) if helpers is None else helpers
    controlled=globals_|helpers
    class Bindings(ast.NodeVisitor):
        def __init__(self):self.counts={name:0 for name in controlled}
        def bind(self,name):
            if name in self.counts:self.counts[name]+=1
        def unknown(self):
            for name in controlled:self.bind(name)
        def namespace(self,node):
            return (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and
                    node.func.id in ('globals','locals','vars') and not node.args and not node.keywords)
        def visit_Name(self,node):
            if isinstance(node.ctx,(ast.Store,ast.Del)):self.bind(node.id)
            elif node.id in helpers or extra_globals and node.id in ('shutil','datetime'):
                # Helper captures can mutate the function object without
                # rebinding its name. This includes annotated/container refs
                # in selector closures as well as the stage-only imports.
                self.bind(node.id)
        def visit_Assign(self,node):
            if extra_globals and isinstance(node.value,ast.Name):self.bind(node.value.id)
            self.generic_visit(node)
        def visit_Import(self,node):
            for name in node.names:self.bind(name.asname or name.name.split('.')[0])
        def visit_ImportFrom(self,node):
            for name in node.names:
                if name.name=='*':
                    for key in controlled:self.bind(key)
                else:self.bind(name.asname or name.name)
        def visit_FunctionDef(self,node):
            self.bind(node.name)
            for value in [*node.decorator_list,*node.args.defaults,*[item for item in node.args.kw_defaults if item is not None]]:
                self.visit(value)
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_ClassDef(self,node):
            self.bind(node.name)
            for value in [*node.decorator_list,*node.bases,*node.keywords,*node.body]:self.visit(value)
        def visit_Attribute(self,node):
            if isinstance(node.ctx,(ast.Store,ast.Del)) and isinstance(node.value,ast.Name):self.bind(node.value.id)
            self.generic_visit(node)
        def visit_Subscript(self,node):
            if isinstance(node.ctx,(ast.Store,ast.Del)) and self.namespace(node.value):
                if isinstance(node.slice,ast.Constant) and isinstance(node.slice.value,str):self.bind(node.slice.value)
                else:self.unknown()
            else:self.visit_Attribute(node)
        def visit_Call(self,node):
            if isinstance(node.func,ast.Attribute) and node.func.attr in _MUTATING:
                if isinstance(node.func.value,ast.Name):self.bind(node.func.value.id)
                elif self.namespace(node.func.value):self.unknown()
            elif isinstance(node.func,ast.Name):
                if node.func.id in ('eval','exec','globals','locals','vars'):self.unknown()
                if node.func.id in ('setattr','delattr') and node.args:
                    if isinstance(node.args[0],ast.Name):self.bind(node.args[0].id)
                    if len(node.args)>1 and isinstance(node.args[1],ast.Constant):self.bind(node.args[1].value)
            self.generic_visit(node)
    bindings=Bindings();bindings.visit(tree)
    globals_match=(all(bindings.counts[name]==1 for name in globals_) and
        any(isinstance(node,ast.Import) and any(name.name=='re' and name.asname is None for name in node.names) for node in tree.body) and
        any(isinstance(node,ast.ImportFrom) and node.module=='pathlib' and not node.level and
            any(name.name=='Path' and name.asname is None for name in node.names) for node in tree.body))
    if 'shutil' in globals_:
        globals_match=globals_match and any(isinstance(node,ast.Import) and any(name.name=='shutil' and name.asname is None for name in node.names) for node in tree.body)
    if 'datetime' in globals_:
        globals_match=globals_match and any(isinstance(node,ast.ImportFrom) and node.module=='datetime' and not node.level and
            any(name.name=='datetime' and name.asname is None for name in node.names) for node in tree.body)
    return {name for name in helpers if globals_match and bindings.counts[name]==1}


def _empty_material_reads(nodes,selected):
    """Derive falsy-container leaf facts only from fully gated source bodies."""
    def fallback(node):
        return (isinstance(node,ast.BoolOp) and isinstance(node.op,ast.Or) and
            isinstance(node.values[-1],ast.Dict) and not node.values[-1].keys and
            any(isinstance(value,ast.Call) and isinstance(value.func,ast.Attribute) and value.func.attr=='get' and
                value.args and isinstance(value.args[0],ast.Constant) and value.args[0].value=='materials' for value in node.values))
    result={}
    for name in sorted(selected):
        tree=ast.parse(ast.unparse(nodes[name])).body[0];sites={}
        def add(container,field):
            calls=[value for value in container.values if isinstance(value,ast.Call) and isinstance(value.func,ast.Attribute) and
                value.func.attr=='get' and value.args and isinstance(value.args[0],ast.Constant) and value.args[0].value=='materials']
            if len(calls)!=1:raise ValueError('Recognized material fallback requires one exact get call')
            call=calls[0];position=(call.lineno,call.col_offset,call.end_lineno,call.end_col_offset)
            sites.setdefault(position,set()).add('record.materials.'+field)
        for node in ast.walk(tree):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=='get' and fallback(node.func.value):
                if node.args and isinstance(node.args[0],ast.Constant):add(node.func.value,node.args[0].value)
            if isinstance(node,ast.Assign) and fallback(node.value):
                locals_={target.id for target in node.targets if isinstance(target,ast.Name)}
                reads=sorted((call for call in ast.walk(tree) if isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and
                    call.func.attr=='get' and isinstance(call.func.value,ast.Name) and call.func.value.id in locals_),
                    key=lambda call:(call.lineno,call.col_offset))
                # The recognized portfolio body returns immediately on this
                # empty first lookup. No later resume comparison is consumed.
                if reads and reads[0].args and isinstance(reads[0].args[0],ast.Constant):add(node.value,reads[0].args[0].value)
        if sites:result[name]=[dict(position=list(position),fields=sorted(fields)) for position,fields in sorted(sites.items())]
    return result


def _naming_data(values):
    try:
        person=ast.literal_eval(values['SUBMIT_PERSON']);kinds=ast.literal_eval(values['SUBMIT_KINDS'])
        valid=(isinstance(person,str) and bool(person) and isinstance(kinds,dict) and
               {'resume','portfolio','cover_letter'}<=set(kinds) and
               all(isinstance(k,str) and isinstance(v,str) and v for k,v in kinds.items()))
        return person,kinds,valid
    except (KeyError,TypeError,ValueError):return None,None,False


def _material_environment_bound(source,tree,selected,*,stage=False):
    try:raw=inside(Path(source.root),'apply.py').read_bytes()
    except (OSError,Refused):return False
    if raw!=source.module('apply')['text'].encode():return False
    families=('re','pathlib.Path')+(('shutil','datetime.datetime') if stage else ())
    if stdlib_shadowed(source.root,tree,implicit=tuple(name.split('.')[0] for name in families)):return False
    # Known helper declarations may carry plain Path type annotations without
    # executing their bodies. Operation eligibility still gates full nodes.
    declarations=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in set(_HASHES)|set(_STAGE_HELPERS)]
    if canonical_environment_bound(tree,[*selected,*declarations],families=families):return True
    if not _naming_data(source.module('apply')['values'])[2]:return False
    view=copy.deepcopy(tree)
    for node in view.body:
        if isinstance(node,(ast.Assign,ast.AnnAssign)):
            targets=node.targets if isinstance(node,ast.Assign) else [node.target]
            if any(isinstance(t,ast.Name) and t.id in ('SUBMIT_PERSON','SUBMIT_KINDS') for t in targets):
                node.value=ast.Constant(None)
    return _module_binding(source,_ENVIRONMENTS,ast_views={'apply':view}) is not None


def render_material_policy(source, site='application-routing'):
    if site!='application-routing':return dict(files={},command=None,pending=[],replacements={},proof=[])
    tree=source.module('apply')['tree']
    nodes={node.name:node for node in tree.body if isinstance(node,ast.FunctionDef)}
    values=source.module('apply')['values']
    bound=_helper_bindings(tree)
    recognized={name for name,expected in _HASHES.items() if name in bound and name in nodes and _fingerprint(nodes[name])==expected}
    layout=all(name in values and ast.dump(values[name])==ast.dump(ast.parse(text,mode='eval').body)
               for name,text in [('HERE','Path(__file__).resolve().parent'),('HARNESS','HERE.parent'),
                                 ('CAREER','HARNESS.parent'),('FLAVORS',"CAREER / 'base' / 'cv' / 'flavors'")])
    person,kinds,constants=_naming_data(values)
    operations=[kind for kind,root in [('resume','pick_resume'),('portfolio','portfolio_pdf')]
                if layout and constants and {'resolve_path','submission_name',root}<=recognized and
                _material_environment_bound(source,tree,[nodes[name] for name in ('resolve_path','submission_name',root)])]
    pending=[dict(site=site,source='apply.py',code='ADAPTER_MATERIAL_POLICY_UNSUPPORTED',
        reason='Material selection requires its complete recognized source body, literal data and root layout.',definitions=[root])
        for kind,root in [('resume','pick_resume'),('portfolio','portfolio_pdf')] if root in nodes and kind not in operations]
    if not operations:return dict(files={},command=None,pending=pending,replacements={},proof=[])
    selected={'resolve_path','submission_name'}|({'pick_resume'} if 'resume' in operations else set())|({'portfolio_pdf'} if 'portfolio' in operations else set())
    sources={kind:dict(source='apply.py',symbol='pick_resume' if kind=='resume' else 'portfolio_pdf',
        source_sha256=hashlib.sha256(ast.unparse(nodes['pick_resume' if kind=='resume' else 'portfolio_pdf']).encode()).hexdigest()) for kind in operations}
    readset=dict(version=1,filesystem_version=2,helper='select-material',operations={},
        root_layout={'here':'source-module-parent','harness':'here.parent','career':'harness.parent',
                     'cwd':'explicit-context-or-unbound','home':'explicit-context-or-unbound'},
        sources=sources,naming={'person':person,'kinds':kinds})
    if 'resume' in operations:
        default=next(node.value.right.value for node in nodes['pick_resume'].body if isinstance(node,ast.Assign) and
            any(isinstance(target,ast.Name) and target.id=='default' for target in node.targets))
        readset['operations']['resume']=dict(lookup_refs=['input.resume_arg','record.materials.resume_pdf'],
            literal_files=[dict(anchor='career',parts=['base','cv','flavors',default])],
            glob_queries=[dict(anchor='career',parts=['base','cv','flavors'],pattern='*.pdf')])
    if 'portfolio' in operations:
        readset['operations']['portfolio']=dict(lookup_refs=['record.materials.portfolio_pdf','input.resume',
            'record.materials.resume_pdf','record.materials.resume_source'],literal_files=[],glob_queries=[])
    readset_text=json.dumps(readset,sort_keys=True,separators=(',',':'))+'\n'
    readset_sha=hashlib.sha256(readset_text.encode()).hexdigest()
    from site_material_stage import capability,HASHES as STAGE_HASHES,RUNTIME as STAGE_RUNTIME
    stage=capability(source,tree,nodes,values,recognized,_helper_bindings,_FS_V2)
    if stage:selected|=set(STAGE_HASHES)
    program='from __future__ import annotations\n'+_RUNTIME+'\n'
    program+='SUBMIT_PERSON = '+repr(person)+'\nSUBMIT_KINDS = '+repr(kinds)+'\nOPERATIONS = '+repr(operations)+'\nSOURCES = '+repr(sources)+'\nREADSET_SHA = '+repr(readset_sha)+'\n'
    program+='STAGE_AVAILABLE = '+repr(stage is not None)+'\n'
    program+='EMPTY_MATERIAL_READS = '+repr(_empty_material_reads(nodes,selected))+'\n'
    dispatch,main=_DISPATCH.split("\nif __name__=='__main__':",1)
    program+='\n\n'.join(ast.unparse(nodes[name]) for name in sorted(selected))+'\n'+dispatch
    program+='\n_bind_material_read_calls()\n'
    if stage:program+='\n'+STAGE_RUNTIME
    program+="\nif __name__=='__main__':"+main
    metadata=dict(site=site,name='material-policy',browser=False,access='read',description=_DESCRIPTION)
    js="import {cli} from '@jackwener/opencli/registry';\nimport {spawnSync} from 'node:child_process';\nimport {fileURLToPath} from 'node:url';\n"
    js+='cli({...'+json.dumps(metadata)+",args:[{name:'helper',default:'select-material'},{name:'input',default:'{}'},{name:'context',default:'{}'}],func:async(args)=>{\n"
    js+="const child=spawnSync('python3',['-I',fileURLToPath(new URL('./material-policy.py',import.meta.url))],{input:JSON.stringify(args),encoding:'utf8',maxBuffer:16*1024*1024});\n"
    js+="let body;try{body=JSON.parse(child.stdout||'{}');}catch{};if(child.error||child.status!==0||!body||!Object.hasOwn(body,'data'))throw Object.assign(new Error(body?.error?.message||'Material policy requires its explicit inventory'),{code:body?.error?.code||'ADAPTER_CONTEXT_REQUIRED'});return body.data;}});\n"
    notes=('Material selection reads explicit virtual inventory data only. Filesystem v1 is a closed-universe DATA fixture, never a partial host scan. '
        'Filesystem v2 requests exact missing lookup/glob observations; roots are namespace labels, not admission or absence proof. '
        'material-readset.json is source-owned query data; the host must intersect requests with its private admitted mapping. '
        'Its ordered glob observation is required only for the source fallback. '
        'SHA/size/mtime are declared snapshot evidence, not a new observation or file-content proof. No original initializer, host path, copy or upload runs. '
        'The parent must bind fresh source inventory and staging/native bytes. Source stage_for_submission, pick_submission_resume and Workday delegates remain pending. '
        'Unknown user homes, unobserved path resolutions and absent glob coverage hold with ADAPTER_CONTEXT_REQUIRED.\n')
    proof=[dict(source='apply.py',symbol=name,source_sha256=hashlib.sha256(ast.unparse(nodes[name]).encode()).hexdigest(),
        status='verified',scope='material-stage-effect-plan' if name in STAGE_HASHES else 'material-selection-policy',
        subset='predicted-stage-effects-only' if name in STAGE_HASHES else 'explicit-inventory-data-only',
        proof=['test_site_material_stage_plan.py' if name in STAGE_HASHES else 'test_site_material_policy.py']) for name in sorted(selected)]
    files={'material-policy.py':program,'material-policy.js':js,'MATERIAL_POLICY.md':notes,'material-readset.json':readset_text}
    stage_ref=None
    if stage:
        text=json.dumps(stage,sort_keys=True,separators=(',',':'))+'\n';files['material-stage-plan.json']=text
        stage_ref=dict(path='material-stage-plan.json',sha256=hashlib.sha256(text.encode()).hexdigest())
        files['MATERIAL_POLICY.md']+='plan-material predicts only ordered mkdir/copy2 effects and raw source results; no host copy, metadata preservation or ready-file proof occurs. Stage/refresh helpers remain unretired.\n'
    return dict(files=files,
        command=dict(name='material-policy',site=site,browser=False,access='read',transport='public',help=_DESCRIPTION),
        material_readset=dict(path='material-readset.json',sha256=readset_sha),
        material_stage_plan=stage_ref,
        material_resolver=dict(version=1,enabled=True,adapter=site,company='material-policy',arguments=['--helper','select-material'],
            operations=operations,context_schema=_CONTEXT_SCHEMA),
        source_modules=['apply.py'],proof=proof,replacements={},pending=pending,context_schema=_CONTEXT_SCHEMA)
