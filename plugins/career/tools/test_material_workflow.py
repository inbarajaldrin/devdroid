"""Configured material preparation reaches the real CLI and authenticated HTTP."""
import environment
from copy import deepcopy
import json
from pathlib import Path

import pytest

import career
import integrations
from runtime import Refused,read_json,write_json
from test_workflow import system,api
from test_application_materials import generate_choices,dependency_run,TEXT
from test_workflow import Browser,Agents,Text,seed,ready


@pytest.fixture
def selected(system):
    settings=read_json(system.root/'settings.json');settings['resume_mode']='as-is'
    write_json(system.root/'settings.json',settings);system.settings=settings
    rec=system.record('job-one')
    paths={}
    for role in ('portfolio','cover_letter'):
        path=system.root/(role+'.pdf');path.write_bytes(b'%PDF-1.4\n'+role.encode()+b'\n%%EOF\n')
        rec.setdefault('materials',{})[role+'_pdf']=str(path);paths[role]=path
    paths['resume']=Path(settings['resume_pdf'])
    system.save(rec)
    return system,paths


def test_public_prepare_stages_all_roles_without_approval_or_browser_work(selected):
    system,paths=selected;before={role:path.read_bytes() for role,path in paths.items()}
    receipt=system.dispatch('prepare-materials','job-one')
    assert receipt['state']=='ready' and set(receipt['files'])==set(paths)
    rec=system.record('job-one')
    for role,path in paths.items():
        assert Path(rec['materials'][role+'_pdf']).read_bytes()==before[role]==path.read_bytes()
        assert rec['materials']['evidence'][role]['sha256']==receipt['files'][role]['sha256']
        reference=system.adir('job-one')/rec['materials']['prepared'][role]['receipt']
        assert read_json(reference)['posting_id']=='job-one'
    assert rec['status']=='new' and not rec.get('ruling',{}).get('submit_digest')
    assert not system.browser.opened and not system.browser.writes and not system.agents.tasks
    assert not (system.root/'.private/current-requests').exists()


def test_repeat_preparation_keeps_material_digest_and_file_identity(selected):
    system,_=selected
    system.dispatch('prepare-materials','job-one')
    rec=system.record('job-one');before=system.material_digest(rec)
    paths={role:rec['materials'][role+'_pdf'] for role in ('resume','portfolio','cover_letter')}
    system.dispatch('prepare-materials','job-one')
    current=system.record('job-one')
    assert system.material_digest(current)==before
    assert {role:current['materials'][role+'_pdf'] for role in paths}==paths


def test_derived_global_ready_selection_refreshes_without_becoming_an_explicit_record_override(selected):
    system,_=selected;system.dispatch('prepare-materials','job-one',roles=['resume'])
    old=system.record('job-one');before=system.material_digest(old)
    assert old['materials']['prepared']['resume']['source_origin']=='settings.resume_pdf'
    changed=system.root/'updated.pdf';changed.write_bytes(b'%PDF-1.4\nUpdated chosen CV\n%%EOF\n')
    settings=read_json(system.root/'settings.json');settings['resume_pdf']=str(changed)
    write_json(system.root/'settings.json',settings);system.settings=settings
    assert system.material_digest(old)!=before
    system.dispatch('prepare-materials','job-one',roles=['resume'])
    current=system.record('job-one')
    assert Path(current['materials']['resume_pdf']).read_bytes()==changed.read_bytes()
    assert current['materials']['prepared']['resume']['source_path']==str(changed)
    assert current['materials']['prepared']['resume']['source_origin']=='settings.resume_pdf'


def test_explicit_record_source_provenance_survives_repeated_immutable_copy(selected):
    system,paths=selected;rec=system.record('job-one');rec['materials']['resume_pdf']=str(paths['resume']);system.save(rec)
    for _ in range(2):system.dispatch('prepare-materials','job-one',roles=['resume'])
    prepared=system.record('job-one')['materials']['prepared']['resume']
    assert prepared['source_origin']=='record.materials.resume_pdf' and prepared['source_path']==str(paths['resume'])


