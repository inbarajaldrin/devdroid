"""Release migration uses only disposable sources, homes and injected operations."""
import environment
from dataclasses import replace
import json
from pathlib import Path
import stat

import pytest

import migration
import runtime
from migration import MigrationOperations, migrate, preview
from runtime import Refused, read_json, write_json
from test_existing_workspace import harness, snapshot
from workspace import Workspace, application_dir


@pytest.fixture
def move(harness, tmp_path, monkeypatch):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setattr(Path, 'home', lambda: home)
    monkeypatch.setattr(runtime, 'WORKSPACE_CONFIG', home / '.devdroid/career-workspace.json')
    (harness / 'site').mkdir()
    (harness / 'site/portfolio.bin').write_bytes(b'non-job\x00\xff')
    (harness / 'base/cv').mkdir(parents=True)
    (harness / 'base/cv/main.pdf').write_bytes(b'%PDF fixture\x00\xff')
    (harness / 'harness/.private').mkdir()
    (harness / 'harness/.private/token').write_bytes(b'synthetic token')
    (harness / 'harness/unknown.dat').write_bytes(b'unknown\x00\xff')
    (harness / 'applications/acme/2026-11_robot-intern/file.pdf').write_bytes(b'fixture artifact')
    calls = []
    def effect(name):
        def invoke(context):
            calls.append((name, dict(context)))
            return {'ok': True}
        return invoke
    def readiness(context):
        calls.append(('readiness', dict(context)))
        return {'ready': True, 'protocol': 1, 'web_ready': True, 'phone_ready': True,
                'shell_hash': 'fixture', 'requires_shell_install': False}
    ops = MigrationOperations(**{name: effect(name) for name in ('quiesce', 'carry', 'switch', 'health', 'rollback')}, readiness=readiness)
    return harness, home / '.devdroid/career', ops, calls


def test_preview_no_mutation_exact_confirmation_and_importer_only_source(move):
    source, target, ops, calls = move
    before = snapshot(source)
    plan = preview(source)
    assert plan['destination'] == str(target)
    assert plan['counts'] == Workspace(source).inspect()['counts']
    assert not target.exists() and not calls
    assert snapshot(source) == before
    with pytest.raises(Refused, match='exact'):
        migrate(plan, confirmation='old approval', operations=ops)
    assert snapshot(source) == before
    assert not target.exists()


def test_copy_verify_switch_archive_preserves_every_byte_and_nonjobs(move):
    source, target, ops, calls = move
    before = snapshot(source)
    nonjob_mode = (source / 'site').stat().st_mode
    plan = preview(source)
    result = migrate(plan, confirmation=plan['digest'], operations=ops)
    assert result['ok'] and result['source_retained']
    assert [name for name, _ in calls] == ['readiness', 'quiesce', 'readiness', 'carry', 'switch', 'readiness', 'health']
    assert snapshot(source) == before
    assert (source / 'site').stat().st_mode == nonjob_mode
    assert not (source / 'harness/profile.yml').stat().st_mode & stat.S_IWUSR
    assert not (source / 'applications').stat().st_mode & stat.S_IWUSR
    backup = target / '.private/backups' / Path(result['attempt']).name / 'source'
    assert migration.inventory(backup) == plan['files']
    counts = Workspace(target).inspect()['counts']
    # Old questions retire to private history; Questions starts clean after the move.
    assert {k: v for k, v in counts.items() if 'questions' not in k} == {k: v for k, v in plan['counts'].items() if 'questions' not in k}
    assert read_json(target / '.private/history/question-move.json')['retired'] == plan['counts']['questions']
    assert (target / 'resume/legacy/main.pdf').read_bytes() == b'%PDF fixture\x00\xff'
    assert (target / '.private/token').read_bytes() == b'synthetic token'
    assert (backup / 'harness/unknown.dat').read_bytes() == b'unknown\x00\xff'
    assert read_json(runtime.WORKSPACE_CONFIG)['workspace'] == str(target)
    rec = read_json(target / 'data/postings/acme--robot-intern.json')
    assert rec['submission']['attempted_at'] == 'historical outcome; timestamp unknown'
    assert application_dir(target, rec) == target / 'data/applications/acme/2026-11_robot-intern'
    assert not (target / 'tools').exists() and not (target / 'web').exists()


