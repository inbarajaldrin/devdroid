"""Daily adapters work from the base workflow without CLI, HTTP or web changes."""
if __package__:
    from . import environment
else:
    import environment
import json

import pytest

import daily
import intake
import mail
from runtime import Refused, read_json, write_json
from test_workflow import system
from workflow import digest


def test_daily_module_exact_approval_and_replay_refusal(system):
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    shown = daily.preview(system, ['job-one'])
    assert shown['items'][0]['fill'] == system.fill('job-one')
    before = (list(system.browser.clicks), list(system.text.messages), len(system.agents.tasks))
    assert daily.approve(system, shown['items'], shown['batch_digest'])['approved'] == ['job-one']
    assert system.record('job-one')['ruling']['submit_digest'] == digest(system.fill('job-one'))
    assert not daily.holds(system, 'job-one')
    assert before == (system.browser.clicks, system.text.messages, len(system.agents.tasks))
    with pytest.raises(Refused) as error:
        daily.approve(system, shown['items'], shown['batch_digest'])
    assert error.value.code == 'STALE_APPROVAL'


def test_daily_module_warning_hold_and_stale_no_writes(system):
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    shown = daily.preview(system, ['job-one'])
    rec = system.record('job-one'); rec['preview_notes'] = ['Reviewer needs a personal decision']; system.save(rec)
    before = {p:p.read_bytes() for p in (system.root / 'data').rglob('*') if p.is_file()}
    with pytest.raises(Refused) as error:
        daily.approve(system, shown['items'], shown['batch_digest'])
    assert error.value.code == 'STALE_APPROVAL'
    shown = daily.preview(system, ['job-one'])
    assert daily.holds(system, 'job-one')
    with pytest.raises(Refused) as error:
        daily.approve(system, shown['items'], shown['batch_digest'])
    assert error.value.code == 'DAILY_HOLD'
    assert all(p.read_bytes() == content for p, content in before.items())


def test_a_link_pasted_in_the_app_needs_no_channel_setup_until_turned_off(system):
    url = 'https://careers.example.org/job/pasted-role'
    event = intake.add(system, url, channel='app', fetcher=lambda u: dict(url=u, status=200))
    assert event['state'] == 'accepted' and system.record(event['posting_id'])['intake_channel'] == 'app'
    intake.configure(system, 'app', enabled=False)
    with pytest.raises(Refused) as error:
        intake.add(system, url + '-two', channel='app', fetcher=lambda _: pytest.fail('disabled channel fetched'))
    assert error.value.code == 'INTAKE_DISABLED'


def test_intake_module_channels_and_known_variant(system):
    url = 'https://careers.example.org/job/job-one?utm_source=forwarded'
    with pytest.raises(Refused) as error:
        intake.add(system, url, fetcher=lambda _:pytest.fail('disabled channel fetched'))
    assert error.value.code == 'INTAKE_DISABLED'
    intake.configure(system, 'forwarded', enabled=True, quota=0)
    event = intake.add(system, url, fetcher=lambda u:dict(url=u, status=200))
    assert event['state'] == 'duplicate' and event['posting_id'] == 'job-one'
    event = intake.add(system, 'https://careers.example.org/new', fetcher=lambda u:dict(url=u, status=200))
    assert event['state'] == 'accepted'
    assert intake.status(system)['channels']['forwarded']['accepted_today'] == 1
    assert system.record(event['posting_id'])['untrusted'] is True


def test_mail_module_only_google_gmail_list_get_and_dedup(system, tmp_path, monkeypatch):
    assert mail.poll(system.root, runner=lambda *_:pytest.fail('disabled read'))['state'] == 'disabled'
    entry = tmp_path / 'sign-in.mjs'; entry.write_text('// fixture public entrance')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    settings = read_json(system.root / 'settings.json')
    settings['mail'] = dict(enabled=True, account='fixture-account')
    write_json(system.root / 'settings.json', settings)
    rec = system.record('job-one')
    rec['submission'] = dict(attempted_at='2026-01-01', mail=dict(account='fixture-account', thread_id='known', message_ids=[]))
    system.save(rec)
    gets = []
    def runner(argv, **kwargs):
        assert argv[2:10] == ['google', 'read', 'fixture-account', '--service', 'gmail', '--', 'users', 'messages']
        assert argv[10] in ('get', 'list')
        if argv[10] == 'list':
            payload = dict(messages=[dict(id='incoming')])
        else:
            gets.append(json.loads(argv[-1]))
            payload = dict(id='incoming', threadId='known', labelIds=['INBOX'],
                           payload=dict(headers=[dict(name='From', value='sender@example.invalid')]))
        return json.dumps(dict(ok=True, data=dict(trust='untrusted', data=payload)))
    assert mail.poll(system.root, runner=runner)['events'][0]['outcome'] == 'matched'
    assert mail.poll(system.root, runner=runner)['events'] == []
    assert len(gets) == 1 and gets[0]['format'] == 'metadata'
    assert not system.browser.opened and not system.text.messages