def test_record_origin_logical_pdf_remains_in_current_material_fingerprint(selected):
    system,paths=selected;rec=system.record('job-one')
    rec['materials']['resume_pdf']=str(paths['resume']);system.save(rec)
    system.dispatch('prepare-materials','job-one',roles=['resume'])
    system.dispatch('pick','job-one',decision='approved');system.dispatch('fill','job-one')
    rec=system.record('job-one');before=system.material_digest(rec)
    from current_requests import CurrentRequests
    requests=CurrentRequests(system.root)
    request_id=requests.issue(system,[requests.snapshot(system,'job-one')],by='phone')['id']
    prepared=Path(rec['materials']['resume_pdf']);unchanged=prepared.read_bytes()
    paths['resume'].write_bytes(b'%PDF-1.4\nChanged original record source\n%%EOF\n')
    assert prepared.read_bytes()==unchanged and system.material_digest(rec)!=before
    with pytest.raises(Refused) as error:requests.validate(system,request_id,'job-one')
    assert error.value.code=='STALE_REQUEST'


@pytest.mark.parametrize('changed',['portfolio','cover_letter','strategy','target'])
def test_current_material_digest_covers_all_selected_files_and_semantic_choices(selected,changed):
    system,paths=selected;rec=system.record('job-one');before=system.material_digest(rec)
    if changed in paths:paths[changed].write_bytes(b'%PDF-1.4\nChanged document\n%%EOF\n')
    elif changed=='strategy':system.settings['resume_strategy']={'instructions':'Use the updated confirmed material.'}
    else:rec['company_info']={'products':'New employer context'}
    assert system.material_digest(rec)!=before


def test_configured_tailoring_without_recipe_is_held_not_old_pdf_reuse(selected):
    system,_=selected;before=deepcopy(system.record('job-one'))
    settings=read_json(system.root/'settings.json');settings['resume_mode']='per-application'
    write_json(system.root/'settings.json',settings)
    receipt=system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert receipt['state']=='held' and receipt['holds'][0]['code']=='MATERIAL_POLICY_UNPROVEN'
    assert system.record('job-one')==before and not system.browser.opened and not system.agents.tasks


def test_cover_only_preparation_does_not_require_a_pdf_or_cv_strategy(selected):
    system,_=selected;settings=read_json(system.root/'settings.json')
    settings.pop('resume_mode');settings.pop('resume_pdf');write_json(system.root/'settings.json',settings)
    receipt=system.dispatch('prepare-materials','job-one',roles=['cover_letter'])
    assert receipt['state']=='ready' and set(receipt['files'])=={'cover_letter'}


def test_cli_and_authenticated_route_use_the_same_saved_choices(selected,api,capsys):
    system,_=selected
    assert career.main(['--home',str(system.root),'prepare-materials','job-one','--roles','resume'])==0
    cli=json.loads(capsys.readouterr().out)
    assert cli['state']=='ready' and cli['roles']==['resume']
    assert api('POST','/postings/job-one/prepare-materials',{'roles':['portfolio']},token='wrong')[0]==401
    assert api('POST','/postings/job-one/prepare-materials',{'roles':['portfolio'],'choices':{}})[0]==400
    status,receipt=api('POST','/postings/job-one/prepare-materials',{'roles':['portfolio']})
    assert status==200 and receipt['state']=='ready' and receipt['roles']==['portfolio']
    assert not system.browser.opened and not system.browser.clicks and not system.agents.tasks


@pytest.mark.parametrize('state',['approved','attempted'])
def test_existing_submit_authority_and_attempts_refuse_material_mutation(selected,state):
    system,_=selected;rec=system.record('job-one')
    if state=='approved':rec['ruling']={'submit_digest':'existing'}
    else:rec['submission']={'attempted_at':'2026-01-01T00:00:00Z'}
    system.save(rec);before=deepcopy(system.record('job-one'))
    with pytest.raises(Refused) as error:system.dispatch('prepare-materials','job-one')
    assert error.value.code in ('APPROVAL_ACTIVE','ALREADY_ATTEMPTED')
    assert system.record('job-one')==before and not system.agents.tasks