def test_preview_changes_and_tampering_refuse_before_effects(move):
    source, target, ops, calls = move
    plan = preview(source)
    (source / 'harness/unknown.dat').write_bytes(b'changed')
    with pytest.raises(Refused, match='changed'):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    assert not calls and not target.exists()
    plan = preview(source)
    plan['mappings'][0]['target'] = '../escaped'
    with pytest.raises(Refused, match='exact'):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    assert not calls


@pytest.mark.parametrize('kind', ['backup', 'native'])
def test_byte_mismatch_stops_before_carry_and_retains_evidence(move, monkeypatch, kind):
    source, target, ops, calls = move
    original = migration._copy
    def corrupt(old, new):
        original(old, new)
        if (kind == 'backup' and new.name == 'source') or (kind == 'native' and new.name == 'postings'):
            path = new / ('harness/unknown.dat' if kind == 'backup' else 'acme--robot-intern.json')
            path.write_bytes(b'X' * path.stat().st_size)
    monkeypatch.setattr(migration, '_copy', corrupt)
    plan = preview(source)
    with pytest.raises(Refused, match='rollback completed'):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    assert 'carry' not in [n for n, _ in calls] and not target.exists()
    receipt = next(target.parent.glob('career-migrations/*/receipt.json'))
    assert read_json(receipt)['status'] == 'rolled_back'
    assert (receipt.parent / 'home/.private/backups').is_dir()


def test_phone_waits_before_quiescence_and_web_only_is_explicit(move):
    source, target, ops, calls = move
    web = replace(ops, readiness=lambda ctx: {'ready': not ctx['require_phone'], 'protocol': 1,
                    'web_ready': True, 'phone_ready': False, 'requires_shell_install': True})
    plan = preview(source)
    with pytest.raises(Refused, match='waits'):
        migrate(plan, confirmation=plan['digest'], operations=web)
    assert not calls and not target.exists()
    plan = preview(source, require_phone=False)
    assert migrate(plan, confirmation=plan['digest'], operations=web)['ok']


def test_interrupted_switch_retains_new_attempts_then_new_import_keeps_old_evidence(move):
    source, target, ops, calls = move
    before = snapshot(source)
    write_json(runtime.WORKSPACE_CONFIG, {'version': 1, 'workspace': str(source)})
    def interrupt(ctx):
        write_json(Path(ctx['home']) / 'data/new-submit-intent.json', {'attempted_at': 'uncertain'})
        raise KeyboardInterrupt()
    plan = preview(source)
    with pytest.raises(Refused, match='rollback completed'):
        migrate(plan, confirmation=plan['digest'], operations=replace(ops, switch=interrupt))
    first = next(target.parent.glob('career-migrations/*/receipt.json'))
    evidence = first.parent / 'retained-home/data/new-submit-intent.json'
    assert read_json(evidence)['attempted_at'] == 'uncertain'
    assert snapshot(source) == before
    assert read_json(runtime.WORKSPACE_CONFIG)['workspace'] == str(source)
    assert not target.exists()
    with pytest.raises(Refused, match='Reconcile'):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    assert evidence.exists() and read_json(first)['reconciliation_required']


def test_failed_rollback_blocks_new_attempt_and_never_deletes_new_data(move):
    source, target, ops, calls = move
    def fail(ctx):
        raise RuntimeError('fixture')
    plan = preview(source)
    with pytest.raises(Refused, match='needs recovery'):
        migrate(plan, confirmation=plan['digest'], operations=replace(ops, health=fail, rollback=fail))
    receipt = next(target.parent.glob('career-migrations/*/receipt.json'))
    assert target.is_dir() and (target / '.private/migration-hold.json').is_file()
    with pytest.raises(Refused, match='unproven'):
        write_json(target / 'data/unsafe.json', {})
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=ops)