def test_daily_holds_is_safe_for_the_final_gate(system, monkeypatch):
    monkeypatch.setattr(system, 'preview', lambda *_:pytest.fail('holds must not recurse through preview/gate'))
    assert daily.holds(system, 'job-one') == []


def test_daily_stages_and_publishes_external_application_artifacts(system, tmp_path, monkeypatch):
    import shutil
    # Decision artifacts can use this fixture's explicit external directory;
    # prepared files retain their separate canonical immutable identities.
    system.settings.pop('resume_pdf',None)
    write_json(system.root/'settings.json',system.settings)
    system.browser.fields=[field for field in system.browser.fields if field.get('type')!='file']
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    original = system.adir('job-one')
    external = tmp_path.parent / (tmp_path.name + '-applications') / 'company' / '2026-12_role'
    external.parent.mkdir(parents=True)
    shutil.move(str(original), external)
    monkeypatch.setattr(system, 'adir', lambda pid:external if pid == 'job-one' else original.parent / pid)
    rec = system.record('job-one')
    rec.setdefault('materials', {})['application_dir'] = str(external)
    system.save(rec)
    shown = daily.preview(system, ['job-one'])
    daily.approve(system, shown['items'], shown['batch_digest'])
    assert system.record('job-one')['ruling']['submit_digest'] == digest(system.fill('job-one'))
    assert system.record('job-one')['materials']['application_dir'] == str(external)
    assert all(box['state'] == 'approved' for box in read_json(external / 'review.json')['boxes'])
    assert not original.exists()


def test_daily_cannot_relocate_immutable_prepared_files_with_decision_artifacts(system,tmp_path,monkeypatch):
    import shutil
    system.dispatch('pick','job-one',decision='approved')
    system.dispatch('fill','job-one')
    original=system.adir('job-one');external=tmp_path/'relocated-application'
    shutil.move(str(original),external)
    monkeypatch.setattr(system,'adir',lambda pid:external if pid=='job-one' else original.parent/pid)
    rec=system.record('job-one');rec['materials']['application_dir']=str(external);system.save(rec)
    before={path:path.read_bytes() for folder in (system.root/'data',external) for path in folder.rglob('*') if path.is_file()}
    shown=daily.preview(system,['job-one'])
    with pytest.raises(Refused) as error:daily.approve(system,shown['items'],shown['batch_digest'])
    assert error.value.code in ('GATE','DAILY_HOLD','MATERIAL_RECEIPT')
    assert all(path.read_bytes()==data for path,data in before.items())
    assert not system.record('job-one').get('ruling',{}).get('submit_digest')


@pytest.mark.parametrize('source,severity,state,by,pending,expected', [
    ('workflow', 'warn', 'pending', None, None, True),
    ('workflow', 'warn', 'approved', 'web', None, False),
    ('workflow', 'warn', 'approved', 'auto', None, True),
    ('workflow', 'warn', 'approved', 'web', 'needs_apply', True),
    ('workflow', 'warn', 'approved', 'web', 'requires_person', True),
    ('workflow', 'warn', 'approved', 'web', 'missing', True),
    ('reviewer', 'warn', 'approved', 'web', None, True),
    (None, 'warn', 'approved', 'web', None, True),
    ('workflow', 'block', 'approved', 'web', None, True),
    ('workflow', 'info', 'approved', 'web', None, False),
])
def test_daily_distinguishes_personally_acknowledged_workflow_notices(
        system, source, severity, state, by, pending, expected):
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    review = system.review('job-one')
    box = next(box for box in review['boxes'] if box['name'] == 'Why this role?')
    box.update(flags=[dict(source=source, severity=severity, text='Fixture notice')], state=state,
               approved_by=by, needs_apply=False, requires_person=False, missing=False)
    if pending:
        box[pending] = True
    write_json(system.adir('job-one') / 'review.json', review)
    assert bool(daily.holds(system, 'job-one')) == expected


def test_personal_box_approval_clears_workflow_notice_without_editing_the_value(system):
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    review = system.review('job-one')
    box = next(box for box in review['boxes'] if box['name'] == 'Why this role?')
    value = box['value']
    box['flags'] = [dict(source='workflow', severity='warn', text='Confirm this proposed fact.')]
    write_json(system.adir('job-one') / 'review.json', review)
    shown = daily.preview(system, ['job-one'])
    with pytest.raises(Refused) as error:
        daily.approve(system, shown['items'], shown['batch_digest'])
    assert error.value.code == 'DAILY_HOLD'
    system.dispatch('box', 'job-one', name=box['name'], decision='approve', by='web')
    box = next(box for box in system.review('job-one')['boxes'] if box['name'] == 'Why this role?')
    assert box['value'] == value and box['flags'] and not box.get('needs_apply')
    shown = daily.preview(system, ['job-one'])
    assert not shown['items'][0]['holds']
    assert daily.approve(system, shown['items'], shown['batch_digest'])['approved'] == ['job-one']
