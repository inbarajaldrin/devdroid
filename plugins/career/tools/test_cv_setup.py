"""The CV sidecar feeds the existing interview/transaction in disposable homes."""
import environment
import copy
import json
from pathlib import Path

import pytest
import yaml

import cv_documents as CV
import cv_setup as S
import onboarding as O
import onboarding_apply as A
from roles import RoleCatalog
from runtime import Refused, locked, read_json, write_json
from test_application_materials import case, TEXT
from test_cv_documents import tools as document_tools, configured, real_pdf, synthetic_transport


def snapshot(root):
    return {str(path.relative_to(root)):path.read_bytes() for path in root.rglob('*') if path.is_file()}


def interview(workflow, source, *, strategy='as-is'):
    root=workflow.root
    view=O.plan(root)
    view=O.answer(root,'intake_resume',dict(resume=str(source),update_resume=False,convert_latex=False,all_upfront=False),expected_revision=view['revision'])
    A.configure(root,expected_revision=view['revision'],by='web',steps=['intake_resume'])
    for step, values in [('intake_roles',{'roles':['Robotics']}),('intake_companies',{'companies':[]}),
                         ('cv_curation',{'strategy':strategy,'instructions':''})]:
        view=O.answer(root,step,values,expected_revision=view['revision'])
    return view


def confirmed_role(workflow,tmp_path):
    configured(workflow,tmp_path)
    RoleCatalog(workflow.root).configure('drafter',{'app':'synthetic','model':'fixture-model','reasoning_effort':'high'},confirmed=True)


@pytest.fixture
def setup(case,tmp_path):
    workflow,rec,paths=case
    view=interview(workflow,workflow.root/'resume/source.txt')
    return workflow,rec,view


def tool_options(document_tools):
    selected,renderer=document_tools
    return dict(pdf_extractor=selected['pdf']['argv'][0],latex_compiler=selected['latex']['argv'][0],
                resource_roots=selected['latex']['resource_roots'],template=renderer['template']['path'])


def two_file_intake(workflow, tmp_path):
    source = tmp_path/'original.tex'
    source.write_text('\\documentclass{article}\n\\begin{document}\n\\input{parts/work}\n\\end{document}\n')
    companion = tmp_path/'parts/work.tex'
    companion.parent.mkdir()
    companion.write_text(TEXT)
    interview(workflow,source)
    return source, companion


def test_public_two_file_tex_tools_extract_guidance_and_exact_prepared_bytes(case,tmp_path,document_tools,monkeypatch):
    from application_materials import prepare, choose
    from test_cv_documents import select
    workflow,rec,_ = case; root = workflow.root
    source,companion = two_file_intake(workflow,tmp_path)
    originals = {path:path.read_bytes() for path in (source,companion)}
    before = {name:(root/name).read_bytes() for name in ('settings.json','.private/onboarding.json')}
    chosen = S.tools(root,source_files={'parts/work.tex':str(companion)},**tool_options(document_tools))
    toolchain = chosen['result']['toolchain']
    assert toolchain['files']=={'parts/work.tex':str(companion)}
    assert toolchain['source_files']=={'parts/work.tex':dict(selected_path=str(companion),
        path=str(companion.resolve()),sha256=CV.file_hash(companion))}
    extracted = S.extract(root,tools_id=chosen['id'])
    intake = Path(read_json(root/'settings.json')['resume_source'])
    assert extracted['result']['source']['path']==str(intake) and intake!=source
    assert not (intake.parent/'parts/work.tex').exists()
    assert TEXT in extracted['result']['material']['texts']['source.txt']
    assert extracted['result']['source_files'][str(companion)]==CV.file_hash(companion)
    assert len(extracted['result']['builds'])==2  # Actual TeX compiler and PDF extractor.
    guided = S.guidance(root,extraction_id=extracted['id'],tools_id=chosen['id'])
    choice = guided['result']['settings']['application_materials']['resume']
    assert choice['mode']=='ready' and choice['source']==extracted['result']['pdf']['path']
    assert not guided['result']['needed_choices'] and guided['result']['ready'] is False
    assert all((root/name).read_bytes()==data for name,data in before.items())
    monkeypatch.setattr('subprocess.run',lambda *a,**k:pytest.fail('Verification/guidance cannot start a process.'))
    pure_before = snapshot(root)
    for receipt in (chosen,extracted,guided):
        assert S.verify(root,receipt['id'])==receipt
    packet = attach(root,guided=guided)
    assert 'profile_answer' not in packet and snapshot(root)==pure_before
    # Apply the returned choices only in this disposable fixture, through the
    # existing material entrance; no model or second compiler may be needed.
    select(workflow,guided['result'])
    rec['materials'].pop('resume_pdf')
    prepared = prepare(workflow,rec,roles=['resume'])
    entry = choose(prepared,'resume')
    assert Path(entry['path']).read_bytes()==Path(extracted['result']['pdf']['path']).read_bytes()
    assert entry['sha256']==extracted['result']['pdf']['sha256'] and entry['mode']=='ready'
    assert all(path.read_bytes()==data for path,data in originals.items())


