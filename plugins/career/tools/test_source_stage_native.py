"""Full source VM -> same preparer/publisher -> native scratch file effects."""
import environment
import copy
import json
import inspect
import os
from pathlib import Path
import shutil
import stat

import pytest

import application_materials as M
from integrations import run as dependency_run
from runtime import Refused,read_json,write_json
from site_adapter_import import Source
from site_material_policy import render_material_policy
from site_port_protocol import prepare_port
from test_source_materials import world
from test_workflow import make_system
from test_site_companies import public_runtime

PDF=b'%PDF-1.4\nNative stage input\n%%EOF\n'
NEW=b'%PDF-1.4\nNew source bytes\n%%EOF\n'
ADIR='/career/applications/job-one'


@pytest.fixture
def native(world,monkeypatch):
    source=world['root'].parent/'source'
    shutil.copyfile(Path(__file__).parent/'fixtures/site-material-policy/stage/apply.py',source/'apply.py')
    model=Source(source);rendered=render_material_policy(model);prepared=prepare_port(model,'application-routing','material-policy',rendered)
    for name,text in prepared['files'].items():(world['site']/name).write_text(text)
    world['policy'].update(rendered['material_resolver'],files=prepared['file_hashes'],
        notes=[dict(path=n,sha256=prepared['file_hashes'][n]) for n in prepared['notes']],
        source_files=prepared['source_files'],proof=prepared['proof'],readset=prepared['material_readset'])
    origin,path=world['admit']('base/cv/file.pdf',PDF);os.chmod(path,0o640)
    os.utime(path,ns=(1700000000000000001,1700001000000000002))
    world['binding']['mounts'].append(dict(id='applications',virtual_prefix='/career/applications',source_prefix='applications',
        logical_prefix='data/applications',lookup=True,glob_patterns=[]))
    world['index']['directories']+=['applications','applications/job-one']
    (world['root']/'.private/backups/import/raw/applications/job-one').mkdir(parents=True)
    world['owner']()
    system=make_system(world['root'])
    choice=dict(mode='source-stage',plan=prepared['material_stage_plan'],operation='pick_submission_resume',
        inputs=dict(adir=ADIR,resume_arg='/career/base/cv/file.pdf',generic=False))
    config=dict(source_policy=copy.deepcopy(world['policy']),resume=choice)
    settings=read_json(system.root/'settings.json');settings['application_materials']=config
    write_json(system.root/'settings.json',settings);system.settings=settings
    monkeypatch.setattr(M,'_source_owner',lambda workflow,config:world['owner']())
    return dict(world=world,system=system,source=path,config=config,origin=origin)


def prepare(native):
    system=native['system'];return M.prepare(system,system.record('job-one'),roles=['resume'])


def test_native_full_vm_to_existing_preparer_publishes_exact_bytes_mode_times_flags(native):
    result=prepare(native)
    assert result['state']=='ready',result['holds']
    entry=M.choose(result,'resume');path=Path(entry['path']);node=path.stat()
    assert path.read_bytes()==PDF and entry['name']=='Fixture_Person_CV_Example_Company.pdf'
    assert (stat.S_IMODE(node.st_mode),node.st_mtime_ns,node.st_flags)==(0o640,1700001000000000002,0)
    ctx=entry['stage_context'];assert [e['op'] for e in ctx['evidence']['plan']['effects']]==['mkdir','copy2']
    assert ctx['projection_after']['revision']==1 and ctx['projection_after']['virtual_destination']==ADIR+'/'+entry['name']
    assert entry['object_policy_digest']==entry['policy_digest']==entry['stage_policy_digest']
    assert native['source'].read_bytes()==PDF
    assert not native['system'].browser.opened and not native['system'].browser.writes


def test_unmapped_virtual_directory_is_not_write_or_absence_authority(native):
    native['config']['resume']['inputs']['adir']='/unmapped/application'
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']=native['config']
    write_json(native['system'].root/'settings.json',settings)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_STAGE_PROJECTION'
    assert not list(native['system'].root.glob('data/applications/job-one/materials/prepared/**/*.pdf'))


