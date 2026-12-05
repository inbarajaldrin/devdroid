"""Public material preparation uses disposable files and declared fixture CLIs only."""
import environment
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from application_materials import prepare, choose, verify
import integrations
from integrations import Agents, run as dependency_run
from runtime import Refused, read_json, write_json

FIXTURES = Path(__file__).parent / 'fixtures/application-materials'
TEXT = 'I built a robot simulation using confirmed project evidence.'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def case(tmp_path):
    root = tmp_path / 'workspace'
    (root / 'resume').mkdir(parents=True)
    (root / 'data/applications/job-one').mkdir(parents=True)
    (root / 'resume/source.txt').write_text(TEXT)
    paths = {}
    for role in ('resume','portfolio','cover_letter'):
        path = root / 'resume' / (role+'.pdf')
        path.write_bytes(b'%PDF-1.4\n'+role.encode()+b'\n%%EOF\n')
        paths[role] = path
    settings = {'resume_mode':'as-is','resume_pdf':str(paths['resume'])}
    write_json(root/'settings.json', settings)
    write_json(root/'resume/selection.json', {'strategy':'as-is','instructions':'','update_resume':False,'convert_latex':False,
                                              'path':str(paths['resume']), 'sha256':sha(paths['resume'])})
    rec = {'id':'job-one','company':'Fixture company','title':'Robot developer',
           'materials':{role+'_pdf':str(path) for role,path in paths.items()}}
    workflow = SimpleNamespace(root=root, settings=settings, adir=lambda pid:root/'data/applications'/pid,
                               agents=SimpleNamespace(task=lambda *args:pytest.fail('Ready files must not start an agent')),
                               material=lambda record,*,resume_source=None:{'profile':{},
                                   'resume':Path(resume_source).read_text() if resume_source else TEXT,'posting':record})
    return workflow, rec, paths


def generate_choices(workflow, tmp_path):
    root = workflow.root
    tool = tmp_path / 'fixture renderer.py'
    agent = tmp_path / 'fixture drafter.py'
    shutil.copyfile(FIXTURES/'render.py', tool)
    shutil.copyfile(FIXTURES/'drafter.py', agent)
    executable = Path(sys.executable).resolve()
    settings = read_json(root/'settings.json')
    settings.update(resume_mode='per-application', resume_strategy={'strategy':'per-application','instructions':'Preserve confirmed facts.'},
        roles={'drafter':{'app':'fixture','model':'fixture-model','reasoning_effort':'high'}},
        agent_commands={'fixture':{'argv':[str(executable),str(agent),'--model','{model}','--effort','{reasoning_effort}']}})
    write_json(root/'settings.json', settings)
    write_json(root/'resume/selection.json', {'strategy':'per-application','instructions':'Preserve confirmed facts.'})
    workflow.agents = Agents(settings, root=root)
    return {'resume':{'mode':'generate','source':'resume/source.txt','recipe':'chosen'}, 'recipes':{'chosen':{
        'source_format':'text','argv':[str(executable),str(tool),'--source','{source}','--output','{output}'],
        'executable_sha256':sha(executable),'dependencies':{str(tool):sha(tool)},'timeout_seconds':10,'output_name':'chosen.pdf'}}}, agent, tool


def test_ready_record_roles_choose_exact_bytes_and_preserve_source_and_record(case):
    workflow, rec, paths = case
    original, files = copy.deepcopy(rec), {key:path.read_bytes() for key,path in paths.items()}
    # Per-application PDF wins over a different selected global PDF.
    settings = read_json(workflow.root/'settings.json')
    settings['resume_pdf'] = str(paths['portfolio'])
    write_json(workflow.root/'settings.json', settings)
    receipt = prepare(workflow, rec)
    assert receipt['state'] == 'ready' and set(receipt['files']) == set(paths)
    for role, source in paths.items():
        chosen = choose(receipt, role)
        assert Path(chosen['path']).read_bytes() == files[role] and chosen['sha256'] == sha(source)
        assert chosen['mode'] == 'ready' and chosen['source_path'] == str(source)
        assert source.read_bytes() == files[role]
    assert rec == original and read_json(Path(receipt['directory'])/'receipt.json') == receipt


def test_canonical_as_is_global_selection_works_without_new_settings_gate(case):
    workflow, rec, paths = case
    rec['materials'] = {}
    receipt = prepare(workflow, rec)
    assert receipt['state'] == 'ready' and choose(receipt,'resume')['sha256'] == sha(paths['resume'])
    with pytest.raises(Refused):choose(receipt,'portfolio')


def test_record_file_precedence_over_conflicting_ready_and_global_choices_is_explicit(case):
    workflow,rec,paths=case
    choices={role:{'mode':'ready','source':str(paths['portfolio' if role=='resume' else 'resume'])} for role in paths}
    receipt=prepare(workflow,rec,choices=choices)
    assert receipt['state']=='ready'
    for role,path in paths.items():
        entry=choose(receipt,role)
        assert entry['source_path']==str(path) and entry['sha256']==sha(path)
        assert entry['source_origin']=='record.materials.'+role+'_pdf'


def test_explicit_ready_source_precedes_global_when_record_has_no_choice(case):
    workflow,rec,paths=case
    rec['materials'].pop('resume_pdf')
    receipt=prepare(workflow,rec,choices={'resume':{'mode':'ready','source':str(paths['portfolio'])}})
    entry=choose(receipt,'resume')
    assert entry['sha256']==sha(paths['portfolio']) and entry['source_origin']=='choices.resume.source'


@pytest.mark.parametrize('mode,flags', [('custom',{}),('per-role',{}),('latex',{}),('as-is',{'update_resume':True}),
                                     ('as-is',{'convert_latex':True}),('as-is',{'instructions':'Rewrite the selected CV.'})])
