"""Trusted importer observations into actual pinned public source policy."""
import environment
import copy
import json
from pathlib import Path
import shutil

import pytest

import migration
import source_material_bindings as B
from integrations import run as dependency_run
from runtime import Refused, read_json, write_json
from site_adapters import SiteAdapters
from source_materials import SourceMaterials, validate_binding
from test_site_companies import public_runtime
from test_source_materials import world, sha


@pytest.fixture
def imported(world, tmp_path):
    def build(*, layout='harness', reference=None):
        source = tmp_path/'old-Career'
        if layout=='career':source /= 'harness'
        tools = source/('harness/tools' if layout=='harness' else 'tools')
        shutil.copytree(Path(__file__).parent/'fixtures/site-material-policy',tools)
        material = source/'harness' if layout=='harness' else source
        (material/'resume').mkdir()
        cv = source/'base/cv/flavors' if layout=='harness' else material/'resume'
        cv.mkdir(parents=True,exist_ok=True)
        chosen = cv/'Aldrin Inbaraj - CV (2-page).pdf'
        chosen.write_bytes(b'synthetic chosen CV bytes')
        postings = material/'data/postings';postings.mkdir(parents=True)
        if layout=='harness':(material/'data/chat').mkdir()
        record = dict(id='posting',version=3,status='queued',company='Fixture',ruling={})
        if reference is not None:
            record['materials']={'resume_pdf':str(chosen) if reference=='absolute' else reference}
        raw_record = postings/'posting.json';raw_record.write_text(json.dumps(record))
        root = world['root']
        files = migration.inventory(source)
        mappings = migration._mappings(source,layout=='harness',files)
        policy = copy.deepcopy(world['policy']);policy.pop('binding')
        plan = dict(version=1,source=str(source),destination=str(root),layout=layout,
            files=files,mappings=mappings,
            adapters={'conversion':{'proposed_source_policy':policy}})
        plan['digest']=migration.digest(plan)
        backup = '.private/backups/build/source'
        migration._copy(source,root/backup)
        # Consume the actual importer return values without observing again.
        seen = migration._verify(source,root/backup,plan['files'])
        mapped = migration._native(root,plan,root/backup)
        observation = B.verified_copy(plan,backup_path=backup,**seen,
            mapped_observations=mapped)
        refs = [{'source':raw_record.relative_to(source).as_posix(),'active':'data/postings/posting.json'}]
        args = dict(copy_observation=observation, source_module=tools.relative_to(source).as_posix()+'/apply.py',
                    policy=policy,readset=(world['site']/'material-readset.json').read_bytes(),records=refs)
        return dict(world,source=source,plan=plan,backup=backup,chosen=chosen,observation=observation,
                    seen=seen,mapped=mapped,args=args)
    return build


def publish(fixture, proposal):
    for path,text in proposal['artifacts'].items():
        target=fixture['root']/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text)
    policy=dict(fixture['args']['policy'],binding=proposal['proposed_binding'])
    return SourceMaterials(fixture['root'],policy,adapters=SiteAdapters(fixture['clis'],runner=dependency_run))


def test_default_builder_to_actual_public_policy_without_record_reference_or_material_rescan(imported,monkeypatch):
    f=imported()
    from source_materials import _Root
    read=_Root.read;reads=[]
    def bounded(self,path):reads.append(path);return read(self,path)
    before={str(p):p.read_bytes() for p in f['root'].rglob('*') if p.is_file()}
    with monkeypatch.context() as scoped:
        scoped.setattr(_Root,'read',bounded)
        scoped.setattr(migration,'inventory',lambda *a:pytest.fail('No second source or backup scan.'))
        scoped.setattr(migration,'checksum',lambda *a:pytest.fail('No additional material payload hashes.'))
        proposal=B.preview(f['root'],f['plan'],**f['args'])
    assert reads==[f['backup']+'/'+f['args']['source_module'],
                   f['backup']+'/'+f['args']['records'][0]['source'],'data/postings/posting.json']
    assert {str(p):p.read_bytes() for p in f['root'].rglob('*') if p.is_file()}==before
    assert not proposal['pending'] and not (f['root']/proposal['proposed_binding']['path']).exists()
    assert all(sha(text.encode())==proposal['files'][path] for path,text in proposal['artifacts'].items())
    owner=publish(f,proposal)
    record=read_json(f['root']/'data/postings/posting.json')
    selected=owner.select(record,'resume',{})
    assert selected.read_verified()==b'synthetic chosen CV bytes'
    assert selected.evidence['result']['how'].startswith('default 2-page CV')


