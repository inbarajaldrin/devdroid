"""Compile full recognized source staging bodies into a prediction-only VM.

The runtime string extends the existing material-policy MemoryPath and Inventory.
No original import, filesystem operation or publication is performed by it.
"""
import ast
import hashlib

from site_schema_reads import _fingerprint

HASHES={
    'slug':'978fb9c1dc49676bf08ab10593b956701d3285c3a3d2e4342f87bc3395a13c93',
    'app_dir':'553d014b6f8f9412b8a7e253d5de1e18d7f6b85738c6c99a2f390b2f5d0c2fb7',
    'rel_career':'438a629a1e6e740830fc67768aa7017a69b7affcb91cab5130a4a029bc850e12',
    'stage_for_submission':'f20554f7f019e42531679563db5921eb3bcdee25de1ebe88f4c8116357dd27cd',
    'pick_submission_resume':'f7c9ec52fe52f610c5578653a3c7a3f26a54eb4d74354fe52536f9810f317465',
}
SCOPE='material-stage-effect-plan'
TRACKING=dict(version=1,stage_source='full-body-argument',empty_material_reads='source-derived-negative-leaves')

def valid_tracking(value):
    return isinstance(value,dict) and type(value.get('version')) is int and value==TRACKING


def capability(source,tree,nodes,values,recognized,bindings,fs_schema):
    """Gate stage companions independently; selection availability is unchanged."""
    from site_material_policy import _material_environment_bound
    required={'resolve_path','pick_resume','submission_name'}
    bound=bindings(tree,helpers=set(HASHES)|required,extra_globals={'shutil','datetime','APPLICATIONS'})
    if (not required<=recognized or not required<=bound or not all(name in bound and name in nodes and _fingerprint(nodes[name])==sha for name,sha in HASHES.items()) or
            'APPLICATIONS' not in values or ast.dump(values['APPLICATIONS'])!=ast.dump(ast.parse("CAREER/'applications'",mode='eval').body)):
        return None
    if not _material_environment_bound(source,tree,[nodes[name] for name in sorted(required|set(HASHES))],stage=True):return None
    source=[dict(source='apply.py',symbol=name,source_sha256=hashlib.sha256(ast.unparse(nodes[name]).encode()).hexdigest()) for name in sorted(required|set(HASHES))]
    path=dict(type='string');ref=dict(type='string',minLength=1);sha=dict(type='string',pattern='^[0-9a-f]{64}$')
    def rows(properties):return dict(type='array',items=dict(type='object',required=list(properties),additionalProperties=False,properties=properties))
    schema=dict(type='object',required=['filesystem','effect_observations'],additionalProperties=False,
        properties=dict(filesystem=fs_schema,effect_observations=dict(type='object',additionalProperties=False,
            required=['version','resolutions','contents','metadata','clock'],properties=dict(version=dict(const=1),
                resolutions=rows(dict(path=path,canonical=path,kind=dict(enum=['file','directory','absent']))),
                contents=rows(dict(path=path,ref=ref,sha256=sha,size=dict(type='integer',minimum=0))),
                metadata=rows(dict(path=path,ref=ref,digest=sha,profile=dict(const='python-shutil-copy2'))),
                clock=dict(oneOf=[dict(type='null'),dict(type='object',additionalProperties=False,
                    required=['local_datetime','ref'],properties=dict(local_datetime=dict(type='string'),ref=ref))])))))
    default=next(node.value.right.value for node in nodes['pick_resume'].body if isinstance(node,ast.Assign) and
        any(isinstance(target,ast.Name) and target.id=='default' for target in node.targets))
    readset=dict(version=1,operations={
        'stage_for_submission':dict(lookup_refs=['input.src'],literal_files=[],glob_queries=[]),
        'pick_submission_resume':dict(lookup_refs=['input.resume_arg','record.materials.resume_pdf','record.materials.resume_source'],
            literal_files=[dict(anchor='career',parts=['base','cv','flavors',default])],
            glob_queries=[dict(anchor='career',parts=['base','cv','flavors'],pattern='*.pdf')])},
        canonical_roots=['career'],destination=dict(anchor='input.adir',depth=1),
        record_fields=['id','company','materials.resume_pdf','materials.resume_source'])
    return dict(version=3,helper='plan-material',arguments=['--helper','plan-material'],readset=readset,tracking=TRACKING.copy(),
        operations=['stage_for_submission','pick_submission_resume'],scope=SCOPE,
        input_schema=dict(type='object',required=['operation','record'],additionalProperties=False,properties={
            'operation':dict(enum=['stage_for_submission','pick_submission_resume']),
            'record':dict(type='object'),'src':dict(type='string'),'kind':dict(type='string'),
            'resume_arg':dict(type=['string','null']),'adir':dict(type=['string','null']),'generic':dict(type='boolean')}),
        context_schema=schema,sources=source)