def test_policy_change_cannot_quietly_reuse_historical_ready_pdf(case, mode, flags):
    workflow, rec, paths = case
    settings = read_json(workflow.root/'settings.json')
    settings.update(resume_mode=mode,resume_strategy={'strategy':mode,**flags})
    write_json(workflow.root/'settings.json', settings)
    write_json(workflow.root/'resume/selection.json', {'strategy':mode,**flags})
    receipt = prepare(workflow, rec)
    assert receipt['state'] == 'held' and any(h['code']=='MATERIAL_POLICY_UNPROVEN' for h in receipt['holds'])
    with pytest.raises(Refused):choose(receipt,'resume')


@pytest.mark.parametrize('reference', ['resume','resume_pdf','resume_source','name'])
def test_source_owned_portfolio_exclusions_can_be_explicitly_overridden(case, reference):
    workflow, rec, paths = case
    selected = paths['resume'] if reference in ('resume','resume_pdf') else paths['portfolio']
    rec['materials']['portfolio_pdf'] = str(selected)
    if reference == 'resume_source':rec['materials']['resume_source'] = str(selected)
    policy = {'enabled':True,'distinct_from':['resume','resume_pdf','resume_source'],
              'reject_names':[selected.name.upper()] if reference == 'name' else [], 'source':{'kind':'fixture legacy portfolio rule'}}
    choices = {'policies':{'portfolio':policy}}
    receipt = prepare(workflow, rec, choices=choices)
    assert receipt['state'] == 'held' and any(h['role']=='portfolio' and h['code']=='MATERIAL_POLICY' for h in receipt['holds'])
    choices['policies']['portfolio']['enabled'] = False
    receipt = prepare(workflow, rec, choices=choices)
    assert receipt['state'] == 'ready' and choose(receipt,'portfolio')['sha256'] == sha(selected)


def test_configured_drafter_and_declared_renderer_generate_real_pdf_with_evidence(case, tmp_path, monkeypatch):
    workflow, rec, paths = case
    choices, agent, renderer = generate_choices(workflow,tmp_path)
    originals = {path:path.read_bytes() for path in [*paths.values(),workflow.root/'resume/source.txt']}
    calls = []
    def execute(argv, **kwargs):
        assert argv[1] == str(agent)
        calls.append(argv)
        return dependency_run(argv, **kwargs)
    monkeypatch.setattr(integrations,'run',execute)
    receipt = prepare(workflow,rec,choices=choices)
    assert receipt['state'] == 'ready', receipt['holds']
    entry = choose(receipt,'resume')
    assert entry['mode'] == 'generated' and entry['content_review_required']
    assert entry['role'] == {'name':'drafter','app':'fixture','model':'fixture-model','reasoning_effort':'high'}
    assert calls[0][-4:] == ['--model','fixture-model','--effort','high']
    data = Path(entry['path']).read_bytes()
    assert data.startswith(b'%PDF-1.4') and b'/Type /Page' in data and b'Robot developer' in data
    assert entry['source_sha256'] == sha(workflow.root/'resume/source.txt')
    assert entry['draft_evidence'] == [TEXT] and all(path.read_bytes()==raw for path,raw in originals.items())
    assert choose(receipt,'portfolio')['sha256'] == sha(paths['portfolio'])
    # Matching current-policy evidence permits its already-generated file, without another model turn.
    rec['materials']['resume_pdf'] = entry['path']
    rec['materials']['evidence'] = {'resume':{'sha256':entry['sha256'],'policy_digest':entry['policy_digest']}}
    reused = prepare(workflow,rec,choices=choices)
    assert reused['state'] == 'ready' and choose(reused,'resume')['mode'] == 'ready' and len(calls)==1
    assert choose(reused,'resume')['path'] == entry['path']
    (workflow.root/'resume/source.txt').write_text(TEXT+' Additional confirmed work.')
    rebuilt = prepare(workflow,rec,choices=choices)
    assert rebuilt['state']=='ready' and choose(rebuilt,'resume')['mode']=='generated' and len(calls)==2
    settings=read_json(workflow.root/'settings.json');settings['resume_strategy']['instructions']='Different confirmed instructions.'
    write_json(workflow.root/'settings.json',settings)
    choices['resume'].pop('mode')
    held = prepare(workflow,rec,choices=choices)
    assert held['state']=='held' and len(calls)==2


@pytest.mark.parametrize('missing', ['recipe','model','effort','renderer','latex','shell','source-code'])
def test_generation_dependencies_hold_before_model_or_old_pdf_reuse(case,tmp_path,monkeypatch,missing):
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    monkeypatch.setattr(integrations,'run',lambda *a,**kw:pytest.fail('An incomplete preparation cannot run a model'))
    if missing=='recipe':choices['recipes'].clear()
    if missing in ('model','effort'):
        settings=read_json(workflow.root/'settings.json');settings['roles']['drafter'].pop('model' if missing=='model' else 'reasoning_effort')
        write_json(workflow.root/'settings.json',settings)
    if missing=='renderer':renderer.write_text('# modified renderer\n')
    if missing=='latex':choices['recipes']['chosen']['source_format']='latex'
    if missing=='shell':choices['recipes']['chosen']['argv'].append('--shell-escape')
    if missing=='source-code':choices['recipes']['chosen']['argv']=[str(Path(sys.executable).resolve()),'{source}','{output}']
    receipt=prepare(workflow,rec,choices=choices)
    assert receipt['state']=='held' and 'resume' not in receipt['files']
    with pytest.raises(Refused):choose(receipt,'resume')