def test_absolute_raw_record_link_pins_original_and_actual_normalized_values(imported):
    f=imported(reference='absolute')
    proposal=B.preview(f['root'],f['plan'],**f['args'])
    binding=json.loads(proposal['artifacts'][proposal['proposed_binding']['path']])
    field=binding['record_links'][0]['fields'][0]
    assert field['source_literal']==str(f['chosen']) and field['origin_id']
    assert field['active_value']=='resume/legacy/flavors/'+f['chosen'].name
    proof=json.loads(next(text for path,text in proposal['artifacts'].items() if path.endswith('material-binding-evidence.json')))
    source=f['args']['records'][0]['source']
    assert proof['records'][0]['source']==dict(path=source,version=3,
        sha256=sha((f['root']/f['backup']/source).read_bytes()),size=(f['root']/f['backup']/source).stat().st_size)
    assert proof['records'][0]['fields'][0]['forward_origin']['id']==field['origin_id']
    rec=read_json(f['root']/'data/postings/posting.json')
    assert rec['status']=='new'  # Actual importer normalization, not a synthetic record projection.
    selected=publish(f,proposal).select(rec,'resume',{})
    assert selected.read_verified()==f['chosen'].read_bytes()
    assert selected.evidence['semantic_input']['record']['materials']['resume_pdf']==str(f['chosen'])


def test_relative_record_stays_unresolved_and_selected_branch_holds(imported):
    f=imported(reference='base/cv/flavors/Aldrin Inbaraj - CV (2-page).pdf')
    proposal=B.preview(f['root'],f['plan'],**f['args'])
    assert proposal['pending'][0]['code']=='SOURCE_MATERIAL_RECORD_UNRESOLVED'
    binding=json.loads(proposal['artifacts'][proposal['proposed_binding']['path']])
    assert binding['record_links'][0]['fields'][0]['origin_id'] is None
    owner=publish(f,proposal);rec=read_json(f['root']/'data/postings/posting.json')
    with pytest.raises(Refused) as error:owner.select(rec,'resume',{})
    assert error.value.code=='SOURCE_MATERIAL_CHANGED'
    # The explicit absolute argument remains branch-lazy and uses no record ref.
    assert owner.select(rec,'resume',{'resume_arg':str(f['chosen'])}).read_verified()==f['chosen'].read_bytes()


def test_native_index_uses_parent_namespace_but_only_copied_namespace_negative_cap(imported):
    f=imported(layout='career',reference='absolute')
    proposal=B.preview(f['root'],f['plan'],**f['args'])
    binding=json.loads(proposal['artifacts'][proposal['proposed_binding']['path']])
    index=json.loads(proposal['artifacts'][binding['source_index']['path']])
    assert index['root_namespace']==str(f['source'].parent)
    assert all(path.startswith('harness/') for path in index['files'])
    assert binding['negative_capabilities']==[dict(id='copied-source',virtual_prefix=str(f['source']),
        source_prefix='harness',logical_prefix=f['backup'])]
    validate_binding(binding,index)
    owner=publish(f,proposal);rec=read_json(f['root']/'data/postings/posting.json')
    assert owner.select(rec,'resume',{}).read_verified()==f['chosen'].read_bytes()
    missing=owner.select({'id':'no-reference'},'resume',{'resume_arg':str(f['source']/'missing.pdf')})
    assert missing.evidence['result']['status']=='unavailable'  # Exact negative inside copied namespace.
    with pytest.raises(Refused) as error:owner.select({'id':'no-reference'},'resume',{})
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'  # No pretend CAREER/base absence outside copy.


@pytest.mark.parametrize('change',['source','backup','mapped-hash','mapped-source','missing-map'])
def test_observation_correspondence_is_pure_and_refuses_mismatch(imported,monkeypatch,change):
    f=imported();seen=copy.deepcopy(f['seen']);mapped=copy.deepcopy(f['mapped'])
    if change in ('source','backup'):seen[change+'_observation'].pop()
    elif change=='mapped-hash':
        row=next(item for mapping in mapped for item in mapping['files'] if item['kind']=='file');row['sha256']='0'*64
    elif change=='mapped-source':mapped[0]['source_row']['mode'] ^= 1
    else:mapped.pop()
    monkeypatch.setattr(B._Root,'read',lambda *a:pytest.fail('Copy correspondence must perform zero IO.'))
    monkeypatch.setattr(migration,'inventory',lambda *a:pytest.fail('Reuse existing observations.'))
    with pytest.raises(Refused):B.verified_copy(f['plan'],backup_path=f['backup'],**seen,mapped_observations=mapped)


