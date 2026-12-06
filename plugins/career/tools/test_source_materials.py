"""Synthetic host filesystem and actual public-policy tests; no original code."""
import environment
import copy
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from integrations import run as dependency_run
from runtime import Refused
from site_adapter_import import Source
from site_adapters import SiteAdapters
from site_material_policy import render_material_policy
from site_port_protocol import prepare_port
from source_materials import SourceMaterials,validate_binding
from test_site_companies import public_runtime


def encoded(value):return json.dumps(value,sort_keys=True,separators=(',',':')).encode()
def sha(data):return hashlib.sha256(data).hexdigest()

def write_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);raw=encoded(value);path.write_bytes(raw);return dict(path=str(path),sha256=sha(raw))


@pytest.fixture
def world(tmp_path,public_runtime):
    source=tmp_path/'source';shutil.copytree(Path(__file__).parent/'fixtures/site-material-policy',source)
    model=Source(source);rendered=render_material_policy(model);prepared=prepare_port(model,'application-routing','material-policy',rendered)
    clis=tmp_path/'clis';site=clis/'application-routing';site.mkdir(parents=True)
    for name,text in prepared['files'].items():(site/name).write_text(text)
    (site/'package.json').write_text('{"type":"module"}')
    write_json(site/'career.json',dict(version=1,site='application-routing',platform=dict(version=1,commands={},notes=[]),
        companies={'material-policy':dict(version=1,commands={'detail':prepared['command']},notes=prepared['notes'])}))
    root=tmp_path/'home';root.mkdir()
    binding=dict(version=1,id='fixture',provenance=dict(kind='reviewed-import',plan_digest='a'*64,source_index_digest=''),
        source_index={},roots={key:dict(namespace=value,state='bound' if key in ('career','harness') else 'unbound')
            for key,value in dict(career='/career',harness='/career/harness',cwd='/old-cwd',home='/old-home').items()},
        mounts=[dict(id='cv',virtual_prefix='/career/base/cv',source_prefix='base/cv',logical_prefix='resume/legacy',lookup=True,glob_patterns=['*.pdf']),
            dict(id='harness',virtual_prefix='/career/harness/resume',source_prefix='harness/resume',logical_prefix='resume',lookup=True,glob_patterns=[])],
        origins=[],record_links=[],negative_capabilities=[dict(id='old',virtual_prefix='/career',logical_prefix='.private/backups/import/raw',source_prefix='')])
    index=dict(version=1,root_namespace='/career',files={},directories=['','base','base/cv','base/cv/flavors','harness','harness/resume'])
    for path in index['directories']:(root/'.private/backups/import/raw'/path).mkdir(parents=True,exist_ok=True)
    (root/'resume/legacy/flavors').mkdir(parents=True)
    policy=dict(rendered['material_resolver'],files=prepared['file_hashes'],notes=[dict(path=n,sha256=prepared['file_hashes'][n]) for n in prepared['notes']],
        source_files=prepared['source_files'],proof=prepared['proof'],readset=prepared['material_readset'],binding={})
    def admit(original='base/cv/file.pdf',data=b'fixture CV',*,mapping='cv',identity=None):
        mount=next(m for m in binding['mounts'] if m['id']==mapping)
        suffix=original[len(mount['source_prefix']):].lstrip('/')
        logical=mount['logical_prefix']+'/'+suffix
        target=root/logical;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        initial=dict(sha256=sha(data),size=len(data));index['files'][original]=initial
        raw=root/'.private/backups/import/raw'/original;raw.parent.mkdir(parents=True,exist_ok=True);raw.write_bytes(data)
        item=dict(id=identity or 'origin-'+str(len(binding['origins'])),original_relative=original,
            virtual_path='/career/'+original,logical_path=logical,mapping_id=mapping,canonical_origin='',imported=initial)
        item['canonical_origin']=item['id'];binding['origins'].append(item)
        return item,target
    def owner(*,adapters=None):
        reference=write_json(root/'.private/backups/import/source-index.json',index)
        reference['path']='.private/backups/import/source-index.json'
        binding['source_index']=reference;binding['provenance']['source_index_digest']=reference['sha256']
        bound=write_json(root/'.private/material-source-bindings/fixture.json',binding);bound['path']='.private/material-source-bindings/fixture.json'
        policy['binding']=bound
        return SourceMaterials(root,policy,adapters=adapters or SiteAdapters(clis,runner=dependency_run))
    return dict(root=root,binding=binding,index=index,policy=policy,admit=admit,owner=owner,clis=clis,site=site)