def test_prepared_file_tamper_and_implicit_field_guess_are_refused(case):
    workflow,rec,paths=case
    receipt=prepare(workflow,rec)
    with pytest.raises(Refused) as error:choose(receipt,'Upload your CV')
    assert error.value.code=='MATERIAL_ROLE'
    Path(receipt['files']['resume']['path']).write_bytes(b'changed')
    with pytest.raises(Refused) as error:choose(receipt,'resume')
    assert error.value.code=='MATERIAL_CHANGED'


def test_staging_symlink_cannot_write_outside_application(case,tmp_path):
    workflow,rec,paths=case
    outside=tmp_path/'outside';outside.mkdir()
    (workflow.adir(rec['id'])/'materials').symlink_to(outside,target_is_directory=True)
    with pytest.raises(Refused) as error:prepare(workflow,rec)
    assert error.value.code=='MATERIAL_PATH' and not list(outside.iterdir())


def test_changed_saved_resume_bytes_need_a_new_explicit_selection(case):
    workflow,rec,paths=case
    paths['resume'].write_bytes(b'%PDF-1.4\nchanged chosen bytes\n%%EOF\n')
    receipt=prepare(workflow,rec)
    assert receipt['state']=='held' and any(h['code']=='MATERIAL_SOURCE_CHANGED' for h in receipt['holds'])


def test_missing_or_conflicting_strategy_is_an_explicit_hold(case):
    workflow,rec,paths=case
    write_json(workflow.root/'settings.json',{'resume_mode':'custom'})
    receipt=prepare(workflow,rec)
    assert receipt['state']=='held' and any(h['code']=='MATERIAL_STRATEGY_CONFLICT' for h in receipt['holds'])
    write_json(workflow.root/'settings.json',{})
    write_json(workflow.root/'resume/selection.json',{})
    receipt=prepare(workflow,rec)
    assert receipt['state']=='held' and any(h['code']=='MATERIAL_STRATEGY_REQUIRED' for h in receipt['holds'])


def test_explicit_source_policy_from_settings_is_data_and_remains_unchanged(case):
    workflow,rec,paths=case
    config={'policies':{'portfolio':{'enabled':True,'distinct_from':['resume','resume_pdf','resume_source'],
                                    'reject_names':['UNRELATED.pdf'],'source':{'owner':'fixture source choice'}}}}
    settings=read_json(workflow.root/'settings.json');settings['application_materials']=config
    write_json(workflow.root/'settings.json',settings)
    receipt=prepare(workflow,rec)
    assert receipt['state']=='ready' and receipt['choices']==config
    assert choose(receipt,'portfolio')['policy']==config['policies']['portfolio']
    assert read_json(workflow.root/'settings.json')==settings


@pytest.mark.parametrize('failure', ['timeout','no-output','invalid-pdf'])
def test_renderer_failure_retains_attempt_and_never_falls_back(case,tmp_path,monkeypatch,failure):
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    original=paths['resume'].read_bytes()
    monkeypatch.setattr(integrations,'run',dependency_run)
    def run(argv,**kwargs):
        assert kwargs['timeout']==10 and 'shell' not in kwargs
        if failure=='timeout':raise subprocess.TimeoutExpired(argv,10)
        if failure=='invalid-pdf':Path(argv[-1]).write_bytes(b'not a PDF')
        return SimpleNamespace(returncode=0)
    receipt=prepare(workflow,rec,choices=choices,run=run)
    assert receipt['state']=='held' and 'resume' not in receipt['files']
    assert paths['resume'].read_bytes()==original
    assert (Path(receipt['directory'])/'resume/source.txt').is_file()
    with pytest.raises(Refused):choose(receipt,'resume')


def test_policy_change_during_build_cannot_publish_a_ready_receipt(case,tmp_path,monkeypatch):
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    monkeypatch.setattr(integrations,'run',dependency_run)
    def run(argv,**kwargs):
        settings=read_json(workflow.root/'settings.json')
        settings['resume_strategy']['instructions']='New confirmed instructions while rendering.'
        write_json(workflow.root/'settings.json',settings)
        return subprocess.run(argv,**kwargs)
    receipt=prepare(workflow,rec,choices=choices,run=run)
    assert receipt['state']=='held' and any(h['code']=='MATERIAL_POLICY_CHANGED' for h in receipt['holds'])
    with pytest.raises(Refused):choose(receipt,'resume')


def test_repeated_ready_materials_reuse_immutable_paths_and_copied_receipts(case):
    workflow,rec,paths=case
    first=prepare(workflow,rec)
    second=prepare(workflow,rec)
    assert first['directory'] != second['directory']
    for role in paths:
        assert choose(first,role)['path']==choose(second,role)['path']
    copied=json.loads(json.dumps(first))
    copied['directory']='/unrelated/planning/receipt-copy'
    assert choose(copied,'resume')['path']==choose(first,'resume')['path']
    assert (Path(first['directory'])/'receipt.json').is_file()
    assert (Path(second['directory'])/'receipt.json').is_file()


@pytest.mark.parametrize('collision', ['bytes','symlink','directory'])
def test_immutable_path_collisions_hold_without_overwriting(case,collision):
    workflow,rec,paths=case
    first=prepare(workflow,rec)
    entry=choose(first,'resume')
    target=Path(entry['path'])
    if collision=='bytes':target.write_bytes(b'collision retained')
    else:
        target.unlink()
        if collision=='symlink':target.symlink_to(paths['resume'])
        else:target.mkdir()
    original=paths['resume'].read_bytes()
    second=prepare(workflow,rec)
    assert second['state']=='held' and any(h['code']=='MATERIAL_COLLISION' for h in second['holds'])
    assert paths['resume'].read_bytes()==original
    if collision=='bytes':assert target.read_bytes()==b'collision retained'
    elif collision=='symlink':assert target.is_symlink()
    else:assert target.is_dir()


