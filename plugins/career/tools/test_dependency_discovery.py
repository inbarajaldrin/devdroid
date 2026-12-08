"""Dependency discovery: synthetic dependencies and workspace data."""
if __package__:
    from . import environment
else:
    import environment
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

def test_ask_finds_publication_and_registry_without_scanning_checkout(tmp_path, monkeypatch):
    import integrations
    monkeypatch.delenv('ASK_SCRIPT', raising=False); monkeypatch.delenv('CLAUDE_PLUGIN_ROOT', raising=False)
    home=tmp_path/'home'; monkeypatch.setattr(Path, 'home', lambda:home)
    code=tmp_path/'market/plugins/career'; (code/'skills/jobs').mkdir(parents=True)
    monkeypatch.setattr(integrations, 'CODE', code, raising=False)
    sibling=code/'skills/ask/scripts/ask.py'; sibling.parent.mkdir(parents=True); sibling.write_text('# fake')
    publication=home/'.devdroid/ask/location.json'
    write_json(publication, {'version':1, 'script':str(sibling)})
    assert integrations.script('ASK_SCRIPT','skills/ask/scripts/ask.py','.claude/skills/ask/scripts/ask.py') == str(sibling)
    publication.unlink()
    installed=tmp_path/'installed'; path=installed/'skills/ask/scripts/ask.py'; path.parent.mkdir(parents=True);path.write_text('# fake')
    write_json(home/'.claude/plugins/installed_plugins.json', {'plugins':{'session-tools@devdroid':[{'installPath':str(installed)}]}})
    assert integrations.script('ASK_SCRIPT','skills/ask/scripts/ask.py','.claude/skills/ask/scripts/ask.py') == str(path)
    (home/'.claude/plugins/installed_plugins.json').unlink()
    catalog=tmp_path/'market/.claude-plugin/marketplace.json'
    write_json(catalog,{'plugins':[{'name':'session-tools','source':'./plugins/session-tools'}]})
    source=tmp_path/'market/plugins/session-tools/skills/ask/scripts/ask.py';source.parent.mkdir(parents=True);source.write_text('# fake')
    with pytest.raises(Refused) as missing:
        integrations.script('ASK_SCRIPT','skills/ask/scripts/ask.py','.claude/skills/ask/scripts/ask.py')
    assert missing.value.code == 'DEPENDENCY_MISSING'


@pytest.mark.parametrize('host,caller,expected',[(None,'CODEX_THREAD_ID','codex'),
    (None,'CLAUDE_CODE_SESSION_ID','claude'),('claude','CODEX_THREAD_ID','claude'),('codex','CLAUDE_CODE_SESSION_ID','codex')])
def test_installer_consumes_manifest_in_selected_host_and_stops_on_refusal(tmp_path, monkeypatch, host, caller, expected):
    from dependencies import install
    import dependencies
    monkeypatch.setattr(dependencies, 'script', lambda *args: (_ for _ in ()).throw(Refused('DEPENDENCY_MISSING','fake missing')))
    for name in ('CODEX_THREAD_ID','CODEX_SESSION_ID','CLAUDE_CODE_SESSION_ID','CLAUDECODE'):
        monkeypatch.delenv(name,raising=False)
    monkeypatch.setenv(caller,'synthetic-session')
    monkeypatch.setattr(dependencies.shutil,'which',lambda name:'/synthetic/'+name)
    calls=[]
    installed=install(marketplace='local-test', host=host, runner=lambda argv:calls.append(argv))
    assert len(installed)==3 and [c[3] for c in calls] == ['sign-in@local-test','session-tools@devdroid','apple-docs@devdroid']
    assert all(c[:3]==[expected,'plugin','add' if expected=='codex' else 'install'] for c in calls)
    calls.clear()
    def refuse(argv):
        calls.append(argv);raise Refused('DEPENDENCY_REFUSED','fake installer refused')
    with pytest.raises(Refused):install(marketplace='local-test',host=host,runner=refuse)
    assert len(calls)==1


def test_agent_is_allowed_to_finish_without_an_unexplained_deadline(monkeypatch):
    import integrations
    from subprocess import CompletedProcess
    calls=[]
    monkeypatch.setattr(integrations.subprocess,'run',lambda *a,**kw:calls.append(kw) or CompletedProcess(a[0],0,stdout='done'))
    assert dependency_run(['fake','worker'])=='done'
    assert calls[0].get('timeout') is None


def test_missing_text_reports_failure_after_saving_question(system, monkeypatch,capsys):
    monkeypatch.setattr(questions,'notify',lambda text, **kwargs:(_ for _ in ()).throw(Refused('DEPENDENCY_MISSING','fake missing')))
    args=['--questions',str(paths(system).questions),'--postings',str(paths(system).postings),'--profile',str(paths(system).profile),
          'add','--topic','other','--title','Saved question','--question','Which?']
    assert questions.main(args)!=0
    assert len(questions.list_q(paths(system)))==1
    assert 'fake missing' in capsys.readouterr().err


def test_explicit_dependency_does_not_read_later_registry(tmp_path,monkeypatch):
    import integrations
    home=tmp_path/'home'; monkeypatch.setattr(Path,'home',lambda:home)
    path=tmp_path/'ask.py';path.write_text('# fake installed entrance')
    monkeypatch.setenv('ASK_SCRIPT',str(path))
    registry=home/'.claude/plugins/installed_plugins.json';write_json(registry,{'plugins':{}})
    original=Path.read_text;reads=[]
    def read(path,*a,**kw):reads.append(path);return original(path,*a,**kw)
    monkeypatch.setattr(Path,'read_text',read)
    assert integrations.script('ASK_SCRIPT','skills/ask/scripts/ask.py','.claude/skills/ask/scripts/ask.py')==str(path)
    assert registry not in reads


def test_installer_reuses_documented_installed_dependency_fallbacks(tmp_path,monkeypatch):
    import dependencies
    monkeypatch.setattr(Path,'home',lambda:tmp_path)
    for relative in ('.devdroid/browser/runtime/scripts/sign-in.mjs','.devdroid/text/runtime/scripts/text.cjs',
                     '.claude/skills/ask/scripts/ask.py','.claude/skills/apple-docs/SKILL.md'):
        path=tmp_path/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('# fake entrance')
    write_json(tmp_path/'.devdroid/ask/location.json',{'version':1,'script':str(tmp_path/'.claude/skills/ask/scripts/ask.py')})
    calls=[]
    result=dependencies.install(marketplace='local-test',runner=lambda argv:calls.append(argv))
    assert len(result)==3 and all(item['state']=='available' for item in result) and not calls