def test_raw_projection_json_cannot_authorize_capture(native):
    owner=native['world']['owner']()
    with pytest.raises(Refused) as error:owner.capture_stage({'id':'job-one'},'stage_for_submission',{'adir':ADIR},projection={})
    assert error.value.code=='SOURCE_STAGE_PROJECTION'


def dispatched(native):
    result=native['system'].dispatch('prepare-materials','job-one',roles=['resume'])
    assert result['state']=='ready',result['holds']
    return result


def test_equal_bytes_reuses_owned_object_without_copystat_and_fingerprint_is_readonly(native,monkeypatch):
    first=dispatched(native);old=first['files']['resume'];path=Path(old['path'])
    before=path.stat();os.chmod(native['source'],0o600);os.utime(native['source'],ns=(1600000000000000001,1600000001000000002))
    second=dispatched(native);entry=second['files']['resume']
    assert entry['path']==old['path'] and entry['policy_digest']==old['policy_digest']
    assert [r['op'] for r in entry['stage_context']['evidence']['plan']['effects']]==['mkdir']
    now=path.stat();assert (stat.S_IMODE(now.st_mode),now.st_mtime_ns,now.st_flags)==(stat.S_IMODE(before.st_mode),before.st_mtime_ns,before.st_flags)
    monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('Read-only verification must not publish'))
    record=native['system'].record('job-one')
    assert M.verify(native['system'],record,second,roles=['resume'])['resume']['path']==old['path']
    assert M.stage_fingerprint(native['system'],record,'resume')['projection']['revision']==2


def test_same_canonical_owned_destination_has_no_stage_effects(native):
    first=dispatched(native);old=first['files']['resume'];virtual=ADIR+'/'+old['name']
    settings=read_json(native['system'].root/'settings.json')
    settings['application_materials']['resume']['inputs']['resume_arg']=virtual
    write_json(native['system'].root/'settings.json',settings)
    result=dispatched(native);entry=result['files']['resume']
    assert entry['path']==old['path'] and entry['stage_context']['evidence']['plan']['effects']==[]
    assert entry['stage_context']['evidence']['plan']['result']['source']=='applications/job-one/'+old['name']


def test_staged_virtual_alias_refreshes_from_explicit_original_and_retains_old_object(native):
    first=dispatched(native);old=first['files']['resume'];native['source'].write_bytes(NEW)
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']['resume']['inputs'].pop('resume_arg')
    write_json(native['system'].root/'settings.json',settings)
    record=native['system'].record('job-one');record['materials']['resume_source']='/career/base/cv/file.pdf';native['system'].save(record)
    result=dispatched(native);entry=result['files']['resume']
    assert Path(entry['path']).read_bytes()==NEW and Path(old['path']).read_bytes()==PDF and entry['path']!=old['path']
    assert 'refreshed from materials.resume_source' in entry['stage_context']['evidence']['plan']['result']['how']
    assert entry['stage_context']['evidence']['plan']['result']['source']=='base/cv/file.pdf'
    assert M.verify(native['system'],native['system'].record('job-one'),result,roles=['resume'])


def test_same_path_imported_unprepared_file_holds_without_faking_zero_effect_copy(native):
    # This admitted directory is not the application mapping, so it cannot be
    # used to grant a write namespace through a raw adir string.
    native['config']['resume']['inputs']['adir']='/career/base/cv'
    native['config']['resume']['inputs']['resume_arg']='/career/base/cv/file.pdf'
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']=native['config'];write_json(native['system'].root/'settings.json',settings)
    result=prepare(native);assert result['state']=='held' and not result['files']


def test_unsupported_source_flags_hold_before_immutable_publish(native):
    import stat
    os.chflags(native['source'],stat.UF_NODUMP)
    try:
        result=prepare(native)
        assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_STAGE_METADATA_UNSUPPORTED'
        assert not list(native['system'].root.glob('data/applications/job-one/materials/prepared/**/*.pdf'))
    finally:os.chflags(native['source'],0)


