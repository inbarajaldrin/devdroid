"""Real declared Poppler/TeX builds and synthetic configured agent transport."""
import environment
import copy
import json
import os
from pathlib import Path
import shutil
import sys

import pytest

import cv_documents as CV
from application_materials import prepare, choose, verify
import integrations
from integrations import Agents, run as dependency_run
from runtime import Refused, read_json, write_json
from test_application_materials import case, sha, TEXT

FIXTURES = Path(__file__).parent/'fixtures/cv-documents'


@pytest.fixture(autouse=True)
def synthetic_transport(monkeypatch):
    def run(argv, **kwargs):
        assert Path(argv[1]).name=='configured-drafter.py'
        return dependency_run(argv, **kwargs)
    monkeypatch.setattr(integrations,'run',run)


@pytest.fixture
def tools(tmp_path):
    pdf = os.environ.get('CAREER_TEST_PDFTOTEXT') or shutil.which('pdftotext')
    tex = os.environ.get('CAREER_TEST_PDFLATEX') or shutil.which('pdflatex')
    if not pdf or not tex:
        pytest.skip('Declare Poppler pdftotext and TeX Live pdflatex for real CV toolchain tests.')
    resources = os.environ.get('CAREER_TEST_TEX_RESOURCES') or str(Path(tex).resolve().parents[2])
    if not (Path(resources)/'texmf-dist').is_dir():
        pytest.skip('Declare CAREER_TEST_TEX_RESOURCES containing the installed TeX distribution.')
    template = tmp_path/'chosen-template.tex';shutil.copyfile(FIXTURES/'plain.tex',template)
    extractor = dict(source_format='pdf',argv=[pdf,'-enc','UTF-8','-nopgbrk','{source}','{output}'],
        executable_sha256=sha(pdf),dependencies={},timeout_seconds=10,output_name='extracted.txt')
    compiler = dict(source_format='latex',argv=[tex,'-no-shell-escape','-halt-on-error','-interaction=nonstopmode',
        '-recorder','-output-directory={workdir}','{source}'],executable_sha256=sha(tex),dependencies={},
        timeout_seconds=15,output_name='source.pdf',resource_roots=[resources])
    return dict(pdf=extractor,latex=compiler),dict(compiler,template={'path':str(template),'sha256':sha(template)})


def configured(workflow,tmp_path):
    agent=tmp_path/'configured-drafter.py';shutil.copyfile(FIXTURES/'drafter.py',agent)
    settings=read_json(workflow.root/'settings.json')
    settings.update(roles={'drafter':{'app':'synthetic','model':'fixture-model','reasoning_effort':'high'}},
        agent_commands={'synthetic':{'argv':[str(Path(sys.executable).resolve()),str(agent),'--model','{model}','--effort','{reasoning_effort}']}})
    write_json(workflow.root/'settings.json',settings)
    workflow.agents=Agents(settings,root=workflow.root)
    return settings


def select(workflow, proposal):
    settings=read_json(workflow.root/'settings.json');settings.update(proposal['settings'])
    write_json(workflow.root/'settings.json',settings);workflow.settings=settings
    write_json(workflow.root/'resume/selection.json',settings['resume_strategy'])


def persist(rec, receipt):
    material=rec.setdefault('materials',{})
    for role,entry in receipt['files'].items():
        material[role+'_pdf']=entry['path']
        material.setdefault('evidence',{})[role]={key:entry[key] for key in ('sha256','policy_digest')}
    return rec


def real_pdf(tmp_path, tools, text=TEXT):
    work=tmp_path/'input-build';work.mkdir()
    source=work/'source.tex';source.write_text(CV.latex_document(text,tools[1]))
    pdf,_=CV.run_recipe(tools[1],source,work)
    return pdf


def test_actual_pdf_to_text_to_source_backed_profile_proposals(case,tmp_path,tools):
    workflow,rec,paths=case;configured(workflow,tmp_path)
    pdf=real_pdf(tmp_path,tools)
    before=pdf.read_bytes()
    extracted=CV.extract(pdf,destination=workflow.root/'resume/extractions',toolchain=tools[0])
    assert 'robot simulation' in extracted['material']['texts']['source.txt']
    result=CV.propose_profile(workflow,extracted)
    assert result['requires_confirmation'] is True and result['proposals'][0]['path']=='work_history.0.summary'
    assert result['proposals'][0]['evidence'][0]['source_sha256']==sha(pdf)
    assert pdf.read_bytes()==before and not (workflow.root/'profile.yml').exists()
    assert result['role']['model']=='fixture-model' and result['role']['reasoning_effort']=='high'