@pytest.mark.parametrize('change',['bytes','alias'])
def test_public_dependency_changes_refuse_before_extract_or_pure_attachment(case,tmp_path,document_tools,monkeypatch,change):
    workflow,_,_ = case; root = workflow.root
    _,companion = two_file_intake(workflow,tmp_path)
    selected = companion
    if change=='alias':
        selected = tmp_path/'selected-work.tex'; selected.symlink_to(companion)
    chosen = S.tools(root,source_files={'parts/work.tex':str(selected)},**tool_options(document_tools))
    extracted = S.extract(root,tools_id=chosen['id'])
    guided = S.guidance(root,extraction_id=extracted['id'],tools_id=chosen['id'])
    if change=='bytes':
        companion.write_text(TEXT+' changed')
    else:
        replacement = tmp_path/'other-work.tex'; replacement.write_bytes(companion.read_bytes())
        selected.unlink(); selected.symlink_to(replacement)
    before = snapshot(root)
    monkeypatch.setattr('subprocess.run',lambda *a,**k:pytest.fail('Stale dependencies must hold without execution.'))
    for receipt in (chosen,extracted,guided):
        with pytest.raises(Refused) as error:S.verify(root,receipt['id'])
        assert error.value.code=='CV_SOURCE_CHANGED'
    with pytest.raises(Refused):CV.verify_extraction(extracted['result'])
    with pytest.raises(Refused):attach(root,guided=guided)
    with pytest.raises(Refused):S.extract(root,tools_id=chosen['id'])
    assert snapshot(root)==before


def test_public_tex_does_not_find_undeclared_companion_in_original_parent(case,tmp_path,document_tools):
    workflow,_,_ = case; root = workflow.root
    _,companion = two_file_intake(workflow,tmp_path)
    chosen = S.tools(root,**tool_options(document_tools))
    with pytest.raises(Refused):S.extract(root,tools_id=chosen['id'])
    assert companion.read_text()==TEXT
    failures = [read_json(path) for path in (root/'.private/cv-setup/receipts').glob('*.json')
                if read_json(path).get('state')=='failed']
    assert len(failures)==1 and failures[0]['kind']=='extraction'


def test_tools_recheck_dependency_pins_before_complete_receipt(case,tmp_path,monkeypatch):
    workflow,_,_ = case; root = workflow.root
    companion = tmp_path/'work.tex'; companion.write_text(TEXT)
    original = CV.toolchain_proposal
    def propose(**kwargs):
        result = original(**kwargs)
        companion.write_text(TEXT+' concurrent change')
        return result
    monkeypatch.setattr(CV,'toolchain_proposal',propose)
    monkeypatch.setattr('subprocess.run',lambda *a,**k:pytest.fail('Technical proposals do not execute tools.'))
    settings = (root/'settings.json').read_bytes()
    with pytest.raises(Refused) as error:S.tools(root,source_files={'work.tex':str(companion)})
    assert error.value.code=='CV_SOURCE_CHANGED' and (root/'settings.json').read_bytes()==settings
    stored = list((root/'.private/cv-setup/receipts').glob('*.json'))
    assert len(stored)==1 and read_json(stored[0])['state']=='failed'