@pytest.mark.parametrize('change',['module','readset','policy','record-backup','record-id','active-path','plan','free-copy'])
def test_preview_checks_exact_reviewed_closure_and_actual_record_provenance(imported,change):
    f=imported(reference='absolute');args=copy.deepcopy(f['args']);plan=copy.deepcopy(f['plan'])
    if change=='module':
        path=f['root']/f['backup']/args['source_module'];path.write_bytes(path.read_bytes()+b'\n')
    elif change=='readset':args['readset']+=b'\n'
    elif change=='policy':args['policy']['enabled']=False
    elif change=='record-backup':
        path=f['root']/f['backup']/args['records'][0]['source'];path.write_text('{"id":"forged"}')
    elif change=='record-id':
        path=f['root']/'data/postings/posting.json';rec=read_json(path);rec['id']='other';write_json(path,rec)
    elif change=='active-path':args['records'][0]['active']='settings.json'
    elif change=='plan':plan['mappings'].pop()
    else:args['copy_observation']={}
    with pytest.raises(Refused):B.preview(f['root'],plan,**args)


def test_equal_bytes_never_prove_another_active_record_origin(imported):
    f=imported(reference='absolute')
    path=f['root']/'data/postings/posting.json';rec=read_json(path)
    other=f['root']/'resume/other.pdf';other.write_bytes(f['chosen'].read_bytes())
    rec['materials']['resume_pdf']='resume/other.pdf';write_json(path,rec)
    proposal=B.preview(f['root'],f['plan'],**f['args'])
    assert proposal['pending']
    binding=json.loads(proposal['artifacts'][proposal['proposed_binding']['path']])
    assert binding['record_links'][0]['fields'][0]['origin_id'] is None


def test_singleton_observation_requires_explicit_original_and_actual_target_metadata(tmp_path,monkeypatch):
    row=dict(path='resume.pdf',kind='file',mode=0o600,size=4,sha256=sha(b'data'))
    plan=dict(version=1,source=str(tmp_path/'legacy'),layout='career',files=[row],
              mappings=[dict(source='resume.pdf',target='resume/resume.pdf')])
    plan['digest']=migration.digest(plan)
    mapping=dict(plan['mappings'][0],source_row=row,files=[dict(row,path='')])
    monkeypatch.setattr(migration,'inventory',lambda *a:pytest.fail('No scan.'))
    receipt=B.verified_copy(plan,backup_path='.private/backups/one/source',source_observation=[row],
        backup_observation=[row],mapped_observations=[mapping])
    assert isinstance(receipt,B.CopyObservation)
    mapping['files'][0]['size']+=1
    assert json.loads(receipt._payload)['mapped_observations'][0]['files'][0]['size']==4
    with pytest.raises(Refused):B.verified_copy(plan,backup_path='.private/backups/one/source',
        source_observation=[row],backup_observation=[row],mapped_observations=[mapping])


def test_shared_importer_collision_rule_rejects_distinct_equal_byte_origins(tmp_path):
    rows=[dict(path=p,kind='file',mode=0o600,size=4,sha256=sha(b'data')) for p in ('a.pdf','b.pdf')]
    plan=dict(version=1,source=str(tmp_path/'legacy'),layout='career',files=rows,
        mappings=[dict(source=p,target='resume/same.pdf') for p in ('a.pdf','b.pdf')])
    plan['digest']=migration.digest(plan)
    with pytest.raises(Refused) as error:B.verified_copy(plan,backup_path='.private/backups/one/source',
        source_observation=rows,backup_observation=rows,mapped_observations=[])
    assert error.value.code=='MIGRATION_COLLISION'


@pytest.mark.parametrize('kind',['file-link','directory-link','dangling-link'])
def test_deleted_opaque_backup_entry_never_manufactures_absence(imported,monkeypatch,kind):
    inventory=migration.inventory;created=[]
    target={'file-link':'base/cv/flavors/Aldrin Inbaraj - CV (2-page).pdf',
            'directory-link':'base/cv','dangling-link':'unavailable-original-target'}[kind]
    def with_link(root):
        root=Path(root)
        if root.name=='old-Career' and not created:
            (root/'opaque-alias.pdf').symlink_to(target,target_is_directory=kind=='directory-link')
            created.append(True)
        return inventory(root)
    monkeypatch.setattr(migration,'inventory',with_link)
    f=imported();proposal=B.preview(f['root'],f['plan'],**f['args'])
    assert not proposal['pending']
    binding=json.loads(proposal['artifacts'][proposal['proposed_binding']['path']])
    index=json.loads(proposal['artifacts'][binding['source_index']['path']])
    assert set(index)=={'version','root_namespace','files','directories','opaque'} and index['version']==2
    opaque=next(row for row in f['plan']['files'] if row['path']=='opaque-alias.pdf')
    assert index['opaque']=={'opaque-alias.pdf':{k:opaque[k] for k in ('kind','target','mode')}}
    assert binding['negative_capabilities']==[dict(id='copied-source',virtual_prefix=str(f['source']),
        source_prefix='',logical_prefix=f['backup'])]
    proof=json.loads(next(text for path,text in proposal['artifacts'].items() if path.endswith('material-binding-evidence.json')))
    assert proof['opaque_entries']==[next(row for row in f['plan']['files'] if row['path']=='opaque-alias.pdf')]
    owner=publish(f,proposal);inputs={'resume_arg':str(f['source']/'opaque-alias.pdf')}
    with pytest.raises(Refused):owner.select({'id':'probe'},'resume',inputs)
    (f['root']/f['backup']/'opaque-alias.pdf').unlink()
    with pytest.raises(Refused) as error:owner.select({'id':'probe'},'resume',inputs)
    assert error.value.code=='SOURCE_MATERIAL_SCOPE'
    missing=owner.select({'id':'probe'},'resume',{'resume_arg':str(f['source']/'actually-absent.pdf')})
    assert missing.evidence['result']['status']=='unavailable'
    assert (f['source']/'opaque-alias.pdf').is_symlink()
    # Known regular mapped origins remain usable; no new identity is invented.
    assert owner.select({'id':'default'},'resume',{}).read_verified()==b'synthetic chosen CV bytes'