def test_text_extraction_is_stable_and_needs_no_binary_or_agent(tmp_path):
    source=tmp_path/'chosen.txt';source.write_text(TEXT)
    first=CV.extract(source,destination=tmp_path/'extracts')
    second=CV.extract(source,destination=tmp_path/'extracts')
    assert first['text']==second['text'] and CV.verify_extraction(first)==second['material']
    source.write_text(TEXT+' changed')
    with pytest.raises(Refused):CV.verify_extraction(first)


def test_actual_latex_snapshot_compiles_and_extracts_only_supplied_files(tmp_path,tools):
    source=tmp_path/'original.tex';source.write_text('\\documentclass{article}\n\\begin{document}\n\\input{section}\n\\end{document}\n')
    section=tmp_path/'section.tex';section.write_text(TEXT)
    toolchain=dict(tools[0],files={'section.tex':str(section)})
    extracted=CV.extract(source,destination=tmp_path/'extracts',toolchain=toolchain)
    assert 'robot simulation' in extracted['material']['texts']['source.txt']
    assert extracted['source_files'][str(section)]==sha(section)
    assert extracted['builds'][0]['files'] and CV.verify_extraction(extracted)
    section.write_text('Changed original section')
    with pytest.raises(Refused):CV.verify_extraction(extracted)


@pytest.mark.parametrize('relative',['', '.', '../work.tex', '/work.tex', 'a/../work.tex', 'a//work.tex',
    './work.tex', 'parts\\work.tex', 'source.tex', 'source.tex/work', 'source.pdf', 'pdf-text/work.tex', 'receipt.json'])
def test_source_file_proposals_reject_unsafe_or_reserved_snapshot_names(tmp_path,relative):
    original = tmp_path/'work.tex'; original.write_text(TEXT)
    with pytest.raises(Refused) as error:CV.toolchain_proposal(source_files={relative:str(original)})
    assert error.value.code=='CV_INPUT'


def test_source_file_proposals_require_explicit_absolute_originals_and_nonconflicting_names(tmp_path):
    original = tmp_path/'work.tex'; original.write_text(TEXT)
    for mapping in ({'work.tex':'relative.tex'}, {'parts':str(original),'parts/work.tex':str(original)},
                    {'work.tex':None}, []):
        with pytest.raises(Refused) as error:CV.toolchain_proposal(source_files=mapping)
        assert error.value.code=='CV_INPUT'


@pytest.mark.parametrize('change',['missing-pin','extra-pin','files-path','pin-alias','resolved-path','hash'])
def test_dependency_pin_map_is_exact_and_readonly(tmp_path,monkeypatch,change):
    original = tmp_path/'work.tex'; original.write_text(TEXT)
    toolchain = CV.toolchain_proposal(source_files={'parts/work.tex':str(original)})['toolchain']
    pin = toolchain['source_files']['parts/work.tex']
    if change=='missing-pin':toolchain['source_files'].clear()
    elif change=='extra-pin':toolchain['source_files']['extra.tex']=copy.deepcopy(pin)
    elif change=='files-path':toolchain['files']['parts/work.tex']=str(tmp_path/'other.tex')
    elif change=='pin-alias':pin['selected_path']=str(tmp_path/'other.tex')
    elif change=='resolved-path':pin['path']=str(tmp_path/'other.tex')
    else:pin['sha256']='0'*64
    monkeypatch.setattr('subprocess.run',lambda *a,**k:pytest.fail('Pin verification must be pure.'))
    before = original.read_bytes()
    with pytest.raises(Refused):CV.verify_source_files(toolchain)
    assert original.read_bytes()==before