def receipts(workflow,tmp_path, *, guidance=True):
    confirmed_role(workflow,tmp_path)
    extracted=S.extract(workflow.root)
    suggested=S.suggest(workflow,extraction_id=extracted['id'])
    guided=S.guidance(workflow.root,extraction_id=extracted['id']) if guidance else None
    return extracted,suggested,guided


def attach(root,suggested=None,guided=None,paths=None,**kwargs):
    return S.attachment(root,suggestion_id=suggested['id'] if suggested else None,guidance_id=guided['id'] if guided else None,
        accepted_paths=[] if paths is None else paths,expected_revision=O.plan(root)['revision'],by='web',
        seen={**({'suggestion':suggested['seen']} if suggested else {}),**({'guidance':guided['seen']} if guided else {})},**kwargs)


@pytest.mark.parametrize('kind',['text','pdf','latex'])
def test_tools_extract_suggest_guidance_then_existing_profile_answer_and_configure(case,tmp_path,document_tools,kind):
    workflow,rec,_=case;root=workflow.root
    source=root/'resume/source.txt'
    if kind=='pdf':source=real_pdf(tmp_path,document_tools)
    if kind=='latex':
        source=tmp_path/'original.tex';source.write_text(CV.latex_document(TEXT,document_tools[1]))
    source_bytes=source.read_bytes()
    view=interview(workflow,source)
    (root/'profile.yml').write_text('work_history:\n- summary: Existing summary\n  employer: Keep employer\n- summary: Keep next item\ncontact:\n  email: keep@example.org\n')
    confirmed_role(workflow,tmp_path)
    before={name:(root/name).read_bytes() for name in ('settings.json','profile.yml','.private/onboarding.json')}
    chosen=S.tools(root,**tool_options(document_tools))
    extracted=S.extract(root,tools_id=chosen['id'])
    suggested=S.suggest(workflow,extraction_id=extracted['id'])
    row=suggested['result']['proposals'][0]
    assert row['current_present'] is True and row['current_value']=='Existing summary'
    assert row['evidence'][0]['source_sha256']==extracted['result']['source']['sha256']
    guided=S.guidance(root,extraction_id=extracted['id'],tools_id=chosen['id'])
    assert guided['result']['ready'] is False and guided['result']['settings']['resume']==extracted['result']['text']['path']
    assert all((root/name).read_bytes()==data for name,data in before.items())
    before=snapshot(root)
    with locked(root):
        packet=attach(root,suggested,guided,['work_history.0.summary'])
        assert S.verify(root,suggested['id'])['seen']==suggested['seen']
    assert snapshot(root)==before
    assert packet['profile_answer']['facts']['work_history'][1]=={'summary':'Keep next item'}
    assert packet['profile_answer']['facts']['work_history'][0]['employer']=='Keep employer'
    view=O.answer(root,'profile',packet['profile_answer'],expected_revision=view['revision'])
    proposal=A.proposal(root,expected_revision=view['revision'],steps=['profile'])
    result=A.configure(root,expected_revision=view['revision'],by='web',steps=['profile'],expected_digest=proposal['digest'])
    assert result['ok'] and source.read_bytes()==source_bytes
    profile=yaml.safe_load((root/'profile.yml').read_text())
    assert 'robot simulation' in profile['work_history'][0]['summary'] and profile['contact']['email']=='keep@example.org'
    assert profile['work_history'][1]=={'summary':'Keep next item'}
    assert O.plan(root)['next_step']=='voice_claims' and len(O.plan(root)['ordered_steps'])==11
    assert not packet['submission_authority'] and not packet['services_started']
    assert not (root/'.private/current-requests').exists()
    assert S.verify(root,extracted['id'])['kind']=='extraction'
    with pytest.raises(Refused):S.verify(root,suggested['id'])


def test_unapplied_intake_is_not_a_silent_default_source(case):
    workflow,_,_=case
    view=O.answer(workflow.root,'intake_resume',dict(resume=str(workflow.root/'resume/source.txt'),update_resume=False,convert_latex=False,all_upfront=False),expected_revision=0)
    with pytest.raises(Refused) as error:S.extract(workflow.root)
    assert error.value.code=='CV_SETUP_SOURCE'
    extracted=S.extract(workflow.root,source=str(workflow.root/'resume/source.txt'))
    assert extracted['source_binding']['origin']=='explicit'
    with pytest.raises(Refused):S.verify(workflow.root,extracted['id'])
    assert S.verify(workflow.root,extracted['id'],source=str(workflow.root/'resume/source.txt'))
    assert O.plan(workflow.root)==view