@pytest.mark.parametrize('link', ['source-file', 'destination-parent', 'source-root'])
def test_links_and_outside_root_writes_refuse(move, tmp_path, link):
    source, target, ops, calls = move
    outside = tmp_path / 'outside'
    outside.mkdir()
    if link == 'source-file':
        (outside / 'file').write_text('keep')
        (source / 'harness/data/postings/escape.json').symlink_to(outside / 'file')
    elif link == 'destination-parent':
        target.parent.symlink_to(outside, target_is_directory=True)
    else:
        alias = tmp_path / 'source-alias'
        alias.symlink_to(source, target_is_directory=True)
        source = alias
    with pytest.raises(Refused):
        preview(source)
    assert not calls
    assert sorted(p.name for p in outside.iterdir()) == (['file'] if link == 'source-file' else [])


def test_custom_destination_and_existing_home_never_overwrite(move, tmp_path):
    source, target, ops, calls = move
    with pytest.raises(Refused, match='custom'):
        preview(source, destination=tmp_path / 'custom')
    target.mkdir(parents=True)
    (target / 'keep').write_bytes(b'existing')
    plan = preview(source)
    with pytest.raises(Refused, match='already exists'):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    assert (target / 'keep').read_bytes() == b'existing'


def test_legacy_writer_registry_cannot_enable_harness(move, monkeypatch):
    source, target, ops, calls = move
    monkeypatch.setattr(runtime, 'WRITER_CONFIG', source.parent / 'writers.json')
    write_json(runtime.WRITER_CONFIG, {'version': 1, 'workspaces': {str(source): {'writer': 'career'}}})
    assert not runtime.writer_enabled(source)
    with pytest.raises(Refused, match='read-only'):
        write_json(source / 'harness/data/new.json', {})
    from switch_over import enable
    with pytest.raises(Refused, match='retired'):
        enable(source, [], backup_path=source.parent / 'unused')


def test_rolled_back_copy_can_start_new_attempt_without_overwriting_evidence(move):
    source, target, ops, calls = move
    def interrupt(ctx):
        raise KeyboardInterrupt()
    plan = preview(source)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=replace(ops, carry=interrupt))
    first = next(target.parent.glob('career-migrations/*/receipt.json'))
    first_bytes = first.read_bytes()
    result = migrate(plan, confirmation=plan['digest'], operations=ops)
    assert result['attempt'] != str(first.parent) and first.read_bytes() == first_bytes


@pytest.fixture
def adapter_import(move, monkeypatch):
    import sys
    from types import SimpleNamespace
    source, target, ops, calls = move
    tools = source / 'harness/tools'
    tools.mkdir()
    (tools / 'employer.py').write_text('raise RuntimeError("never execute source")\n')
    pending = []
    def plan_import(root):
        return {'source': {'files': [{'path': 'employer.py', 'kind': 'python', 'sha256': migration.checksum(root / 'employer.py')}]}}
    def convert(root, destination):
        assert not destination.is_relative_to(Path.home() / '.opencli/clis')
        assert destination.stat().st_mode & 0o077 == 0
        path = destination / 'employer/commands.js'
        path.parent.mkdir()
        path.write_text('// converted fixture, not source execution\n')
        return {'files': {'employer/commands.js': migration.checksum(path)},
                'source': plan_import(root)['source'], 'sites': {'employer': {'commands': ['read'], 'sources': ['employer.py']}},
                'pending': list(pending), 'complete': not pending}
    monkeypatch.setitem(sys.modules, 'site_adapter_import', SimpleNamespace(plan_import=plan_import, convert=convert))
    return pending


def test_adapters_private_conversion_then_verified_publication(move, adapter_import):
    source, target, ops, calls = move
    plan = preview(source)
    assert 'adapters' in plan
    result = migrate(plan, confirmation=plan['digest'], operations=ops)
    published = Path.home() / '.opencli/clis/employer/commands.js'
    assert published.read_text().startswith('// converted fixture')
    receipt = read_json(Path(result['receipt']))
    assert receipt['adapters']['conversion']['complete']
    assert published.is_file() and not (source / 'harness/tools/employer.py').stat().st_mode & stat.S_IWUSR