def choose(world,**inputs):return world['owner']().select({'id':'posting','company':'Fixture'},'resume',inputs)


def test_actual_public_selection_reads_verified_current_bytes_and_returns_copies(world):
    origin,path=world['admit']()
    selected=choose(world,resume_arg='base/cv/file.pdf')
    evidence=selected.evidence
    assert selected.read_verified()==b'fixture CV'
    assert evidence['result']['submission_name']=='Fixture_Person_CV_Fixture.pdf'
    assert evidence['selected']['initial']==origin['imported']
    assert evidence['selected']['current']['sha256']==sha(b'fixture CV')
    assert len(evidence['observations'])==1
    evidence['selected']['current']['sha256']='0'*64
    assert selected.evidence['selected']['current']['sha256']!=evidence['selected']['current']['sha256']
    assert not list((world['root']).glob('data/*'))


def test_current_user_edit_is_fresh_selection_but_invalidates_prior_capture(world):
    _,path=world['admit']();owner=world['owner']();rec={'id':'posting'};inputs={'resume_arg':'base/cv/file.pdf'}
    old=owner.select(rec,'resume',inputs);path.write_bytes(b'updated user CV')
    with pytest.raises(Refused,match='changed|stale'):old.read_verified()
    with pytest.raises(Refused):owner.select(rec,'resume',inputs,previous=old.evidence)
    fresh=owner.select(rec,'resume',inputs)
    assert fresh.read_verified()==b'updated user CV'
    assert fresh.evidence['selected']['initial']['sha256']==sha(b'fixture CV')
    assert fresh.evidence['selected']['current']['sha256']==sha(b'updated user CV')


def test_record_input_uses_declared_reads_without_history_or_other_role_churn(world):
    origin,path=world['admit']()
    record=dict(id='posting',company='Fixture',status='approved',history=['before'],
        materials=dict(resume_pdf='base/cv/file.pdf',resume_source='unused-old-source',portfolio_pdf='other-role',prepared={}))
    owner=world['owner']();projected=owner.record_input(record,'resume')
    assert projected==dict(id='posting',company='Fixture',materials={'resume_pdf':'base/cv/file.pdf'})
    selected=owner.select(projected,'resume',{})
    record.update(status='ready',history=['after'])
    record['materials']['portfolio_pdf']='changed-other-role'
    assert owner.select(owner.record_input(record,'resume'),'resume',{},previous=selected.evidence).read_verified()==b'fixture CV'
    portfolio=owner.record_input(record,'portfolio')
    assert portfolio['materials']=={key:record['materials'][key] for key in ('resume_pdf','resume_source','portfolio_pdf')}
    portfolio['materials']['resume_pdf']='caller-mutation'
    assert record['materials']['resume_pdf']=='base/cv/file.pdf'


@pytest.mark.parametrize('removed',[False,True])
def test_index_v2_retains_original_opaque_identity_after_backup_link_disappears(world,removed):
    world['admit']()
    world['index'].update(version=2,opaque={'opaque-alias.pdf':dict(kind='symlink',target='../outside-original',mode=0o777)})
    link=world['root']/'.private/backups/import/raw/opaque-alias.pdf'
    link.symlink_to('../outside-original')
    if removed:link.unlink()
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/opaque-alias.pdf')
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'
    assert choose(world,resume_arg='/career/base/cv/file.pdf').read_verified()==b'fixture CV'


