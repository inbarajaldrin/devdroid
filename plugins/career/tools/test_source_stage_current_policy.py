"""Current constraint inputs remain live independently of lazy source AST reads."""
import environment
import copy
from pathlib import Path

import pytest

import application_materials as M
from runtime import Refused, read_json, write_json
from test_source_stage_workflow import native, world, public_runtime, settings, prepare, request
from test_source_stage_native import PDF


@pytest.mark.parametrize('chosen',['origin','equal-source'])
@pytest.mark.parametrize('domain',['physical','virtual'])
def test_current_source_exclusion_is_checked_for_the_saved_full_body_input(native,chosen,domain):
    system=native['system'];config=copy.deepcopy(native['config'])
    config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    source=native['source']
    if chosen=='equal-source':
        _,source=native['world']['admit']('base/cv/equal-source.pdf',PDF)
        native['world']['owner']();config['source_policy']=copy.deepcopy(native['world']['policy'])
    settings(native,config)
    first=prepare(native);old=first['files']['resume']
    if chosen=='equal-source':
        config['resume']['inputs']['resume_arg']='/career/base/cv/equal-source.pdf'
        settings(native,config)
    requests,issued=request(native);record=system.record('job-one')
    prepared=record['materials']['prepared']['resume']
    receipt=read_json(system.adir('job-one')/prepared['receipt']);entry=receipt['files']['resume']
    assert entry['path']==old['path'] and entry['policy_digest']==old['policy_digest']
    assert entry['stage_context']['evidence']['plan']['record_reads']==[]
    assert not any(effect['op']=='copy2' for effect in entry['stage_context']['evidence']['plan']['effects'])
    assert M.verify(system,record,receipt,roles=['resume'])['resume']['path']==old['path']
    before=(Path(old['path']).read_bytes(),copy.deepcopy(requests.read(issued['id'])))
    record['materials']['resume_source']=(str(source) if domain=='physical' else
        '/career/base/cv/'+('file.pdf' if chosen=='origin' else 'equal-source.pdf'))
    system.save(record)
    with pytest.raises(Refused) as error:M.verify(system,record,receipt,roles=['resume'])
    assert error.value.code=='MATERIAL_POLICY'
    with pytest.raises(Refused):requests.validate(system,issued['id'],'job-one')
    assert Path(old['path']).read_bytes()==before[0]
    assert requests.read(issued['id'])==before[1]
    assert not system.browser.clicks


def test_changed_allowed_policy_reference_stales_only_the_existing_request(native):
    system=native['system'];world=native['world']
    _,unrelated=world['admit']('base/cv/unrelated.pdf',PDF);world['owner']()
    config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
    config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);requests,issued=request(native);record=system.record('job-one')
    prepared=record['materials']['prepared']['resume'];receipt=read_json(system.adir('job-one')/prepared['receipt'])
    initial=M.stage_fingerprint(system,record,'resume')
    assert initial['policy_references']=={'resume_source':None}
    record['materials']['resume_source']=str(unrelated);system.save(record)
    assert M.verify(system,record,receipt,roles=['resume'])['resume']['path']==prepared['path']
    current=M.stage_fingerprint(system,record,'resume')
    assert current['policy_references']=={'resume_source':str(unrelated)}
    assert current['stage_policy_digest']==initial['stage_policy_digest']
    with pytest.raises(Refused) as error:requests.validate(system,issued['id'],'job-one')
    assert error.value.code=='STALE_REQUEST'


@pytest.mark.parametrize('policy',[None,{'enabled':False,'distinct_from':['resume_source']},
    {'enabled':True,'distinct_from':[]},{'enabled':True,'reject_names':['Unrelated.pdf']}])
def test_unused_policy_inputs_add_no_fingerprint_key_or_request_hold(native,policy):
    system=native['system'];config=copy.deepcopy(native['config'])
    if policy is not None:config['policies']={'resume':policy}
    settings(native,config);requests,issued=request(native);record=system.record('job-one')
    initial=M.stage_fingerprint(system,record,'resume')
    assert 'policy_references' not in initial
    record['materials']['resume_source']=str(native['source']);system.save(record)
    assert M.stage_fingerprint(system,record,'resume')==initial
    requests.validate(system,issued['id'],'job-one')


@pytest.mark.parametrize('fallback',['ready','global'])
def test_current_resume_fallback_is_shared_with_material_verification(native,fallback):
    system=native['system'];config=copy.deepcopy(native['config']);plan=config.pop('resume')['plan']
    config['portfolio']=dict(mode='source-stage',plan=plan,operation='stage_for_submission',
        inputs=dict(adir='/career/applications/job-one',src='/career/base/cv/file.pdf',kind='portfolio'))
    config['policies']={'portfolio':{'enabled':True,'distinct_from':['resume']}}
    if fallback=='ready':config['resume']={'mode':'ready','source':str(system.root/'resume.pdf')}
    settings(native,config);result=prepare(native,['portfolio']);record=system.record('job-one')
    assert 'resume_pdf' not in record['materials']
    assert M.verify(system,record,result,roles=['portfolio'])
    assert M.stage_fingerprint(system,record,'portfolio')['policy_references']=={'resume':str(system.root/'resume.pdf')}
    if fallback=='ready':
        config['resume']['source']=str(native['source']);settings(native,config)
    else:
        value=read_json(system.root/'settings.json');value['resume_pdf']=str(native['source'])
        write_json(system.root/'settings.json',value);system.settings=value
    with pytest.raises(Refused) as error:M.stage_fingerprint(system,record,'portfolio')
    assert error.value.code=='MATERIAL_POLICY'
    with pytest.raises(Refused):M.verify(system,record,result,roles=['portfolio'])