def test_pending_conversion_retains_report_and_does_not_carry_or_publish(move, adapter_import):
    source, target, ops, calls = move
    adapter_import.append({'path': 'employer.py', 'reason': 'dynamic code requires review'})
    plan = preview(source)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    assert not (Path.home() / '.opencli').exists()
    assert 'carry' not in [n for n, _ in calls]
    receipt = read_json(next(target.parent.glob('career-migrations/*/receipt.json')))
    assert receipt['adapters']['conversion']['pending'] == adapter_import


def test_adapter_rollback_restores_overwritten_bytes_and_retains_new_versions(move, adapter_import):
    source, target, ops, calls = move
    published = Path.home() / '.opencli/clis/employer/commands.js'
    published.parent.mkdir(parents=True)
    published.write_bytes(b'personal commands\x00\xff')
    def fail(ctx):
        assert published.read_text().startswith('// converted fixture')
        raise RuntimeError('health failed')
    plan = preview(source)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=replace(ops, health=fail))
    assert published.read_bytes() == b'personal commands\x00\xff'
    receipt = next(target.parent.glob('career-migrations/*/receipt.json'))
    assert (receipt.parent / 'adapters-after/employer/commands.js').is_file()


def test_watcher_needs_explicit_account_and_calls_private_import_hook(move, monkeypatch):
    import mail
    source, target, ops, calls = move
    watcher = source / 'harness/data/gmail-watch-state.json'
    state = {'announced': {'message-one': {'question': 'open'}}, 'last_ok': '2026-12-01T07:00:00Z',
             'last_run': '2026-12-01T07:00:00Z', 'auth_alert': 'alert-one'}
    watcher.write_text(json.dumps(state))
    plan = preview(source)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    receipt = read_json(next(target.parent.glob('career-migrations/*/receipt.json')))
    assert receipt['failure']['code'] == 'MIGRATION_MAIL_ACCOUNT'
    imported = []
    def import_watcher(root, path, *, account, query=None):
        assert root != source and path.is_relative_to(root)
        imported.append((account, query))
        write_json(root / '.private/mail.json', {'legacy': read_json(path), 'account': account})
    monkeypatch.setattr(mail, 'import_watcher', import_watcher, raising=False)
    plan = preview(source, mail_account='jobs-mail', mail_query='after:2026/01/01')
    migrate(plan, confirmation=plan['digest'], operations=ops)
    assert imported == [('jobs-mail', 'after:2026/01/01')]
    assert read_json(target / 'settings.json')['mail'] == {'enabled': False, 'account': 'jobs-mail', 'query': 'after:2026/01/01'}
    assert read_json(target / '.private/mail.json')['legacy'] == state


def test_unchanged_phone_receipt_and_real_readiness_contract_are_forwarded(move, monkeypatch):
    import sys
    from types import SimpleNamespace
    source, target, ops, calls = move
    seen = []
    def readiness(root, *, require_phone):
        seen.append((root, require_phone))
        return {'ready': True, 'protocol': 1, 'web_ready': True, 'phone_ready': True,
                'shell_hash': 'already-installed', 'shell_changed': False, 'shell_installed': True,
                'requires_shell_install': False}
    monkeypatch.setitem(sys.modules, 'screens', SimpleNamespace(readiness=readiness))
    plan = preview(source)
    migrate(plan, confirmation=plan['digest'], operations=replace(ops, readiness=None))
    assert all(phone for root, phone in seen) and seen[-1][0] == target
    assert not any(name == 'install' for name, ctx in calls)


def test_resume_paths_use_imported_files_and_service_templates_use_final_home(move):
    source, target, ops, calls = move
    (source / 'harness/settings.json').write_text(json.dumps({'resume': '../base/cv/main.pdf',
                'resume_pdf': str(source / 'base/cv/main.pdf')}))
    plan = preview(source)
    migrate(plan, confirmation=plan['digest'], operations=ops)
    settings = read_json(target / 'settings.json')
    assert settings['resume'] == settings['resume_pdf'] == 'resume/legacy/main.pdf'
    for template in (target / '.private/services').glob('*'):
        assert str(target).encode() in template.read_bytes()
        assert str(target.parent / 'career-migrations').encode() not in template.read_bytes()