@pytest.mark.parametrize('component',['opaque-alias.pdf','base/cv/file.pdf','missing-directory'])
def test_parent_normalization_cannot_erase_opaque_file_or_unobserved_directory(world,component):
    world['admit']()
    world['index'].update(version=2,opaque={'opaque-alias.pdf':dict(kind='symlink',target='base/cv/file.pdf',mode=0o777)})
    path='/career/'+component+'/../'+('file.pdf' if component=='base/cv/file.pdf' else 'base/cv/file.pdf')
    with pytest.raises(Refused) as error:choose(world,resume_arg=path)
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


def test_parent_traversal_through_an_admitted_directory_keeps_native_lookup_semantics(world):
    world['admit']()
    selected=choose(world,resume_arg='/career/base/cv/flavors/../file.pdf')
    assert selected.read_verified()==b'fixture CV'


def test_deleted_opaque_glob_member_cannot_make_the_query_complete(world):
    world['admit']('base/cv/flavors/a.pdf')
    world['index'].update(version=2,opaque={'base/cv/flavors/blocked.pdf':dict(kind='symlink',target='../unobserved',mode=0o777)})
    with pytest.raises(Refused) as error:choose(world)
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


@pytest.mark.parametrize('declared,requested',[('Opaque-Alias.PDF','opaque-alias.pdf'),('cafe\u0301.pdf','caf\u00e9.pdf')])
def test_missing_opaque_case_or_unicode_alias_never_certifies_absence(world,declared,requested):
    world['index'].update(version=2,opaque={declared:dict(kind='symlink',target='base/cv/file.pdf',mode=0o777)})
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/'+requested)
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


@pytest.mark.parametrize('change',[
    lambda index:index['opaque']['link'].update(mode=True),
    lambda index:index['opaque']['link'].update(kind='file'),
    lambda index:index['opaque']['link'].update(extra='not-opaque-metadata'),
    lambda index:index['opaque'].update({'../escape':index['opaque'].pop('link')}),
    lambda index:index['directories'].append('link'),
    lambda index:index.update(version=1),
])
def test_opaque_index_requires_versioned_disjoint_original_metadata(world,change):
    world['index'].update(version=2,opaque={'link':dict(kind='symlink',target='../outside',mode=0o777)})
    change(world['index'])
    with pytest.raises(Refused):world['owner']().record_input({'id':'posting'},'resume')


def test_branch_lazy_direct_path_does_not_read_unbound_roots_or_glob(world):
    world['admit']()
    source=choose(world,resume_arg='/career/base/cv/file.pdf')
    assert [r['request'] for r in source.evidence['observations']]==[dict(op='is_file',path='/career/base/cv/file.pdf')]


def test_unbound_relative_fallback_is_scope_hold_not_unavailable(world):
    with pytest.raises(Refused) as error:choose(world,resume_arg='absent.pdf')
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


def test_private_exact_negative_copy_is_not_a_positive_upload_source(world):
    index=world['index'];index['files']['private.pdf']=dict(size=4,sha256=sha(b'data'))
    (world['root']/'.private/backups/import/raw/private.pdf').write_bytes(b'data')
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/private.pdf')
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'
    (world['root']/'.private/backups/import/raw/private.pdf').unlink()
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/private.pdf')
    assert error.value.code=='SOURCE_MATERIAL_CHANGED'


def test_explicit_absent_absolute_is_unavailable_but_positive_or_new_negative_change_holds(world):
    owner=world['owner']();rec={'id':'posting'};inputs={'resume_arg':'/career/missing.pdf'}
    selected=owner.select(rec,'resume',inputs)
    assert selected.evidence['result']['status']=='unavailable'
    (world['root']/'.private/backups/import/raw/missing.pdf').write_bytes(b'unindexed')
    with pytest.raises(Refused):owner.select(rec,'resume',inputs,previous=selected.evidence)


