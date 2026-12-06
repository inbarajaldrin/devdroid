"""Synthetic confirmed migration retains proposals without activating a policy."""
import environment
import copy
from dataclasses import replace
import json
from pathlib import Path
import shutil

import pytest

import migration
import source_material_bindings as bindings
from integrations import run as dependency_run
from runtime import Refused, read_json
from site_adapter_import import Source
from site_adapters import SiteAdapters
from site_material_policy import render_material_policy
from site_port_protocol import prepare_port
from source_materials import SourceMaterials, validate_binding
from test_migration import move, harness
from test_site_companies import public_runtime


@pytest.fixture
def proposed(move, public_runtime, monkeypatch, request):
    source,target,operations,calls=move
    native=getattr(request,'param','harness')=='career'
    if native:
        source=source.with_name('native-only')
        for part in ('data/postings','data/questions','data/applications'):(source/part).mkdir(parents=True,exist_ok=True)
        (source/'data/postings/native.json').write_text('{"id":"native","status":"new"}')
        (source/'data/chat.json').write_text('[]')
        for name,text in [('profile.yml','name: Fixture'),('writing.md','Synthetic voice'),('rulings.md','Fixture rulings')]:
            (source/name).write_text(text)
    tools=source/('tools' if native else 'harness/tools')
    shutil.copytree(Path(__file__).parent/'fixtures/site-material-policy',tools)
    chosen=source/('resume/chosen.pdf' if native else 'base/cv/flavors/Aldrin Inbaraj - CV (2-page).pdf')
    chosen.parent.mkdir(parents=True,exist_ok=True);chosen.write_bytes(b'synthetic migration CV')
    state=dict(pending=[],policy=True,module=True,conversions=0,change=False,tamper=False)
    def convert(material, original_tools, stage, config, settings, companies_present, **options):
        assert original_tools==tools
        state['conversions']+=1
        model=Source(original_tools);rendered=render_material_policy(model)
        port=prepare_port(model,'application-routing','material-policy',rendered)
        site=stage/'application-routing';site.mkdir(parents=True)
        for name,text in port['files'].items():(site/name).write_text(text)
        (site/'career.json').write_text(json.dumps(dict(version=1,site='application-routing',
            platform=dict(version=1,commands={},notes=[]),companies={'material-policy':dict(version=1,
            commands={'detail':port['command']},notes=port['notes'])})))
        policy=dict(rendered['material_resolver'],files=port['file_hashes'],
            notes=[dict(path=name,sha256=port['file_hashes'][name]) for name in port['notes']],
            source_files=port['source_files'],proof=port['proof'],readset=port['material_readset'])
        if not state['module']:policy['source_files'].pop('apply.py')
        pending=copy.deepcopy(state['pending'])
        # Completeness is an explicit converter protocol fixture, not retirement
        # evidence for the original module. The emitted policy/CLI are actual.
        receipt=dict(conversion={'proposed_source_policy':policy if state['policy'] else None},
            company_conversion=None,files=migration._staged_files(stage),pending=pending,
            complete=not pending,registration_needs=[])
        if state['conversions']==3 and state['change']:receipt['unexpected']='changed conversion'
        if state['conversions']==3 and state['tamper']:
            path=site/'material-readset.json';path.write_bytes(path.read_bytes()+b'\n')
        return receipt
    monkeypatch.setattr(migration,'_convert_adapters',convert)
    return dict(source=source,target=target,operations=operations,calls=calls,state=state,chosen=chosen)


def journal_for(fixture):
    return read_json(next(fixture['target'].parent.glob('career-migrations/*/receipt.json')))


def check_artifacts(home, state):
    assert state['status']=='proposed'
    for path,sha in state['files'].items():assert migration.checksum(home/path)==sha
    binding=read_json(home/state['proposed_binding']['path'])
    index=read_json(home/binding['source_index']['path'])
    validate_binding(binding,index)
    assert index['version']==2
    return binding