def test_record_material_sources_use_forward_import_mappings_and_keep_originals_writable(move):
    source,target,ops,calls=move
    record=source/'harness/data/postings/acme--robot-intern.json'
    rec=read_json(record)
    rec['materials'].update(resume_pdf=str(source/'applications/acme/2026-11_robot-intern/file.pdf'),
                            resume_source=str(source/'harness/../base/cv/main.pdf'))
    record.write_text(json.dumps(rec))
    before=snapshot(source)
    original_mode=stat.S_IMODE((source/'base/cv/main.pdf').stat().st_mode)
    plan=preview(source)
    migrate(plan,confirmation=plan['digest'],operations=ops)
    imported=read_json(target/'data/postings/acme--robot-intern.json')
    assert imported['materials']['resume_source']=='resume/legacy/main.pdf'
    assert imported['materials']['resume_pdf']=='applications/acme/2026-11_robot-intern/file.pdf'
    assert (target/imported['materials']['resume_source']).read_bytes()==(source/'base/cv/main.pdf').read_bytes()
    assert stat.S_IMODE((source/'base/cv/main.pdf').stat().st_mode)==original_mode
    assert (source/'base/cv/main.pdf').stat().st_mode & stat.S_IWUSR
    assert snapshot(source)==before


def test_forward_mapping_prefers_explicit_nested_source_without_inverse_destination_aliases():
    plan={'mappings':[{'source':'harness/resume','target':'resume'},
                      {'source':'base/cv','target':'resume/legacy'},
                      {'source':'base/cv/special','target':'resume/special'}]}
    assert migration._mapped_relative(plan,Path('base/cv/special/CV.pdf'))==Path('resume/special/CV.pdf')
    assert migration._mapped_relative(plan,Path('harness/resume/legacy/absent.pdf'))==Path('resume/legacy/absent.pdf')
    assert migration._mapped_relative(plan,Path('site/portfolio.pdf')) is None
    assert migration._mapped_relative(plan,Path('harness/tools/nonmaterial.py')) is None
    with pytest.raises(Refused):migration._mapped_relative(plan,Path('../outside.pdf'))


@pytest.mark.parametrize('same_bytes',[False,True])
def test_overlapping_resume_destinations_refuse_before_preview_or_effects(move,same_bytes):
    source,target,ops,calls=move
    old=source/'harness/resume/legacy/main.pdf'
    old.parent.mkdir(parents=True)
    old.write_bytes((source/'base/cv/main.pdf').read_bytes() if same_bytes else b'%PDF selected ORIGINAL HARNESS resume')
    record=source/'harness/data/postings/acme--robot-intern.json'
    rec=read_json(record);rec['materials']['resume_source']=str(old)
    record.write_text(json.dumps(rec))
    before=snapshot(source)
    with pytest.raises(Refused) as error:preview(source)
    assert error.value.code=='MIGRATION_COLLISION'
    assert not calls and not target.exists() and snapshot(source)==before


def test_import_verification_returns_the_existing_copy_observations_for_binding_builder(move,monkeypatch):
    source,target,ops,calls=move
    verify,native=migration._verify,migration._native
    copied=[];mapped=[]
    def observe_copy(*args):
        result=verify(*args);copied.append(result);return result
    def observe_native(*args):
        result=native(*args);mapped.extend(result);return result
    monkeypatch.setattr(migration,'_verify',observe_copy)
    monkeypatch.setattr(migration,'_native',observe_native)
    plan=preview(source)
    migrate(plan,confirmation=plan['digest'],operations=ops)
    assert copied[0]['source_observation']==copied[0]['backup_observation']==plan['files']
    assert [{key:row[key] for key in ('source','target')} for row in mapped]==plan['mappings']
    for row in mapped:
        assert row['source_row']==next(original for original in plan['files'] if original['path']==row['source'])
        if row['source_row']['kind']=='file':
            assert row['files']==[dict(row['source_row'],path='')]
        else:assert all(observation['path'] for observation in row['files'])