def test_technical_tools_can_be_proposed_before_source_or_model_choices(case,monkeypatch):
    workflow,_,_=case
    monkeypatch.setattr('subprocess.run',lambda *a,**k:pytest.fail('Tool discovery cannot execute a process.'))
    chosen=S.tools(workflow.root)
    assert chosen['source_binding'] is None and chosen['result']['needed_choices']
    assert S.verify(workflow.root,chosen['id'])==chosen


@pytest.mark.parametrize('missing',['app','model','reasoning_effort','disabled'])
def test_suggestion_requires_existing_explicit_role_choices_before_model(setup,missing):
    workflow,_,_=setup
    selected={'app':'synthetic','model':'fixture-model','reasoning_effort':'high'}
    if missing=='disabled':selected['enabled']=False
    else:selected.pop(missing)
    settings=read_json(workflow.root/'settings.json');settings['roles']={'drafter':selected};write_json(workflow.root/'settings.json',settings)
    extracted=S.extract(workflow.root)
    workflow.agents.task=lambda *a:pytest.fail('Confirm missing role choices through RoleCatalog first.')
    with pytest.raises(Refused) as error:S.suggest(workflow,extraction_id=extracted['id'])
    assert error.value.code=='ROLE_DISABLED' if missing=='disabled' else error.value.code=='ROLE_INCOMPLETE'


@pytest.mark.parametrize('change',['profile','source-path','source-bytes','role','command'])
def test_model_interval_changes_fail_without_overwriting_current_profile_or_choices(setup,tmp_path,change):
    workflow,_,_=setup;root=workflow.root
    (root/'profile.yml').write_text('name: Existing person\n')
    confirmed_role(workflow,tmp_path)
    extracted=S.extract(root)
    original=workflow.agents.task
    def task(role,context):
        result=original(role,context)
        if change=='profile':(root/'profile.yml').write_text('name: Concurrently confirmed person\n')
        elif change=='source-bytes':Path(read_json(root/'settings.json')['resume_source']).write_text(TEXT+' changed')
        elif change=='role':RoleCatalog(root).configure('drafter',{},confirmed=True,prompt='Newly confirmed role prompt')
        else:
            settings=read_json(root/'settings.json')
            if change=='source-path':
                replacement=root/'resume/new-source.txt';replacement.write_text(TEXT)
                settings['resume_source']=str(replacement)
            if change=='command':settings['agent_commands']['synthetic']['argv'].append('--changed-command')
            write_json(root/'settings.json',settings)
        return result
    workflow.agents.task=task
    with pytest.raises(Refused):S.suggest(workflow,extraction_id=extracted['id'])
    expected='name: Concurrently confirmed person\n' if change=='profile' else 'name: Existing person\n'
    assert (root/'profile.yml').read_text()==expected
    failed=[read_json(path) for path in (root/'.private/cv-setup/receipts').glob('*.json') if read_json(path).get('state')=='failed']
    assert len(failed)==1 and failed[0]['kind']=='suggestion'
    with pytest.raises(Refused):S.verify(root,failed[0]['id'])


@pytest.mark.parametrize('change',['profile','source-path','role','runtime-choice','saved-choice'])
def test_verify_and_attachment_recheck_current_inputs_without_writes(setup,tmp_path,change):
    workflow,_,_=setup;root=workflow.root
    extracted,suggested,guided=receipts(workflow,tmp_path)
    if change=='profile':(root/'profile.yml').write_text('name: New fact\n')
    elif change=='role':RoleCatalog(root).configure('drafter',{},confirmed=True,prompt='New confirmed prompt')
    elif change=='saved-choice':
        path=root/'.private/onboarding.json';state=read_json(path);state['answers']['cv_curation']['instructions']='New saved instructions';write_json(path,state)
    else:
        settings=read_json(root/'settings.json')
        if change=='runtime-choice':settings['resume_strategy']={'strategy':'as-is','instructions':'Different current policy'}
        else:
            source=root/'resume/reselected.txt';source.write_text(TEXT);settings['resume_source']=str(source)
        write_json(root/'settings.json',settings)
    before=snapshot(root)
    with pytest.raises(Refused):attach(root,suggested,guided,['work_history.0.summary'])
    assert snapshot(root)==before


