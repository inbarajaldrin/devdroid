"""Public source selector feeds the existing preparer and exact reuse verifier."""
import environment
import copy
import json
from pathlib import Path
import shutil

import pytest

import application_materials as M
import integrations
from integrations import run as dependency_run
from runtime import Refused, read_json, write_json
from test_site_companies import public_runtime
from test_source_materials import world
from test_workflow import make_system

PDF = b'%PDF-1.4\nExplicit source bytes\n%%EOF\n'
CHANGED = b'%PDF-1.4\nUpdated explicit source bytes\n%%EOF\n'


@pytest.fixture
def selected(world, monkeypatch):
    origin,path=world['admit']('base/cv/file.pdf',PDF)
    world['owner']()  # Persist the exact private registry pins.
    default=Path.home()/'.opencli/clis'
    shutil.copytree(world['clis'],default)
    monkeypatch.setattr(integrations,'run',dependency_run)
    system=make_system(world['root'])
    config={'resume':{'mode':'source-policy','inputs':{'resume_arg':'/career/base/cv/file.pdf'}},
            'source_policy':copy.deepcopy(world['policy'])}
    settings=read_json(system.root/'settings.json');settings['application_materials']=config
    write_json(system.root/'settings.json',settings);system.settings=settings
    return system,world,path


def prepare(system,roles=None):
    result=system.dispatch('prepare-materials','job-one',roles=roles or ['resume'])
    assert result['state']=='ready',result['holds']
    return result


def test_actual_public_source_to_immutable_preparation_and_pure_reuse(selected,monkeypatch):
    system,world,path=selected;before=path.read_bytes()
    receipt=prepare(system);entry=M.choose(receipt,'resume')
    assert entry['source_origin']==M.SOURCE_POLICY_ORIGIN
    assert entry['name']=='Fixture_Person_CV_Example_Company.pdf'
    assert Path(entry['path']).read_bytes()==before==path.read_bytes()
    assert entry['source_context']['evidence']['result']['how']=='--resume'
    assert entry['source_context']['record']=={'id':'job-one','company':'Example Company'}
    rec=system.record('job-one')
    monkeypatch.setattr(M,'_publish',lambda *a:pytest.fail('Verification must not prepare files.'))
    assert system.verified_materials(rec)['resume']==entry
    assert not system.browser.opened and not system.browser.writes and not system.agents.tasks


def test_record_branch_repeated_preparation_preserves_exact_original_input(selected):
    system,world,path=selected
    settings=read_json(system.root/'settings.json');settings['application_materials']['resume']['inputs']={}
    write_json(system.root/'settings.json',settings);system.settings=settings
    rec=system.record('job-one');rec['materials']={'resume_pdf':'/career/base/cv/file.pdf'};system.save(rec)
    first=prepare(system);rec=system.record('job-one');before=system.material_digest(rec)
    assert first['files']['resume']['source_context']['record']['materials']['resume_pdf']=='/career/base/cv/file.pdf'
    second=prepare(system)
    assert second['files']['resume']['path']==first['files']['resume']['path']
    assert second['files']['resume']['source_context']==first['files']['resume']['source_context']
    rec=system.record('job-one');assert system.material_digest(rec)==before
    assert system.verified_materials(rec)['resume']['path']==first['files']['resume']['path']
    # Ledger-only changes do not alter the source's declared input.
    rec['history']=[{'note':'A local journal entry'}];rec['status']='queued';system.save(rec)
    assert system.verified_materials(rec)['resume']['path']==first['files']['resume']['path']


def test_fresh_source_edit_invalidates_reuse_but_refresh_uses_new_bytes(selected):
    system,world,path=selected
    first=prepare(system);rec=system.record('job-one');before=system.material_digest(rec)
    path.write_bytes(CHANGED)
    assert system.material_digest(rec)!=before
    with pytest.raises(Refused):system.verified_materials(rec)
    assert Path(first['files']['resume']['path']).read_bytes()==PDF
    second=prepare(system)
    assert second['files']['resume']['path']!=first['files']['resume']['path']
    assert Path(second['files']['resume']['path']).read_bytes()==CHANGED
    assert system.verified_materials(system.record('job-one'))['resume']['sha256']==second['files']['resume']['sha256']