@pytest.mark.parametrize('change',['bytes','metadata','named-path','projection'])
def test_late_source_or_projection_drift_cannot_create_ready_receipt(native,monkeypatch,change):
    original=M._publish;calls=[]
    def drift(*args,**kwargs):
        calls.append(1)
        if change=='bytes':native['source'].write_bytes(NEW)
        elif change=='metadata':os.chmod(native['source'],0o600)
        elif change=='named-path':
            native['source'].rename(native['source'].with_name('retained.pdf'));native['source'].write_bytes(PDF)
        else:
            ledger=native['system'].adir('job-one')/'materials/stage-projections.json'
            write_json(ledger,dict(version=1,application_id='job-one',entries={'unexpected':{}}))
        return original(*args,**kwargs)
    monkeypatch.setattr(M,'_publish',drift)
    result=prepare(native)
    assert calls and result['state']=='held' and not result['files']
    assert not list(native['system'].root.glob('data/applications/job-one/materials/prepared/**/*.pdf'))


@pytest.mark.parametrize('change',['source-bytes','source-metadata','config','semantic-record','owned-object','receipt','projection'])
def test_public_fingerprint_is_stable_readonly_and_invalidates_changed_proof(native,monkeypatch,change):
    receipt=dispatched(native);entry=receipt['files']['resume'];record=native['system'].record('job-one')
    before=M.stage_fingerprint(native['system'],record,'resume')
    record['status']='queued';record['history']=['new ledger entry']
    assert M.stage_fingerprint(native['system'],record,'resume')==before
    monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('Fingerprint never publishes'))
    if change=='source-bytes':native['source'].write_bytes(NEW)
    elif change=='source-metadata':os.chmod(native['source'],0o600)
    elif change=='config':
        settings=read_json(native['system'].root/'settings.json');settings['application_materials']['resume']['inputs']['generic']=True;write_json(native['system'].root/'settings.json',settings)
    elif change=='semantic-record':record['company']='Different company'
    elif change=='owned-object':Path(entry['path']).write_bytes(NEW)
    elif change=='receipt':
        path=Path(receipt['directory'])/'stage-object.json';path.write_bytes(path.read_bytes()+b'\n')
    else:
        ledger=native['system'].adir('job-one')/'materials/stage-projections.json';state=read_json(ledger)
        next(iter(state['entries'].values()))['revision']+=1;write_json(ledger,state)
    with pytest.raises(Refused):M.stage_fingerprint(native['system'],record,'resume')


def test_current_source_policy_mode_remains_distinct_from_stage_mode(native):
    record=native['system'].record('job-one')
    intent=M.stage_fingerprint(native['system'],record,'resume')
    assert intent['state']=='unprepared' and 'projection' not in intent and 'sources' not in intent


@pytest.mark.parametrize('role',['portfolio','cover_letter'])
def test_direct_source_stage_roles_use_same_publisher_without_site_inference(native,role):
    config=native['config'];config[role]=dict(mode='source-stage',plan=config['resume']['plan'],
        operation='stage_for_submission',inputs=dict(adir=ADIR,src='/career/base/cv/file.pdf',kind=role,generic=False))
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']=config;write_json(native['system'].root/'settings.json',settings)
    result=M.prepare(native['system'],native['system'].record('job-one'),roles=[role])
    assert result['state']=='ready',result['holds']
    entry=M.choose(result,role);assert Path(entry['path']).read_bytes()==PDF
    assert role=='portfolio' and '_Portfolio_' in entry['name'] or role=='cover_letter' and '_Cover_Letter_' in entry['name']


@pytest.mark.parametrize('change',['active-selection','strategy','policy'])
def test_saved_fingerprint_binds_active_selection_and_current_material_policy(native,change):
    result=dispatched(native);record=native['system'].record('job-one')
    if change=='active-selection':record['materials']['resume_pdf']=str(native['source'])
    else:
        settings=read_json(native['system'].root/'settings.json')
        if change=='strategy':settings['resume_strategy']={'strategy':'as-is','instructions':'New constraints','update_resume':True}
        else:settings['application_materials']['policies']={'resume':{'enabled':False}}
        write_json(native['system'].root/'settings.json',settings)
    with pytest.raises(Refused):M.stage_fingerprint(native['system'],record,'resume')