@pytest.mark.parametrize('identity', ['url','apply_url','site','proof_site','job_key','company_info','summary_ai','description'])
def test_changed_application_identity_requires_new_generated_evidence(case,tmp_path,monkeypatch,identity):
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    rec.update(url='https://jobs.example.invalid/original',site='original-site',proof_site='original-login',job_key='original-key')
    monkeypatch.setattr(integrations,'run',dependency_run)
    first=prepare(workflow,rec,choices=choices)
    entry=choose(first,'resume')
    rec['materials']['resume_pdf']=entry['path']
    rec['materials']['evidence']={'resume':{'sha256':entry['sha256'],'policy_digest':entry['policy_digest']}}
    if identity=='apply_url':rec['posting']={'apply_url':'https://jobs.example.invalid/new-application'}
    else:rec[identity]='https://jobs.example.invalid/new-target' if identity=='url' else 'changed-identity'
    if identity=='site':rec['proof_site']='changed-registered-site'
    second=prepare(workflow,rec,choices=choices)
    assert second['state']=='ready',second['holds']
    current=choose(second,'resume')
    assert current['mode']=='generated' and current['policy_digest']!=entry['policy_digest'] and current['path']!=entry['path']
    assert Path(entry['path']).is_file()


def test_prepare_persist_prepare_and_actual_core_fill_keep_chosen_path(tmp_path):
    from test_workflow import make_system
    flow=make_system(tmp_path)
    settings=read_json(tmp_path/'settings.json');settings['resume_mode']='as-is'
    write_json(tmp_path/'settings.json',settings)
    flow.settings=settings
    rec=flow.record('job-one')
    rec['materials']={'resume_pdf':str(tmp_path/'resume.pdf')}
    first=prepare(flow,rec)
    selected=choose(first,'resume')
    rec['materials'].update(resume_pdf=selected['path'],evidence={'resume':{'sha256':selected['sha256'],'policy_digest':selected['policy_digest']}})
    flow.save(rec)
    before=flow.material_digest(rec)
    second=prepare(flow,flow.record('job-one'))
    assert choose(second,'resume')['path']==selected['path']
    assert flow.material_digest(flow.record('job-one'))==before
    flow.dispatch('pick','job-one',decision='approved',by='web')
    flow.dispatch('fill','job-one')
    row=next(row for row in flow.fill('job-one')['rows'] if row['type']=='file')
    assert row['value']==selected['path'] and row['upload_sha256']==selected['sha256']
    approved=flow.approval_content(flow.fill('job-one'))
    assert next(row for row in approved['rows'] if row['type']=='file')['value']==selected['path']
    assert any(value==selected['path'] for name,value,kind in flow.browser.writes if kind=='file')
    assert not flow.browser.clicks


def test_concurrent_preparations_publish_one_identical_immutable_file(case,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import application_materials
    workflow,rec,paths=case
    link=application_materials.os.link
    barrier=threading.Barrier(2)
    def race(source,target):
        barrier.wait(timeout=5)
        return link(source,target)
    monkeypatch.setattr(application_materials.os,'link',race)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(prepare,workflow,rec) for _ in range(2)]
        first,second=[future.result(timeout=10) for future in futures]
    assert first['state']==second['state']=='ready'
    for role in paths:
        assert choose(first,role)['path']==choose(second,role)['path']
        assert Path(choose(first,role)['path']).read_bytes()==paths[role].read_bytes()


@pytest.mark.parametrize('global_source', ['missing','binary','stale'])
def test_real_workflow_generation_uses_selected_text_without_global_resume_dependency(case,tmp_path,monkeypatch,global_source):
    from workflow import Workflow
    from test_workflow import Browser, Text
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    global_path=workflow.root/'unrelated-global.txt'
    if global_source!='missing':global_path.write_bytes(b'\xff\xfe' if global_source=='binary' else b'Obsolete global text; do not draft from this.')
    settings=read_json(workflow.root/'settings.json');settings['resume']=str(global_path)
    write_json(workflow.root/'settings.json',settings)
    profile=workflow.root/'profile.yml';profile.write_text('contact:\n  email: fixture@example.invalid\n')
    (workflow.root/'writing.md').write_text('Keep the established personal voice.')
    original=profile.read_bytes()
    observed=[]
    def execute(argv,**kwargs):
        assert argv[1]==str(agent)
        context=json.loads(kwargs['input'].rsplit('\n',1)[-1])
        assert context['resume']==TEXT and context['profile']['contact']['email']=='fixture@example.invalid'
        assert context['writing_rules']=='Keep the established personal voice.'
        observed.append(context)
        return dependency_run(argv,**kwargs)
    monkeypatch.setattr(integrations,'run',execute)
    actual=Workflow(workflow.root,browser=Browser(),agents=workflow.agents,text=Text())
    receipt=prepare(actual,rec,choices=choices)
    assert receipt['state']=='ready',receipt['holds']
    entry=choose(receipt,'resume')
    assert entry['mode']=='generated' and entry['source_path']==str(workflow.root/'resume/source.txt')
    assert entry['source_origin']=='choices.resume.source' and len(observed)==1
    assert read_json(workflow.root/'settings.json')==settings and profile.read_bytes()==original