def test_pinned_snapshot_bytes_are_rechecked_before_compiler(tmp_path,tools,monkeypatch):
    source = tmp_path/'original.tex'; source.write_text('\\input{work}')
    companion = tmp_path/'work.tex'; companion.write_text(TEXT)
    proposal = CV.toolchain_proposal(source_files={'work.tex':str(companion)})['toolchain']
    toolchain = dict(tools[0],**proposal)
    original = CV.read_bytes
    reads = []
    def read(path):
        if Path(path)==companion:
            reads.append(path)
            if len(reads)==2:return (TEXT+' changed during copy').encode()
        return original(path)
    monkeypatch.setattr(CV,'read_bytes',read)
    with pytest.raises(Refused) as error:
        CV.extract(source,destination=tmp_path/'extracts',toolchain=toolchain,
                   run=lambda *a,**k:pytest.fail('Changed dependency bytes cannot reach a compiler.'))
    assert error.value.code=='CV_SOURCE_CHANGED' and len(reads)==2


@pytest.mark.parametrize('strategy',['as-is','latex','master','per-role','per-application'])
def test_guided_strategies_reach_real_public_preparation_and_same_byte_verification(case,tmp_path,tools,strategy):
    workflow,rec,paths=case;configured(workflow,tmp_path)
    source=workflow.root/'resume/source.txt'
    if strategy=='as-is':
        source=real_pdf(tmp_path,tools)
    extracted=CV.extract(source,destination=workflow.root/'resume/extractions',toolchain=tools[0])
    proposal=CV.guided_choices(strategy=strategy,source=source,recipe=tools[1],extraction=extracted,
        role_key='robotics-engineer',role_context={'focus':'robotics'})
    assert proposal['requires_confirmation'] and not proposal['needed_choices']
    before=copy.deepcopy(rec);select(workflow,proposal)
    # Explicit record choices win ready paths. Generated strategies deliberately build.
    rec['materials'].pop('resume_pdf')
    receipt=prepare(workflow,rec,roles=['resume'])
    assert receipt['state']=='ready',receipt['holds']
    entry=choose(receipt,'resume')
    assert Path(entry['path']).read_bytes().startswith(b'%PDF-')
    if strategy=='as-is':
        assert entry['sha256']==sha(source) and entry['mode']=='ready'
    else:
        assert entry['mode']=='generated' and entry['latex_source']['sha256']==sha(entry['latex_source']['path'])
        assert '-no-shell-escape' in entry['build_argv'] and entry['role']['model']=='fixture-model'
    persist(rec,receipt)
    assert verify(workflow,rec,receipt,roles=['resume'])['resume']['path']==entry['path']
    repeated=prepare(workflow,rec,roles=['resume'])
    assert repeated['state']=='ready' and choose(repeated,'resume')['path']==entry['path']
    assert source.read_bytes() and before['title']==rec['title']


@pytest.mark.parametrize('strategy',['master','per-role'])
def test_reusable_scopes_do_not_leak_employer_target_and_keep_full_prepared_target_binding(case,tmp_path,tools,strategy):
    workflow,rec,paths=case;configured(workflow,tmp_path)
    proposal=CV.guided_choices(strategy=strategy,source=workflow.root/'resume/source.txt',recipe=tools[1],
        role_key='robotics',role_context={'focus':'Robotics'})
    select(workflow,proposal)
    calls=[];original=workflow.agents.task
    def agent(role,context):calls.append(copy.deepcopy(context));return original(role,context)
    workflow.agents.task=agent
    first=prepare(workflow,rec,roles=['resume']);assert first['state']=='ready',first['holds']
    other=dict(rec,id='job-two',company='Other employer',title='Other role',url='https://other.invalid/job')
    second=prepare(workflow,other,roles=['resume']);assert second['state']=='ready',second['holds']
    assert len(calls)==1 and 'Fixture company' not in json.dumps(calls[0]) and 'Other employer' not in json.dumps(calls[0])
    a,b=choose(first,'resume'),choose(second,'resume')
    assert a['sha256']==b['sha256'] and a['policy_digest']!=b['policy_digest'] and a['path']!=b['path']
    assert a['draft_evidence']==b['draft_evidence'] and a['generation_context_digest']==b['generation_context_digest']
    settings=read_json(workflow.root/'settings.json');settings['application_materials']['resume']['instructions']='Use the revised confirmed instructions.'
    write_json(workflow.root/'settings.json',settings)
    third=prepare(workflow,other,roles=['resume']);assert third['state']=='ready',third['holds']
    assert len(calls)==2