def test_default_glob_uses_complete_native_query_and_rechecks_membership_and_current_mtime(world):
    _,first=world['admit']('base/cv/flavors/a.pdf',b'A')
    _,second=world['admit']('base/cv/flavors/b.pdf',b'B')
    import os
    os.utime(first,ns=(1000000000,1000000000));os.utime(second,ns=(2000000000,2000000000))
    selected=choose(world)
    assert selected.read_verified()==b'B'
    assert selected.evidence['observations'][-1]['request']['op']=='rglob'
    os.utime(first,ns=(3000000000,3000000000))
    with pytest.raises(Refused):selected.read_verified()


@pytest.mark.parametrize('kind',['unowned','directory-link','file-link'])
def test_glob_incomplete_or_linked_membership_holds_instead_of_claiming_complete(world,kind):
    world['admit']('base/cv/flavors/a.pdf')
    directory=world['root']/'resume/legacy/flavors'
    if kind=='unowned':(directory/'new.pdf').write_bytes(b'new')
    else:(directory/'link').symlink_to(world['root'] if kind=='directory-link' else directory/'a.pdf',target_is_directory=kind=='directory-link')
    with pytest.raises(Refused) as error:choose(world)
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


def test_indexed_active_missing_is_not_false_absence(world):
    _,path=world['admit']();path.unlink()
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/base/cv/file.pdf')
    assert error.value.code=='SOURCE_MATERIAL_CHANGED'


def test_destination_overlap_never_fabricates_old_file_or_accepts_equal_hash_ownership(world):
    first,_=world['admit']('base/cv/file.pdf')
    # harness/resume/legacy/file.pdf would resolve to an injected CV destination.
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/harness/resume/legacy/file.pdf')
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'
    other=copy.deepcopy(first);other.update(id='other',original_relative='harness/resume/legacy/file.pdf',
        virtual_path='/career/harness/resume/legacy/file.pdf',mapping_id='harness',canonical_origin='other')
    world['binding']['origins'].append(other);world['index']['files'][other['original_relative']]=other['imported']
    with pytest.raises(Refused):world['owner']().select({'id':'posting'},'resume',{})


def test_record_projection_is_explicit_and_active_field_drift_holds(world):
    origin,_=world['admit']()
    world['binding']['record_links']=[dict(posting_id='posting',fields=[dict(field='materials.resume_pdf',
        source_literal='base/cv/file.pdf',active_value='resume/legacy/file.pdf',origin_id=origin['id'])])]
    owner=world['owner']();record={'id':'posting','materials':{'resume_pdf':'resume/legacy/file.pdf'}}
    selected=owner.select(record,'resume',{})
    assert selected.read_verified()==b'fixture CV'
    assert record['materials']['resume_pdf']=='resume/legacy/file.pdf'
    assert selected.evidence['semantic_input']['record']['materials']['resume_pdf']=='base/cv/file.pdf'
    record['materials']['resume_pdf']='changed.pdf'
    with pytest.raises(Refused):owner.select(record,'resume',{})


def test_canonical_alias_requires_exact_native_link_not_matching_bytes(world):
    target,target_path=world['admit']()
    alias,alias_path=world['admit']('base/cv/alias.pdf')
    alias['canonical_origin']=target['id'];alias_path.unlink();alias_path.symlink_to(target_path.name)
    selected=choose(world,resume_arg='base/cv/alias.pdf')
    assert selected.read_verified()==b'fixture CV'
    alias_path.unlink();alias_path.write_bytes(b'fixture CV')
    with pytest.raises(Refused):selected.read_verified()


@pytest.mark.parametrize('change',['policy','readset','notes','binding','index','runtime-file','manifest'])
def test_captured_selection_rechecks_full_closure_binding_and_index(world,change):
    world['admit']();owner=world['owner']();selected=owner.select({'id':'posting'},'resume',{'resume_arg':'base/cv/file.pdf'})
    targets={'policy':'material-policy.js','readset':'material-readset.json','notes':'MATERIAL_POLICY.md','runtime-file':'material-policy.py','manifest':'career.json'}
    if change in targets:
        path=world['site']/targets[change];path.write_bytes(path.read_bytes()+b'\n')
    else:
        path=world['root']/('.private/material-source-bindings/fixture.json' if change=='binding' else '.private/backups/import/source-index.json')
        path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(Refused):selected.read_verified()