def test_actual_migrate_proposes_before_carry_without_activation_or_added_copy_scan(proposed,monkeypatch):
    f=proposed;plan=migration.preview(f['source']);counts={'source':0,'backup':0};reads=[];writes=[]
    inventory=migration.inventory
    def observed(path):
        path=Path(path)
        if path==f['source']:counts['source']+=1
        if path.name=='source' and path.parent.parent.name=='backups':counts['backup']+=1
        return inventory(path)
    monkeypatch.setattr(migration,'inventory',observed)
    original=migration._source_material_bindings
    from source_materials import _Root
    read=_Root.read
    def capture(*args,**kwargs):
        with monkeypatch.context() as scoped:
            def bounded(self,path):reads.append(path);return read(self,path)
            scoped.setattr(_Root,'read',bounded)
            return original(*args,**kwargs)
    monkeypatch.setattr(migration,'_source_material_bindings',capture)
    open_path=Path.open
    def journal_before_write(path,mode='r',*args,**kwargs):
        if mode=='xb':
            journal=journal_for(f);state=journal.get('source_material_bindings')
            if state and any(Path(path)==Path(journal['home'])/relative for relative in state['files']):
                assert state['status']=='staging';writes.append(str(path))
        return open_path(path,mode,*args,**kwargs)
    monkeypatch.setattr(Path,'open',journal_before_write)
    def carry(context):
        home=Path(context['home']);journal=read_json(context['evidence'])
        state=journal['source_material_bindings'];check_artifacts(home,state)
        assert not state['pending'] and not journal.get('promotion_started')
        settings=read_json(home/'settings.json')
        assert 'source_policy' not in settings.get('application_materials',{})
        assert not any((r.get('materials') or {}).get('prepared') for r in
            [read_json(p) for p in (home/'data/postings').glob('*.json')])
        # Inspect the proposal explicitly; this does not select a runtime choice.
        policy=dict(plan['adapters']['conversion']['proposed_source_policy'],binding=state['proposed_binding'])
        owner=SourceMaterials(home,policy,adapters=SiteAdapters(home/'.private/opencli-stage',runner=dependency_run))
        assert owner.select({'id':'probe'},'resume',{}).read_verified()==b'synthetic migration CV'
        f['calls'].append(('carry',copy.deepcopy(context)))
        return {'ok':True}
    result=migration.migrate(plan,confirmation=plan['digest'],operations=replace(f['operations'],carry=carry))
    journal=read_json(result['receipt']);check_artifacts(f['target'],journal['source_material_bindings'])
    assert counts=={'source':4,'backup':3}  # Fresh preview plus the three existing _verify calls.
    assert len(reads)==3 and reads[0].endswith('/source/harness/tools/apply.py')
    assert reads[1].endswith('/source/harness/data/postings/acme--robot-intern.json')
    assert reads[2]=='data/postings/acme--robot-intern.json'
    assert len(writes)==3
    assert 'source_policy' not in read_json(f['target']/'settings.json').get('application_materials',{})


def test_pending_helpers_retain_proposal_but_never_carry_or_publish(proposed):
    f=proposed;f['state']['pending']=[dict(code='SOURCE_HELPER_PENDING',source='apply.py',definitions=['stage_for_submission'])]
    plan=migration.preview(f['source'])
    with pytest.raises(Refused):migration.migrate(plan,confirmation=plan['digest'],operations=f['operations'])
    journal=journal_for(f);check_artifacts(Path(journal['home']),journal['source_material_bindings'])
    assert journal['adapters']['pending']==f['state']['pending']
    assert journal['failure']['code']=='MIGRATION_ADAPTERS' and journal['status']=='rolled_back'
    assert 'carry' not in [name for name,_ in f['calls']] and not f['target'].exists()
    assert not (Path.home()/'.opencli/clis').exists()


@pytest.mark.parametrize('failure',['receipt','readset'])
def test_changed_evidence_cannot_publish_binding_or_carry(proposed,failure):
    f=proposed;f['state']['change' if failure=='receipt' else 'tamper']=True
    plan=migration.preview(f['source'])
    with pytest.raises(Refused):migration.migrate(plan,confirmation=plan['digest'],operations=f['operations'])
    journal=journal_for(f)
    assert 'source_material_bindings' not in journal
    assert journal['failure']['code']==('MIGRATION_ADAPTERS' if failure=='receipt' else 'SOURCE_MATERIAL_BUILD')
    assert not f['target'].exists() and 'carry' not in [name for name,_ in f['calls']]


def test_unrecognized_policy_creates_no_binding_or_choice(proposed):
    f=proposed;f['state']['policy']=False;plan=migration.preview(f['source'])
    result=migration.migrate(plan,confirmation=plan['digest'],operations=f['operations'])
    assert 'source_material_bindings' not in read_json(result['receipt'])
    assert not (f['target']/'.private/material-source-bindings').exists()


def test_claimed_policy_without_original_module_declaration_refuses_without_invention(proposed):
    f=proposed;f['state']['module']=False;plan=migration.preview(f['source'])
    with pytest.raises(Refused):migration.migrate(plan,confirmation=plan['digest'],operations=f['operations'])
    journal=journal_for(f)
    assert 'source_material_bindings' not in journal and 'carry' not in [name for name,_ in f['calls']]
    assert journal['failure']['code']=='MIGRATION_MATERIAL_BINDINGS'