@pytest.mark.parametrize('attack',['read','write','shell','closure'])
def test_latex_refuses_external_paths_shell_escape_and_snapshot_traversal(tmp_path,tools,attack):
    outside=tmp_path/'private.txt';outside.write_text('Synthetic secret not in supplied snapshot.')
    payload=r'\input{'+str(outside)+'}' if attack=='read' else r'\newwrite\f\immediate\openout\f=../escape.txt\immediate\write\f{bad}'
    source=tmp_path/'source.tex';source.write_text('\\documentclass{article}\n\\begin{document}\n'+payload+'\n\\end{document}')
    selected=copy.deepcopy(tools[0])
    if attack=='shell':selected['latex']['argv'].append('-shell-escape')
    if attack=='closure':selected['files']={'../escape.tex':str(outside)}
    with pytest.raises(Refused):CV.extract(source,destination=tmp_path/'extracts',toolchain=selected)
    assert outside.read_text()=='Synthetic secret not in supplied snapshot.' and not (tmp_path/'escape.txt').exists()


def test_extraction_dependencies_and_no_guessed_profile_facts(case,tmp_path,tools):
    workflow,_,_=case;configured(workflow,tmp_path)
    pdf=real_pdf(tmp_path,tools)
    with pytest.raises(Refused):CV.extract(pdf,destination=tmp_path/'extracts')
    snapshot=CV.extract(pdf,destination=tmp_path/'extracts',toolchain=tools[0])
    workflow.agents.task=lambda *args:{'proposals':[{'path':'name.first','value':'Invented','evidence':[{'quote':'missing','source_sha256':sha(pdf)}]}]}
    with pytest.raises(Refused):CV.propose_profile(workflow,snapshot)


def test_guidance_holds_for_missing_explicit_role_context_or_toolchain(case):
    workflow,_,_=case
    proposal=CV.guided_choices(strategy='per-role',source=workflow.root/'resume/source.txt')
    assert set(proposal['needed_choices'])=={'role_key_and_context','renderer_recipe'}
    assert 'roles' not in proposal['settings'] and 'agent_commands' not in proposal['settings']