@pytest.mark.parametrize('seen',['one-token','missing-guidance','extra-kind','swapped'])
def test_attachment_requires_seen_for_exactly_all_requested_receipts(setup,tmp_path,seen):
    workflow,_,_=setup;root=workflow.root
    extracted,suggested,guided=receipts(workflow,tmp_path)
    values={'suggestion':suggested['seen'],'guidance':guided['seen']}
    if seen=='one-token':values=suggested['seen']
    elif seen=='missing-guidance':values.pop('guidance')
    elif seen=='extra-kind':values['extraction']=extracted['seen']
    else:values={'suggestion':guided['seen'],'guidance':suggested['seen']}
    before=snapshot(root)
    with pytest.raises(Refused) as error:S.attachment(root,suggestion_id=suggested['id'],guidance_id=guided['id'],accepted_paths=[],
        expected_revision=O.plan(root)['revision'],seen=values,by='web')
    assert error.value.code=='CV_SETUP_SEEN' and snapshot(root)==before


@pytest.mark.parametrize('paths',[None,['unknown'],['work_history.0.summary','work_history.0.summary']])
def test_confirmation_accepts_only_explicit_unique_observed_paths(setup,tmp_path,paths):
    workflow,_,_=setup
    _,suggested,_=receipts(workflow,tmp_path,guidance=False)
    with pytest.raises(Refused):S.attachment(workflow.root,suggestion_id=suggested['id'],accepted_paths=paths,
        expected_revision=O.plan(workflow.root)['revision'],seen={'suggestion':suggested['seen']},by='web')


def test_guidance_only_empty_selection_and_person_revision_checks_are_pure(setup,tmp_path,monkeypatch):
    workflow,_,_=setup;root=workflow.root
    confirmed_role(workflow,tmp_path)
    extracted=S.extract(root);guided=S.guidance(root,extraction_id=extracted['id'])
    before=snapshot(root)
    monkeypatch.setattr('subprocess.run',lambda *a,**k:pytest.fail('Pure validation cannot execute a process.'))
    workflow.agents.task=lambda *a:pytest.fail('Pure validation cannot invoke a model.')
    with locked(root):packet=attach(root,guided=guided)
    assert 'profile_answer' not in packet and packet['cv_documents']['receipts']['guidance']['id']==guided['id']
    for override in ({'by':'agent'},{'expected_revision':-1}):
        args=dict(guidance_id=guided['id'],accepted_paths=[],expected_revision=O.plan(root)['revision'],by='web',seen={'guidance':guided['seen']})
        args.update(override)
        with pytest.raises(Refused):S.attachment(root,**args)
    assert snapshot(root)==before


@pytest.mark.parametrize('parent,child,allowed',[("scalar",'leaf',False),({'email':'one'},'two',False),({'email':'same'},'same',True)])
def test_selected_container_and_leaf_must_agree(setup,tmp_path,parent,child,allowed):
    workflow,_,_=setup;root=workflow.root;confirmed_role(workflow,tmp_path)
    extracted=S.extract(root)
    def task(role,context):
        proof=[{'quote':TEXT,'source_sha256':context['source']['sha256']}]
        return {'proposals':[{'path':'contact','value':parent,'evidence':proof},{'path':'contact.email','value':child,'evidence':proof}]}
    workflow.agents.task=task;suggested=S.suggest(workflow,extraction_id=extracted['id'])
    before=snapshot(root)
    if allowed:
        assert attach(root,suggested=suggested,paths=['contact','contact.email'])['profile_answer']=={'facts':{'contact':{'email':'same'}}}
    else:
        with pytest.raises(Refused) as error:attach(root,suggested=suggested,paths=['contact','contact.email'])
        assert error.value.code=='CV_SETUP_FACTS'
    assert snapshot(root)==before