def test_validator_is_pure_and_builder_reusable_and_requires_confirmed_initial_index(world):
    world['admit']();world['owner']()
    assert validate_binding(world['binding'],world['index'])==world['binding']
    altered=copy.deepcopy(world['binding']);altered['origins'][0]['imported']['sha256']='0'*64
    with pytest.raises(Refused):validate_binding(altered,world['index'])
    with pytest.raises(Refused):SourceMaterials(world['root'],world['policy'],adapters=object())


def test_previous_and_bound_read_keep_current_record_and_input_freshness(world):
    world['admit']();owner=world['owner']();record={'id':'posting'};inputs={'resume_arg':'base/cv/file.pdf'}
    selected=owner.select(record,'resume',inputs);record['company']='Changed'
    with pytest.raises(Refused):selected.read_verified()
    record.pop('company');inputs['generic']=True
    with pytest.raises(Refused):selected.read_verified()


def test_final_byte_check_occurs_after_all_policy_and_query_rechecks(world,monkeypatch):
    _,path=world['admit']();owner=world['owner']();selected=owner.select({'id':'posting'},'resume',{'resume_arg':'base/cv/file.pdf'})
    original=owner._recheck;calls=[]
    def mutate_after_final_readback(evidence):
        original(evidence);calls.append(1)
        if len(calls)==2:path.write_bytes(b'late change')
    monkeypatch.setattr(owner,'_recheck',mutate_after_final_readback)
    with pytest.raises(Refused) as error:selected.read_verified()
    assert len(calls)==2 and error.value.code=='SOURCE_MATERIAL_CHANGED'


@pytest.mark.parametrize('kind',['root-parent','file','backup-parent'])
def test_unadmitted_links_never_become_file_or_negative_lookup(world,kind):
    origin,path=world['admit']();root=world['root'];outside=root.parent/'outside';outside.mkdir();(outside/'file.pdf').write_bytes(b'escape')
    if kind=='file':path.unlink();path.symlink_to(outside/'file.pdf');arg='/career/base/cv/file.pdf'
    elif kind=='root-parent':
        shutil.rmtree(path.parent);path.parent.symlink_to(outside,target_is_directory=True);arg='/career/base/cv/file.pdf'
    else:
        raw=root/'.private/backups/import/raw';shutil.rmtree(raw);raw.symlink_to(outside,target_is_directory=True);arg='/career/absent.pdf'
    with pytest.raises(Refused):choose(world,resume_arg=arg)


@pytest.mark.parametrize('kind',['unversioned','provenance','outside-index','outside-negative','wrong-forward','same-destination','wrong-initial','canonical-cycle'])
def test_pure_binding_validator_rejects_unproven_or_conflicting_registry(world,kind):
    world['admit']();world['owner']();value=copy.deepcopy(world['binding'])
    if kind=='unversioned':value.pop('version')
    elif kind=='provenance':value['provenance']['kind']='adapter-supplied'
    elif kind=='outside-index':value['source_index']['path']='settings.json'
    elif kind=='outside-negative':value['negative_capabilities'][0]['logical_prefix']='resume'
    elif kind=='wrong-forward':value['origins'][0]['logical_path']='resume/another.pdf'
    elif kind=='same-destination':
        other=copy.deepcopy(value['origins'][0]);other.update(id='second',canonical_origin='second');value['origins'].append(other)
    elif kind=='wrong-initial':value['origins'][0]['imported']['size']+=1
    else:value['origins'][0]['canonical_origin']='missing'
    with pytest.raises(Refused):validate_binding(value,world['index'])