def test_eexist_collision_never_decorates_existing_object(native,monkeypatch):
    original=M._publish;seen=[]
    def collide(parent,attempt,role,policy_digest,name,data,**kwargs):
        target=parent/'prepared'/role/policy_digest/M._sha(data)/name;target.parent.mkdir(parents=True)
        target.write_bytes(data);os.chmod(target,0o600);seen.append(target)
        return original(parent,attempt,role,policy_digest,name,data,**kwargs)
    monkeypatch.setattr(M,'_publish',collide)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_COLLISION'
    assert stat.S_IMODE(seen[0].stat().st_mode)==0o600 and seen[0].read_bytes()==PDF
    assert not (native['system'].adir('job-one')/'materials/stage-projections.json').exists()


def test_raw_directory_return_is_held_before_publication(native,monkeypatch):
    target=native['system'].adir('job-one')/'Fixture_Person_CV_Example_Company.pdf';target.mkdir(parents=True)
    monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('A directory return must not publish'))
    result=prepare(native)
    assert result['state']=='held' and not result['files']
    assert not list((target).iterdir())


def test_default_directory_profile_is_explicitly_deferred(native):
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']['resume']['inputs']['adir']=None
    write_json(native['system'].root/'settings.json',settings)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_CONFIG'


def test_nonregular_or_malformed_projection_state_is_a_typed_hold(native):
    dispatched(native)
    ledger=native['system'].adir('job-one')/'materials/stage-projections.json';ledger.write_text('not json')
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_STAGE_PROJECTION'


@pytest.mark.parametrize('policy',[{'enabled':True},{'enabled':True,'reject_names':['Unrelated.pdf']}])
def test_enabled_policy_verifies_and_reuses_the_same_owned_object(native,policy):
    settings=read_json(native['system'].root/'settings.json')
    settings['application_materials']['policies']={'resume':policy}
    write_json(native['system'].root/'settings.json',settings)
    first=dispatched(native);record=native['system'].record('job-one');entry=first['files']['resume']
    assert M.verify(native['system'],record,first,roles=['resume'])
    before=Path(entry['path']).stat();fingerprint=M.stage_fingerprint(native['system'],record,'resume')
    second=dispatched(native);new=second['files']['resume'];after=Path(new['path']).stat()
    assert new['path']==entry['path'] and new['policy_digest']==entry['policy_digest']
    assert (before.st_ino,before.st_mode,before.st_mtime_ns,before.st_ctime_ns)==(after.st_ino,after.st_mode,after.st_mtime_ns,after.st_ctime_ns)
    assert [effect['op'] for effect in new['stage_context']['evidence']['plan']['effects']]==['mkdir']
    assert M.verify(native['system'],native['system'].record('job-one'),second,roles=['resume'])
    assert M.stage_fingerprint(native['system'],native['system'].record('job-one'),'resume')['projection']['revision']==fingerprint['projection']['revision']+1


def test_a_new_allowed_policy_can_reprepare_an_owned_stage_object(native):
    first=dispatched(native);old=first['files']['resume']
    settings=read_json(native['system'].root/'settings.json')
    settings['application_materials']['policies']={'resume':{'enabled':True}}
    write_json(native['system'].root/'settings.json',settings)
    second=dispatched(native)
    assert second['files']['resume']['path']==old['path']
    assert second['files']['resume']['policy_digest']==old['policy_digest']
    assert M.verify(native['system'],native['system'].record('job-one'),second,roles=['resume'])


def test_historical_alias_does_not_require_an_unread_original_for_owned_same_path(native):
    first=dispatched(native);old=first['files']['resume'];native['source'].unlink()
    settings=read_json(native['system'].root/'settings.json')
    settings['application_materials']['resume']['inputs'].pop('resume_arg')
    settings['application_materials']['policies']={'resume':{'enabled':True}}
    write_json(native['system'].root/'settings.json',settings)
    second=dispatched(native)
    assert second['files']['resume']['path']==old['path']
    assert second['files']['resume']['stage_context']['evidence']['plan']['effects']==[]
    assert M.verify(native['system'],native['system'].record('job-one'),second,roles=['resume'])


@pytest.mark.parametrize('constraint',['name','distinct'])
def test_stage_owned_alias_support_does_not_waive_material_constraints(native,constraint):
    policy={'enabled':True}
    if constraint=='name':policy['reject_names']=['Fixture_Person_CV_Example_Company.pdf']
    else:
        policy['distinct_from']=['resume_source']
        rec=native['system'].record('job-one');rec.setdefault('materials',{})['resume_source']=str(native['source']);native['system'].save(rec)
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']['policies']={'resume':policy}
    write_json(native['system'].root/'settings.json',settings)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_POLICY'