def test_drafter_target_projection_is_the_fingerprint_input_and_excludes_volatile_record_fields(case,tmp_path,monkeypatch):
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    rec.update(company_info={'product':'robot simulations'},summary_ai={'text':'Role uses confirmed simulation skills'},
               description='Build reliable robot simulations',ruling={'approved_at':'old'},status='new')
    targets=[]
    def execute(argv,**kwargs):
        context=json.loads(kwargs['input'].rsplit('\n',1)[-1])
        targets.append(context['posting'])
        assert context['posting']['company_info']==rec['company_info']
        assert context['posting']['summary_ai']==rec['summary_ai']
        assert not {'materials','ruling','status','submission'} & context['posting'].keys()
        return dependency_run(argv,**kwargs)
    monkeypatch.setattr(integrations,'run',execute)
    first=prepare(workflow,rec,choices=choices);entry=choose(first,'resume')
    rec['materials']['resume_pdf']=entry['path']
    rec['materials']['evidence']={'resume':{'sha256':entry['sha256'],'policy_digest':entry['policy_digest']}}
    rec['ruling']={'approved_at':'new'};rec['status']='enriched';rec['submission']={'notes':'metadata only'}
    again=prepare(workflow,rec,choices=choices)
    assert choose(again,'resume')['path']==entry['path'] and len(targets)==1
    rec['company_info']={'product':'new employer information'}
    refreshed=prepare(workflow,rec,choices=choices)
    assert choose(refreshed,'resume')['mode']=='generated' and len(targets)==2


@pytest.mark.parametrize('role', ['portfolio','cover_letter'])
def test_explicit_role_subset_does_not_require_unused_resume_choices_or_files(case,role):
    workflow,rec,paths=case
    rec['materials']={role+'_pdf':str(paths[role])}
    settings={'resume_mode':'conflicting unused strategy','resume_strategy':{'strategy':'other'},
              'resume_pdf':'missing-resume.pdf','application_materials':{'resume':{'mode':'unused-invalid-mode'}}}
    write_json(workflow.root/'settings.json',settings)
    receipt=prepare(workflow,rec,roles=[role])
    assert receipt['state']=='ready' and receipt['roles']==[role] and receipt['strategy'] is None
    assert set(receipt['files'])=={role} and choose(receipt,role)['sha256']==sha(paths[role])
    assert not (Path(receipt['directory'])/'resume').exists()
    assert not (Path(receipt['prepared_directory'])/'resume').exists()
    with pytest.raises(Refused) as error:choose(receipt,'resume')
    assert error.value.code=='MATERIAL_ROLE'
    # None retains the original all-three behavior, including its resume holds.
    default=prepare(workflow,rec)
    assert default['roles']==['resume','portfolio','cover_letter'] and default['state']=='held'


@pytest.mark.parametrize('reference', ['resume','resume_pdf','resume_source'])
def test_subset_source_policy_uses_unprepared_other_role_paths_as_context(case,reference):
    workflow,rec,paths=case
    rec['materials']={'portfolio_pdf':str(paths['portfolio'])}
    choices={'policies':{'portfolio':{'enabled':True,'distinct_from':[reference],'reject_names':[]}}}
    if reference=='resume':choices['resume']={'mode':'ready','source':str(paths['portfolio'])}
    else:rec['materials'][reference]=str(paths['portfolio'])
    receipt=prepare(workflow,rec,choices=choices,roles=['portfolio'])
    assert receipt['state']=='held' and receipt['roles']==['portfolio']
    assert all(hold['role']=='portfolio' for hold in receipt['holds'])
    assert any(hold['code']=='MATERIAL_POLICY' for hold in receipt['holds'])
    assert not (Path(receipt['directory'])/'resume').exists()


def test_explicitly_requested_missing_file_holds_only_that_role(case):
    workflow,rec,paths=case
    rec['materials']={}
    receipt=prepare(workflow,rec,roles=['cover_letter'])
    assert receipt['state']=='held' and receipt['files']=={}
    assert [hold['role'] for hold in receipt['holds']]==['cover_letter']
    assert receipt['holds'][0]['code']=='MATERIAL_SOURCE_REQUIRED'


@pytest.mark.parametrize('roles', [[], 'resume', ('resume',), ['unknown'], ['resume','resume'], [None]])
def test_subset_requires_explicit_nonempty_unique_enum_list(case,roles):
    workflow,rec,paths=case
    with pytest.raises(Refused) as error:prepare(workflow,rec,roles=roles)
    assert error.value.code=='MATERIAL_ROLE'
    assert not (workflow.adir(rec['id'])/'materials').exists()


def test_subset_preserves_stable_addresses_and_order(case):
    workflow,rec,paths=case
    default=prepare(workflow,rec)
    subset=prepare(workflow,rec,roles=['cover_letter','portfolio'])
    assert subset['roles']==['cover_letter','portfolio'] and subset['state']=='ready'
    for role in subset['roles']:
        assert choose(default,role)['path']==choose(subset,role)['path']
        assert choose(default,role)['policy_digest']==choose(subset,role)['policy_digest']


def test_only_cover_letter_can_generate_without_any_resume_policy(case,tmp_path,monkeypatch):
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    choices['cover_letter']=choices.pop('resume')
    settings=read_json(workflow.root/'settings.json')
    settings.pop('resume_mode');settings.pop('resume_strategy');settings.pop('resume_pdf')
    write_json(workflow.root/'settings.json',settings)
    rec['materials']={}
    agent.write_text("import json,sys\n"
        "assert sys.argv[-4:]==['--model','fixture-model','--effort','high']\n"
        "ctx=json.loads(sys.stdin.read().rsplit('\\n',1)[-1])\n"
        "assert ctx['strategy'] is None and ctx['material_role']=='cover_letter'\n"
        "print(json.dumps({'value':ctx['source']['text'],'evidence':[ctx['source']['text']]}))\n")
    monkeypatch.setattr(integrations,'run',dependency_run)
    receipt=prepare(workflow,rec,choices=choices,roles=['cover_letter'])
    assert receipt['state']=='ready',receipt['holds']
    assert receipt['strategy'] is None and set(receipt['files'])=={'cover_letter'}
    assert choose(receipt,'cover_letter')['mode']=='generated'