def test_stock_discovery_cache_cannot_claim_current_callable_policy(world):
    world['admit']();owner=world['owner']();(world['clis'].parent/'cli-manifest.json').write_text('{}')
    with pytest.raises(Refused) as error:owner.select({'id':'posting'},'resume',{'resume_arg':'base/cv/file.pdf'})
    assert error.value.code=='SOURCE_MATERIAL_POLICY'


def test_adapter_demands_are_intersected_with_source_readset_before_any_host_lookup(world):
    world['admit']();owner=world['owner']();api=owner._adapters;invoke=api.invoke
    def forge(*args,**kwargs):
        result=invoke(*args,**kwargs)
        data=result['result']['data']
        if data['status']=='needs-observation':data['requests']=[dict(op='is_file',path='/unadmitted/private.key')]
        return result
    api.invoke=forge
    with pytest.raises(Refused) as error:owner.select({'id':'posting'},'resume',{'resume_arg':'base/cv/file.pdf'})
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


def test_portfolio_exclusion_uses_same_source_command_and_exact_origins(world):
    cv,_=world['admit']();portfolio,_=world['admit']('base/cv/portfolio.pdf',b'portfolio')
    materials={'portfolio_pdf':portfolio['virtual_path'],'resume_pdf':cv['virtual_path']}
    source=world['owner']().select({'id':'posting','materials':materials},'portfolio',{})
    assert source.read_verified()==b'portfolio'
    materials['portfolio_pdf']=cv['virtual_path']
    source=world['owner']().select({'id':'posting','materials':materials},'portfolio',{})
    assert source.evidence['result']['status']=='unavailable'


def test_new_unowned_candidate_is_not_adopted_from_mount_or_equal_bytes(world):
    world['admit']();(world['root']/'resume/legacy/unowned.pdf').write_bytes(b'fixture CV')
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/base/cv/unowned.pdf')
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


@pytest.mark.parametrize('target',['mapping-root','backup-root'])
def test_missing_admitted_root_never_proves_lookup_absence(world,target):
    if target=='mapping-root':
        shutil.rmtree(world['root']/'resume/legacy');arg='/career/base/cv/never.pdf'
    else:
        shutil.rmtree(world['root']/'.private/backups/import/raw');arg='/career/never.pdf'
    with pytest.raises(Refused) as error:choose(world,resume_arg=arg)
    assert error.value.code=='SOURCE_MATERIAL_CHANGED'


def test_empty_nested_other_mapping_cannot_prove_original_namespace_absence(world):
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/harness/resume/legacy/absent.pdf')
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


def test_record_link_cannot_silently_choose_a_different_admitted_origin(world):
    first,_=world['admit']();second,_=world['admit']('base/cv/second.pdf',b'second')
    world['binding']['record_links']=[dict(posting_id='posting',fields=[dict(field='materials.resume_pdf',
        source_literal=first['virtual_path'],active_value='active.pdf',origin_id=second['id'])])]
    with pytest.raises(Refused) as error:world['owner']().select({'id':'posting','materials':{'resume_pdf':'active.pdf'}},'resume',{})
    assert error.value.code=='SOURCE_MATERIAL_CHANGED'


def test_changed_unused_record_alias_does_not_block_explicit_argument_fast_path(world):
    origin,_=world['admit']()
    world['binding']['record_links']=[dict(posting_id='posting',fields=[dict(field='materials.resume_pdf',
        source_literal='base/cv/file.pdf',active_value='resume/legacy/file.pdf',origin_id=origin['id'])])]
    selected=world['owner']().select({'id':'posting','materials':{'resume_pdf':'new-unadmitted-fallback.pdf'}},
        'resume',{'resume_arg':origin['virtual_path']})
    assert selected.read_verified()==b'fixture CV'
    assert len(selected.evidence['observations'])==1


