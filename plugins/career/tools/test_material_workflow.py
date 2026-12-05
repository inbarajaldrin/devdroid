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
