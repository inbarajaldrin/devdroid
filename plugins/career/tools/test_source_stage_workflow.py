"""Saved native stage decisions enter the real material/current-request digest."""
import environment
import copy
import hashlib
from pathlib import Path

import pytest

import application_materials as M
import workflow as W
from current_requests import CurrentRequests
from runtime import Refused, read_json, write_json
from site_adapters import SiteAdapters
from source_materials import SourceMaterials
from test_source_stage_native import native, PDF, NEW, ADIR
from test_source_materials import world
from test_site_companies import public_runtime


def payloads(monkeypatch):
    observed=[];actual=W.digest
    def capture(value):
        if isinstance(value,list) and value and value[0]==W.DRAFT_CONTRACT:
            observed.append(copy.deepcopy(value))
        return actual(value)
    monkeypatch.setattr(W,'digest',capture)
    return observed


def settings(native,config):
    system=native['system'];value=read_json(system.root/'settings.json')
    value['application_materials']=copy.deepcopy(config)
    write_json(system.root/'settings.json',value);system.settings=value


def files(path):
    return {str(file.relative_to(path)):(hashlib.sha256(file.read_bytes()).hexdigest(),
        file.stat().st_ino,file.stat().st_mode,file.stat().st_mtime_ns,file.stat().st_ctime_ns)
        for file in path.rglob('*') if file.is_file()}


def prepare(native,roles=None):
    system=native['system']
    result=system.prepare_materials(system.record('job-one'),roles=roles or ['resume'])
    assert result['state']=='ready',result['holds']
    return result


def request(native):
    system=native['system'];prepare(native)
    system.dispatch('pick','job-one',decision='approved')
    system.dispatch('fill','job-one')
    assert system.fill('job-one')['complete']
    requests=CurrentRequests(system.root)
    shown=requests.snapshot(system,'job-one')
    issued=requests.issue(system,[shown],by='web')
    requests.validate(system,issued['id'],'job-one')
    return requests,issued


def test_actual_public_stage_prepare_fill_and_request_share_a_readonly_saved_decision(native,monkeypatch):
    system=native['system'];observed=payloads(monkeypatch)
    requests,issued=request(native);record=system.record('job-one')
    prepared=record['materials']['prepared']['resume'];material_dir=system.adir('job-one')/'materials'
    before=files(material_dir)
    assert any(kind=='file' and value==prepared['path'] for name,value,kind in system.browser.writes)
    assert not system.browser.clicks
    def refuse(*args,**kwargs):pytest.fail('Digest verification must not plan, select or publish material.')
    monkeypatch.setattr(M,'prepare',refuse);monkeypatch.setattr(M,'_publish',refuse)
    monkeypatch.setattr(SourceMaterials,'capture_stage',refuse)
    monkeypatch.setattr(SourceMaterials,'select',refuse)
    monkeypatch.setattr(SiteAdapters,'invoke',refuse)
    first=system.material_digest(record)
    assert system.material_digest(record)==first
    assert requests.snapshot(system,'job-one')['material_digest']==first
    requests.validate(system,issued['id'],'job-one')
    assert files(material_dir)==before
    assert observed[-1][3]['source_stages']=={'resume':M.stage_fingerprint(system,record,'resume')}
    assert observed[-1][3]['source_policies']=={}


@pytest.mark.parametrize('role',['resume','portfolio','cover_letter'])
def test_only_explicit_stage_roles_receive_intent_then_owned_proof(native,monkeypatch,role):
    system=native['system'];config=copy.deepcopy(native['config'])
    plan=config.pop('resume')['plan']
    config[role]=dict(mode='source-stage',plan=plan,operation='stage_for_submission',
        inputs=dict(adir=ADIR,src='/career/base/cv/file.pdf',kind=role,generic=False))
    settings(native,config);observed=payloads(monkeypatch)
    system.material_digest(system.record('job-one'))
    intent=observed[-1][3]['source_stages']
    assert set(intent)=={role} and intent[role]['state']=='unprepared'
    assert 'projection' not in intent[role] and 'sources' not in intent[role]
    assert not (system.adir('job-one')/'materials/stage-projections.json').exists()
    prepare(native,[role]);record=system.record('job-one')
    system.material_digest(record)
    assert observed[-1][3]['source_stages']=={role:M.stage_fingerprint(system,record,role)}
    assert observed[-1][3]['source_stages'][role]['projection']['revision']==1