def test_native_opaque_index_preserves_prefix_and_other_negative_observations(imported,monkeypatch):
    inventory=migration.inventory;created=[]
    def with_link(root):
        root=Path(root)
        if root.name=='harness' and not created:
            (root/'opaque-alias.pdf').symlink_to('resume/Aldrin Inbaraj - CV (2-page).pdf')
            created.append(True)
        return inventory(root)
    monkeypatch.setattr(migration,'inventory',with_link)
    f=imported(layout='career',reference='absolute')
    proposal=B.preview(f['root'],f['plan'],**f['args'])
    binding=json.loads(proposal['artifacts'][proposal['proposed_binding']['path']])
    index=json.loads(proposal['artifacts'][binding['source_index']['path']])
    assert index['version']==2 and set(index['opaque'])=={'harness/opaque-alias.pdf'}
    owner=publish(f,proposal)
    (f['root']/f['backup']/'opaque-alias.pdf').unlink()
    with pytest.raises(Refused):
        owner.select({'id':'probe'},'resume',{'resume_arg':str(f['source']/'opaque-alias.pdf')})
    missing=owner.select({'id':'probe'},'resume',{'resume_arg':str(f['source']/'actually-absent.pdf')})
    assert missing.evidence['result']['status']=='unavailable'
    assert owner.select(read_json(f['root']/'data/postings/posting.json'),'resume',{}).read_verified()==f['chosen'].read_bytes()


def test_opaque_entry_inside_active_mapping_is_refused_before_mount_admission(imported,monkeypatch):
    inventory=migration.inventory;created=[]
    def with_link(root):
        root=Path(root)
        if root.name=='old-Career' and not created:
            folder=root/'base/cv/flavors'
            (folder/'opaque-alias.pdf').symlink_to('Aldrin Inbaraj - CV (2-page).pdf')
            created.append(True)
        return inventory(root)
    monkeypatch.setattr(migration,'inventory',with_link)
    with pytest.raises(Refused) as error:imported()
    assert error.value.code=='SOURCE_MATERIAL_BUILD' and 'opaque original entry' in str(error.value)


@pytest.mark.parametrize('original',['absolute','relative'])
def test_existing_application_alias_is_proved_only_from_absolute_original(imported,monkeypatch,original):
    inventory=migration.inventory;created=[]
    def with_application(root):
        root=Path(root)
        if root.name=='old-Career' and not created:
            file=root/'applications/acme/chosen.pdf';file.parent.mkdir(parents=True)
            file.write_bytes(b'application selected CV')
            raw=root/'harness/data/postings/posting.json';record=json.loads(raw.read_text())
            record['materials']={'resume_pdf':str(file) if original=='absolute' else 'applications/acme/chosen.pdf'}
            raw.write_text(json.dumps(record));created.append(True)
        return inventory(root)
    monkeypatch.setattr(migration,'inventory',with_application)
    f=imported();proposal=B.preview(f['root'],f['plan'],**f['args'])
    binding=json.loads(proposal['artifacts'][proposal['proposed_binding']['path']])
    field=binding['record_links'][0]['fields'][0]
    assert field['active_value']=='applications/acme/chosen.pdf'
    owner=publish(f,proposal);rec=read_json(f['root']/'data/postings/posting.json')
    if original=='absolute':
        assert field['origin_id'] is not None and not proposal['pending']
        origin=next(row for row in binding['origins'] if row['id']==field['origin_id'])
        assert origin['original_relative']=='applications/acme/chosen.pdf'
        assert origin['logical_path']=='data/applications/acme/chosen.pdf'
        assert owner.select(rec,'resume',{}).read_verified()==b'application selected CV'
    else:
        assert field['origin_id'] is None and proposal['pending']
        with pytest.raises(Refused):owner.select(rec,'resume',{})