def test_as_is_text_is_actually_rendered_without_rewriting(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    source=workflow.root/'resume/source.txt'
    proposal=CV.guided_choices(strategy='as-is',source=source,recipe=tools[1])
    select(workflow,proposal)
    receipt=prepare(workflow,rec,roles=['resume'])
    assert receipt['state']=='ready',receipt['holds']
    entry=choose(receipt,'resume')
    assert entry['draft_sha256']==sha(source)
    extracted=CV.extract(entry['path'],destination=workflow.root/'resume/extractions',toolchain=tools[0])
    assert 'robot simulation' in extracted['material']['texts']['source.txt']
    workflow.agents.task=lambda *args:{'value':TEXT+' Silently revised.', 'evidence':[TEXT]}
    # A changed explicit instruction is not needed to invalidate the selected file:
    # without record cache evidence a new as-is build must still preserve exact text.
    source.write_text(TEXT+' Additional literal source text.')
    held=prepare(workflow,rec,roles=['resume'])
    assert held['state']=='held' and held['holds'][0]['code']=='MATERIAL_AS_IS'


def test_chosen_latex_conversion_flag_is_executed_and_preserved(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    proposal=CV.guided_choices(strategy='as-is',source=workflow.root/'resume/source.txt',recipe=tools[1],convert_latex=True)
    select(workflow,proposal)
    receipt=prepare(workflow,rec,roles=['resume'])
    assert receipt['state']=='ready',receipt['holds']
    assert receipt['strategy']['convert_latex'] is True and choose(receipt,'resume')['latex_source']


@pytest.mark.parametrize('changed',['source','profile','instructions','model','effort','prompt','template','role-key','role-context'])
def test_scoped_cache_binds_every_current_generation_input(case,tmp_path,tools,changed):
    workflow,rec,_=case;configured(workflow,tmp_path)
    proposal=CV.guided_choices(strategy='per-role',source=workflow.root/'resume/source.txt',recipe=tools[1],
        role_key='robotics',role_context={'focus':'robotics'})
    select(workflow,proposal)
    calls=[];original=workflow.agents.task
    def agent(role,context):calls.append(copy.deepcopy(context));return original(role,context)
    workflow.agents.task=agent
    first=prepare(workflow,rec,roles=['resume']);assert first['state']=='ready',first['holds']
    settings=read_json(workflow.root/'settings.json');choice=settings['application_materials']['resume']
    if changed=='source':(workflow.root/'resume/source.txt').write_text(TEXT+' Extra confirmed evidence.')
    if changed=='profile':workflow.material=lambda record,*,resume_source=None:dict(profile={'new_fact':'confirmed'},resume=Path(resume_source).read_text(),posting=record)
    if changed=='instructions':choice['instructions']='Use the newly confirmed wording.'
    if changed in ('model','effort'):
        # The actual transport asserts the original model and effort. These
        # deliberately different choices must reach it, never reuse cached bytes.
        settings['roles']['drafter']['model' if changed=='model' else 'reasoning_effort']='new-explicit-choice'
    if changed=='prompt':
        (workflow.root/'roles').mkdir();(workflow.root/'roles/drafter.md').write_text('Different confirmed drafter prompt.')
    if changed=='template':
        template=Path(tools[1]['template']['path']);template.write_text(template.read_text().replace('\\pagestyle{empty}','\\pagestyle{plain}'))
        settings['application_materials']['recipes']['chosen-cv']['template']['sha256']=sha(template)
    if changed=='role-key':choice['role_key']='controls'
    if changed=='role-context':choice['role_context']['focus']='controls'
    write_json(workflow.root/'settings.json',settings)
    second=prepare(workflow,rec,roles=['resume'])
    assert len(calls)==2
    if changed not in ('model','effort'):
        assert second['state']=='ready',second['holds']
        assert choose(first,'resume')['generation_context_digest']!=choose(second,'resume')['generation_context_digest']
    else:
        assert second['state']=='held' and not second['files']


def test_originating_generated_evidence_survives_ready_reuse_and_pure_verify_has_no_effects(case,tmp_path,tools,monkeypatch):
    workflow,rec,_=case;configured(workflow,tmp_path)
    select(workflow,CV.guided_choices(strategy='latex',source=workflow.root/'resume/source.txt',recipe=tools[1]))
    initial=prepare(workflow,rec,roles=['resume']);assert initial['state']=='ready',initial['holds']
    entry=choose(initial,'resume');persist(rec,initial)
    rec['materials']['prepared']={'resume':dict(receipt=str((Path(initial['directory'])/'receipt.json').relative_to(workflow.adir(rec['id']))),
        **{key:entry[key] for key in ('path','sha256','policy_digest','source_origin','source_path','source_sha256')},
        generation={key:entry[key] for key in ('draft_sha256','role','build','latex_source','generation_context_digest')})}
    workflow.agents.task=lambda *args:pytest.fail('A current proof reuses the originating generation.')
    repeated=prepare(workflow,rec,roles=['resume']);assert repeated['state']=='ready',repeated['holds']
    reused=choose(repeated,'resume')
    assert reused['path']==entry['path'] and reused['mode']=='ready' and reused['content_review_required']
    for key in ('draft_sha256','draft_evidence','role','build','latex_source','generation_context_digest'):
        assert reused[key]==entry[key]
    def snapshot():return {str(path):path.read_bytes() for path in workflow.root.rglob('*') if path.is_file()}
    before=snapshot()
    monkeypatch.setattr('subprocess.run',lambda *a,**kw:pytest.fail('verify must never run a tool'))
    assert verify(workflow,rec,repeated,roles=['resume'])['resume']['path']==entry['path']
    assert snapshot()==before


def test_extraction_attempt_paths_do_not_churn_prepared_policy_or_upload_path(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    source=real_pdf(tmp_path,tools)
    destination=workflow.root/'resume/extractions'
    first=CV.extract(source,destination=destination,toolchain=tools[0])
    second=CV.extract(source,destination=destination,toolchain=tools[0])
    assert first['text']==second['text'] and first['builds'][0]['argv']!=second['builds'][0]['argv']
    first_proposal=CV.guided_choices(strategy='master',source=source,recipe=tools[1],extraction=first)
    second_proposal=CV.guided_choices(strategy='master',source=source,recipe=tools[1],extraction=second)
    from application_materials import semantic_choices
    assert semantic_choices(first_proposal['settings']['application_materials'])==semantic_choices(second_proposal['settings']['application_materials'])
    select(workflow,first_proposal)
    a=prepare(workflow,rec,roles=['resume']);assert a['state']=='ready',a['holds']
    select(workflow,second_proposal)
    b=prepare(workflow,rec,roles=['resume']);assert b['state']=='ready',b['holds']
    assert choose(a,'resume')['path']==choose(b,'resume')['path']


def test_original_pdf_drift_after_extraction_cannot_reuse_generated_proof(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    source=real_pdf(tmp_path,tools)
    extracted=CV.extract(source,destination=workflow.root/'resume/extractions',toolchain=tools[0])
    select(workflow,CV.guided_choices(strategy='latex',source=source,recipe=tools[1],extraction=extracted))
    receipt=prepare(workflow,rec,roles=['resume']);assert receipt['state']=='ready',receipt['holds']
    persist(rec,receipt);source.write_bytes(source.read_bytes()+b'\nchanged')
    workflow.agents.task=lambda *args:pytest.fail('Stale extraction cannot trigger generation.')
    with pytest.raises(Refused):verify(workflow,rec,receipt,roles=['resume'])
    held=prepare(workflow,rec,roles=['resume']);assert held['state']=='held' and not held['files']


def test_latex_literal_text_cannot_become_commands(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    source=workflow.root/'resume/source.txt';source.write_text(TEXT+r' \input{/private/missing-secret} & 100% literal')
    select(workflow,CV.guided_choices(strategy='latex',source=source,recipe=tools[1]))
    receipt=prepare(workflow,rec,roles=['resume']);assert receipt['state']=='ready',receipt['holds']
    tex=Path(choose(receipt,'resume')['latex_source']['path']).read_text()
    assert r'\textbackslash{}input\{' in tex and r'\& 100\%' in tex


def test_latex_timeout_retains_log_without_outside_effects(tmp_path,tools):
    source=tmp_path/'endless.tex';source.write_text('\\documentclass{article}\n\\begin{document}\n\\loop\\iftrue\\repeat\n\\end{document}')
    selected=copy.deepcopy(tools[0]);selected['latex']['timeout_seconds']=1
    with pytest.raises(Refused) as error:CV.extract(source,destination=tmp_path/'extracts',toolchain=selected)
    assert error.value.code=='CV_BUILD' and list((tmp_path/'extracts').glob('extract-*/build.log'))


def test_tool_discovery_only_proposes_pinned_choices_and_never_executes_or_saves(tmp_path,tools,monkeypatch):
    def no_run(*args,**kwargs):pytest.fail('Tool discovery must not execute tools.')
    monkeypatch.setattr('subprocess.run',no_run)
    result=CV.toolchain_proposal(pdf_extractor=tools[0]['pdf']['argv'][0],latex_compiler=tools[0]['latex']['argv'][0],
        resource_roots=tools[0]['latex']['resource_roots'],template=tools[1]['template']['path'])
    assert result['requires_confirmation'] and not result['needed_choices']
    assert result['toolchain']['latex']['template']['sha256']==sha(tools[1]['template']['path'])
    assert CV.toolchain_proposal()['needed_choices']


@pytest.mark.parametrize('raw',[b'\xff\xfe',b'',b'\0binary'])
def test_invalid_text_sources_are_typed_holds(tmp_path,raw):
    source=tmp_path/'source.txt';source.write_bytes(raw)
    with pytest.raises(Refused):CV.extract(source,destination=tmp_path/'extracts')


def test_original_selected_symlink_target_cannot_drift_even_with_identical_text(tmp_path):
    original=tmp_path/'original.txt';original.write_text(TEXT)
    other=tmp_path/'other.txt';other.write_text(TEXT)
    selected=tmp_path/'selected.txt';selected.symlink_to(original)
    receipt=CV.extract(selected,destination=tmp_path/'extracts')
    selected.unlink();selected.symlink_to(other)
    with pytest.raises(Refused):CV.verify_extraction(receipt)


def test_generated_latex_source_proof_tampering_holds_pure_verify(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    select(workflow,CV.guided_choices(strategy='latex',source=workflow.root/'resume/source.txt',recipe=tools[1]))
    receipt=prepare(workflow,rec,roles=['resume']);assert receipt['state']=='ready',receipt['holds']
    entry=choose(receipt,'resume');persist(rec,receipt)
    Path(entry['latex_source']['path']).write_text('Changed source provenance after build.')
    with pytest.raises(Refused):verify(workflow,rec,receipt,roles=['resume'])


def test_latex_conversion_does_not_silently_tailor_to_the_application(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    select(workflow,CV.guided_choices(strategy='latex',source=workflow.root/'resume/source.txt',recipe=tools[1]))
    calls=[];original=workflow.agents.task
    def agent(role,context):calls.append(copy.deepcopy(context));return original(role,context)
    workflow.agents.task=agent
    receipt=prepare(workflow,rec,roles=['resume']);assert receipt['state']=='ready',receipt['holds']
    assert calls[0]['posting']=={} and choose(receipt,'resume')['document_scope']=='source'
    assert choose(receipt,'resume')['draft_sha256']==sha(workflow.root/'resume/source.txt')


def test_explicit_switch_to_as_is_can_select_a_previous_generated_pdf(case,tmp_path,tools):
    workflow,rec,_=case;configured(workflow,tmp_path)
    select(workflow,CV.guided_choices(strategy='latex',source=workflow.root/'resume/source.txt',recipe=tools[1]))
    initial=prepare(workflow,rec,roles=['resume']);assert initial['state']=='ready',initial['holds']
    entry=choose(initial,'resume');persist(rec,initial)
    rec['materials']['prepared']={'resume':dict(receipt=str((Path(initial['directory'])/'receipt.json').relative_to(workflow.adir(rec['id']))),
        **{key:entry[key] for key in ('path','sha256','policy_digest','source_origin','source_path','source_sha256')},
        generation={key:entry[key] for key in ('draft_sha256','build','latex_source')})}
    select(workflow,CV.guided_choices(strategy='as-is',source=entry['path']))
    workflow.agents.task=lambda *args:pytest.fail('An explicit as-is PDF selection needs no model.')
    reused=prepare(workflow,rec,roles=['resume']);assert reused['state']=='ready',reused['holds']
    selected=choose(reused,'resume')
    assert selected['sha256']==entry['sha256'] and selected['policy_digest']!=entry['policy_digest']
    assert selected['content_review_required'] and selected['build']==entry['build']
    persist(rec,reused)
    assert verify(workflow,rec,reused,roles=['resume'])['resume']['path']==selected['path']


def test_existing_latex_can_be_used_as_is_without_rewriting_or_a_model(case,tmp_path,tools):
    workflow,rec,_=case
    source=tmp_path/'existing.tex';source.write_text(CV.latex_document(TEXT,tools[1]))
    original=source.read_bytes()
    extracted=CV.extract(source,destination=workflow.root/'resume/extractions',toolchain=tools[0])
    proposal=CV.guided_choices(strategy='as-is',source=source,extraction=extracted)
    assert not proposal['needed_choices'] and proposal['settings']['application_materials']['resume']['mode']=='ready'
    select(workflow,proposal);rec['materials'].pop('resume_pdf')
    receipt=prepare(workflow,rec,roles=['resume']);assert receipt['state']=='ready',receipt['holds']
    assert choose(receipt,'resume')['sha256']==extracted['pdf']['sha256'] and source.read_bytes()==original
    persist(rec,receipt)
    assert verify(workflow,rec,receipt,roles=['resume'])
    source.write_text(source.read_text()+'\n% Changed selected source\n')
    with pytest.raises(Refused):verify(workflow,rec,receipt,roles=['resume'])


@pytest.mark.parametrize('strategy,scope',[('master','master'),('latex','source'),('as-is','source'),('per-role','per-role')])
def test_raw_generate_choices_use_saved_strategy_scope_without_employer_leak(case,tmp_path,tools,strategy,scope):
    workflow,rec,_=case;configured(workflow,tmp_path)
    settings=read_json(workflow.root/'settings.json')
    settings.update(resume_mode=strategy,resume_strategy={'strategy':strategy,'instructions':''},application_materials={
        'resume':{'mode':'generate','source':str(workflow.root/'resume/source.txt'),'recipe':'chosen'},
        'recipes':{'chosen':tools[1]}})
    if scope=='per-role':settings['application_materials']['resume'].update(role_key='robotics',role_context={'focus':'controls'})
    write_json(workflow.root/'settings.json',settings);workflow.settings=settings
    write_json(workflow.root/'resume/selection.json',settings['resume_strategy'])
    original_material=workflow.material
    workflow.material=lambda record,**kwargs:dict(original_material(record,**kwargs),site_knowledge={'employer':record['company'],'url':record['url']})
    calls=[];original_agent=workflow.agents.task
    def agent(role,context):calls.append(copy.deepcopy(context));return original_agent(role,context)
    workflow.agents.task=agent
    rec.update(company='Employer A',title='Role A',url='https://employer-a.invalid/job',site='employer-a')
    first=prepare(workflow,rec,roles=['resume']);assert first['state']=='ready',first['holds']
    other=dict(rec,id='job-two',company='Employer B',title='Role B',url='https://employer-b.invalid/job',site='employer-b')
    second=prepare(workflow,other,roles=['resume']);assert second['state']=='ready',second['holds']
    assert len(calls)==1 and 'site_knowledge' not in calls[0]
    assert calls[0]['document_scope']==scope
    assert calls[0]['posting']==({'role_key':'robotics','role_context':{'focus':'controls'}} if scope=='per-role' else {})
    for token in ('Employer A','Role A','employer-a','Employer B','Role B','employer-b'):
        assert token not in json.dumps(calls[0])
    a,b=choose(first,'resume'),choose(second,'resume')
    assert a['document_scope']==b['document_scope']==scope
    assert a['sha256']==b['sha256'] and a['policy_digest']!=b['policy_digest'] and a['path']!=b['path']


@pytest.mark.parametrize('missing',['role_key','role_context'])
def test_raw_per_role_strategy_without_required_context_holds_before_agent(case,tmp_path,tools,missing):
    workflow,rec,_=case;configured(workflow,tmp_path)
    choice={'mode':'generate','source':str(workflow.root/'resume/source.txt'),'recipe':'chosen',
            'role_key':'robotics','role_context':{'focus':'controls'}}
    choice.pop(missing)
    settings=read_json(workflow.root/'settings.json')
    settings.update(resume_mode='per-role',resume_strategy={'strategy':'per-role'},
                    application_materials={'resume':choice,'recipes':{'chosen':tools[1]}})
    write_json(workflow.root/'settings.json',settings);write_json(workflow.root/'resume/selection.json',settings['resume_strategy'])
    workflow.agents.task=lambda *a:pytest.fail('Missing per-role context must hold before any model call.')
    receipt=prepare(workflow,rec,roles=['resume'])
    assert receipt['state']=='held' and not receipt['files'] and receipt['holds'][0]['code']=='MATERIAL_SCOPE'


@pytest.mark.parametrize('strategy',['as-is','master','latex'])
@pytest.mark.parametrize('same_bytes',[False,True])
def test_guidance_refuses_extraction_for_a_different_original_source(tmp_path,strategy,same_bytes):
    chosen=tmp_path/'chosen-a.txt';chosen.write_text(TEXT)
    other=tmp_path/'other-b.txt';other.write_text(TEXT if same_bytes else 'Different synthetic CV source B.')
    extraction=CV.extract(other,destination=tmp_path/'extracts')
    before={str(path):path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    with pytest.raises(Refused) as error:CV.guided_choices(strategy=strategy,source=chosen,extraction=extraction)
    assert error.value.code=='CV_SOURCE_MISMATCH'
    assert {str(path):path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}==before


def test_guidance_accepts_declared_original_alias_and_canonical_path_but_not_new_alias(tmp_path):
    source=tmp_path/'original.txt';source.write_text(TEXT)
    alias=tmp_path/'chosen.txt';alias.symlink_to(source)
    snapshot=CV.extract(alias,destination=tmp_path/'extracts')
    for choice in (source,alias):
        proposal=CV.guided_choices(strategy='master',source=choice,extraction=snapshot)
        assert proposal['settings']['application_materials']['resume']['source']==snapshot['text']['path']
    undeclared=tmp_path/'unreviewed-alias.txt';undeclared.symlink_to(source)
    with pytest.raises(Refused) as error:CV.guided_choices(strategy='master',source=undeclared,extraction=snapshot)
    assert error.value.code=='CV_SOURCE_MISMATCH'


def test_guidance_cannot_replace_original_with_a_declared_dependency_alias(tmp_path,tools):
    source=tmp_path/'existing.tex';source.write_text('\\documentclass{article}\n\\begin{document}\n\\input{section}\n\\end{document}\n')
    part=tmp_path/'section.tex';part.write_text(TEXT)
    snapshot=CV.extract(source,destination=tmp_path/'extracts',toolchain=dict(tools[0],files={'section.tex':str(part)}))
    assert str(part) in snapshot['source_choices']
    with pytest.raises(Refused) as error:CV.guided_choices(strategy='master',source=part,extraction=snapshot)
    assert error.value.code=='CV_SOURCE_MISMATCH'