def test_resume_outside_source_refuses_without_outside_reads(move, tmp_path):
    source, target, ops, calls = move
    outside = tmp_path / 'outside.pdf'
    outside.write_bytes(b'outside untouched')
    (source / 'harness/settings.json').write_text(json.dumps({'resume': str(outside)}))
    plan = preview(source)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=ops)
    assert outside.read_bytes() == b'outside untouched'
    assert 'carry' not in [n for n, _ in calls]


@pytest.fixture
def legacy_default(move):
    source, target, ops, calls = move
    target.mkdir(parents=True)
    for folder in ('tools', 'app', 'data/postings', 'data/questions', 'data/applications/job-one'):
        (target / folder).mkdir(parents=True)
    (target / 'tools/private-worker.py').write_text('raise RuntimeError("never execute")')
    (target / 'profile.yml').write_text('name: Fixture')
    (target / 'STATE.md').write_text('Personal rulings')
    (target / 'WRITING.md').write_text('Personal voice')
    (target / 'resume.pdf').write_bytes(b'fixture resume')
    (target / 'settings.json').write_text(json.dumps({'resume': 'resume.pdf'}))
    (target / 'data/postings/job-one.json').write_text(json.dumps({'id': 'job-one', 'status': 'new'}))
    (target / 'data/chat.json').write_text('[]')
    return target, ops, calls


def test_existing_default_home_becomes_data_only_and_original_is_retained(legacy_default):
    target, ops, calls = legacy_default
    before = snapshot(target)
    with pytest.raises(Refused, match='legacy default'):
        write_json(target / 'data/new.json', {})
    plan = preview(target)
    assert plan['same_home']
    assert all(mapping['source'] in {row['path'] for row in plan['files']} for mapping in plan['mappings'])
    result = migrate(plan, confirmation=plan['digest'], operations=ops)
    retained = Path(result['attempt']) / 'original-home'
    assert snapshot(retained) == before
    assert not retained.stat().st_mode & stat.S_IWUSR
    assert not (target / 'tools').exists() and not (target / 'app').exists()
    assert read_json(target / '.private/layout.json')['code'] == 'installed-plugin'
    assert read_json(target / 'settings.json')['resume'] == 'resume/resume.pdf'
    assert (target / 'resume/resume.pdf').read_bytes() == b'fixture resume'


def test_existing_default_failure_restores_original_without_overwriting_new_evidence(legacy_default):
    target, ops, calls = legacy_default
    before = snapshot(target)
    def fail(context):
        write_json(Path(context['home']) / 'data/new-submit.json', {'uncertain': True})
        raise RuntimeError('switch failed')
    plan = preview(target)
    with pytest.raises(Refused):
        migrate(plan, confirmation=plan['digest'], operations=replace(ops, switch=fail))
    assert snapshot(target) == before
    receipt = next(target.parent.glob('career-migrations/*/receipt.json'))
    assert read_json(receipt)['reconciliation_required']
    assert read_json(receipt.parent / 'retained-home/data/new-submit.json')['uncertain']
    with pytest.raises(Refused, match='Reconcile'):
        migrate(plan, confirmation=plan['digest'], operations=ops)


def test_nonjob_harness_projects_keep_permissions_and_stay_out_of_native_data(move):
    source, target, operations, calls = move
    project = source / 'harness/data/competition-assets'
    project.mkdir()
    file = project / 'project.bin'
    file.write_bytes(b'nonjob project')
    modes = (project.stat().st_mode, file.stat().st_mode)
    plan = preview(source)
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    assert not (target / 'data/competition-assets').exists()
    assert modes == (project.stat().st_mode, file.stat().st_mode)
    raw = target / '.private/backups' / Path(result['attempt']).name / 'source'
    assert (raw / 'harness/data/competition-assets/project.bin').read_bytes() == b'nonjob project'


