"""One source-bound native text proof; no other legacy operation is certified."""
import environment
import ast
import hashlib
import inspect
import json
import os
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from site_adapter_import import Source, _extension, _page_program
from site_adapters import SiteAdapters
from site_binding_proofs import OPERABLE, binding_contract, fixture_proof, apply_catalog
from test_form_reader import reader
from test_site_companies import public_runtime
from test_workflow import make_system

FIXTURE=Path(__file__).parent/'fixtures/site-binding-native'


def sha(value):
    return hashlib.sha256(value).hexdigest()


def function(source):
    return next(node for node in source.module('workday_page')['tree'].body
                if isinstance(node,ast.FunctionDef) and node.name=='set_text')


@pytest.mark.skipif('context' not in inspect.signature(OpenCLIBrowser.submit).parameters,
                    reason='The binding fixture requires the current-request browser boundary.')
def test_workday_native_text_binding_with_exact_reader_owned_context_and_final_guard(tmp_path,monkeypatch,reader,public_runtime):
    # The optional source is a temporary code snapshot, read as AST/data only.
    selected=os.environ.get('CAREER_BINDING_SOURCE')
    source_root=Path(selected).resolve() if selected else tmp_path/'source-tools'
    if not selected:
        source_root.mkdir()
        base=Path(__file__).parent/'fixtures/site-import-source/workday_page.py'
        (source_root/'workday_page.py').write_text(base.read_text()+'\n'+(FIXTURE/'set-text.py').read_text())
    raw=(source_root/'workday_page.py').read_bytes()
    source=Source(source_root,{'workday_page.py':sha(raw)})
    original=function(source)
    expected=next(node for node in ast.parse((FIXTURE/'set-text.py').read_text()).body if isinstance(node,ast.FunctionDef) and node.name=='set_text')
    assert ast.dump(original)==ast.dump(expected), 'The source operation needs its own reviewed fixture.'
    extension=_extension(_page_program(source,'workday_page'))+'\n'
    home=tmp_path/'adapter-home';monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    site=home/'.opencli/clis/workday';site.mkdir(parents=True)
    (site/'page-reader.js').write_text(extension)
    write_json(site/'career.json',dict(version=1,site='workday',platform=dict(version=1,commands={},
        reader=dict(path='page-reader.js',sha256=sha(extension.encode()),normalizer='site-state-v1'))))
    root=tmp_path/'career';root.mkdir();owner=make_system(root)
    html=(FIXTURE/'form.html').read_text();reader(html)
    rec=owner.record('job-one');rec.update(adapter='workday',url=reader.url);owner.save(rec)
    settings=read_json(root/'settings.json');settings.update(live_browser_writes='Enabled',account='jobs',notifications='Disabled')
    write_json(root/'settings.json',settings)
    browser=OpenCLIBrowser(settings,root=root,runner=reader.runner);browser.posting_id='job-one'
    browser.open(reader.url,'jobs','workday','owned-text-fixture')
    before=browser.read()
    assert before['site_fields'] and before['site_state'] and not before['unreadable']
    assert browser.state['context']=='fixture-context' and browser.state['account']=='jobs'
    browser.fill('Legal name','Fixture Person','text')
    page=browser.read();field=next(field for field in page['fields'] if field['name']=='Legal name')
    assert field['value']=='Fixture Person'
    assert reader.command('eval','document.querySelector("#legal-name").value')=='Fixture Person'
    row={**field,'options':field.get('options',[]),'human_completed':False,'missing':False}
    approved=([row],None,page['url'],page)
    try:preflight=browser.preflight_submit('Submit application',approved=approved)
    except Refused as error:pytest.fail('Native preflight code: '+error.code)
    assert preflight['career_preflight']
    with pytest.raises(Refused) as error:browser.submit('Submit application',approved=approved)
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'
    reader.command('eval','document.querySelector("#legal-name").value="Changed";true')
    with pytest.raises(Refused):browser.preflight_submit('Submit application',approved=approved)
    assert reader.command('eval','window.finalClicks')==0 and not reader.posts
    # A source reader may not hide a native control it cannot account for.
    reader.command('eval','const unknown=document.createElement("div");unknown.setAttribute("contenteditable","true");unknown.setAttribute("role","textbox");unknown.setAttribute("aria-label","Unsupported detail");document.querySelector("form").append(unknown);true')
    unreadable=browser._raw_read()
    assert unreadable['unreadable'] and any('Unsupported detail' in str(item) for item in unreadable.get('unknown',[]))
    writes=reader.command('eval','window.nativeWrites')
    with pytest.raises(Refused):browser.fill('Legal name','Do not write','text')
    assert reader.command('eval','window.nativeWrites')==writes
    assert (source_root/'workday_page.py').read_bytes()==raw
    descriptor=SiteAdapters().describe('workday')['reader']
    check=binding_contract(dict(source='workday_page.py',symbol='set_text',site='workday',
        source_sha256=sha(ast.unparse(original).encode()),facility='integrations.OpenCLIBrowser.fill',
        expected_effects=[],status='requires-visible-proof',proof=[]),source_file_sha256=sha(raw),reader_sha256=descriptor['sha256'])
    proof=fixture_proof(check,dict(status='passed',capability='operable',assertions=sorted(OPERABLE),effects=[],
        tests=['test_site_binding_native.py::test_workday_native_text_binding_with_exact_reader_owned_context_and_final_guard'],
        fixtures=[dict(name='fixtures/site-binding-native/form.html',sha256=sha(html.encode())),
                  dict(name='workday_page.py raw source',sha256=sha(raw)),
                  dict(name='generated Workday reader',sha256=descriptor['sha256'])]))
    catalog=dict(version=1,bindings=[proof])
    assert apply_catalog([check],catalog)[0]['capability']=='operable'
    output=os.environ.get('CAREER_BINDING_CATALOG_OUTPUT')
    if output:write_json(Path(output),catalog)