def test_guidance_pending_choices_do_not_claim_prepared_files_or_invent_models(setup):
    workflow,_,_=setup;root=workflow.root
    extracted=S.extract(root)
    guided=S.guidance(root,extraction_id=extracted['id'],strategy='per-role')
    pending=guided['result']['needed_choices']
    assert 'renderer_recipe' in pending and 'role_key_and_context' in pending and 'drafter.model' in pending
    assert guided['result']['ready'] is False
    assert not guided['result'].get('files') and not list((root/'data/applications').glob('*/materials'))
    assert 'roles' not in guided['result']['settings']


def test_tool_reference_drift_and_receipt_tampering_fail_without_actions(setup,document_tools,tmp_path):
    workflow,_,_=setup;root=workflow.root
    tool=S.tools(root,**tool_options(document_tools));extracted=S.extract(root,tools_id=tool['id'])
    Path(document_tools[1]['template']['path']).write_text('Changed selected template.')
    before=snapshot(root)
    with pytest.raises(Refused):S.verify(root,extracted['id'])
    assert snapshot(root)==before
    unrelated=S.extract(root)
    path=root/'.private/cv-setup/receipts'/(unrelated['id']+'.json')
    value=read_json(path);value['result']['source']['sha256']='a'*64;write_json(path,value)
    with pytest.raises(Refused):S.verify(root,unrelated['id'])
    with pytest.raises(Refused):S.verify(root,'../outside')


def test_missing_agent_command_is_reported_before_profile_model_and_as_pending_guidance(setup):
    workflow,_,_=setup;root=workflow.root
    RoleCatalog(root).configure('drafter',{'app':'synthetic','model':'fixture-model','reasoning_effort':'high'},confirmed=True)
    extracted=S.extract(root)
    workflow.agents.task=lambda *a:pytest.fail('No configured command may start a profile model.')
    with pytest.raises(Refused) as error:S.suggest(workflow,extraction_id=extracted['id'])
    assert error.value.code=='AGENT_CONFIG'
    guided=S.guidance(root,extraction_id=extracted['id'],strategy='master')
    assert 'drafter.agent_command' in guided['result']['needed_choices'] and not guided['result']['ready']


def test_extraction_result_cannot_be_relabelled_with_another_captured_source(setup,monkeypatch):
    workflow,_,_=setup;root=workflow.root
    original=CV.extract;source=Path(read_json(root/'settings.json')['resume_source']);before=source.read_bytes()
    def switched(*args,**kwargs):
        source.write_text('A different synthetic source read during extraction.')
        try:return original(*args,**kwargs)
        finally:source.write_bytes(before)
    monkeypatch.setattr(CV,'extract',switched)
    with pytest.raises(Refused) as error:S.extract(root)
    assert error.value.code=='CV_SETUP_SOURCE_CHANGED' and source.read_bytes()==before


def test_guidance_only_cannot_confirm_profile_paths(setup):
    workflow,_,_=setup;root=workflow.root
    extracted=S.extract(root);guided=S.guidance(root,extraction_id=extracted['id'])
    with pytest.raises(Refused):attach(root,guided=guided,paths=['work_history.0.summary'])


def test_confirmed_false_and_existing_list_neighbors_reach_the_existing_transaction(setup):
    workflow,_,view=setup;root=workflow.root
    (root/'profile.yml').write_text('work_history:\n- current: true\n  employer: Keep employer\n- current: true\n  employer: Keep next employer\n')
    source=Path(read_json(root/'settings.json')['resume_source']);source.write_text('I do not currently work at this employer.\n')
    RoleCatalog(root).configure('drafter',{'app':'synthetic','model':'fixture-model','reasoning_effort':'high'},confirmed=True)
    settings=read_json(root/'settings.json');settings['agent_commands']={'synthetic':{'argv':['fixture','--model','{model}','--effort','{reasoning_effort}']}};write_json(root/'settings.json',settings)
    extracted=S.extract(root)
    workflow.agents.task=lambda role,context:{'proposals':[{'path':'work_history.0.current','value':False,
        'evidence':[{'quote':'I do not currently work at this employer.','source_sha256':context['source']['sha256']}]}]}
    suggested=S.suggest(workflow,extraction_id=extracted['id'])
    packet=attach(root,suggested=suggested,paths=['work_history.0.current'])
    assert packet['profile_answer']['facts']['work_history'][0]['current'] is False
    view=O.answer(root,'profile',packet['profile_answer'],expected_revision=view['revision'])
    A.configure(root,expected_revision=view['revision'],by='web',steps=['profile'])
    history=yaml.safe_load((root/'profile.yml').read_text())['work_history']
    assert history==[{'current':False,'employer':'Keep employer'},{'current':True,'employer':'Keep next employer'}]