def test_public_material_generation_uses_the_configured_role_and_renderer(selected,tmp_path,monkeypatch):
    system,_=selected
    (system.root/'resume').mkdir();(system.root/'resume/source.txt').write_text(TEXT)
    choices,agent,renderer=generate_choices(system,tmp_path)
    settings=read_json(system.root/'settings.json');settings['application_materials']=choices
    write_json(system.root/'settings.json',settings)
    observed=[]
    def execute(argv,**kwargs):
        observed.append(argv)
        return dependency_run(argv,**kwargs)
    monkeypatch.setattr(integrations,'run',execute)
    receipt=system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert receipt['state']=='ready',receipt['holds']
    rec=system.record('job-one');entry=receipt['files']['resume']
    assert entry['mode']=='generated' and entry['content_review_required']
    assert observed[0][-4:]==['--model','fixture-model','--effort','high']
    assert b'/Type /Page' in Path(rec['materials']['resume_pdf']).read_bytes()
    assert rec['materials']['prepared']['resume']['generation']['draft_sha256']==entry['draft_sha256']
    system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert len(observed)==1 and system.record('job-one')['materials']['prepared']['resume']['generation']['draft_sha256']==entry['draft_sha256']
    assert not system.browser.opened and not (system.root/'.private/current-requests').exists()


def test_fill_prepares_explicit_roles_before_open_and_uses_exact_files(selected,monkeypatch):
    system,paths=selected
    system.browser.fields=[dict(name=role,type='file',required=True,value='',material_role=role,
        disposition='profile',scope='application',meaning=role) for role in paths]
    original=system.browser.open
    def opened(*args):
        rec=system.record('job-one')
        assert set(rec['materials']['prepared'])==set(paths)
        assert system.verified_materials(rec)
        return original(*args)
    monkeypatch.setattr(system.browser,'open',opened)
    system.dispatch('pick','job-one',decision='approved')
    system.dispatch('fill','job-one')
    fill=system.fill('job-one')
    assert fill['complete'] and fill['material_digest']==system.material_digest(system.record('job-one'))
    for row in fill['rows']:
        assert row['material_role']==row['name'] and row['verified']
        assert Path(row['value']).read_bytes()==paths[row['material_role']].read_bytes()
        assert row['value']==system.record('job-one')['materials'][row['material_role']+'_pdf']
    assert not system.browser.clicks and not (system.root/'.private/current-requests').exists()


@pytest.mark.parametrize('required',[False,True])
def test_semantic_upload_role_without_a_selected_file_is_optional_or_held(system,required):
    system.browser.fields.append(dict(name='Work sample',type='file',material_role='portfolio',
        required=required,value='',disposition='profile',scope='application',meaning='Work sample'))
    system.dispatch('pick','job-one',decision='approved')
    if required:
        with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
        assert error.value.code=='UPLOAD_REQUIRED' and not system.browser.writes
    else:
        system.dispatch('fill','job-one')
        row=next(row for row in system.fill('job-one')['rows'] if row['name']=='Work sample')
        assert row['value']=='' and not row['missing']
        assert all(write[0]!='Work sample' for write in system.browser.writes)


@pytest.mark.parametrize('reply',['resume',None])
def test_classifier_cannot_replace_an_explicit_document_role(selected,monkeypatch,reply):
    system,paths=selected
    system.browser.fields=[dict(name='Document',type='file',material_role='portfolio',required=True,value='')]
    original=system.agents.task
    def classify(role,context):
        if role=='classifier':return dict(disposition='profile',resume=True,material_role=reply)
        return original(role,context)
    monkeypatch.setattr(system.agents,'task',classify)
    system.dispatch('pick','job-one',decision='approved');system.dispatch('fill','job-one')
    row=system.fill('job-one')['rows'][0]
    assert row['material_role']=='portfolio' and Path(row['value']).read_bytes()==paths['portfolio'].read_bytes()


def test_unproven_tailoring_holds_before_browser_open_or_write(selected):
    system,_=selected
    settings=read_json(system.root/'settings.json');settings['resume_mode']='per-application'
    write_json(system.root/'settings.json',settings)
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code=='MATERIAL_POLICY_UNPROVEN'
    assert not system.browser.opened and not system.browser.writes and not system.agents.tasks


def test_no_selected_document_skips_preparation_entirely(system,monkeypatch):
    settings=read_json(system.root/'settings.json');settings.pop('resume_pdf');write_json(system.root/'settings.json',settings)
    system.browser.fields=[system.browser.fields[0]]
    monkeypatch.setattr(system,'prepare_materials',lambda *a,**kw:pytest.fail('No roles were selected.'))
    system.dispatch('pick','job-one',decision='approved');system.dispatch('fill','job-one')
    assert not system.record('job-one').get('materials',{}).get('prepared')
    assert not (system.adir('job-one')/'materials').exists()