def stored(rec,receipt):
    for role,entry in receipt['files'].items():
        rec['materials'][role+'_pdf']=entry['path']
        rec['materials'].setdefault('evidence',{})[role]={'sha256':entry['sha256'],'policy_digest':entry['policy_digest']}
    return receipt


def prepared_record(rec,receipt):
    stored(rec,receipt)
    for role,entry in receipt['files'].items():
        value={key:entry[key] for key in ('path','sha256','policy_digest','source_origin','source_path','source_sha256')}
        if entry['mode']=='generated':value['generation']={'source_path':entry['source_path'],'source_sha256':entry['source_sha256']}
        rec['materials'].setdefault('prepared',{})[role]=value
    return receipt


def snapshot(root):
    return {str(path.relative_to(root)):(path.stat().st_mode,sha(path) if path.is_file() else None)
            for path in root.rglob('*')}


def test_verify_is_pure_with_copied_receipt_and_current_record_paths(case,monkeypatch):
    import application_materials
    workflow,rec,paths=case
    receipt=stored(rec,prepare(workflow,rec))
    copied=copy.deepcopy(receipt);copied.pop('directory')
    before=snapshot(workflow.root)
    def refuse(*args,**kwargs):pytest.fail('Verification cannot write, prepare, draft or build')
    monkeypatch.setattr(application_materials,'prepare',refuse)
    monkeypatch.setattr(application_materials,'_generate',refuse)
    monkeypatch.setattr(application_materials,'write_json',refuse)
    monkeypatch.setattr(application_materials,'write_text',refuse)
    monkeypatch.setattr(application_materials.subprocess,'run',refuse)
    monkeypatch.setattr(workflow.agents,'task',refuse)
    selected=verify(workflow,rec,copied)
    assert set(selected)==set(paths) and snapshot(workflow.root)==before
    assert selected['resume']['path']==receipt['files']['resume']['path']
    selected['resume']['name']='caller mutation'
    assert copied['files']['resume']['name']!='caller mutation'


@pytest.mark.parametrize('change', ['posting','role-scope','origin','root','record-path','bytes','evidence'])
def test_verify_rejects_wrong_scope_identity_and_changed_bytes(case,change):
    workflow,rec,paths=case
    receipt=stored(rec,prepare(workflow,rec))
    if change=='posting':receipt['posting_id']='other-posting'
    if change=='role-scope':receipt['roles']=['cover_letter']
    if change=='origin':receipt.pop('choices_origin')
    if change=='root':receipt['prepared_directory']=str(workflow.root/'other/prepared')
    if change=='record-path':rec['materials']['resume_pdf']=str(paths['resume']) # Same bytes are insufficient.
    if change=='bytes':Path(receipt['files']['resume']['path']).write_bytes(b'changed')
    if change=='evidence':rec['materials']['evidence']['resume']['policy_digest']='f'*64
    before=snapshot(workflow.root)
    with pytest.raises(Refused):verify(workflow,rec,receipt,roles=['resume'])
    assert snapshot(workflow.root)==before


def test_verify_without_preparation_receipt_cannot_infer_freshness_from_pdf(case):
    workflow,rec,paths=case
    with pytest.raises(Refused):verify(workflow,rec,{})


def test_verify_subset_ignores_unused_resume_policy_and_unrelated_config(case):
    workflow,rec,paths=case
    settings=read_json(workflow.root/'settings.json')
    settings['application_materials']={'cover_letter':{'mode':'ready'}}
    write_json(workflow.root/'settings.json',settings)
    receipt=stored(rec,prepare(workflow,rec,roles=['cover_letter']))
    settings.update(resume_mode='irrelevant changed strategy',resume_pdf='missing-unused.pdf')
    settings['application_materials']['resume']={'mode':'invalid-unused'}
    write_json(workflow.root/'settings.json',settings)
    assert set(verify(workflow,rec,receipt))=={'cover_letter'}
    with pytest.raises(Refused) as error:verify(workflow,rec,receipt,roles=['resume'])
    assert error.value.code=='MATERIAL_ROLE'


@pytest.mark.parametrize('change', ['delete','choice','policy','strategy','target'])
def test_verify_recomputes_current_settings_origin_policy(case,change):
    workflow,rec,paths=case
    settings=read_json(workflow.root/'settings.json');settings['application_materials']={'resume':{'mode':'ready'}}
    write_json(workflow.root/'settings.json',settings)
    receipt=stored(rec,prepare(workflow,rec))
    if change=='delete':settings.pop('application_materials')
    if change=='choice':settings['application_materials']['resume']['instructions']='New selected work.'
    if change=='policy':settings['application_materials']['policies']={'resume':{'enabled':False}}
    if change=='strategy':settings['resume_strategy']={'strategy':'as-is','instructions':'New CV instructions.'}
    if change=='target':rec['company_info']={'text':'Changed employer facts'}
    write_json(workflow.root/'settings.json',settings)
    with pytest.raises(Refused) as error:verify(workflow,rec,receipt,roles=['resume'])
    assert error.value.code=='MATERIAL_POLICY_CHANGED'