def test_file_path_replaced_during_native_read_is_not_returned_as_current_bytes(world,monkeypatch):
    import source_materials
    import os
    _,path=world['admit']();owner=world['owner']()
    selected=owner.select({'id':'posting'},'resume',{'resume_arg':'base/cv/file.pdf'})
    inode=path.stat().st_ino;read=os.read;changed=[]
    def replace_after_data(fd,size):
        data=read(fd,size)
        if data and os.fstat(fd).st_ino==inode and not changed:
            replacement=path.with_name('replacement');replacement.write_bytes(b'replaced CV');replacement.replace(path);changed.append(1)
        return data
    monkeypatch.setattr(source_materials.os,'read',replace_after_data)
    with pytest.raises(Refused) as error:selected.read_verified()
    assert changed and error.value.code=='SOURCE_MATERIAL_CHANGED'


def test_glob_does_not_silently_drop_directory_matching_the_source_pattern(world):
    (world['root']/'resume/legacy/flavors/not-a-file.pdf').mkdir()
    with pytest.raises(Refused) as error:choose(world)
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'


def test_glob_native_order_breaks_equal_mtime_ties_without_sorting_paths(world):
    import os
    _,second=world['admit']('base/cv/flavors/z.pdf',b'Z')
    _,first=world['admit']('base/cv/flavors/a.pdf',b'A')
    for path in (first,second):os.utime(path,ns=(1000000000,1000000000))
    expected=[p.name for p in first.parent.rglob('*.pdf')]
    chosen=choose(world)
    glob=chosen.evidence['observations'][-1]['result']['glob']
    assert [Path(p).name for p in glob['paths']]==expected
    assert Path(chosen.evidence['selected']['logical_path']).name==expected[0]


def test_glob_candidate_disappearing_during_native_observation_is_typed_hold(world,monkeypatch):
    import contextlib
    import os
    import source_materials
    _,path=world['admit']('base/cv/flavors/a.pdf')
    inode=path.parent.stat().st_ino;scandir=os.scandir;changed=[]
    @contextlib.contextmanager
    def remove_after_enumeration(fd):
        with scandir(fd) as entries:items=list(entries)
        if os.fstat(fd).st_ino==inode and not changed:path.unlink();changed.append(1)
        yield items
    monkeypatch.setattr(source_materials.os,'scandir',remove_after_enumeration)
    with pytest.raises(Refused) as error:choose(world)
    assert changed and error.value.code=='SOURCE_MATERIAL_CHANGED'


def test_partial_backup_missing_indexed_parent_cannot_prove_absence(world):
    world['index']['directories'].append('old-directory')
    with pytest.raises(Refused) as error:choose(world,resume_arg='/career/old-directory/never.pdf')
    assert error.value.code=='SOURCE_MATERIAL_CHANGED'


def test_selected_file_deleted_after_last_query_is_typed_changed_hold(world,monkeypatch):
    _,path=world['admit']();owner=world['owner']();selected=owner.select({'id':'posting'},'resume',{'resume_arg':'base/cv/file.pdf'})
    original=owner._recheck;calls=[]
    def delete_after_final_queries(evidence):
        original(evidence);calls.append(1)
        if len(calls)==2:path.unlink()
    monkeypatch.setattr(owner,'_recheck',delete_after_final_queries)
    with pytest.raises(Refused) as error:selected.read_verified()
    assert len(calls)==2 and error.value.code=='SOURCE_MATERIAL_CHANGED'