def test_logical_source_changed_during_classification_holds_before_any_field_write(selected,monkeypatch):
    system,paths=selected
    original=system.agents.task
    def classify(role,context):
        result=original(role,context)
        if role=='classifier' and context['field']['name']=='Start date':
            paths['resume'].write_bytes(b'%PDF-1.4\nChanged chosen source\n%%EOF\n')
        return result
    monkeypatch.setattr(system.agents,'task',classify)
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code=='MATERIAL_SOURCE_CHANGED'
    assert not system.browser.writes and not system.browser.clicks


def test_text_only_step_rechecks_selected_documents_after_classification(selected,monkeypatch):
    system,paths=selected
    system.browser.fields=[system.browser.fields[0]]
    original=system.agents.task
    def classify(role,context):
        result=original(role,context)
        if role=='classifier':paths['resume'].write_bytes(b'%PDF-1.4\nChanged selected CV\n%%EOF\n')
        return result
    monkeypatch.setattr(system.agents,'task',classify)
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused) as error:system.dispatch('fill','job-one')
    assert error.value.code=='MATERIAL_SOURCE_CHANGED' and not system.browser.writes


def test_approved_restore_never_reprepares_stale_document(system,monkeypatch):
    ready(system)
    fill,review=system.fill('job-one'),system.review('job-one')
    from workflow import digest
    monkeypatch.setattr(system,'prepare_materials',lambda *a,**kw:pytest.fail('Approved restoration is read-only.'))
    before=deepcopy(system.browser.writes)
    Path(system.settings['resume_pdf']).write_bytes(b'%PDF-1.4\nChanged source\n%%EOF\n')
    with pytest.raises(Refused):system.dispatch('resume-approved','job-one',fill_digest=digest(fill),review_digest=digest(review))
    assert system.browser.writes==before and not system.browser.clicks


def test_generated_proposal_and_actual_current_request_share_prepared_bytes(system,tmp_path,monkeypatch):
    from proposals import propose
    from workflow import Workflow
    import tap_actions,work_requests
    system.browser.fields=system.browser.fields[:2]
    system.dispatch('pick','job-one',decision='approved');system.dispatch('fill','job-one')
    seed(system,'fresh')
    (system.root/'resume').mkdir();(system.root/'resume/source.txt').write_text(TEXT)
    choices,_,_=generate_choices(system,tmp_path)
    settings=read_json(system.root/'settings.json');settings.update(application_materials=choices,review_mode='one_tap')
    settings['roles']['reviewer']={'enabled':False}
    write_json(system.root/'settings.json',settings)
    calls=[]
    def execute(argv,**kwargs):
        calls.append(argv);return dependency_run(argv,**kwargs)
    monkeypatch.setattr(integrations,'run',execute)
    plan=propose(system,'fresh')
    assert plan['state']=='proposed',plan
    rec=system.record('fresh');path=rec['materials']['resume_pdf']
    assert b'/Type /Page' in Path(path).read_bytes() and len(calls)==1
    assert rec['materials']['prepared']['resume']['generation']
    assert not system.active_state('fresh')
    shown=tap_actions.preview(system,['fresh'])
    action=tap_actions.today(system,['fresh'],seen=shown['seen'],dispatcher=lambda *a,**kw:{'ok':True,'state':'queued'})
    browser=Browser();browser.fields=browser.fields[:2]
    actual=Workflow(system.root,posting_id='fresh',browser=browser,agents=system.agents,text=Text())
    from testing.company_cli import company_cli
    factory=lambda pid:actual
    result=work_requests.execute(system.root,action['request_id'],workflow_factory=factory,
        agent_runner=company_cli(system.root,monkeypatch,workflow_factory=factory))
    assert result['state']=='completed',result
    row=next(row for row in actual.fill('fresh')['rows'] if row.get('material_role')=='resume')
    assert row['value']==path and len(calls)==1 and actual.approval_content(actual.fill('fresh'))==plan['approved_content']
    assert browser.clicks==['Submit application']