def test_cli_preview_ready_apply_uses_reviewed_argv_and_literal_json(move, tmp_path):
    import os
    import subprocess
    import sys
    source, target, ops, calls = move
    operations = tmp_path / 'operations.json'
    effect = [sys.executable, '-c', 'import json; print(json.dumps({"ok": True}))']
    readiness = [sys.executable, '-c', 'import json; print(json.dumps({"ready": True, "protocol": 1, "web_ready": True, "phone_ready": True}))']
    write_json(operations, {**{name:effect for name in ('quiesce', 'carry', 'switch', 'health', 'rollback')}, 'readiness': readiness})
    entry = str(Path(migration.__file__))
    env = dict(os.environ, HOME=str(Path.home()), CAREER_HOME=str(source))
    result = subprocess.run([sys.executable, entry, 'preview', '--source', str(source),
                             '--operations', str(operations)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    plan = json.loads(result.stdout)
    file = tmp_path / 'plan.json'
    write_json(file, plan)
    result = subprocess.run([sys.executable, entry, 'ready', '--plan', str(file)],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0 and json.loads(result.stdout)['ready'], result.stderr
    assert not target.exists()
    result = subprocess.run([sys.executable, entry, 'apply', '--plan', str(file), '--confirm', plan['digest']],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0 and json.loads(result.stdout)['ok'], result.stderr
    assert (target / '.private/layout.json').is_file()


def test_adapter_changes_after_preview_refuse_before_carry(move, adapter_import):
    source, target, operations, calls = move
    plan = preview(source)
    published = Path.home() / '.opencli/clis/employer/commands.js'
    published.parent.mkdir(parents=True)
    published.write_text('new personal commands after preview')
    with pytest.raises(Refused, match='changed'):
        migrate(plan, confirmation=plan['digest'], operations=operations)
    assert not calls and published.read_text() == 'new personal commands after preview'


@pytest.mark.parametrize('plan', [None, [], {}, {'version': 1}])
def test_invalid_plans_are_typed_refusals(move, plan):
    source, target, operations, calls = move
    with pytest.raises(Refused):
        migrate(plan, confirmation='invalid', operations=operations)
    assert not calls and not target.exists()


def test_unknown_dependency_symlinks_are_backed_up_opaquely_without_following(move, tmp_path):
    source, target, operations, calls = move
    dependencies = source / 'harness/.venv/bin'
    dependencies.mkdir(parents=True)
    outside = tmp_path / 'external-python'
    outside.write_bytes(b'external never copied or changed')
    (dependencies / 'python').symlink_to(outside)
    plan = preview(source)
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    raw = target / '.private/backups' / Path(result['attempt']).name / 'source'
    link = raw / 'harness/.venv/bin/python'
    assert link.is_symlink() and link.readlink() == outside
    assert outside.read_bytes() == b'external never copied or changed'
    assert not (target / '.venv').exists()


@pytest.mark.parametrize('layout', ['harness', 'native'])
def test_legacy_answers_copy_into_canonical_paths_without_losing_raw_evidence(move, request, layout):
    harness_source, harness_target, operations, calls = move
    source, operations, calls = request.getfixturevalue('legacy_default') if layout == 'native' else (harness_source, operations, calls)
    target = source if layout == 'native' else harness_target
    material = source if layout == 'native' else source / 'harness'
    values = {'data/answers.json': {'known': {'value': 'Keep my wording', 'scope': 'country'}},
              'data/earlier_answers.json': {'entries': [{'question': 'Why?', 'answer': 'Approved wording'}]},
              'field-rules.json': {'Authorization': {'meaning': 'authorized to work', 'scope': 'country'}}}
    for name, value in values.items():
        (material / name).write_text(json.dumps(value))
    plan = preview(source)
    result = migrate(plan, confirmation=plan['digest'], operations=operations)
    raw = target / '.private/backups' / Path(result['attempt']).name / 'source'
    for old, new in (('data/answers.json', 'answers/saved.json'), ('data/earlier_answers.json', 'answers/earlier.json'),
                     ('field-rules.json', 'answers/labels.json')):
        assert read_json(target / new) == values[old]
        assert read_json(target / old) == values[old]
        assert read_json(raw / (old if layout == 'native' else 'harness/' + old)) == values[old]