@pytest.mark.parametrize('mode',['existing','after-stat'])
def test_native_special_file_refuses_without_waiting_for_a_writer(tmp_path,mode):
    import os
    import subprocess
    import sys
    if mode=='existing':os.mkfifo(tmp_path/'fifo')
    else:(tmp_path/'fifo').write_bytes(b'initial')
    script=tmp_path/'read_fifo.py'
    script.write_text('import sys\nsys.path.insert(0,'+repr(str(Path(__file__).parent))+')\n'
        'import environment\nfrom source_materials import _Root\nfrom runtime import Refused\n'
        'import os\n'
        'native_open=os.open\n'
        'def swap_open(path,flags,*args,**kwargs):\n'
        ' if path=="fifo" and "dir_fd" in kwargs:\n'
        '  os.unlink(path,dir_fd=kwargs["dir_fd"]);os.mkfifo(sys.argv[1]+"/fifo")\n'
        ' return native_open(path,flags,*args,**kwargs)\n'
        +('os.open=swap_open\n' if mode=='after-stat' else '')+
        'try:_Root(sys.argv[1]).read("fifo")\nexcept Refused:pass\nelse:raise AssertionError("not refused")\n')
    result=subprocess.run([sys.executable,'-I',str(script),str(tmp_path)],text=True,capture_output=True,timeout=5)
    assert result.returncode==0,result.stderr


def test_deferred_record_projection_is_requested_only_when_the_source_reads_it(world,monkeypatch):
    from source_materials import SourceInputRequired
    world['admit']()
    owner=world['owner']();value='/career/owned-prepared-fallback.pdf'
    record={'id':'posting','materials':{'resume_pdf':value}}
    # A branch which never reads that record path does not request projection.
    chosen=owner.select(record,'resume',{'resume_arg':'/career/base/cv/file.pdf'},deferred_paths=[value])
    assert chosen.read_verified()==b'fixture CV' and chosen.evidence['selected']['virtual_path']=='/career/base/cv/file.pdf'
    monkeypatch.setattr(owner,'_lookup',lambda *a:pytest.fail('Deferred inputs must be resolved before native lookup.'))
    with pytest.raises(SourceInputRequired) as error:
        owner.select(record,'resume',{},deferred_paths=[value])
    assert error.value.path==value and error.value.code=='SOURCE_MATERIAL_RECORD_INPUT'


def test_observed_record_projection_omits_only_actual_unused_references(world):
    world['admit']();owner=world['owner']()
    record={'id':'posting','company':'Fixture','materials':{'resume_pdf':'unused.pdf'}}
    selected=owner.select(record,'resume',{'resume_arg':'/career/base/cv/file.pdf'})
    assert owner.record_input(record,'resume',observed=selected.evidence)=={'id':'posting','company':'Fixture'}
    record['materials']['resume_pdf']='/career/base/cv/file.pdf'
    used=owner.select(record,'resume',{})
    assert owner.record_input(record,'resume',observed=used.evidence)==record
    with pytest.raises(Refused):owner.record_input(record,'resume',observed=selected.evidence)
    with pytest.raises(Refused):owner.record_input(record,'portfolio',observed=used.evidence)


def test_unused_other_home_reference_cannot_hold_an_explicit_source_argument(world,monkeypatch):
    world['admit']();owner=world['owner']()
    record={'id':'posting','materials':{'resume_pdf':'~old-user/unread.pdf'}}
    chosen=owner.select(record,'resume',{'resume_arg':'/career/base/cv/file.pdf'})
    assert chosen.read_verified()==b'fixture CV'
    assert chosen.evidence['result']['record_reads']==[]
    assert [row['request']['path'] for row in chosen.evidence['observations']]==['/career/base/cv/file.pdf']
    monkeypatch.setattr(owner,'_lookup',lambda *a:pytest.fail('An unbound user home must never become a host lookup.'))
    with pytest.raises(Refused):owner.select(record,'resume',{})


def test_static_validation_cache_still_reads_current_artifact_bytes(world,monkeypatch):
    import source_materials
    world['admit']();owner=world['owner']();original=source_materials.validate_port_artifacts;calls=[]
    def validate(*args,**kwargs):calls.append(1);return original(*args,**kwargs)
    monkeypatch.setattr(source_materials,'validate_port_artifacts',validate)
    owner.record_input({'id':'posting'},'resume');owner.record_input({'id':'posting'},'resume')
    assert len(calls)==1
    path=world['site']/'material-policy.py';path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(Refused):owner.record_input({'id':'posting'},'resume')
    assert len(calls)==1