def test_profile_patch_never_silently_stringifies_unselected_yaml_dates(setup,tmp_path):
    workflow,_,_=setup;root=workflow.root
    (root/'profile.yml').write_text('work_history:\n- start_date: 2020-01-01\n  summary: Existing\n')
    _,suggested,_=receipts(workflow,tmp_path,guidance=False)
    before=snapshot(root)
    with pytest.raises(Refused) as error:attach(root,suggested=suggested,paths=['work_history.0.summary'])
    assert error.value.code=='CV_SETUP_FACTS' and snapshot(root)==before


def test_confirmed_list_paths_use_numeric_order_without_inventing_gaps(setup,tmp_path):
    workflow,_,_=setup;root=workflow.root;confirmed_role(workflow,tmp_path)
    extracted=S.extract(root)
    def task(role,context):
        proof=[{'quote':TEXT,'source_sha256':context['source']['sha256']}]
        return {'proposals':[{'path':f'work_history.{index}.summary','value':str(index),'evidence':proof} for index in range(11)]}
    workflow.agents.task=task;suggested=S.suggest(workflow,extraction_id=extracted['id'])
    selected=[row['path'] for row in reversed(suggested['result']['proposals'])]
    packet=attach(root,suggested=suggested,paths=selected)
    assert packet['profile_answer']['facts']['work_history']==[{'summary':str(index)} for index in range(11)]


@pytest.mark.parametrize('key',['2024','true','null','3.5'])
@pytest.mark.parametrize('nested_list',[False,True])
def test_selected_list_patch_holds_instead_of_coercing_unselected_native_mapping_keys(setup,tmp_path,key,nested_list):
    workflow,_,_=setup;root=workflow.root
    metrics='metrics:\n    '+key+': 3' if not nested_list else 'metrics:\n  - '+key+': 3'
    (root/'profile.yml').write_text('work_history:\n- summary: Previous\n  '+metrics+'\n')
    _,suggested,_=receipts(workflow,tmp_path,guidance=False)
    before=snapshot(root)
    with pytest.raises(Refused) as error:attach(root,suggested=suggested,paths=['work_history.0.summary'])
    assert error.value.code=='CV_SETUP_FACTS'
    assert snapshot(root)==before and O.plan(root)['next_step']=='profile'


def test_native_keys_outside_the_selected_patch_are_preserved_by_existing_transaction(setup,tmp_path):
    workflow,_,view=setup;root=workflow.root
    (root/'profile.yml').write_text('metrics:\n  2024: 3\nwork_history:\n- summary: Previous\n')
    _,suggested,_=receipts(workflow,tmp_path,guidance=False)
    packet=attach(root,suggested=suggested,paths=['work_history.0.summary'])
    assert 'metrics' not in packet['profile_answer']['facts']
    view=O.answer(root,'profile',packet['profile_answer'],expected_revision=view['revision'])
    A.configure(root,expected_revision=view['revision'],by='web',steps=['profile'])
    assert yaml.safe_load((root/'profile.yml').read_text())['metrics']=={2024:3}


def test_string_mapping_keys_keep_their_types_through_public_profile_confirmation(setup,tmp_path):
    workflow,_,view=setup;root=workflow.root
    (root/'profile.yml').write_text('work_history:\n- summary: Previous\n  metrics:\n    "2024": 3\n')
    _,suggested,_=receipts(workflow,tmp_path,guidance=False)
    packet=attach(root,suggested=suggested,paths=['work_history.0.summary'])
    view=O.answer(root,'profile',packet['profile_answer'],expected_revision=view['revision'])
    A.configure(root,expected_revision=view['revision'],by='web',steps=['profile'])
    assert yaml.safe_load((root/'profile.yml').read_text())['work_history'][0]['metrics']=={'2024':3}
