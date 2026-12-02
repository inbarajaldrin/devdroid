"""Setup preservation: synthetic dependencies and workspace data."""
import copy
import json
from pathlib import Path
import pytest
import yaml
import questions
from runtime import Refused, read_json, write_json
from test_workflow import Agents, Browser, Text, MATERIAL, ready, seed, system
from workflow import Workflow
from integrations import run as dependency_run
from testing.workflow_fakes import paths

def test_setup_preserves_existing_targets_and_resume_setting(tmp_path):
    resume = tmp_path/'new-resume.txt'; resume.write_text(MATERIAL)
    original = 'companies:\n- name: Existing Example\n  notes: Keep this curated note.\n'
    (tmp_path/'companies.yml').write_text(original)
    write_json(tmp_path/'settings.json', {'resume': 'existing-resume.txt'})
    w = Workflow(tmp_path, browser=Browser(), agents=Agents(), text=Text())
    inbox = w.dispatch('setup', resume=str(resume))
    assert inbox['targets']['companies'][0]['name'] == 'Existing Example'
    assert (tmp_path/'companies.yml').read_text() == original
    assert read_json(tmp_path/'settings.json')['resume'] == 'existing-resume.txt'


def test_reconfirming_old_proposal_cannot_erase_a_later_correction(tmp_path):
    resume = tmp_path/'resume.txt'; resume.write_text(MATERIAL)
    w=Workflow(tmp_path,browser=Browser(),agents=Agents(),text=Text())
    inbox=w.dispatch('setup', resume=str(resume))
    question=questions.add(paths(w),topic='profile',title='Proposed profile',question='Use this profile?',kind='confirm',context=json.dumps(inbox['profile']),applies_to={'setup_object':'profile'})
    questions.answer(paths(w),question['id'],'Confirmed',by='phone')
    correction=questions.add(paths(w),topic='profile',title='Contact correction',question='Use this email?',
                             applies_to={'profile_key':'contact.email'})
    questions.answer(paths(w),correction['id'],'corrected@example.org',by='phone')
    questions.answer(paths(w),question['id'],'Confirmed',by='phone')
    assert yaml.safe_load((tmp_path/'profile.yml').read_text())['contact']['email'] == 'corrected@example.org'


def test_schedule_respects_declining_scans(tmp_path):
    from schedule import tick
    from subprocess import CompletedProcess
    write_json(tmp_path/'settings.json', {'scheduled_scans':'Disabled'})
    calls=[]
    tick(tmp_path, run=lambda argv, **kw: calls.append(argv) or CompletedProcess(argv,0))
    assert not calls
    write_json(tmp_path/'settings.json', {'scheduled_scans':'Enabled'})
    tick(tmp_path, run=lambda argv, **kw: calls.append(argv) or CompletedProcess(argv,0))
    assert len(calls) == 1 and calls[0][1].endswith('/scan.mjs')


def test_funnel_refuses_without_the_public_access_choice(system, tmp_path):
    import os, subprocess, sys
    binary=tmp_path/'bin'; binary.mkdir()
    log=tmp_path/'fake-network-actions'
    fake=binary/'tailscale'; fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_LOG"\n'); fake.chmod(0o755)
    result=subprocess.run(['sh', str(Path(__file__).parent.parent/'scripts/funnel.sh'), 'on'], capture_output=True,
        env=dict(os.environ,PATH=str(binary)+os.pathsep+os.environ['PATH'],CAREER_HOME=str(system.root),
                 CAREER_PYTHON=sys.executable,FUNNEL_PORT='8443',SERVER_PORT='7490',FAKE_LOG=str(log)))
    assert result.returncode != 0 and not log.exists()


def test_preparation_does_not_replace_person_edited_service_templates(tmp_path):
    from setup import prepare
    root=tmp_path/'owned'
    prepare(root, platform='darwin')
    path=root/'.private/services/dev.career.server.plist'
    path.write_text('Person-owned service customization.\n')
    prepare(root, platform='darwin')
    assert path.read_text() == 'Person-owned service customization.\n'


def test_failed_scan_retries_at_next_hour_without_repeating_successful_feed(tmp_path):
    from datetime import datetime,timedelta,timezone
    from subprocess import CompletedProcess
    from schedule import tick
    write_json(tmp_path/'settings.json',{'scheduled_scans':'Enabled'})
    calls=[]
    def run(argv,**kw):
        calls.append(argv);return CompletedProcess(argv,1 if argv[1].endswith('/scan.mjs') else 0)
    instant=__import__('datetime').datetime(2027,1,1,tzinfo=timezone.utc)
    with pytest.raises(Refused):tick(tmp_path,run=run,instant=instant)
    with pytest.raises(Refused):tick(tmp_path,run=run,instant=instant+timedelta(hours=1))
    assert len(calls)==2


def test_distributable_examples_do_not_seed_a_persons_search():
    root=Path(__file__).parent.parent
    assert not any(c.get('enabled') is not False for c in yaml.safe_load((root/'skills/jobs/examples/companies.yml').read_text())['companies'])


def test_pair_tailnet_uses_discovered_address_without_activating_anything(monkeypatch):
    import serve,sys
    monkeypatch.setattr(sys.stdout,'reconfigure',lambda **kw:None)
    monkeypatch.setattr(serve,'load_or_create_token',lambda:'fake-token')
    monkeypatch.setattr(serve,'tailscale_ipv4',lambda:'192.0.2.10')
    pairs=[];monkeypatch.setattr(serve,'print_pairing',lambda *args:pairs.append(args))
    assert serve.main(['--pair-tailnet'])==0
    assert pairs[0][0]=='192.0.2.10'


def test_default_state_home_follows_plugin_convention(tmp_path,monkeypatch):
    import runtime
    monkeypatch.delenv('CAREER_HOME',raising=False)
    monkeypatch.setattr(Path,'home',lambda:tmp_path)
    namespace={'__file__':runtime.__file__}
    exec(compile(Path(runtime.__file__).read_text(),runtime.__file__,'exec'),namespace)
    assert namespace['HOME']==tmp_path/'.devdroid/career'


def test_shared_server_ui_names_the_server_and_actual_pairing_command():
    root=Path(__file__).parent.parent
    ui=(root/'skills/jobs/examples/web/app.js').read_text()+'\n'+'\n'.join(p.read_text() for p in (root/'skills/jobs/examples/app/Sources').glob('*.swift'))
    for stale in ("Can't reach the Mac",'The Mac refused','Pair with Mac','scripts/setup.sh prints'):
        assert stale not in ui

