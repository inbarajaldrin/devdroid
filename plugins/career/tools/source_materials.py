"""Read source-owned material choices through explicit private forward origins.

No staging, record writes or browser operations occur here. The injected
SiteAdapters executes only the reviewed public data policy. Imported hashes
prove initial association; current selection and freshness use current bytes.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import unicodedata
import sys

from runtime import Refused
from site_adapters import SiteAdapters,opencli_version
from site_port_protocol import validate_port_artifacts


_FIELDS=('materials.resume_pdf','materials.portfolio_pdf','materials.resume_source')
_SHA=re.compile(r'[0-9a-f]{64}\Z')


def _fail(message,code='SOURCE_MATERIAL_BINDING'):
    raise Refused(code,message)


def _json(value):
    try:return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)
    except (ValueError,TypeError):_fail('Material evidence must be finite JSON data.')


def _digest(value):return hashlib.sha256(_json(value).encode()).hexdigest()


def _hash(value):return isinstance(value,str) and bool(_SHA.fullmatch(value))


def _keys(value,keys):return isinstance(value,dict) and set(value)==set(keys.split())


def _relative(value,*,empty=False):
    if (not isinstance(value,str) or (not value and not empty) or '\\' in value or '\0' in value or
            value.startswith('/') or value and any(p in ('','.','..') for p in value.split('/'))):
        _fail('Host paths must be exact root-relative registry paths.')
    return value


def _virtual(value):
    if not isinstance(value,str) or not value.startswith('/') or '\\' in value or '\0' in value or value.startswith('//'):
        _fail('Virtual paths must be explicit POSIX namespace labels.')
    return posixpath.normpath(value)


def _under(path,prefix):return path==prefix or path.startswith(prefix.rstrip('/')+'/')


def _opaque_name(value):return unicodedata.normalize('NFC',value).casefold()


def _join(prefix,suffix):return str(PurePosixPath(prefix)/suffix) if suffix else prefix


def _backup(path):
    return _relative(path).startswith('.private/backups/')


def _metadata(value):
    return (_keys(value,'sha256 size') and _hash(value['sha256']) and
            type(value['size']) is int and value['size']>=0)


def validate_binding(value,source_index):
    """Pure shared validator for the importer-built versioned registry/index."""
    try:
        _json(value);_json(source_index)
        return _validate_binding(value,source_index)
    except (TypeError,ValueError,KeyError,AttributeError) as error:
        raise Refused('SOURCE_MATERIAL_BINDING','The private binding has malformed schema data.') from error


def _validate_binding(value,source_index):
    """Validate caller-confirmed registry data; no IO or admission inference.

    The builder must separately verify its copy and pin the serialized index.
    This function checks explicit forward mappings and per-file ownership.
    """
    if (not _keys(value,'version id provenance source_index roots mounts origins record_links negative_capabilities') or
            type(value['version']) is not int or value['version']!=1 or not isinstance(value['id'],str) or not value['id']):
        _fail('Use an explicit version-one material source binding.')
    provenance=value['provenance'];index_ref=value['source_index']
    if (not _keys(provenance,'kind plan_digest source_index_digest') or provenance['kind']!='reviewed-import' or
            not _hash(provenance['plan_digest']) or not _hash(provenance['source_index_digest']) or
            not _keys(index_ref,'path sha256') or not _backup(index_ref['path']) or
            index_ref['sha256']!=provenance['source_index_digest']):
        _fail('Bindings need reviewed import provenance and a pinned private backup index.')
    index_keys='version root_namespace files directories'+(' opaque' if source_index.get('version')==2 else '') if isinstance(source_index,dict) else ''
    if (not _keys(source_index,index_keys) or
            type(source_index['version']) is not int or source_index['version'] not in (1,2) or
            _virtual(source_index['root_namespace'])!=source_index['root_namespace'] or
            not isinstance(source_index['files'],dict) or not isinstance(source_index['directories'],list)):
        _fail('The source index must preserve original file and directory identities.')
    for path,metadata in source_index['files'].items():
        _relative(path)
        if not _metadata(metadata):_fail('Original files need verified initial size and hash.')
    directories=source_index['directories']
    if len(directories)!=len(set(directories)):_fail('Original directories cannot repeat.')
    for directory in directories:_relative(directory,empty=True)
    opaque=source_index.get('opaque',{})
    if not isinstance(opaque,dict):_fail('Opaque original entries must retain their exact identities.')
    for path,row in opaque.items():
        _relative(path)
        if (not _keys(row,'kind target mode') or row['kind']!='symlink' or not isinstance(row['target'],str)
                or '\0' in row['target'] or type(row['mode']) is not int or not 0<=row['mode']<=0o7777):
            _fail('Opaque links need their original literal target and mode, without traversal.')
    if (set(directories)&set(source_index['files']) or set(opaque)&(set(directories)|set(source_index['files']))):
        _fail('Original files, directories and opaque identities cannot overlap.')
    for path in [*source_index['files'],*opaque,*(p for p in directories if p)]:
        parent=str(PurePosixPath(path).parent)
        if ('' if parent=='.' else parent) not in directories:
            _fail('The source index must include original parent directory identities.')
    roots=value['roots']
    if not isinstance(roots,dict) or set(roots)!={'career','harness','cwd','home'}:_fail('Supply every original virtual anchor.')
    for row in roots.values():
        if (not _keys(row,'namespace state') or row['state'] not in ('bound','unbound') or
                _virtual(row['namespace'])!=row['namespace'] or row['namespace']=='/'):
            _fail('Anchors are bound or unbound virtual labels, never inferred host directories.')
    if (roots['career']['namespace']!=source_index['root_namespace'] or
            str(PurePosixPath(roots['harness']['namespace']).parent)!=roots['career']['namespace']):
        _fail('Preserve recognized CAREER/HARNESS ancestry.')
    if not isinstance(value['mounts'],list):_fail('Supply explicit forward mappings.')
    mounts={}
    for mount in value['mounts']:
        if (not _keys(mount,'id virtual_prefix source_prefix logical_prefix lookup glob_patterns') or
                not isinstance(mount['id'],str) or not mount['id'] or mount['id'] in mounts or
                mount['lookup'] is not True or not isinstance(mount['glob_patterns'],list) or
                mount['glob_patterns'] not in ([],['*.pdf'])):
            _fail('Each forward mapping needs a unique id and exact query permissions.')
        _relative(mount['source_prefix'],empty=True);_relative(mount['logical_prefix'])
        if mount['logical_prefix'].startswith('.'):_fail('Positive origins cannot be private backup files.')
        if mount['virtual_prefix']!=_join(source_index['root_namespace'],mount['source_prefix']):
            _fail('Virtual mappings must be forward projections of original source prefixes.')
        mounts[mount['id']]=mount
    if not isinstance(value['origins'],list):_fail('Supply per-file forward ownership.')
    origins={};virtuals=set();logical=set()
    for origin in value['origins']:
        if (not _keys(origin,'id original_relative virtual_path logical_path mapping_id canonical_origin imported') or
                not isinstance(origin['id'],str) or not origin['id'] or origin['id'] in origins or
                origin['mapping_id'] not in mounts or not _metadata(origin['imported'])):
            _fail('Each admitted file needs one original identity and initial copy proof.')
        original=_relative(origin['original_relative']);target=_relative(origin['logical_path'])
        mount=mounts[origin['mapping_id']];prefix=mount['source_prefix']
        if (source_index['files'].get(original)!=origin['imported'] or
                not (not prefix or _under(original,prefix)) or
                origin['virtual_path']!=_join(source_index['root_namespace'],original)):
            _fail('An admitted origin must match its exact original index entry.')
        suffix=original[len(prefix):].lstrip('/') if prefix else original
        if target!=_join(mount['logical_prefix'],suffix):_fail('Resolve file destinations forward, never by reversing a prefix.')
        if target in logical or origin['virtual_path'] in virtuals:_fail('Two origins cannot own the same logical or virtual file, even with equal bytes.')
        logical.add(target);virtuals.add(origin['virtual_path']);origins[origin['id']]=origin
    for origin in origins.values():
        canonical=origins.get(origin['canonical_origin'])
        if canonical is None or canonical['canonical_origin']!=canonical['id']:_fail('Canonical origin references must terminate at an explicit file origin.')
    if not isinstance(value['negative_capabilities'],list):_fail('Negative lookup capabilities must be explicit.')
    cap_ids=set()
    for cap in value['negative_capabilities']:
        if (not _keys(cap,'id virtual_prefix logical_prefix source_prefix') or not isinstance(cap['id'],str) or
                not cap['id'] or cap['id'] in cap_ids or not _backup(cap['logical_prefix'])):
            _fail('Negative lookup copies must remain inside private backups.')
        _relative(cap['source_prefix'],empty=True)
        if cap['virtual_prefix']!=_join(source_index['root_namespace'],cap['source_prefix']):
            _fail('Negative namespaces require original path identities from the pinned index.')
        cap_ids.add(cap['id'])
    if not isinstance(value['record_links'],list):_fail('Record path projections must be explicit.')
    postings=set()
    for record in value['record_links']:
        if (not _keys(record,'posting_id fields') or not isinstance(record['posting_id'],str) or not record['posting_id'] or
                record['posting_id'] in postings or not isinstance(record['fields'],list)):_fail('A record needs one explicit field linkage.')
        postings.add(record['posting_id']);fields=set()
        for field in record['fields']:
            if (not _keys(field,'field source_literal active_value origin_id') or field['field'] not in _FIELDS or
                    field['field'] in fields or field['source_literal'] is not None and not isinstance(field['source_literal'],str) or
                    field['origin_id'] is not None and field['origin_id'] not in origins):_fail('Record linkages need exact source literals and admitted origin ids.')
            fields.add(field['field'])
    return copy.deepcopy(value)


class _Root:
    """Open registry-owned relative paths without following directory links."""
    def __init__(self,path):
        self.path=Path(path).resolve(strict=True)
        st=self.path.stat();self.identity=(st.st_dev,st.st_ino)

    def directory(self,relative=''):
        _relative(relative,empty=True)
        fd=os.open(self.path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd)
            if (st.st_dev,st.st_ino)!=self.identity:_fail('The admitted workspace root changed.','SOURCE_MATERIAL_CHANGED')
            for part in PurePosixPath(relative).parts:
                next_fd=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd);fd=next_fd
            return fd
        except BaseException:
            os.close(fd);raise

    def node(self,relative):
        path=PurePosixPath(_relative(relative));fd=self.directory(str(path.parent) if str(path.parent)!='.' else '')
        try:return os.stat(path.name,dir_fd=fd,follow_symlinks=False)
        finally:os.close(fd)

    def read(self,relative):
        try:return self._read_checked(relative)
        except OSError as error:
            raise Refused('SOURCE_MATERIAL_CHANGED','A pinned file or its path association became unreadable.') from error

    def _read_checked(self,relative):
        path=PurePosixPath(_relative(relative));parent=str(path.parent)
        directory=self.directory('' if parent=='.' else parent)
        try:
            if not stat.S_ISREG(os.stat(path.name,dir_fd=directory,follow_symlinks=False).st_mode):
                _fail('Material evidence must be a regular file.')
            fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        finally:os.close(directory)
        try:
            before=os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):_fail('Material evidence must be a regular file.')
            blocks=[]
            while True:
                block=os.read(fd,1024*1024)
                if not block:break
                blocks.append(block)
            after=os.fstat(fd);data=b''.join(blocks)
            keys=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
            named=self.node(relative)
            if (keys(before)!=keys(after) or keys(named)!=keys(after) or not stat.S_ISREG(named.st_mode) or
                    len(data)!=after.st_size):_fail('Material bytes or their path association changed while being read.','SOURCE_MATERIAL_CHANGED')
            return data,dict(device=after.st_dev,inode=after.st_ino,size=after.st_size,mtime_ns=after.st_mtime_ns,
                ctime_ns=after.st_ctime_ns,sha256=hashlib.sha256(data).hexdigest())
        finally:os.close(fd)

    def link(self,relative):
        path=PurePosixPath(relative);fd=self.directory('' if str(path.parent)=='.' else str(path.parent))
        try:return os.readlink(path.name,dir_fd=fd)
        finally:os.close(fd)


class SourceInputRequired(Refused):
    """The source demanded a value whose owned record projection is deferred."""
    def __init__(self,path):
        super().__init__('SOURCE_MATERIAL_RECORD_INPUT','Resolve the owned record input demanded by the source.')
        self.path=path


class BoundSource:
    """Captured selection; read_verified is the only byte entrance."""
    def __init__(self,owner,record,role,inputs,evidence):
        self._owner=owner;self._record=record;self._role=role;self._inputs=inputs
        self._evidence=copy.deepcopy(evidence)

    @property
    def evidence(self):return copy.deepcopy(self._evidence)

    def read_verified(self):
        fresh=self._owner.select(self._record,self._role,self._inputs,previous=self._evidence)
        selected=fresh._evidence['selected']
        if selected is None:_fail('The source policy selected no material.','SOURCE_MATERIAL_UNAVAILABLE')
        self._owner._recheck(fresh._evidence)
        data,proof=self._owner._root.read(selected['logical_path'])
        if proof!=selected['current']:_fail('Selected bytes changed since capture.','SOURCE_MATERIAL_CHANGED')
        return data


class SourceMaterials:
    """One host owner for explicitly activated source policy and private mappings.

    The caller supplies the reviewed policy and a real SiteAdapters instance.
    This constructor never discovers settings, posting adapters, CWD or HOME.
    """
    def __init__(self,root,policy,*,adapters):
        if not isinstance(adapters,SiteAdapters):_fail('Inject an actual SiteAdapters instance.','SOURCE_MATERIAL_POLICY')
        self._root=_Root(root);self._adapters=adapters;self._policy=copy.deepcopy(policy)

    def record_input(self,record,role,*,observed=None):
        """Project only source-declared record reads, plus identity and naming data."""
        if not isinstance(record,dict):_fail('Select with an explicit current record.','SOURCE_MATERIAL_CONTEXT')
        if role not in ('resume','portfolio'):_fail('Use an explicitly supported material role.','SOURCE_MATERIAL_CONTEXT')
        _,_,readset,identity=self._load()
        if role not in readset['operations']:_fail('The source operation is not recognized.','SOURCE_MATERIAL_POLICY')
        result={key:copy.deepcopy(record[key]) for key in ('id','company') if key in record}
        materials=record.get('materials')
        if materials is not None and not isinstance(materials,dict):_fail('Record materials must be an object.','SOURCE_MATERIAL_CONTEXT')
        fields={}
        refs=readset['operations'][role].get('lookup_refs')
        if not isinstance(refs,list) or any(not isinstance(ref,str) for ref in refs):
            _fail('The source must declare explicit record references.','SOURCE_MATERIAL_POLICY')
        if observed is not None:
            if (not isinstance(observed,dict) or observed.get('identity')!=identity or
                    observed.get('record_digest')!=_digest(record) or
                    (observed.get('result') or {}).get('kind')!=role):
                _fail('Use the actual source observation for this record.','SOURCE_MATERIAL_CHANGED')
            reads=(observed.get('result') or {}).get('record_reads')
            if (not isinstance(reads,list) or any(not isinstance(ref,str) or ref not in refs+['record.materials'] for ref in reads)):
                _fail('The selector must report its actual declared record reads.','SOURCE_MATERIAL_RECEIPT')
            refs=reads
        for ref in refs:
            if ref=='record.materials':continue
            if not ref.startswith('record.'):continue
            if ref not in {'record.'+field for field in _FIELDS}:
                _fail('The source declares an unsupported record read.','SOURCE_MATERIAL_POLICY')
            key=ref.split('.')[-1]
            if key in (materials or {}):fields[key]=copy.deepcopy(materials[key])
        if fields:result['materials']=fields
        return result

    def _load(self):
        try:return self._load_checked()
        except (OSError,ValueError,TypeError,KeyError) as error:
            raise Refused('SOURCE_MATERIAL_POLICY','The installed policy or private registry is missing, linked or malformed.') from error

    def _load_checked(self):
        policy=self._policy
        required={'version','enabled','adapter','company','arguments','operations','context_schema','files','notes','readset','binding','source_files','proof'}
        if (not isinstance(policy,dict) or set(policy)!=required or policy['version']!=1 or type(policy['version']) is not int or
                policy['enabled'] is not True or policy['adapter']!='application-routing' or policy['company']!='material-policy' or
                policy['arguments']!=['--helper','select-material'] or not isinstance(policy['operations'],list) or
                not policy['operations'] or any(op not in ('resume','portfolio') for op in policy['operations'])):
            _fail('Activate one explicit reviewed public source policy.','SOURCE_MATERIAL_POLICY')
        for name in ('readset','binding'):
            if not _keys(policy[name],'path sha256') or not _hash(policy[name]['sha256']):_fail('Policy references need exact raw artifact hashes.')
        if not _relative(policy['binding']['path']).startswith('.private/material-source-bindings/'):_fail('Use a private pinned binding registry.')
        knowledge=self._adapters.describe(policy['adapter'],company=policy['company'])
        cache=Path(self._adapters.root).parent/'cli-manifest.json'
        if cache.exists() or cache.is_symlink():
            _fail('A compiled discovery cache needs its owner to reconcile the reviewed public command.','SOURCE_MATERIAL_POLICY')
        command=knowledge.get('commands',{}).get('detail',{})
        if (command.get('browser') is not False or command.get('transport')!='public' or command.get('access')!='read' or
                command.get('name')!='material-policy' or command.get('site',policy['adapter'])!=policy['adapter'] or command.get('arguments',[])):
            _fail('The reviewed policy must remain an account-free public read.','SOURCE_MATERIAL_POLICY')
        directory=_Root(Path(self._adapters.root)/policy['adapter'])
        files=policy['files']
        if (not isinstance(files,dict) or not {'material-policy.py','material-policy.js','MATERIAL_POLICY.md'}<=set(files) or
                policy['readset']['path'] not in files or files[policy['readset']['path']]!=policy['readset']['sha256']):
            _fail('Bind the entire emitted policy closure and readset.','SOURCE_MATERIAL_POLICY')
        artifacts={}
        for name,digest in files.items():
            raw,_=directory.read(_relative(name))
            if not _hash(digest) or hashlib.sha256(raw).hexdigest()!=digest:_fail('The installed policy closure changed.','SOURCE_MATERIAL_CHANGED')
            try:artifacts[name]=raw.decode('utf-8')
            except UnicodeDecodeError:_fail('Policy artifacts must remain UTF-8.','SOURCE_MATERIAL_POLICY')
        validation_key=_digest(dict(files=files,command=command,runtime=opencli_version(),
            parser=hashlib.sha256(Path(__file__).with_name('site-feed-knowledge.mjs').read_bytes()).hexdigest()))
        if getattr(self,'_artifact_validation_key',None)!=validation_key:
            validate_port_artifacts(artifacts,commands={'detail':dict(command,site=policy['adapter'])})
            self._artifact_validation_key=validation_key
        if policy['notes']!=[dict(path='MATERIAL_POLICY.md',sha256=files['MATERIAL_POLICY.md'])]:_fail('Bind source policy notes explicitly.','SOURCE_MATERIAL_POLICY')
        if not any(row.get('path')=='MATERIAL_POLICY.md' and row.get('text')==artifacts['MATERIAL_POLICY.md'] for row in knowledge['notes']):
            _fail('Selected adapter notes differ from the reviewed policy.','SOURCE_MATERIAL_POLICY')
        try:readset=json.loads(artifacts[policy['readset']['path']])
        except ValueError:_fail('The source readset is not JSON.','SOURCE_MATERIAL_POLICY')
        if (not isinstance(readset,dict) or readset.get('version')!=1 or readset.get('filesystem_version')!=2 or
                readset.get('helper')!='select-material' or set(readset.get('operations',{}))!=set(policy['operations'])):
            _fail('Use the source-gated filesystem-v2 readset.','SOURCE_MATERIAL_POLICY')
        binding_raw,_=self._root.read(policy['binding']['path'])
        if hashlib.sha256(binding_raw).hexdigest()!=policy['binding']['sha256']:_fail('The private binding changed.','SOURCE_MATERIAL_CHANGED')
        try:
            binding=json.loads(binding_raw)
            reference=binding['source_index']
            if not _backup(reference['path']):_fail('The source index must remain private.')
            index_raw,_=self._root.read(reference['path'])
            if hashlib.sha256(index_raw).hexdigest()!=reference['sha256']:_fail('The original source index changed.','SOURCE_MATERIAL_CHANGED')
            index=json.loads(index_raw)
            binding=validate_binding(binding,index)
        except (KeyError,ValueError,TypeError):_fail('The private binding or source index is malformed.')
        manifest,_=directory.read('career.json')
        identity=dict(policy=_digest(policy),binding=policy['binding']['sha256'],readset=policy['readset']['sha256'],
            manifest=hashlib.sha256(manifest).hexdigest(),runtime=opencli_version(),layers=knowledge['layers'])
        return binding,index,readset,identity

    def _project(self,binding,rec):
        record=copy.deepcopy(rec)
        if not isinstance(record,dict):_fail('Select with an explicit current record.','SOURCE_MATERIAL_CONTEXT')
        materials=record.get('materials')
        if materials is not None and not isinstance(materials,dict):_fail('Record materials must be an object.','SOURCE_MATERIAL_CONTEXT')
        links=[r for r in binding['record_links'] if r['posting_id']==record.get('id')]
        if len(links)>1:_fail('Record linkage is ambiguous.')
        for row in links[0]['fields'] if links else []:
            key=row['field'].split('.')[1]
            # A changed field is no longer that imported alias. Leave its
            # explicit current value alone; an unused fallback must not block
            # an argument fast path. A used new path still needs admission.
            if (materials or {}).get(key)!=row['active_value']:continue
            if row['source_literal'] is not None:
                if record.get('materials') is None:record['materials']={}
                record['materials'][key]=row['source_literal']
        return record

    def _check_record_link(self,binding,rec,field,proof):
        link=next((f for row in binding['record_links'] if row['posting_id']==rec.get('id')
                   for f in row['fields'] if f['field']==field and
                   (rec.get('materials') or {}).get(f['field'].split('.')[1])==f['active_value']),None)
        if link:
            expected=next((o for o in binding['origins'] if o['id']==link['origin_id']),None)
            if expected is None or expected['canonical_origin']!=proof['canonical_origin']:
                _fail('The chosen record source no longer resolves to its explicitly linked origin.','SOURCE_MATERIAL_CHANGED')

    def _allowed(self,readset,binding,role,args,request):
        if not isinstance(request,dict) or request.get('op') not in ('is_file','rglob'):_fail('The adapter requested an unsupported host operation.','SOURCE_MATERIAL_SCOPE')
        path=request.get('path');_virtual(path)
        roots=binding['roots'];spec=readset['operations'][role]
        if request['op']=='rglob':
            if set(request)!={'op','path','pattern'}:_fail('Malformed source glob request.','SOURCE_MATERIAL_SCOPE')
            return any(path==_join(roots[q['anchor']]['namespace'],'/'.join(q['parts'])) and request['pattern']==q['pattern'] for q in spec['glob_queries'])
        if set(request)!={'op','path'}:_fail('Malformed source lookup request.','SOURCE_MATERIAL_SCOPE')
        allowed={_join(roots[q['anchor']]['namespace'],'/'.join(q['parts'])) for q in spec['literal_files']}
        for ref in spec['lookup_refs']:
            value=args
            for part in ref.replace('input.','',1).split('.'):
                value=value.get(part) if isinstance(value,dict) else None
            if not value:continue
            # A reference not consumed by the source cannot hold another
            # branch. The compiled source validates it if it is actually used.
            if not isinstance(value,str):continue
            p=PurePosixPath(value)
            if value=='~' or value.startswith('~/'):allowed.add(_join(roots['home']['namespace'],value[2:]))
            elif value.startswith('~'):continue  # No admission for an unbound home; unused references do not hold another branch.
            elif p.is_absolute():allowed.add(str(p))
            else:
                for anchor in ('career','harness','cwd'):allowed.add(_join(roots[anchor]['namespace'],str(p)))
        # This enumerates permitted expressions only. The compiled source chooses
        # their order/branch and requests the next observation.
        return path in allowed

    def _origin(self,binding,origin):
        origins={row['id']:row for row in binding['origins']};canonical=origins[origin['canonical_origin']]
        path=origin['logical_path'];alias=None
        try:
            node=self._root.node(path)
            if origin['id']!=canonical['id']:
                if not stat.S_ISLNK(node.st_mode):_fail('An explicit canonical alias is no longer an actual link.','SOURCE_MATERIAL_CHANGED')
                alias=self._root.link(path)
                target=Path(alias) if Path(alias).is_absolute() else self._root.path/str(PurePosixPath(path).parent)/alias
                # Compare literal association before opening a target. The
                # canonical read below independently rejects linked parents.
                if Path(os.path.normpath(target))!=self._root.path/canonical['logical_path']:
                    _fail('A file link escaped or changed its admitted canonical origin.','SOURCE_MATERIAL_SCOPE')
            elif stat.S_ISLNK(node.st_mode):_fail('An unadmitted file link cannot become a canonical origin.','SOURCE_MATERIAL_SCOPE')
            data,current=self._root.read(canonical['logical_path'])
        except (OSError,RuntimeError) as error:
            raise Refused('SOURCE_MATERIAL_CHANGED','An indexed source file or its exact canonical association is missing or unreadable.') from error
        if not math.isfinite(current['mtime_ns']/1e9):_fail('Source mtime must be finite.')
        entry=dict(path=origin['virtual_path'],canonical=canonical['virtual_path'],logical_path=canonical['logical_path'],
            mtime=current['mtime_ns']/1e9,size=current['size'],sha256=current['sha256'])
        proof=dict(origin=origin['id'],canonical_origin=canonical['id'],logical_path=canonical['logical_path'],
            imported=copy.deepcopy(origin['imported']),current=current,alias=alias)
        return entry,proof,data

    def _lookup(self,binding,index,path):
        normalized=self._checked_virtual(binding,index,path)
        # An unbound anchor is not an empty directory. Construction alone never
        # reaches this method; only the demanded lookup checks admission.
        anchors=[r for r in binding['roots'].values() if _under(normalized,r['namespace'])]
        longest=max((len(r['namespace']) for r in anchors),default=-1)
        if not anchors or any(r['state']!='bound' for r in anchors if len(r['namespace'])==longest):
            _fail('The demanded virtual namespace is unbound.','SOURCE_MATERIAL_SCOPE')
        origin=next((r for r in binding['origins'] if r['virtual_path']==normalized),None)
        if origin:
            entry,proof,_=self._origin(binding,origin);entry['path']=path
            return dict(entry=entry,proof=proof)
        matches=[m for m in binding['mounts'] if _under(normalized,m['virtual_prefix'])]
        caps=[c for c in binding['negative_capabilities'] if _under(normalized,c['virtual_prefix'])]
        if len(matches)>1 or len(caps)>1:_fail('The demanded namespace has ambiguous admission.','SOURCE_MATERIAL_SCOPE')
        if matches:
            original=normalized[len(index['root_namespace']):].lstrip('/')
            if original in index['files']:
                _fail('A positive original file has no admitted active origin.','SOURCE_MATERIAL_SCOPE')
            mapping=matches[0];suffix=normalized[len(mapping['virtual_prefix']):].lstrip('/')
            target=_join(mapping['logical_prefix'],suffix)
            self._directory_proof(mapping['logical_prefix'])
            self._destination_owner(binding,mapping,target)
            # A destination injected by another mapping is never an original file.
            if any(r['logical_path']==target or r['logical_path'].startswith(target+'/') and r['mapping_id']!=mapping['id'] for r in binding['origins']):
                _fail('An overlapping destination belongs to a different original namespace.','SOURCE_MATERIAL_SCOPE')
            kind=self._nonfile(target)
            if kind is None:_fail('A newly appearing file needs explicit forward admission.','SOURCE_MATERIAL_SCOPE')
            return dict(lookup=dict(path=path,kind=kind),proof=dict(mapping_id=mapping['id'],logical_path=target,kind=kind))
        if caps:
            cap=caps[0];suffix=normalized[len(cap['virtual_prefix']):].lstrip('/')
            original=_join(cap['source_prefix'],suffix) if cap['source_prefix'] else suffix
            target=_join(cap['logical_prefix'],suffix)
            self._directory_proof(cap['logical_prefix'])
            parts=PurePosixPath(suffix).parts
            for end in range(1,len(parts)):
                ancestor='/'.join(parts[:end])
                indexed=_join(cap['source_prefix'],ancestor) if cap['source_prefix'] else ancestor
                if indexed in index['directories']:
                    self._directory_proof(_join(cap['logical_prefix'],ancestor))
            kind=self._nonfile(target)
            if original in index['files']:
                if kind is not None:_fail('An indexed original backup file is missing.','SOURCE_MATERIAL_CHANGED')
                raw,current=self._root.read(target)
                if {k:current[k] for k in ('size','sha256')}!=index['files'][original]:_fail('The exact backup copy differs from its original index.','SOURCE_MATERIAL_CHANGED')
                _fail('A positive backup file has no admitted active origin.','SOURCE_MATERIAL_SCOPE')
            expected='directory' if original in index['directories'] else 'absent'
            if kind!=expected:_fail('The exact negative backup observation contradicts the pinned index.','SOURCE_MATERIAL_CHANGED')
            return dict(lookup=dict(path=path,kind=kind),proof=dict(negative_id=cap['id'],original_relative=original,kind=kind))
        _fail('No private admission covers the demanded lookup.','SOURCE_MATERIAL_SCOPE')

    def _checked_virtual(self,binding,index,path):
        normalized=_virtual(path)
        blocked=[_opaque_name(_join(index['root_namespace'],relative)) for relative in index.get('opaque',{})]
        parts=[]
        for part in PurePosixPath(path).parts[1:]:
            if part=='..':
                prefix='/'+ '/'.join(parts)
                observed=self._lookup(binding,index,prefix)
                if observed.get('lookup',{}).get('kind')!='directory':
                    _fail('A parent traversal needs an actually admitted directory.','SOURCE_MATERIAL_SCOPE')
                if parts:parts.pop()
            else:parts.append(part)
            prefix='/'+ '/'.join(parts)
            if any(_under(_opaque_name(prefix),original) for original in blocked):
                _fail('An opaque original path cannot prove a file, directory or absence.','SOURCE_MATERIAL_SCOPE')
        return normalized

    def _directory_proof(self,relative):
        try:fd=self._root.directory(relative)
        except OSError as error:
            raise Refused('SOURCE_MATERIAL_CHANGED','An admitted mapping or backup root is missing, unreadable or linked.') from error
        else:os.close(fd)

    def _destination_owner(self,binding,mapping,target):
        owners=[m for m in binding['mounts'] if _under(target,m['logical_prefix'])]
        longest=max((len(m['logical_prefix']) for m in owners),default=-1)
        owners=[m for m in owners if len(m['logical_prefix'])==longest]
        if len(owners)!=1 or owners[0]['id']!=mapping['id']:
            _fail('Another forward mapping owns this destination subtree.','SOURCE_MATERIAL_SCOPE')

    def _nonfile(self,relative):
        try:node=self._root.node(relative)
        except FileNotFoundError:return 'absent'
        except OSError as error:raise Refused('SOURCE_MATERIAL_SCOPE','An unreadable or linked directory cannot prove absence.') from error
        if stat.S_ISDIR(node.st_mode):return 'directory'
        if stat.S_ISREG(node.st_mode):return None
        _fail('Links and special files cannot prove native absence.','SOURCE_MATERIAL_SCOPE')

    def _glob(self,binding,index,path,pattern,*,entry_reader=None):
        normalized=self._checked_virtual(binding,index,path)
        if any(_under(_opaque_name(_join(index['root_namespace'],relative)),_opaque_name(normalized)) or
               _under(_opaque_name(normalized),_opaque_name(_join(index['root_namespace'],relative))) for relative in index.get('opaque',{})):
            _fail('An opaque original identity prevents complete glob coverage.','SOURCE_MATERIAL_SCOPE')
        matches=[m for m in binding['mounts'] if _under(normalized,m['virtual_prefix']) and pattern in m['glob_patterns']]
        if len(matches)!=1:_fail('The exact source glob is not privately admitted.','SOURCE_MATERIAL_SCOPE')
        mapping=matches[0];suffix=normalized[len(mapping['virtual_prefix']):].lstrip('/')
        logical=_join(mapping['logical_prefix'],suffix);rows=[];proofs=[]
        def walk(relative,virtual):
            self._destination_owner(binding,mapping,relative)
            try:fd=self._root.directory(relative)
            except OSError as error:raise Refused('SOURCE_MATERIAL_SCOPE','The demanded glob root is unreadable or linked.') from error
            try:
                with os.scandir(fd) as listing:items=list(listing)
                directories=[]
                for item in items:
                    info=item.stat(follow_symlinks=False)
                    if stat.S_ISLNK(info.st_mode):_fail('A glob with unproved linked membership remains held.','SOURCE_MATERIAL_SCOPE')
                    if stat.S_ISDIR(info.st_mode):
                        if PurePosixPath(item.name).match(pattern):
                            _fail('A matching directory cannot be represented as a verified file candidate.','SOURCE_MATERIAL_SCOPE')
                        directories.append(item.name)
                    elif PurePosixPath(item.name).match(pattern):
                        observed=(entry_reader(_join(virtual,item.name)) if entry_reader is not None else
                                  self._lookup(binding,index,_join(virtual,item.name)))
                        if 'entry' not in observed:_fail('A glob candidate lacks positive file admission.','SOURCE_MATERIAL_SCOPE')
                        rows.append(observed['entry']);proofs.append(observed['proof'])
                for name in directories:walk(_join(relative,name),_join(virtual,name))
            except OSError as error:
                raise Refused('SOURCE_MATERIAL_CHANGED','The exact glob changed or became unreadable during observation.') from error
            finally:os.close(fd)
        walk(logical,normalized)
        return dict(glob=dict(root=path,pattern=pattern,paths=[r['path'] for r in rows],complete=True),entries=rows,proof=proofs)

    def _recheck(self,evidence):
        binding,index,readset,identity=self._load()
        if identity!=evidence['identity']:_fail('Source policy, private binding or runtime selection changed.','SOURCE_MATERIAL_CHANGED')
        for observation in evidence['observations']:
            request=observation['request']
            actual=(self._lookup(binding,index,request['path']) if request['op']=='is_file' else
                    self._glob(binding,index,request['path'],request['pattern']))
            if actual!=observation['result']:_fail('An exact source lookup or ordered glob changed.','SOURCE_MATERIAL_CHANGED')

    def stage_capability(self,reference):
        """Read an explicitly selected, fully hashed stage-only capability."""
        self._load()
        if (not _keys(reference,'path sha256') or not _hash(reference['sha256']) or
                self._policy['files'].get(reference['path'])!=reference['sha256']):
            _fail('Pin the exact installed stage capability.','SOURCE_STAGE_POLICY')
        directory=_Root(Path(self._adapters.root)/self._policy['adapter'])
        raw,_=directory.read(reference['path'])
        if hashlib.sha256(raw).hexdigest()!=reference['sha256']:_fail('The stage capability changed.','SOURCE_STAGE_CHANGED')
        try:capability=json.loads(raw)
        except ValueError:_fail('The stage capability is malformed.','SOURCE_STAGE_POLICY')
        from site_material_stage import valid_tracking
        if (capability.get('version')!=3 or capability.get('helper')!='plan-material' or
                capability.get('arguments')!=['--helper','plan-material'] or not isinstance(capability.get('readset'),dict) or
                not valid_tracking(capability.get('tracking'))):
            _fail('Native staging requires the gated version-three provenance/readset contract.','SOURCE_STAGE_POLICY')
        return capability

    def capture_stage(self,record,operation,inputs,*,projection):
        """Capture a full plan with a private application-owned projection."""
        from application_materials import _OwnedStageProjection,_STAGE_MARKER
        if type(projection) is not _OwnedStageProjection or projection.marker is not _STAGE_MARKER:
            _fail('Only the preparer can create a stage destination capability.','SOURCE_STAGE_PROJECTION')
        if (not isinstance(inputs,dict) or not isinstance(inputs.get('adir'),str) or
                _virtual(inputs['adir'])!=inputs['adir'] or inputs['adir']=='/' or
                inputs['adir']!=projection.virtual_directory):
            _fail('The first native stage profile requires an explicit owned virtual directory.','SOURCE_STAGE_EXPLICIT_DIRECTORY_REQUIRED')
        return BoundStage(self,record,operation,inputs,projection)

    def select(self,rec,role,inputs,previous=None,*,deferred_paths=()):
        """Run the same data selector until every demanded query is observed."""
        if (role not in ('resume','portfolio') or not isinstance(inputs,dict) or
                set(inputs)-{'resume_arg','generic','resume'}):_fail('Supply explicit material inputs only.','SOURCE_MATERIAL_CONTEXT')
        if not isinstance(deferred_paths,(list,tuple)) or any(not isinstance(p,str) for p in deferred_paths):
            _fail('Deferred record values must be explicit path data.','SOURCE_MATERIAL_CONTEXT')
        binding,index,readset,identity=self._load()
        if role not in self._policy['operations']:_fail('The source operation is not recognized.','SOURCE_MATERIAL_POLICY')
        record=self._project(binding,rec);args=dict(kind=role,record=record,**copy.deepcopy(inputs))
        fs=dict(version=2,readset_sha256=self._policy['readset']['sha256'],
            roots={name:row['namespace'] for name,row in binding['roots'].items()},entries=[],lookup_observations=[])
        observations=[];requests_seen=set()
        for _ in range(256):
            if observations and self._load()[3]!=identity:
                _fail('Policy or binding changed between source demands.','SOURCE_MATERIAL_CHANGED')
            context=dict(filesystem=fs);inventory_digest=_digest(dict(context=context,input=args))
            raw=self._adapters.invoke(self._policy['adapter'],'detail',self._policy['arguments']+
                ['--input',_json(args),'--context',_json(context)],company=self._policy['company'])
            result=raw.get('result',{})
            if not isinstance(result,dict) or result.get('ok') is not True or not isinstance(result.get('data'),dict):
                _fail('The public source policy returned no verified data result.','SOURCE_MATERIAL_RECEIPT')
            data=result['data']
            if (data.get('version')!=1 or data.get('kind')!=role or data.get('inventory_digest')!=inventory_digest or
                    data.get('source')!=readset['sources'][role] or not isinstance(data.get('read_trace'),list)):
                _fail('The source receipt does not match this exact input snapshot.','SOURCE_MATERIAL_RECEIPT')
            if data.get('status')!='needs-observation':break
            requests=data.get('requests')
            if not isinstance(requests,list) or len(requests)!=1:_fail('Observe exactly one source demand at a time.','SOURCE_MATERIAL_RECEIPT')
            request=requests[0]
            if not self._allowed(readset,binding,role,args,request):_fail('The source request is outside its reviewed readset.','SOURCE_MATERIAL_SCOPE')
            if request['op']=='is_file' and request['path'] in deferred_paths:
                raise SourceInputRequired(request['path'])
            key=_json(request)
            if key in requests_seen:_fail('The source repeated an already observed request.','SOURCE_MATERIAL_RECEIPT')
            requests_seen.add(key)
            observed=(self._lookup(binding,index,request['path']) if request['op']=='is_file' else self._glob(binding,index,request['path'],request['pattern']))
            observations.append(dict(request=copy.deepcopy(request),result=observed))
            if 'entry' in observed:fs['entries'].append(observed['entry'])
            elif 'lookup' in observed:fs['lookup_observations'].append(observed['lookup'])
            else:
                for row in observed['entries']:
                    if not any(e['path']==row['path'] for e in fs['entries']):fs['entries'].append(row)
                fs.setdefault('glob_observations',[]).append(observed['glob'])
        else:_fail('Source observation budget exhausted.','SOURCE_MATERIAL_SCOPE')
        if data.get('status') not in ('selected','unavailable'):_fail('The source policy returned an unsupported result.','SOURCE_MATERIAL_RECEIPT')
        selected=None
        if data['status']=='selected':
            origins=[r for r in binding['origins'] if r['logical_path']==data.get('logical_path')]
            if len(origins)!=1:_fail('Selected logical data has no unique private origin.','SOURCE_MATERIAL_RECEIPT')
            entry,proof,_=self._origin(binding,origins[0])
            if (data.get('sha256'),data.get('size'))!=(entry['sha256'],entry['size']):_fail('Selected actual bytes differ from the source snapshot.','SOURCE_MATERIAL_CHANGED')
            if not isinstance(data.get('submission_name'),str) or not data['submission_name']:_fail('A selected source needs its explicit submission name.','SOURCE_MATERIAL_RECEIPT')
            field=('materials.portfolio_pdf' if role=='portfolio' else
                   'materials.resume_pdf' if not inputs.get('resume_arg') and data.get('how')=='materials.resume_pdf' else None)
            self._check_record_link(binding,rec,field,proof)
            selected=dict(logical_path=entry['logical_path'],virtual_path=entry['canonical'],
                          origin=proof['canonical_origin'],initial=origins[0]['imported'],current=proof['current'])
        evidence=dict(version=1,identity=identity,record_digest=_digest(rec),input_digest=_digest(inputs),semantic_input=args,
            observations=observations,result=data,selected=selected)
        self._recheck(evidence)
        if selected:
            _,current=self._root.read(selected['logical_path'])
            if current!=selected['current']:_fail('Selected bytes changed after query verification.','SOURCE_MATERIAL_CHANGED')
        if previous is not None and previous!=evidence:_fail('The prior source selection is stale; a fresh selection is required.','SOURCE_MATERIAL_CHANGED')
        return BoundSource(self,rec,role,inputs,evidence)


class _NativeStageFile:
    """One admitted regular-file FD and its named association, never JSON authority."""
    def __init__(self,owner,logical,entry,alias=None):
        self.owner=owner;self.logical=_relative(logical);self.entry=copy.deepcopy(entry);self.alias=alias
        path=PurePosixPath(logical);directory=owner._root.directory('' if str(path.parent)=='.' else str(path.parent))
        try:self.fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        finally:os.close(directory)
        try:
            self.stable=self._stable(os.fstat(self.fd))
            if not stat.S_ISREG(os.fstat(self.fd).st_mode):_fail('Stage sources must be regular files.','SOURCE_STAGE_CHANGED')
            blocks=[]
            while True:
                block=os.read(self.fd,1024*1024)
                if not block:break
                blocks.append(block)
                if sum(map(len,blocks))>32*1024*1024:_fail('Stage source exceeds the material size limit.','SOURCE_STAGE_CHANGED')
            self.data=b''.join(blocks);self.sha=hashlib.sha256(self.data).hexdigest();self.guard()
            if (self.sha,len(self.data))!=(entry['sha256'],entry['size']):_fail('Source bytes changed during capture.','SOURCE_STAGE_CHANGED')
        except BaseException:
            os.close(self.fd);self.fd=None;raise

    @staticmethod
    def _stable(st):return (st.st_dev,st.st_ino,st.st_mode,st.st_size,st.st_mtime_ns,st.st_ctime_ns,getattr(st,'st_flags',None))
    def guard(self):
        current=os.fstat(self.fd);named=self.owner._root.node(self.logical)
        if self._stable(current)!=self.stable or self._stable(named)!=self.stable:
            _fail('A stage source or named FD association changed.','SOURCE_STAGE_CHANGED')
        if self.alias:
            path,target,device,inode=self.alias;node=self.owner._root.node(path)
            if (not stat.S_ISLNK(node.st_mode) or (node.st_dev,node.st_ino)!=(device,inode) or self.owner._root.link(path)!=target):
                _fail('An admitted stage source alias changed.','SOURCE_STAGE_CHANGED')
    def metadata(self):
        self.guard();st=os.fstat(self.fd)
        if sys.platform!='darwin' or getattr(st,'st_flags',None)!=0 or not hasattr(os,'fchmod') or os.utime not in os.supports_fd:
            _fail('This native stage profile supports zero flags and FD mode/time setters only.','SOURCE_STAGE_METADATA_UNSUPPORTED')
        return dict(profile='macos-fd-zero-v1',mode=stat.S_IMODE(st.st_mode),atime_ns=st.st_atime_ns,mtime_ns=st.st_mtime_ns,flags=0)
    def close(self):
        if self.fd is not None:os.close(self.fd);self.fd=None


class BoundStage:
    """Private stage transaction; only the preparer can provide its projection."""
    def __init__(self,owner,record,operation,inputs,projection):
        self.owner=owner;self.record=copy.deepcopy(record);self.operation=operation;self.inputs=copy.deepcopy(inputs)
        self.projection=projection;self.files={};self.lookups={};self.observations=[];self._evidence=None;self._closed=True
        self._published=None;self._committed_destination=None

    @property
    def evidence(self):return copy.deepcopy(self._evidence)

    def __enter__(self):
        try:
            self.projection.enter(self.owner);self._closed=False;self._capture();return self
        except BaseException:self.__exit__(None,None,None);raise
    def __exit__(self,*unused):
        if self._published is not None:os.close(self._published['fd']);self._published=None
        for value in self.files.values():value.close()
        self.files.clear();self.projection.close();self._closed=True

    def _file(self,path,result):
        entry=result['entry'];logical=entry['logical_path']
        if logical not in self.files:
            alias=None;proof=result.get('proof',{})
            if proof.get('alias'):
                origin=next(o for o in self.binding['origins'] if o['id']==proof['origin'])
                node=self.owner._root.node(origin['logical_path'])
                alias=(origin['logical_path'],proof['alias'],node.st_dev,node.st_ino)
            self.files[logical]=_NativeStageFile(self.owner,logical,entry,alias)
        self.files[logical].guard();return self.files[logical]

    def _lookup(self,path):
        if path in self.lookups:
            result=self.lookups[path]
            if 'entry' in result:self._file(path,result)
            return result
        result=self.projection.observe(path)
        if result is None:result=self.owner._lookup(self.binding,self.index,path)
        self.lookups[path]=copy.deepcopy(result)
        if 'entry' in result:
            file=self._file(path,result)
            self._entries[path]=result['entry']
            self.allowed.add(result['entry']['canonical'])
        elif 'lookup' in result:self._negatives[path]=result['lookup']
        return result

    def _permitted(self,request):
        path=request.get('path')
        if request['op']=='clock':_fail('Default app_dir/clock staging is deferred.','SOURCE_STAGE_EXPLICIT_DIRECTORY_REQUIRED')
        if not isinstance(path,str):_fail('Stage requests need exact virtual paths.','SOURCE_STAGE_SCOPE')
        self.owner._checked_virtual(self.binding,self.index,path)
        if self.projection.contains(path) or path in self.allowed:return
        if request['op']=='resolve' and path in [self.binding['roots'][key]['namespace'] for key in self.readset['canonical_roots']]:return
        probe=dict(op='rglob' if request['op']=='rglob' else 'is_file',path=path)
        if probe['op']=='rglob':probe['pattern']=request.get('pattern')
        if not self.owner._allowed(self.readset,self.binding,self.operation,self.args,probe):
            _fail('Stage query exceeds its source-owned readset.','SOURCE_STAGE_SCOPE')

    def _observe(self,request):
        self._permitted(request);op=request['op'];path=request.get('path')
        if op=='rglob':
            def observed_file(value):return self._lookup(value)
            result=self.owner._glob(self.binding,self.index,path,request['pattern'],entry_reader=observed_file)
            self.fs.setdefault('glob_observations',[]).append(result['glob'])
            self.observations.append(dict(request=request,result=result));return
        if op=='resolve' and path==self.binding['roots']['career']['namespace']:
            row=dict(path=path,canonical=path,kind='directory')
        else:
            observed=self._lookup(path)
            kind='file' if 'entry' in observed else observed['lookup']['kind']
            if op=='is_file':
                self.observations.append(dict(request=request,result=observed));return
            if op=='resolve':
                row=dict(path=path,canonical=observed['entry']['canonical'] if kind=='file' else path,kind=kind)
            elif op in ('read-bytes','copy2-metadata'):
                if kind!='file':_fail('Stage content requires an admitted file.','SOURCE_STAGE_CHANGED')
                file=self._file(path,observed)
                if op=='read-bytes':row=dict(path=path,ref='content-'+str(len(self.effects['contents'])),sha256=file.sha,size=len(file.data))
                else:
                    metadata=file.metadata();ref='metadata-'+str(len(self.effects['metadata']))
                    self.native_metadata[ref]=dict(file=file,values=metadata)
                    row=dict(path=path,ref=ref,digest=_digest(metadata),profile='python-shutil-copy2')
            else:_fail('Unsupported native stage observation.','SOURCE_STAGE_SCOPE')
        target={'resolve':'resolutions','read-bytes':'contents','copy2-metadata':'metadata'}[op]
        self.effects[target].append(row)

    def _capture(self):
        self.binding,self.index,_,self.identity=self.owner._load()
        capability=self.owner.stage_capability(self.projection.plan_ref)
        if self.operation not in capability['operations']:_fail('Unknown stage operation.','SOURCE_STAGE_SCOPE')
        self.readset=capability['readset'];self.allowed=set();self._entries={};self._negatives={};self.native_metadata={}
        self.record=self.owner._project(self.binding,self.record)
        self.args=dict(operation=self.operation,record=self.record,**self.inputs)
        self.fs=dict(version=2,readset_sha256=self.owner._policy['readset']['sha256'],
            roots={key:value['namespace'] for key,value in self.binding['roots'].items()},entries=[],lookup_observations=[])
        self.effects=dict(version=1,resolutions=[],contents=[],metadata=[],clock=None)
        seen=set()
        for _ in range(256):
            self.fs['entries']=list(self._entries.values());self.fs['lookup_observations']=list(self._negatives.values())
            context=dict(filesystem=self.fs,effect_observations=self.effects)
            value=self.owner._adapters.invoke(self.owner._policy['adapter'],'detail',
                ['--helper','plan-material','--input',_json(self.args),'--context',_json(context)],company=self.owner._policy['company'])
            receipt=value.get('result',{});result=receipt.get('data')
            if (receipt.get('ok') is not True or not isinstance(result,dict) or result.get('operation')!=self.operation or
                    result.get('input_digest')!=_digest(self.args) or result.get('context_digest')!=_digest(context) or
                    result.get('scope')!='material-stage-effect-plan'):_fail('The stage receipt differs from its snapshot.','SOURCE_STAGE_RECEIPT')
            if result.get('status')=='planned':
                reads=result.get('record_reads')
                negatives=result.get('record_negative_reads')
                if (not isinstance(reads,list) or not isinstance(negatives,list) or type(result.get('tracking_version')) is not int or
                        result['tracking_version']!=1 or any(ref not in ['record.'+field for field in self.readset['record_fields']] for ref in negatives)):
                    _fail('Stage record provenance observations are missing.','SOURCE_STAGE_RECEIPT')
                materials=self.args['record'].get('materials') or {}
                used={key:value for key,value in materials.items() if 'record.materials.'+key in reads+negatives}
                projected={key:copy.deepcopy(value) for key,value in self.args['record'].items() if key!='materials'}
                if used:projected['materials']=used
                if projected!=self.args['record']:
                    self.args['record']=projected;self.record=projected;continue
                break
            requests=result.get('requests')
            if result.get('status')!='needs-observation' or not isinstance(requests,list) or len(requests)!=1 or 'effects' in result:
                _fail('No incomplete stage prefix may execute.','SOURCE_STAGE_RECEIPT')
            request=requests[0];key=_json(request)
            if key in seen:_fail('Stage repeated an observed request.','SOURCE_STAGE_RECEIPT')
            seen.add(key);self._observe(request)
        else:_fail('Stage observation budget exceeded.','SOURCE_STAGE_SCOPE')
        self.plan=copy.deepcopy(result)
        if (result.get('result',{}).get('path') is None):_fail('The source selected no stage material.','SOURCE_STAGE_UNAVAILABLE')
        self.destination=result['result']['path']
        if not self.projection.is_destination(self.destination):_fail('The stage result is outside its owned application.','SOURCE_STAGE_SCOPE')
        self.projection.bind(self.destination)
        self.output_before=self._lookup(self.destination)
        if self.output_before.get('lookup',{}).get('kind')=='directory':_fail('A raw directory result is not a ready material.','SOURCE_STAGE_DIRECTORY_RESULT')
        self._evidence=dict(version=1,tracking=copy.deepcopy(capability['tracking']),identity=self.identity,record=copy.deepcopy(self.record),inputs=copy.deepcopy(self.inputs),
            operation=self.operation,context=copy.deepcopy(context),plan=self.plan,projection_before=self.projection.snapshot(),
            lookups=copy.deepcopy(self.lookups),files=[dict(logical_path=file.logical,stable=list(file.stable),sha256=file.sha,size=len(file.data)) for file in self.files.values()],
            observations=copy.deepcopy(self.observations))
        self.guard()

    def guard(self):
        if self._closed:_fail('Stage capability is closed.','SOURCE_STAGE_CHANGED')
        if self.owner._load()[3]!=self.identity:_fail('The source stage policy or binding changed.','SOURCE_STAGE_CHANGED')
        self.projection.guard()
        if self._published is not None:
            published=self._published;held=os.fstat(published['fd'])
            directory=self.owner._root.directory(str(PurePosixPath(published['path']).parent))
            try:
                parent=os.fstat(directory)
                named=os.stat(PurePosixPath(published['path']).name,dir_fd=directory,follow_symlinks=False)
            finally:os.close(directory)
            if ((parent.st_dev,parent.st_ino)!=published['parent'] or
                    _NativeStageFile._stable(held)!=published['stable'] or
                    _NativeStageFile._stable(named)!=published['stable']):
                _fail('The published stage object or its named parent changed.','SOURCE_STAGE_CHANGED')
        for file in self.files.values():file.guard()
        for path,result in self.lookups.items():
            if 'entry' in result:continue
            if path==self._committed_destination:continue
            fresh=self.projection.observe(path)
            if fresh is None:fresh=self.owner._lookup(self.binding,self.index,path)
            if fresh!=result:_fail('A stage destination or negative observation changed.','SOURCE_STAGE_CHANGED')
        for observation in self.observations:
            request=observation['request']
            if request['op']=='rglob':
                def cached(path):
                    if path not in self.lookups:_fail('Stage glob membership changed.','SOURCE_STAGE_CHANGED')
                    return self.lookups[path]
                fresh=self.owner._glob(self.binding,self.index,request['path'],request['pattern'],entry_reader=cached)
                if fresh!=observation['result']:_fail('Stage glob order changed.','SOURCE_STAGE_CHANGED')

    def retain_publication(self,fd,path,parent):
        """Retain the verified inode after temporary-link cleanup, until commit."""
        if self._published is not None:_fail('A stage transaction already retained its publication.','SOURCE_STAGE_RECEIPT')
        held=os.dup(fd)
        self._published=dict(fd=held,path=_relative(path),parent=parent,stable=_NativeStageFile._stable(os.fstat(held)))
        self.guard()

    def commit_projection(self,object_reference,digest):
        self.guard()
        after=self.projection.commit(object_reference,digest)
        # Only this successful owned CAS supersedes the exact output's prior
        # absence. Other consumed negatives remain live through the last guard.
        self._committed_destination=self.destination
        self.guard()
        return after

    def publication(self):
        self.guard();effects=self.plan['effects'];copies=[row for row in effects if row['op']=='copy2']
        if any(row['op'] not in ('mkdir','copy2') for row in effects) or len(copies)>1:_fail('Unsupported stage effects.','SOURCE_STAGE_RECEIPT')
        if not copies:
            return None
        copy_effect=copies[0]
        if copy_effect['src']!=self.plan.get('stage_source'):
            _fail('Copy effects differ from the full staging body input.','SOURCE_STAGE_RECEIPT')
        if copy_effect['actual_destination']!=self.destination or copy_effect['destination_argument']!=self.destination:
            _fail('Directory-copy targets cannot become raw returned files.','SOURCE_STAGE_DIRECTORY_RESULT')
        ref=copy_effect['metadata_ref'];native=self.native_metadata.get(ref)
        if native is None:_fail('Stage copy lacks native metadata.','SOURCE_STAGE_RECEIPT')
        file=native['file'];file.guard()
        return dict(data=file.data,sha256=file.sha,metadata=copy.deepcopy(native['values']),source_logical=file.logical)

    def source_path(self):
        """Actual full-body argument, resolved only through observed admission."""
        path=self.plan.get('stage_source')
        if not isinstance(path,str):_fail('The stage helper must report its actual input source.','SOURCE_STAGE_RECEIPT')
        self._permitted(dict(op='is_file',path=path))
        observed=self.lookups.get(path)
        if not isinstance(observed,dict) or 'entry' not in observed:
            _fail('The staging input lacks an actual admitted file observation.','SOURCE_STAGE_RECEIPT')
        file=self._file(path,observed);self.guard()
        return self.owner._root.path/file.logical

    def decorate(self,fd):
        self.guard();publication=self.publication()
        if publication is None:_fail('No-copy plans cannot decorate files.','SOURCE_STAGE_RECEIPT')
        before=os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or getattr(before,'st_flags',None)!=0:_fail('The new stage FD has unsupported metadata.','SOURCE_STAGE_METADATA_UNSUPPORTED')
        metadata=publication['metadata'];os.utime(fd,ns=(metadata['atime_ns'],metadata['mtime_ns']));os.fchmod(fd,metadata['mode'])
        after=os.fstat(fd)
        if ((before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino) or
                (stat.S_IMODE(after.st_mode),after.st_atime_ns,after.st_mtime_ns,getattr(after,'st_flags',None))!=
                (metadata['mode'],metadata['atime_ns'],metadata['mtime_ns'],0)):_fail('Native stage metadata readback differs.','SOURCE_STAGE_METADATA_UNSUPPORTED')