@pytest.mark.parametrize('change',['record','evidence','target','source-path'])
def test_tampered_stored_selection_cannot_retarget_a_prepared_alias(selected,change):
    system,world,path=selected
    settings=read_json(system.root/'settings.json');settings['application_materials']['resume']['inputs']={}
    write_json(system.root/'settings.json',settings);system.settings=settings
    rec=system.record('job-one');rec['materials']={'resume_pdf':'/career/base/cv/file.pdf'};system.save(rec)
    receipt=prepare(system);entry=receipt['files']['resume']
    if change=='record':entry['source_context']['record']['materials']['resume_pdf']='/career/base/cv/other.pdf'
    elif change=='evidence':entry['source_context']['evidence']['result']['how']='forged'
    elif change=='target':entry['source_context']['policy']['target']['id']='other-posting'
    else:entry['source_path']=str(system.root/'resume/equal-byte-other.pdf')
    write_json(Path(receipt['directory'])/'receipt.json',receipt)
    result=system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert result['state']=='held' and not result['files']
    assert system.record('job-one')['materials']['resume_pdf']==entry['path']
    with pytest.raises(Refused):system.verified_materials(system.record('job-one'))


@pytest.mark.parametrize('change',['binding','readset','module','inputs','provider-policy'])
def test_changed_live_source_closure_or_choice_refuses_approved_reuse(selected,change):
    system,world,path=selected;prepare(system);rec=system.record('job-one')
    settings=read_json(system.root/'settings.json');config=settings['application_materials']
    if change=='binding':(system.root/config['source_policy']['binding']['path']).write_text('{}')
    elif change in ('readset','module'):
        filename='material-readset.json' if change=='readset' else 'material-policy.py'
        (Path.home()/'.opencli/clis/application-routing'/filename).write_text('changed')
    elif change=='inputs':config['resume']['inputs']['generic']=True
    else:config['source_policy']['source_files']['apply.py']='0'*64
    write_json(system.root/'settings.json',settings);system.settings=settings
    with pytest.raises(Refused):system.verified_materials(rec)
    assert not system.browser.opened and not system.browser.writes


@pytest.mark.parametrize('kind',['missing','not-pdf','instructions'])
def test_unavailable_invalid_or_rewriting_source_selection_is_a_hold(selected,kind):
    system,world,path=selected;settings=read_json(system.root/'settings.json')
    if kind=='missing':settings['application_materials']['resume']['inputs']['resume_arg']='/career/absent.pdf'
    elif kind=='not-pdf':path.write_bytes(b'not a PDF')
    else:settings['application_materials']['resume']['instructions']='Rewrite my CV'
    write_json(system.root/'settings.json',settings);system.settings=settings
    before=copy.deepcopy(system.record('job-one'))
    result=system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert result['state']=='held' and not result['files']
    assert system.record('job-one')==before and not system.browser.opened


def test_portfolio_uses_same_owner_and_source_owned_exclusions(selected):
    system,world,path=selected
    origin,portfolio=world['admit']('base/cv/portfolio.pdf',PDF.replace(b'Explicit source',b'Portfolio'))
    world['owner']()
    settings=read_json(system.root/'settings.json');config=settings['application_materials']
    config['source_policy']=copy.deepcopy(world['policy']);config['portfolio']={'mode':'source-policy'}
    write_json(system.root/'settings.json',settings);system.settings=settings
    rec=system.record('job-one');rec['materials']={'resume_pdf':'/career/base/cv/file.pdf',
        'portfolio_pdf':'/career/base/cv/portfolio.pdf'};system.save(rec)
    receipt=prepare(system,['resume','portfolio']);entries=system.verified_materials(system.record('job-one'))
    assert set(entries)=={'resume','portfolio'}
    assert entries['portfolio']['name']=='Fixture_Person_Portfolio_Example_Company.pdf'
    assert Path(entries['portfolio']['path']).read_bytes()==portfolio.read_bytes()
    # Changing to the same source as the resume is rejected by original portfolio policy.
    rec=system.record('job-one');rec['materials']['portfolio_pdf']='/career/base/cv/file.pdf';system.save(rec)
    held=system.dispatch('prepare-materials','job-one',roles=['portfolio'])
    assert held['state']=='held' and not held['files']


def test_source_default_is_selected_by_the_public_policy_and_receipted_without_an_override(selected):
    system,world,path=selected
    readset=json.loads((world['site']/'material-readset.json').read_text())
    default=next(item for item in readset['operations']['resume']['literal_files'] if item['anchor']=='career')
    _,actual=world['admit']('/'.join(default['parts']),PDF)
    world['owner']()
    settings=read_json(system.root/'settings.json')
    settings['application_materials']['source_policy']=copy.deepcopy(world['policy'])
    settings['application_materials']['resume']['inputs']={}
    write_json(system.root/'settings.json',settings);system.settings=settings
    receipt=prepare(system)
    assert receipt['files']['resume']['source_context']['evidence']['result']['how'].startswith('default ')
    assert Path(receipt['files']['resume']['path']).read_bytes()==actual.read_bytes()
    assert system.verified_materials(system.record('job-one'))['resume']['path']==receipt['files']['resume']['path']