def test_final_owned_object_read_cannot_hide_a_source_change(native,monkeypatch):
    dispatched(native);record=native['system'].record('job-one');original=M._OwnedStageProjection._owned;changed=[]
    def drift(self,row):
        if self.readonly and not changed:native['source'].write_bytes(NEW);changed.append(True)
        return original(self,row)
    monkeypatch.setattr(M._OwnedStageProjection,'_owned',drift)
    with pytest.raises(Refused) as error:M.stage_fingerprint(native['system'],record,'resume')
    assert changed and error.value.code=='SOURCE_STAGE_CHANGED'


def test_current_no_copy_source_keeps_its_own_exclusion_policy(native):
    world=native['world'];system=native['system']
    _,second_source=world['admit']('base/cv/second.pdf',PDF);world['owner']()
    settings=read_json(system.root/'settings.json')
    settings['application_materials']['source_policy']=copy.deepcopy(world['policy'])
    write_json(system.root/'settings.json',settings);dispatched(native)
    settings=read_json(system.root/'settings.json')
    settings['application_materials']['resume']['inputs']['resume_arg']='/career/base/cv/second.pdf'
    settings['application_materials']['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    write_json(system.root/'settings.json',settings)
    rec=system.record('job-one');rec['materials']['resume_source']=str(second_source);system.save(rec)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_POLICY'


def test_alias_uses_only_the_origin_body_that_passed_validation(native,monkeypatch):
    settings=read_json(native['system'].root/'settings.json')
    settings['application_materials']['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    write_json(native['system'].root/'settings.json',settings)
    first=dispatched(native);record=native['system'].record('job-one')
    record['materials']['resume_source']=str(native['source'])
    origin=native['system'].root/first['files']['resume']['stage_context']['object_receipt']['receipt']
    raw=origin.read_bytes();validate=M._owned_stage_object;changed=[]
    def drift(*args,**kwargs):
        validated=validate(*args,**kwargs)
        if inspect.currentframe().f_back.f_code.co_name=='_stage_origin_alias' and not changed:
            body=json.loads(origin.read_bytes());evidence=body['policy']['stage']
            copied=next(effect for effect in evidence['plan']['effects'] if effect['op']=='copy2')
            evidence['lookups'][copied['src']]['entry']['logical_path']='resume/legacy/changed-unverified.pdf'
            write_json(origin,body);changed.append(True)
        return validated
    monkeypatch.setattr(M,'_owned_stage_object',drift)
    try:
        with pytest.raises(Refused) as error:M.verify(native['system'],record,first,roles=['resume'])
        assert error.value.code=='MATERIAL_POLICY' and changed
    finally:origin.write_bytes(raw)


@pytest.mark.parametrize('version',[1,2])
def test_old_data_capability_cannot_supply_native_provenance(native,version):
    reference=native['config']['resume']['plan'];world=native['world']
    path=world['site']/reference['path'];value=json.loads(path.read_text());value['version']=version
    value.pop('tracking')
    if version==1:value.pop('readset')
    raw=json.dumps(value);path.write_text(raw);digest=M._sha(raw.encode())
    world['policy']['files'][reference['path']]=digest
    with pytest.raises(Refused) as error:world['owner']().stage_capability(dict(path=reference['path'],sha256=digest))
    assert error.value.code=='SOURCE_STAGE_POLICY'


@pytest.mark.parametrize('when', ['subdirectory-after-link', 'target-before-receipt'])
def test_publication_named_object_drift_must_hold_before_committing_ready_metadata(native, monkeypatch, when):
    target_box = {}
    mutated = []
    original_publish = M._publish

    def published(parent, attempt, role, policy_digest, name, data, **kwargs):
        target_box['path'] = parent / 'prepared' / role / policy_digest / M._sha(data) / name
        target_box['data'] = data
        return original_publish(parent, attempt, role, policy_digest, name, data, **kwargs)
    monkeypatch.setattr(M, '_publish', published)
    if when == 'subdirectory-after-link':
        link = os.link

        def linked(*args, **kwargs):
            result = link(*args, **kwargs)
            if kwargs.get('dst_dir_fd') is not None and (not mutated):
                path = target_box['path']
                retained = path.parent.with_name(path.parent.name + '-retained')
                path.parent.rename(retained)
                path.parent.mkdir()
                path.write_bytes(target_box['data'])
                os.chmod(path, 384)
                mutated.append(path)
            return result
        monkeypatch.setattr(os, 'link', linked)
    else:
        write_object = M._write_stage_object

        def changed(directory, body, root):
            path = Path(body['object']['path'])
            path.rename(path.with_name(path.name + '.retained'))
            path.write_bytes(target_box['data'])
            os.chmod(path, 384)
            mutated.append(path)
            return write_object(directory, body, root)
        monkeypatch.setattr(M, '_write_stage_object', changed)
    result = prepare(native)
    assert mutated
    if result['state'] == 'held':
        assert not result['files']
        return
    entry = result['files']['resume']
    metadata = entry['stage_context']['object_receipt']['file']['metadata']
    actual = Path(entry['path']).stat()
    assert stat.S_IMODE(actual.st_mode) == 384 and metadata['mode'] == 416
    print('FALSE_READY_STAGE_METADATA', when, {'path': entry['path'], 'actual_mode': stat.S_IMODE(actual.st_mode), 'claimed_mode': metadata['mode']})
    assert False, 'Stage preparation committed ready/projection metadata for a replaced named output or ancestor'


def test_saved_stage_fingerprint_rechecks_negative_source_under_destination_directory(native):
    system = native['system']
    world = native['world']
    name = 'Fixture_Person_CV_Example_Company.pdf'
    world['admit']('base/cv/' + name, PDF)
    world['owner']()
    settings = read_json(system.root / 'settings.json')
    settings['application_materials']['source_policy'] = copy.deepcopy(world['policy'])
    settings['application_materials']['resume']['inputs'].pop('resume_arg')
    write_json(system.root / 'settings.json', settings)
    original = ADIR + '/fresh-original.pdf'
    rec = system.record('job-one')
    rec['materials'] = {'resume_pdf': '/career/base/cv/' + name, 'resume_source': original}
    system.save(rec)
    prepared = dispatched(native)
    record = system.record('job-one')
    lookups = prepared['files']['resume']['stage_context']['evidence']['lookups']
    assert lookups[original]['lookup']['kind'] == 'absent'
    assert original != prepared['files']['resume']['stage_context']['projection_after']['virtual_destination']
    M.stage_fingerprint(system, record, 'resume')
    injected = system.adir('job-one') / 'fresh-original.pdf'
    injected.write_bytes(PDF)
    owner = world['owner']()
    binding, index, _, _ = owner._load()
    with pytest.raises(Refused):
        owner._lookup(binding, index, original)
    with pytest.raises(Refused):
        M.stage_fingerprint(system, record, 'resume')


@pytest.mark.parametrize('initial', [None, {}])
def test_newly_supplied_original_is_not_lost_by_empty_record_read_tracking(native, initial):
    n = native
    w = n['world']
    s = n['system']
    name = 'Fixture_Person_CV_Example_Company.pdf'
    w['admit']('base/cv/flavors/' + name, PDF)
    w['admit']('base/cv/new-original.pdf', NEW)
    w['owner']()
    n['config']['source_policy'] = copy.deepcopy(w['policy'])
    n['config']['resume']['inputs'].pop('resume_arg')
    settings = read_json(s.root / 'settings.json')
    settings['application_materials'] = n['config']
    write_json(s.root / 'settings.json', settings)
    s.settings = settings
    rec = s.record('job-one')
    if initial is None:
        rec.pop('materials', None)
    else:
        rec['materials'] = initial
    s.save(rec)
    first = s.dispatch('prepare-materials', 'job-one', roles=['resume'])
    assert first['state'] == 'ready', first
    assert first['files']['resume']['stage_context']['evidence']['plan']['record_reads'] == ['record.materials']
    before = M.stage_fingerprint(s, s.record('job-one'), 'resume')
    rec = s.record('job-one')
    rec['materials']['resume_source'] = '/career/base/cv/new-original.pdf'
    s.save(rec)
    with pytest.raises(Refused):
        M.stage_fingerprint(s, s.record('job-one'), 'resume')