@pytest.mark.parametrize('proposed',['career'],indirect=True)
def test_native_migrate_uses_actual_material_relative_tools_declaration(proposed):
    f=proposed;plan=migration.preview(f['source'])
    assert plan['layout']=='career' and plan['adapters']['source_tools']=='tools'
    result=migration.migrate(plan,confirmation=plan['digest'],operations=f['operations'])
    state=read_json(result['receipt'])['source_material_bindings']
    binding=check_artifacts(f['target'],state)
    assert binding['roots']['harness']['namespace']==str(f['source'])
    assert binding['roots']['career']['namespace']==str(f['source'].parent)
    proof=read_json(next(f['target'].glob('.private/backups/*/material-binding-evidence.json')))
    assert proof['source_module']['source']=='tools/apply.py'


def test_health_rollback_retains_proposed_metadata_without_activation(proposed):
    f=proposed;plan=migration.preview(f['source'])
    def fail(context):raise Refused('FIXTURE_HEALTH','Synthetic health failure.')
    with pytest.raises(Refused):
        migration.migrate(plan,confirmation=plan['digest'],operations=replace(f['operations'],health=fail))
    journal=journal_for(f);check_artifacts(Path(journal['home']),journal['source_material_bindings'])
    assert journal['status']=='rolled_back' and Path(journal['home']).name=='retained-home'
    assert not f['target'].exists()
    assert 'source_policy' not in read_json(Path(journal['home'])/'settings.json').get('application_materials',{})


def test_metadata_targets_are_new_only_before_first_artifact_write(proposed,monkeypatch):
    f=proposed;plan=migration.preview(f['source']);original=bindings.preview;collision=[]
    def occupy(home,*args,**kwargs):
        result=original(home,*args,**kwargs)
        path=Path(home)/result['proposed_binding']['path'];path.parent.mkdir(parents=True)
        path.write_text('preserve existing metadata');collision.append(path)
        return result
    monkeypatch.setattr(bindings,'preview',occupy)
    with pytest.raises(Refused):migration.migrate(plan,confirmation=plan['digest'],operations=f['operations'])
    journal=journal_for(f)
    assert journal['failure']['code']=='MIGRATION_MATERIAL_BINDINGS'
    assert collision[0].read_text()=='preserve existing metadata'
    assert 'source_material_bindings' not in journal and 'carry' not in [name for name,_ in f['calls']]


def test_racing_artifact_creation_is_retained_with_staging_journal(proposed,monkeypatch):
    f=proposed;plan=migration.preview(f['source']);open_path=Path.open;collision=[]
    def race(path,mode='r',*args,**kwargs):
        if mode=='xb' and not collision:
            journal=journal_for(f);state=journal.get('source_material_bindings')
            if state and any(Path(path)==Path(journal['home'])/relative for relative in state['files']):
                with open_path(path,'wb') as stream:stream.write(b'concurrent private metadata')
                collision.append(Path(path))
        return open_path(path,mode,*args,**kwargs)
    monkeypatch.setattr(Path,'open',race)
    with pytest.raises(Refused) as error:migration.migrate(plan,confirmation=plan['digest'],operations=f['operations'])
    journal=journal_for(f)
    assert journal['failure']['code']=='MIGRATION_MATERIAL_BINDINGS', repr(error.value.__cause__)
    assert journal['source_material_bindings']['status']=='staging'
    assert collision[0].read_bytes()==b'concurrent private metadata'
    assert 'carry' not in [name for name,_ in f['calls']]


def test_unresolved_record_choice_remains_visible_proposal_data(proposed):
    f=proposed;raw=f['source']/'harness/data/postings/acme--robot-intern.json'
    record=read_json(raw);record['materials']['resume_pdf']='base/cv/main.pdf'
    raw.write_text(json.dumps(record));plan=migration.preview(f['source'])
    def carry(context):
        state=read_json(context['evidence'])['source_material_bindings']
        assert state['status']=='proposed' and state['pending'][0]['code']=='SOURCE_MATERIAL_RECORD_UNRESOLVED'
        assert 'source_policy' not in read_json(Path(context['home'])/'settings.json').get('application_materials',{})
        return {'ok':True}
    result=migration.migrate(plan,confirmation=plan['digest'],operations=replace(f['operations'],carry=carry))
    state=read_json(result['receipt'])['source_material_bindings']
    binding=check_artifacts(f['target'],state)
    assert binding['record_links'][0]['fields'][0]['origin_id'] is None and state['pending']