@pytest.mark.parametrize('record',[None,{}])
def test_no_concrete_record_adds_no_stage_fingerprint(native,monkeypatch,record):
    observed=payloads(monkeypatch)
    monkeypatch.setattr(M,'stage_fingerprint',lambda *args:pytest.fail('A stage proof needs a concrete record.'))
    native['system'].material_digest(record)
    assert 'source_stages' not in observed[-1][3]


@pytest.mark.parametrize('change',['bytes','alias','negative','readset','projection'])
def test_current_request_refuses_stage_source_or_proof_drift_without_preparing(native,monkeypatch,change):
    system=native['system'];world=native['world']
    if change=='negative':
        name='Fixture_Person_CV_Example_Company.pdf'
        world['admit']('base/cv/'+name,PDF);world['owner']()
        config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
        config['resume']['inputs'].pop('resume_arg');settings(native,config)
        rec=system.record('job-one');rec['materials']={'resume_pdf':'/career/base/cv/'+name,
            'resume_source':ADIR+'/fresh-original.pdf'};system.save(rec)
    requests,issued=request(native)
    rec=system.record('job-one');target=Path(rec['materials']['resume_pdf'])
    before=(target.read_bytes(),target.stat().st_ino,target.stat().st_mode,target.stat().st_mtime_ns)
    request_before=requests.read(issued['id'])
    if change=='bytes':native['source'].write_bytes(NEW)
    elif change=='alias':
        original=native['source'];retained=original.with_name('retained.pdf')
        original.rename(retained);original.symlink_to(retained.name)
    elif change=='negative':(system.adir('job-one')/'fresh-original.pdf').write_bytes(PDF)
    elif change=='readset':
        path=world['site']/world['policy']['readset']['path'];path.write_bytes(path.read_bytes()+b'\n')
    else:
        path=system.adir('job-one')/'materials/stage-projections.json';ledger=read_json(path)
        next(iter(ledger['entries'].values()))['revision']+=1;write_json(path,ledger)
    def refuse(*args,**kwargs):pytest.fail('Stale current-request validation must not prepare or replay the VM.')
    monkeypatch.setattr(M,'prepare',refuse);monkeypatch.setattr(M,'_publish',refuse)
    monkeypatch.setattr(SourceMaterials,'capture_stage',refuse);monkeypatch.setattr(SiteAdapters,'invoke',refuse)
    with pytest.raises(Refused):requests.validate(system,issued['id'],'job-one')
    assert requests.read(issued['id'])==request_before
    assert (target.read_bytes(),target.stat().st_ino,target.stat().st_mode,target.stat().st_mtime_ns)==before
    assert not system.browser.clicks


@pytest.mark.parametrize('mode',['ready','source-policy'])
def test_other_material_modes_keep_their_existing_digest_payload(native,monkeypatch,mode):
    system=native['system'];config=copy.deepcopy(native['config'])
    config['resume']=({'mode':'ready','source':str(native['source'])} if mode=='ready' else
        {'mode':'source-policy','inputs':{'resume_arg':'/career/base/cv/file.pdf'}})
    settings(native,config);prepare(native);record=system.record('job-one')
    observed=payloads(monkeypatch)
    monkeypatch.setattr(M,'stage_fingerprint',lambda *args:pytest.fail('Ordinary modes do not use stage fingerprints.'))
    result=system.material_digest(record);value=observed[-1]
    assert 'source_stages' not in value[3]
    assert system.material_digest(record)==result
    expected=({'resume':M._select_source(system,record,'resume',config['resume'],config)[1]}
        if mode=='source-policy' else {})
    assert value[3]['source_policies']==expected