def test_verify_ignores_proof_only_choice_changes_and_rechecks_cross_role_constraints(case):
    workflow,rec,paths=case
    settings=read_json(workflow.root/'settings.json')
    settings['application_materials']={'portfolio':{'mode':'ready','evidence':{'note':'old proof metadata'}},
        'policies':{'portfolio':{'enabled':True,'distinct_from':['resume'],'reject_names':[]}}}
    write_json(workflow.root/'settings.json',settings)
    receipt=stored(rec,prepare(workflow,rec,roles=['portfolio']))
    settings['application_materials']['portfolio']['evidence']={'note':'new proof metadata'}
    write_json(workflow.root/'settings.json',settings)
    assert set(verify(workflow,rec,receipt))=={'portfolio'}
    rec['materials']['resume_pdf']=rec['materials']['portfolio_pdf']
    with pytest.raises(Refused) as error:verify(workflow,rec,receipt)
    assert error.value.code=='MATERIAL_POLICY'


@pytest.mark.parametrize('change', ['none','source','profile','model','recipe','renderer','configured'])
def test_verify_generated_proof_reads_current_inputs_without_reinvoking_tools(case,tmp_path,monkeypatch,change):
    import application_materials
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    monkeypatch.setattr(integrations,'run',dependency_run)
    receipt=stored(rec,prepare(workflow,rec,choices=choices))
    if change=='source':(workflow.root/'resume/source.txt').write_text(TEXT+' Changed source facts.')
    if change=='profile':workflow.material=lambda record,*,resume_source=None:{'profile':{'changed':True},'resume':Path(resume_source).read_text(),'posting':record}
    settings=read_json(workflow.root/'settings.json')
    if change=='model':settings['roles']['drafter']['model']='changed-model'
    if change in ('recipe','configured'):
        settings['application_materials']=copy.deepcopy(choices)
        if change=='recipe':settings['application_materials']['recipes']['chosen']['timeout_seconds']=11
    if change=='renderer':renderer.write_text('# changed renderer\n')
    write_json(workflow.root/'settings.json',settings)
    before=snapshot(workflow.root)
    def refuse(*a,**kw):pytest.fail('verify cannot generate or call an app')
    monkeypatch.setattr(workflow.agents,'task',refuse)
    monkeypatch.setattr(application_materials,'_generate',refuse)
    monkeypatch.setattr(application_materials.subprocess,'run',refuse)
    if change in ('none','configured'):
        selected=verify(workflow,rec,receipt,roles=['resume'])
        assert selected['resume']['path']==receipt['files']['resume']['path']
    else:
        with pytest.raises(Refused):verify(workflow,rec,receipt,roles=['resume'])
    assert snapshot(workflow.root)==before


def test_registered_company_site_is_stable_across_real_start_normalization(tmp_path):
    from test_workflow import make_system
    flow=make_system(tmp_path)
    settings=read_json(tmp_path/'settings.json');settings['resume_mode']='as-is'
    write_json(tmp_path/'settings.json',settings);flow.settings=settings
    companies=tmp_path/'companies.yml'
    companies.write_text('companies:\n  - name: Example Company\n    login: registered-employer\n')
    rec=flow.record('job-one');rec['site']='workday'
    rec['materials']={'resume_pdf':str(tmp_path/'resume.pdf')}
    receipt=stored(rec,prepare(flow,rec,roles=['resume']))
    flow.save(rec)
    selected=verify(flow,rec,receipt)
    policy=selected['resume']['policy_digest']
    flow.dispatch('pick','job-one',decision='approved',by='web')
    flow.dispatch('fill','job-one') # Workflow.start actually normalizes site/login.
    current=flow.record('job-one')
    assert current['site']==current['login']=='registered-employer'
    assert flow.browser.opened[0][2]=='registered-employer'
    assert verify(flow,current,receipt)['resume']['policy_digest']==policy
    repeated=prepare(flow,current,roles=['resume'])
    assert choose(repeated,'resume')['path']==selected['resume']['path']
    companies.write_text('companies:\n  - name: Example Company\n    login: different-registered-employer\n')
    with pytest.raises(Refused) as error:verify(flow,current,receipt)
    assert error.value.code=='MATERIAL_POLICY_CHANGED'
    assert not flow.browser.clicks


@pytest.mark.parametrize('change', ['path','bytes','original-link'])
def test_verify_derived_global_ready_source_follows_current_logical_choice(case,change):
    workflow,rec,paths=case
    rec['materials'].pop('resume_pdf')
    receipt=prepared_record(rec,prepare(workflow,rec,roles=['resume']))
    assert verify(workflow,rec,receipt)['resume']['sha256']==sha(paths['resume'])
    if change=='path':
        other=workflow.root/'resume/another-choice.pdf';other.write_bytes(paths['resume'].read_bytes())
        settings=read_json(workflow.root/'settings.json');settings['resume_pdf']=str(other)
        write_json(workflow.root/'settings.json',settings)
    elif change=='bytes':paths['resume'].write_bytes(b'%PDF-1.4\nnew global source bytes\n%%EOF\n')
    else:
        other=workflow.root/'resume/replaced-source.pdf';other.write_bytes(paths['resume'].read_bytes())
        paths['resume'].unlink();paths['resume'].symlink_to(other)
    before=snapshot(workflow.root)
    with pytest.raises(Refused) as error:verify(workflow,rec,receipt)
    assert error.value.code=='MATERIAL_SOURCE_CHANGED' and snapshot(workflow.root)==before