@pytest.mark.parametrize('references',['resume_source',['unknown'],{'resume_source':True}])
def test_malformed_declared_policy_references_remain_typed_holds(native,references):
    config=copy.deepcopy(native['config']);config['policies']={'resume':{'enabled':True,'distinct_from':references}}
    settings(native,config)
    result=native['system'].prepare_materials(native['system'].record('job-one'),roles=['resume'])
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_POLICY'


@pytest.mark.parametrize('after',[1,2])
def test_policy_io_precedes_the_final_source_freshness_checks(native,monkeypatch,after):
    config=copy.deepcopy(native['config']);config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);prepare(native);system=native['system'];record=system.record('job-one')
    original=M._constraints;calls=[]
    def mutate(*args,**kwargs):
        result=original(*args,**kwargs);calls.append(True)
        if len(calls)==after:native['source'].write_bytes(PDF.replace(b'Native stage input',b'Changed source'))
        return result
    monkeypatch.setattr(M,'_constraints',mutate)
    with pytest.raises(Refused):M.stage_fingerprint(system,record,'resume')
    assert len(calls)>=after


@pytest.mark.parametrize('domain',['physical','virtual'])
def test_prepare_checks_a_declared_same_origin_reference_before_publication(native,monkeypatch,domain):
    config=copy.deepcopy(native['config']);config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);record=native['system'].record('job-one')
    record['materials']={'resume_source':str(native['source']) if domain=='physical' else '/career/base/cv/file.pdf'}
    native['system'].save(record)
    monkeypatch.setattr(M,'_publish',lambda *args,**kwargs:pytest.fail('Excluded input must not publish.'))
    result=M.prepare(native['system'],record,roles=['resume'])
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_POLICY'


@pytest.mark.parametrize('domain',['physical','virtual'])
def test_allowed_policy_origin_is_not_coalesced_by_equal_bytes_and_stays_guarded(native,monkeypatch,domain):
    world=native['world'];system=native['system']
    _,other=world['admit']('base/cv/other.pdf',PDF);world['owner']()
    config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
    config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);record=system.record('job-one')
    raw=str(other) if domain=='physical' else '/career/base/cv/other.pdf'
    record['materials']={'resume_source':raw};system.save(record)
    result=prepare(native);record=system.record('job-one')
    assert M.verify(system,record,result,roles=['resume'])
    assert M.stage_fingerprint(system,record,'resume')['policy_references']=={'resume_source':raw}
    actual=M._constraints;changed=[]
    def mutate(*args,**kwargs):
        value=actual(*args,**kwargs)
        if not changed:other.write_bytes(PDF+b'changed-policy-reference');changed.append(True)
        return value
    monkeypatch.setattr(M,'_constraints',mutate)
    with pytest.raises(Refused):M.stage_fingerprint(system,record,'resume')
    assert changed


@pytest.mark.parametrize('bound',[True,False])
def test_only_explicit_bound_record_links_resolve_relative_policy_aliases(native,monkeypatch,bound):
    world=native['world'];system=native['system']
    world['binding']['record_links']=[dict(posting_id='job-one',fields=[dict(field='materials.resume_source',
        source_literal='/career/base/cv/file.pdf',active_value='legacy-relative.pdf',origin_id=native['origin']['id'] if bound else None)])]
    world['owner']();config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
    config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);record=system.record('job-one');record['materials']={'resume_source':'legacy-relative.pdf'}
    system.save(record);monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('Unproved/excluded aliases must not publish.'))
    result=M.prepare(system,record,roles=['resume'])
    assert result['state']=='held'
    assert result['holds'][0]['code']==('MATERIAL_POLICY' if bound else 'SOURCE_MATERIAL_SCOPE')


def test_unbound_virtual_policy_namespace_is_a_visible_hold(native,monkeypatch):
    config=copy.deepcopy(native['config']);config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);record=native['system'].record('job-one')
    record['materials']={'resume_source':'/old-home/unproved.pdf'};native['system'].save(record)
    monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('Unbound policy namespaces must not publish.'))
    result=M.prepare(native['system'],record,roles=['resume'])
    assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_MATERIAL_SCOPE'


