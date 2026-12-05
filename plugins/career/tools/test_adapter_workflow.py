"""User OpenCLI layers participate in real engine observations and approval material."""
import hashlib
import json
import pytest
from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from site_adapters import SiteAdapters
from test_workflow import make_system, ready
from workflow import Workflow


def install(root,monkeypatch):
    site=root/'.opencli/clis/example';site.mkdir(parents=True)
    source='async(hashFiles,catalog,core)=>({...core,adapter_observed:true})'
    (site/'reader.js').write_text(source);(site/'NOTES.md').write_text('Use the exact observed labels.')
    write_json(site/'career.json',dict(version=1,opencli='2.0.3',site='example',platform=dict(version=1,
        commands={name:dict(name=name,help=name+' fixture')for name in ('search','detail','form','formfill','submit')},
        reader=dict(path='reader.js',sha256=hashlib.sha256(source.encode()).hexdigest()))))
    monkeypatch.setattr('pathlib.Path.home',lambda:root)
    return site


def test_adapter_notes_rules_and_reader_are_material(tmp_path,monkeypatch):
    workflow=make_system(tmp_path);site=install(tmp_path,monkeypatch)
    rec=workflow.record('job-one');rec['adapter']='example';workflow.save(rec)
    assert workflow.material(rec)['site_knowledge']['notes'][0]['text']=='Use the exact observed labels.'
    ready(workflow);before=workflow.material_digest(workflow.record('job-one'))
    (site/'NOTES.md').write_text('A changed site caution.')
    assert workflow.material_digest(workflow.record('job-one'))!=before
    assert any('material changed' in reason for reason in workflow.gate('job-one'))
    browser=OpenCLIBrowser(workflow.settings,root=tmp_path);browser.posting_id='job-one'
    assert 'adapter_observed:true' in browser._reader()
    assert not (tmp_path/'recipes').exists()


def test_user_data_answers_publish_only_canonical_paths(tmp_path):
    workflow=make_system(tmp_path);ready(workflow)
    assert (tmp_path/'answers/labels.json').is_file()
    assert (tmp_path/'answers/saved.json').is_file()
    assert not (tmp_path/'field-rules.json').exists()
    assert not (tmp_path/'data/answers.json').exists()
    (tmp_path/'writing.md').write_text('Use direct language.')
    (tmp_path/'rulings.md').write_text('Keep the agreed target scope.')
    material=workflow.material(workflow.record('job-one'))
    assert material['writing_rules']=='Use direct language.'
    assert material['rulings']=='Keep the agreed target scope.'


def test_public_ownership_is_read_proof_and_mutation_requires_fresh_site_grant(tmp_path,monkeypatch):
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(tmp_path/'sign-in.mjs'))
    (tmp_path/'sign-in.mjs').write_text('// external boundary fixture')
    write_json(tmp_path/'settings.json',{'live_browser_writes':'Enabled','account':'jobs'})
    allowed=True;calls=[]
    def runner(argv,**kwargs):
        calls.append(argv)
        if 'browser-runtime.mjs' in ' '.join(argv):return json.dumps({'ok':True,'data':{'binary':'/fixture/opencli','version':'2.0.3'}})
        if 'context' in argv:
            action=argv[argv.index('--action')+1]
            return json.dumps({'ok':True,'data':{'account':'jobs','site':'example','status':'browser-context',
                'contextId':'owned','origin':'https://example.invalid','resource':'https://example.invalid/apply',
                'action':action,'granted':allowed and action!='read','authentication':'not-asserted'}})
        pytest.fail('No native browser mutation is needed for ownership proof')
    browser=OpenCLIBrowser(read_json(tmp_path/'settings.json'),root=tmp_path,runner=runner)
    assert browser._proof('jobs','example','https://example.invalid/apply?token=private')=='owned'
    browser.state={'account':'jobs','site':'example','origin':'https://example.invalid/apply','context':'owned'}
    browser.authorize_write()
    allowed=False
    with pytest.raises(Refused):browser.authorize_write()
    assert [call[call.index('--action')+1]for call in calls if 'context' in call]==['read','fill','fill']


def test_search_cli_uses_actual_adapter_protocol_without_a_browser(tmp_path,monkeypatch):
    import os
    import subprocess
    import sys
    install(tmp_path,monkeypatch)
    entry=tmp_path/'fixture-sign-in.mjs'
    entry.write_text("if(JSON.stringify(process.argv.slice(2))!==JSON.stringify(['run','jobs','--site','example','--','example','search','--query','engineer']))process.exit(4);console.log(JSON.stringify({ok:true,data:[{title:'Engineer',url:'https://example.invalid/role'}]}));")
    from pathlib import Path
    env={**os.environ,'HOME':str(tmp_path),'SIGN_IN_SCRIPT':str(entry)}
    command=Path(__file__).with_name('site_adapters.py')
    result=subprocess.run([sys.executable,str(command),'--site','example','search','--query','engineer'],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    data=json.loads(result.stdout)
    assert data['result']['data'][0]['title']=='Engineer'
    assert data['knowledge']['notes'][0]['path']=='NOTES.md'