@pytest.mark.parametrize('origin', ['explicit','settings'])
@pytest.mark.parametrize('change', ['bytes','resolved-path'])
def test_verify_ready_choice_source_checks_bytes_and_resolved_path(case,origin,change):
    workflow,rec,paths=case
    rec['materials'].pop('cover_letter_pdf')
    alias=workflow.root/'resume/selected-cover.pdf';alias.symlink_to(paths['cover_letter'])
    choices={'cover_letter':{'mode':'ready','source':str(alias)}}
    if origin=='settings':
        settings=read_json(workflow.root/'settings.json');settings['application_materials']=choices
        write_json(workflow.root/'settings.json',settings)
    receipt=prepared_record(rec,prepare(workflow,rec,roles=['cover_letter'],choices=choices if origin=='explicit' else None))
    assert verify(workflow,rec,receipt)['cover_letter']['sha256']==sha(paths['cover_letter'])
    if change=='bytes':paths['cover_letter'].write_bytes(b'%PDF-1.4\nnew chosen source bytes\n%%EOF\n')
    else:
        other=workflow.root/'resume/other-cover.pdf';other.write_bytes(paths['cover_letter'].read_bytes())
        alias.unlink();alias.symlink_to(other)
    with pytest.raises(Refused) as error:verify(workflow,rec,receipt)
    assert error.value.code=='MATERIAL_SOURCE_CHANGED'


def test_explicit_record_prepared_source_still_overrides_changed_global_selection(case):
    workflow,rec,paths=case
    receipt=prepared_record(rec,prepare(workflow,rec,roles=['resume']))
    settings=read_json(workflow.root/'settings.json');settings['resume_pdf']=str(paths['portfolio'])
    write_json(workflow.root/'settings.json',settings)
    assert verify(workflow,rec,receipt)['resume']['path']==receipt['files']['resume']['path']


@pytest.mark.parametrize('reference', ['resume','resume_pdf','resume_source'])
def test_source_policy_rejects_original_cv_after_resume_staging(case,reference):
    workflow,rec,paths=case
    first=prepared_record(rec,prepare(workflow,rec,roles=['resume']))
    rec['materials']['portfolio_pdf']=str(paths['resume'])
    if reference=='resume_source':rec['materials']['resume_source']=rec['materials']['resume_pdf']
    choices={'policies':{'portfolio':{'enabled':True,'distinct_from':[reference],'reject_names':[]}}}
    receipt=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert receipt['state']=='held' and any(h['code']=='MATERIAL_POLICY' for h in receipt['holds'])
    choices['policies']['portfolio']['enabled']=False
    allowed=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert allowed['state']=='ready'
    assert choose(allowed,'portfolio')['sha256']==first['files']['resume']['sha256']


def test_source_policy_preserves_logical_alias_across_new_policy_and_ready_copy(case):
    workflow,rec,paths=case
    rec['materials']['portfolio_pdf']=str(paths['resume'])
    prepared_record(rec,prepare(workflow,rec))
    # A changed disabled policy produces a new immutable address without losing R.
    choices={'policies':{'portfolio':{'enabled':False,'distinct_from':['resume_pdf'],'reject_names':[]}}}
    copied=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert copied['state']=='ready'
    assert copied['files']['portfolio']['source_path']==str(paths['resume'])
    assert copied['files']['portfolio']['selected_source_path']==rec['materials']['portfolio_pdf']
    prepared_record(rec,copied)
    choices['policies']['portfolio']['enabled']=True
    held=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert held['state']=='held' and any(h['code']=='MATERIAL_POLICY' for h in held['holds'])


def test_source_alias_requires_current_record_path_and_valid_byte_proof(case):
    workflow,rec,paths=case
    prepared_record(rec,prepare(workflow,rec,roles=['resume']))
    rec['materials']['portfolio_pdf']=str(paths['resume'])
    choices={'policies':{'portfolio':{'enabled':True,'distinct_from':['resume_pdf'],'reject_names':[]}}}
    rec['materials']['evidence']['resume']['sha256']='0'*64
    held=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert held['state']=='held' and any(h['code']=='MATERIAL_PROVENANCE' for h in held['holds'])
    # A genuinely new explicit record selection does not inherit the old alias.
    rec['materials']['resume_pdf']=str(paths['cover_letter'])
    allowed=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert allowed['state']=='ready'


def test_unrelated_equal_byte_files_do_not_invent_a_source_alias(case):
    workflow,rec,paths=case
    paths['portfolio'].write_bytes(paths['resume'].read_bytes())
    choices={'policies':{'portfolio':{'enabled':True,'distinct_from':['resume_pdf'],'reject_names':[]}}}
    receipt=prepare(workflow,rec,choices=choices,roles=['portfolio'])
    assert receipt['state']=='ready' and choose(receipt,'portfolio')['sha256']==sha(paths['resume'])
    assert paths['portfolio']!=paths['resume']


def test_generation_input_is_not_a_ready_copy_alias_for_its_new_pdf(case,tmp_path,monkeypatch):
    workflow,rec,paths=case
    choices,agent,renderer=generate_choices(workflow,tmp_path)
    # This ASCII fixture PDF is read as literal text, never executed or parsed as code.
    choices['resume']['source']=str(paths['portfolio'])
    monkeypatch.setattr(integrations,'run',dependency_run)
    prepared_record(rec,prepare(workflow,rec,roles=['resume'],choices=choices))
    assert sha(rec['materials']['resume_pdf'])!=sha(paths['portfolio'])
    choices['policies']={'portfolio':{'enabled':True,'distinct_from':['resume_pdf'],'reject_names':[]}}
    allowed=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert allowed['state']=='ready'
    # Explicitly excluding the source itself still retains the source-owned rule.
    rec['materials']['resume_source']=str(paths['portfolio'])
    choices['policies']['portfolio']['distinct_from'].append('resume_source')
    held=prepare(workflow,rec,roles=['portfolio'],choices=choices)
    assert held['state']=='held' and any(h['code']=='MATERIAL_POLICY' for h in held['holds'])