RUNTIME=r'''
from datetime import datetime as _DataDatetime

class _BytesToken:
    def __init__(self,row):self.row=row
    def __eq__(self,other):
        if not isinstance(other,_BytesToken):need('Byte predictions compare only observed content tokens')
        return (self.row['sha256'],self.row['size'])==(other.row['sha256'],other.row['size'])
    def __ne__(self,other):return not self==other

class _StagePlan:
    def __init__(self,value):
        if (not isinstance(value,dict) or set(value)!={'version','resolutions','contents','metadata','clock'} or
                type(value['version']) is not int or value['version']!=1):need('Supply exact version-one effect observations')
        self.effects=[];self.overlay={};self.resolutions={};self.contents={};self.metadata={};self.source_path=None;refs=set()
        for name,keys in [('resolutions',{'path','canonical','kind'}),('contents',{'path','ref','sha256','size'}),
                          ('metadata',{'path','ref','digest','profile'})]:
            rows=value[name]
            if not isinstance(rows,list):need('Effect observations must be explicit lists')
            target=getattr(self,name)
            for row in rows:
                if not isinstance(row,dict) or set(row)!=keys:need('Effect observation fields differ from the declared protocol')
                path=str(absolute(row['path'],'effect path'))
                if path in target:need('An effect path observation cannot repeat')
                if name=='resolutions':
                    canonical=str(absolute(row['canonical'],'canonical effect path'))
                    if '..' in PurePosixPath(canonical).parts or row['kind'] not in ('file','directory','absent'):
                        need('Canonical resolution needs an exact native kind and canonical path')
                    known=FS.entries.get(path) or FS.canonical.get(path)
                    if known and (row['kind']!='file' or canonical!=known['canonical']):need('Resolution contradicts observed file identity')
                    if path in FS.negatives and FS.negatives[path]!=row['kind']:need('Resolution contradicts exact negative lookup')
                    if row['kind']=='file' and known is None:need('A file resolution needs its exact positive inventory entry')
                else:
                    ref=row['ref']
                    if not isinstance(ref,str) or not ref.strip() or ref in refs:need('Observation references must be explicit and unique')
                    refs.add(ref)
                    known=FS.entries.get(path) or FS.canonical.get(path)
                    if known is None:need('Content and metadata references require an observed file')
                    if name=='contents':
                        if (type(row['size']) is not int or row['size']<0 or not isinstance(row['sha256'],str) or
                                not re.fullmatch('[0-9a-f]{64}',row['sha256']) or
                                (row['sha256'],row['size'])!=(known['sha256'],known['size'])):need('Content token contradicts exact file SHA/size')
                    elif row['profile']!='python-shutil-copy2' or not isinstance(row['digest'],str) or not re.fullmatch('[0-9a-f]{64}',row['digest']):
                        need('Copy metadata needs the declared profile and snapshot digest')
                target[path]=dict(row)
        for row in self.resolutions.values():
            other=self.resolutions.get(row['canonical'])
            known=FS.entries.get(row['canonical']) or FS.canonical.get(row['canonical'])
            if other and (other['canonical']!=row['canonical'] or other['kind']!=row['kind']):need('Canonical resolution observations conflict')
            if known and row['kind']!='file':need('Non-file canonical resolution contradicts a positive file')
            if row['canonical'] in FS.negatives and FS.negatives[row['canonical']]!=row['kind']:
                need('Canonical resolution contradicts exact negative lookup')
        for table in (self.contents,self.metadata):
            by_canonical={}
            for path,row in table.items():
                known=FS.entries.get(path) or FS.canonical.get(path)
                facts=tuple(row[k] for k in ('sha256','size')) if table is self.contents else (row['digest'],row['profile'])
                if known['canonical'] in by_canonical and by_canonical[known['canonical']]!=facts:need('Alias observations conflict on one canonical identity')
                by_canonical[known['canonical']]=facts
        self.clock=value['clock']
        if self.clock is not None:
            if not isinstance(self.clock,dict) or set(self.clock)!={'local_datetime','ref'}:need('Clock data needs an explicit local datetime and reference')
            if not isinstance(self.clock['ref'],str) or not self.clock['ref'].strip() or self.clock['ref'] in refs:need('Clock reference must be explicit and unique')
            try:self.clock_value=_DataDatetime.fromisoformat(self.clock['local_datetime'])
            except (TypeError,ValueError):need('Supply a valid explicit local datetime')
            if self.clock_value.tzinfo is not None:need('Local source clock data must not silently change timezone')

    def path(self,path):return str(path.absolute())
    def demand(self,op,path=None,**extra):
        if path is None:raise ObservationRequired(dict(op=op,**extra))
        FS.record(op,path,'unobserved',**extra)
        raise ObservationRequired(dict(op=op,path=path,**extra))
    def record(self,op,path,state,**extra):FS.record(op,path,state,**extra)
    def resolve(self,path):
        key=self.path(path);row=self.overlay.get(key) or self.resolutions.get(key)
        if row is None:self.demand('resolve',key,strict=False)
        self.record('resolve',key,'predicted' if key in self.overlay else 'observed',canonical=row['canonical'],kind=row['kind'])
        return MemoryPath(row['canonical'])
    def kind(self,path):
        key=self.path(path);row=self.overlay.get(key) or self.resolutions.get(key)
        if row is not None:return row['kind']
        if key in FS.entries or key in FS.canonical:return 'file'
        if key in FS.negatives:return FS.negatives[key]
        self.demand('is_file',key)
    def content(self,path):
        key=self.path(path)
        if key in self.overlay:need('Predicted content is not a new native byte observation')
        if self.kind(path)!='file':need('Source read_bytes requires an observed regular file')
        if key not in self.contents:self.demand('read-bytes',key)
        self.record('read-bytes',key,'observed',ref=self.contents[key]['ref'])
        return _BytesToken(self.contents[key])
    def mkdir(self,path,parents,exist_ok):
        canonical=self.resolve(path)
        kind=self.kind(path)
        if kind=='file':need('Source mkdir would fail on an observed file')
        self.effects.append(dict(id='e'+str(len(self.effects)+1),op='mkdir',path=self.path(path),parents=parents,exist_ok=exist_ok))
        self.overlay[self.path(path)]=dict(canonical=str(canonical),kind='directory')
        self.overlay[str(canonical)]=dict(canonical=str(canonical),kind='directory')
    def copy2(self,src,dest):
        src=MemoryPath(src);dest=MemoryPath(dest)
        actual=dest/src.name if self.kind(dest)=='directory' else dest
        source=self.resolve(src);target=self.resolve(actual)
        if source==target:need('Source copy2 would address the same canonical file')
        if self.kind(actual)=='directory':need('Source copy2 would attempt to overwrite a directory')
        token=self.content(src).row;key=self.path(src)
        if key not in self.metadata:self.demand('copy2-metadata',key,profile='python-shutil-copy2')
        meta=self.metadata[key]
        self.record('copy2-metadata',key,'observed',ref=meta['ref'])
        self.effects.append(dict(id='e'+str(len(self.effects)+1),op='copy2',src=key,destination_argument=self.path(dest),
            actual_destination=self.path(actual),follow_symlinks=True,content_ref=token['ref'],metadata_ref=meta['ref']))
        row=dict(canonical=str(target),kind='file')
        self.overlay[self.path(actual)]=row;self.overlay[str(target)]=row
        return actual
    def now(self):
        if self.clock is None:self.demand('clock',format='local-datetime')
        self.record('clock','local-datetime','observed',ref=self.clock['ref'])
        return self.clock_value

class _Clock:
    @staticmethod
    def now():return PLAN.now()

def _copy2(src,dest):return PLAN.copy2(src,dest)
shutil=SimpleNamespace(copy2=_copy2)
datetime=_Clock

def _observe_stage_source(full_body):
    def observed_stage(src,*args,**kwargs):
        PLAN.source_path=str(MemoryPath(src).absolute())
        return full_body(src,*args,**kwargs)
    return observed_stage

# Preserve the exact recognized body; capture its actual argument even when
# that body chooses a same-path or equal-byte return without a copy effect.
stage_for_submission=_observe_stage_source(stage_for_submission)

def stage_run(payload):
    global FS,PLAN,CAREER,HARNESS,FLAVORS,APPLICATIONS
    context=json.loads(payload.get('context','{}'));args=json.loads(payload.get('input','{}'))
    if not isinstance(context,dict) or set(context)!={'filesystem','effect_observations'}:need('Supply filesystem v2 and exact effect observations')
    if not isinstance(context['filesystem'],dict) or type(context['filesystem'].get('version')) is not int or context['filesystem']['version']!=2:
        need('Stage predictions require filesystem v2')
    if not isinstance(args,dict) or not isinstance(args.get('record'),dict):need('Supply an explicit stage operation and record')
    operation=args.get('operation')
    fields={'stage_for_submission':{'operation','src','record','kind','adir','generic'},
            'pick_submission_resume':{'operation','resume_arg','record','adir','generic'}}
    if operation not in fields or set(args)-fields[operation]:need('Use a declared source stage operation and inputs')
    if type(args.get('generic',False)) is not bool:need('generic must be an explicit boolean')
    if args.get('adir') is not None and (not isinstance(args['adir'],str) or not args['adir']):need('adir must be an explicit virtual path or null')
    if args.get('resume_arg') is not None and not isinstance(args['resume_arg'],str):need('resume_arg must be a string or null')
    if operation=='stage_for_submission' and (not isinstance(args.get('src'),str) or not args['src'] or args.get('kind','resume') not in SUBMIT_KINDS):
        need('Source staging requires an explicit source and recognized material kind')
    FS=Inventory(context['filesystem']);PLAN=_StagePlan(context['effect_observations'])
    CAREER=Path(FS.roots['career']);HARNESS=Path(FS.roots['harness']);FLAVORS=CAREER/'base'/'cv'/'flavors';APPLICATIONS=CAREER/'applications'
    adir=Path(args['adir']) if args.get('adir') is not None else None
    record_reads=[];negative_reads=[];record=_RecordReads(args['record'],record_reads,negative_reads=negative_reads)
    try:
        if operation=='stage_for_submission':
            path=stage_for_submission(Path(args['src']),record,args.get('kind','resume'),adir,generic=args.get('generic',False))
            result=dict(path=str(path))
        else:
            path,how,source=pick_submission_resume(args.get('resume_arg'),record,adir,generic=args.get('generic',False))
            result=dict(path=str(path) if path is not None else None,how=how,source=source)
    except ObservationRequired as demand:
        return dict(version=1,status='needs-observation',operation=operation,requests=[demand.request],
            input_digest=data_digest(args),context_digest=data_digest(context),read_trace=list(FS.trace),scope='material-stage-effect-plan',record_reads=record_reads)
    return dict(version=1,status='planned',operation=operation,effects=list(PLAN.effects),result=result,
        input_digest=data_digest(args),context_digest=data_digest(context),read_trace=list(FS.trace),scope='material-stage-effect-plan',
        record_reads=record_reads,record_negative_reads=negative_reads,tracking_version=1,
        stage_source=PLAN.source_path,
        pending_effects=['host-publication','copy2-metadata','destination-projection'])
'''