@pytest.mark.parametrize('reference',['resume','resume_source'])
def test_policy_reference_can_use_another_roles_exact_owned_projection(native,reference):
    world=native['world'];system=native['system']
    world['admit']('base/cv/portfolio.pdf',PDF.replace(b'Native stage input',b'Portfolio input'));world['owner']()
    config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
    config['portfolio']=dict(mode='source-stage',plan=config['resume']['plan'],operation='stage_for_submission',
        inputs=dict(adir='/career/applications/job-one',src='/career/base/cv/portfolio.pdf',kind='portfolio'))
    config['policies']={'portfolio':{'enabled':True,'distinct_from':[reference]}}
    settings(native,config);resume=prepare(native)
    if reference=='resume_source':
        record=system.record('job-one')
        record['materials']['resume_source']=resume['files']['resume']['stage_context']['projection_after']['virtual_destination']
        system.save(record)
    result=prepare(native,['portfolio']);record=system.record('job-one')
    assert M.verify(system,record,result,roles=['portfolio'])
    raw=(record['materials']['resume_pdf'] if reference=='resume' else record['materials']['resume_source'])
    assert M.stage_fingerprint(system,record,'portfolio')['policy_references']=={reference:raw}


@pytest.mark.parametrize('consistent',[True,False])
def test_policy_link_literal_and_origin_must_describe_the_same_admitted_source(native,consistent):
    world=native['world'];system=native['system'];other,_=world['admit']('base/cv/other-policy.pdf',PDF)
    literal=other['virtual_path'] if consistent else native['origin']['virtual_path']
    world['binding']['record_links']=[dict(posting_id='job-one',fields=[dict(field='materials.resume_source',
        source_literal=literal,active_value='legacy-relative.pdf',origin_id=other['id'])])]
    world['owner']();config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
    config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);record=system.record('job-one');record['materials']={'resume_source':'legacy-relative.pdf'}
    system.save(record);result=M.prepare(system,record,roles=['resume'])
    if consistent:assert result['state']=='ready',result['holds']
    else:assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_MATERIAL_CHANGED'


@pytest.mark.parametrize('consistent',[True,False])
def test_existing_selector_keeps_the_same_record_origin_association_check(native,consistent):
    world=native['world'];other,_=world['admit']('base/cv/other-policy.pdf',PDF)
    world['binding']['record_links']=[dict(posting_id='job-one',fields=[dict(field='materials.resume_pdf',
        source_literal=other['virtual_path'] if consistent else native['origin']['virtual_path'],
        active_value='legacy-relative.pdf',origin_id=other['id'])])]
    owner=world['owner']();record={'id':'job-one','materials':{'resume_pdf':'legacy-relative.pdf'}}
    if consistent:
        selected=owner.select(record,'resume',{})
        assert selected.read_verified()==PDF and selected.evidence['selected']['origin']==other['id']
    else:
        with pytest.raises(Refused) as error:owner.select(record,'resume',{})
        assert error.value.code=='SOURCE_MATERIAL_CHANGED'


@pytest.mark.parametrize('literal',[None,'base/cv/file.pdf'])
def test_policy_links_without_a_resolved_absolute_literal_remain_visible_holds(native,literal):
    world=native['world'];system=native['system']
    world['binding']['record_links']=[dict(posting_id='job-one',fields=[dict(field='materials.resume_source',
        source_literal=literal,active_value='legacy-relative.pdf',origin_id=native['origin']['id'])])]
    world['owner']();config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
    config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);record=system.record('job-one');record['materials']={'resume_source':'legacy-relative.pdf'}
    system.save(record);result=M.prepare(system,record,roles=['resume'])
    assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_MATERIAL_CHANGED'


def test_literal_alias_is_rechecked_after_policy_io_even_when_linked_origin_is_unchanged(native,monkeypatch):
    world=native['world'];system=native['system'];other,other_path=world['admit']('base/cv/other-policy.pdf',PDF)
    alias,alias_path=world['admit']('base/cv/literal-alias.pdf',PDF)
    alias['canonical_origin']=other['id'];alias_path.unlink();alias_path.symlink_to(other_path.name)
    world['binding']['record_links']=[dict(posting_id='job-one',fields=[dict(field='materials.resume_source',
        source_literal=alias['virtual_path'],active_value='legacy-relative.pdf',origin_id=other['id'])])]
    world['owner']();config=copy.deepcopy(native['config']);config['source_policy']=copy.deepcopy(world['policy'])
    config['policies']={'resume':{'enabled':True,'distinct_from':['resume_source']}}
    settings(native,config);record=system.record('job-one');record['materials']={'resume_source':'legacy-relative.pdf'}
    system.save(record);prepare(native);record=system.record('job-one')
    original=M._constraints;changed=[]
    def replace_alias(*args,**kwargs):
        result=original(*args,**kwargs)
        if not changed:alias_path.unlink();alias_path.symlink_to(native['source'].name);changed.append(True)
        return result
    monkeypatch.setattr(M,'_constraints',replace_alias)
    with pytest.raises(Refused):M.stage_fingerprint(system,record,'resume')
    assert changed and other_path.read_bytes()==PDF