def test_changed_source_after_publication_retains_attempt_but_does_not_select_it(selected,monkeypatch):
    system,world,path=selected;before=copy.deepcopy(system.record('job-one'))
    publish=M._publish;attempts=[]
    def changed(*args):
        target=publish(*args);attempts.append(target);path.write_bytes(CHANGED);return target
    monkeypatch.setattr(M,'_publish',changed)
    receipt=system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert receipt['state']=='held' and not receipt['files']
    assert receipt['holds'][0]['code']=='SOURCE_MATERIAL_CHANGED'
    assert attempts[0].read_bytes()==PDF and system.record('job-one')==before


def test_public_cli_prepare_then_actual_fill_request_binds_source_bytes(selected,capsys):
    import career
    from current_requests import CurrentRequests
    system,world,path=selected
    assert career.main(['--home',str(system.root),'prepare-materials','job-one','--roles','resume'])==0
    prepared=json.loads(capsys.readouterr().out)
    assert prepared['state']=='ready'
    system.dispatch('pick','job-one',decision='approved')
    system.dispatch('fill','job-one')
    rec=system.record('job-one');entry=system.verified_materials(rec)['resume']
    uploads=[value for name,value,kind in system.browser.writes if kind=='file']
    assert uploads==[entry['path']] and Path(uploads[0]).read_bytes()==PDF
    assert not system.browser.clicks
    requests=CurrentRequests(system.root)
    snapshot=requests.snapshot(system,'job-one')
    request=requests.issue(system,[snapshot],by='phone')
    path.write_bytes(CHANGED)
    with pytest.raises(Refused):requests.validate(system,request['id'],'job-one')
    assert Path(entry['path']).read_bytes()==PDF


@pytest.mark.parametrize('comparison',[None,'/career/base/cv/file.pdf'])
def test_actual_explicit_resume_override_is_never_published_as_portfolio(selected,comparison):
    system,world,path=selected
    world['admit']('base/cv/override.pdf',PDF.replace(b'Explicit source',b'Explicit override'))
    world['owner']()
    settings=read_json(system.root/'settings.json');config=settings['application_materials']
    config['source_policy']=copy.deepcopy(world['policy'])
    config['resume']['inputs']['resume_arg']='/career/base/cv/override.pdf'
    config['portfolio']={'mode':'source-policy','inputs':({'resume':comparison} if comparison else {})}
    write_json(system.root/'settings.json',settings);system.settings=settings
    rec=system.record('job-one');rec['materials']={'resume_pdf':'/career/base/cv/file.pdf',
        'portfolio_pdf':'/career/base/cv/override.pdf'};system.save(rec)
    before=copy.deepcopy(rec)
    result=system.dispatch('prepare-materials','job-one',roles=['resume','portfolio'])
    assert result['state']=='held' and 'portfolio' not in result['files']
    assert system.record('job-one')==before


def test_new_explicit_resume_does_not_open_an_unused_owned_receipt(selected,monkeypatch):
    system,world,path=selected;old=prepare(system)
    _,other=world['admit']('base/cv/new.pdf',CHANGED);world['owner']()
    settings=read_json(system.root/'settings.json')
    settings['application_materials']['source_policy']=copy.deepcopy(world['policy'])
    settings['application_materials']['resume']['inputs']['resume_arg']='/career/base/cv/new.pdf'
    write_json(system.root/'settings.json',settings);system.settings=settings
    (Path(old['directory'])/'receipt.json').unlink()
    monkeypatch.setattr(M,'_source_copy_entry',lambda *a:pytest.fail('The source did not demand its old record fallback.'))
    result=prepare(system)
    assert result['files']['resume']['source_path']==str(other)
    assert Path(result['files']['resume']['path']).read_bytes()==CHANGED


def test_missing_demanded_receipt_cannot_turn_a_prepared_copy_into_an_original(selected):
    system,world,path=selected;old=prepare(system)
    settings=read_json(system.root/'settings.json');settings['application_materials']['resume']['inputs']={}
    write_json(system.root/'settings.json',settings);system.settings=settings
    (Path(old['directory'])/'receipt.json').unlink()
    result=system.dispatch('prepare-materials','job-one',roles=['resume'])
    assert result['state']=='held' and not result['files']
    assert result['holds'][0]['code']=='MATERIAL_RECEIPT'


def test_other_resume_backend_cannot_silently_omit_the_uploaded_resume_comparison(selected):
    system,world,path=selected
    settings=read_json(system.root/'settings.json');config=settings['application_materials']
    config['resume']={'mode':'ready','source':str(path)};config['portfolio']={'mode':'source-policy'}
    write_json(system.root/'settings.json',settings);system.settings=settings
    result=system.dispatch('prepare-materials','job-one',roles=['portfolio'])
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_SOURCE_REQUIRED'
