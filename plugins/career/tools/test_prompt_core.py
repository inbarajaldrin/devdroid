"""Learned DOM relationships use core prompt actions and the final digest guard."""
import copy
from pathlib import Path

import pytest

from runtime import Refused, write_json
from test_form_reader import reader
from test_native_choice_actions import attached
from test_workflow import system


SCRIPT = '''(hashFiles,catalog,core,helpers) => {
  const root=document.querySelector('#prompt'),search=document.querySelector('#search'),popup=document.querySelector('#popup');
  const visible=el=>!!el && !el.hidden && !!el.getClientRects().length;
  const selector=el=>el.id?'#'+el.id:'#chips > span:nth-of-type('+([...el.parentElement.children].filter(node=>node.tagName===el.tagName).indexOf(el)+1)+')';
  const result=helpers.prompt({root,search,popup,visible,selector,
    label:el=>el.getAttribute('aria-label') || el.textContent.trim(),
    chips:[...root.querySelectorAll('[data-automation-id=selectedItem]')].map(element=>({element,key:element.dataset.key})),
    options:[...popup.querySelectorAll('[data-automation-id=promptLeafNode]')].map(element=>({element,key:element.dataset.key,kind:element.dataset.kind,
      non_submitting:true,evidence:'Fixture-owned handler changes this prompt without submitting.'})),
    path:JSON.parse(root.dataset.path),commit:{command:'keys',key:'Enter',search_selector:'#search',non_submitting:true,evidence:'Fixture-owned Enter handler selects one chip.'}});
  const handled=new Set(result.handled.map(selector));
  const reasons=new Set(core.unknown.filter(item=>handled.has(item.selector)).map(item=>item.reason));
  return {...core,fields:[...core.fields.filter(field=>!handled.has(field.selector)),result.field],
    unreadable:core.unreadable.filter(reason=>!reasons.has(reason)),
    handled_selectors:result.handled.map(el=>({selector:selector(el),field:result.field.name}))};
}'''


def prepared(reader, tmp_path, monkeypatch, html=None):
    reader(html or (Path(__file__).with_name('fixtures') / 'recorded-prompt.html').read_text())
    script = tmp_path / 'recipes/prompt.js'
    script.parent.mkdir()
    script.write_text(SCRIPT)
    write_json(tmp_path / 'data/active.json', {'posting_id':'job-one'})
    write_json(tmp_path / 'data/postings/job-one.json', {'company':'Fixture','page_script':'recipes/prompt.js'})
    return attached(reader, tmp_path, monkeypatch)


def test_public_prompt_cascade_keeps_chip_identity_in_guarded_review(reader, tmp_path, monkeypatch):
    browser = prepared(reader, tmp_path, monkeypatch)
    options = browser.search_choices('Field of Study', 'Robotics')
    assert options[0]['kind'] == 'branch'
    browser.prompt_action('Field of Study', 'option', options[0])
    leaf = next(f for f in browser.read()['fields'] if f['name']=='Field of Study')['choice']['live'][0]
    browser.prompt_action('Field of Study', 'option', leaf)
    assert browser.fill('Field of Study', 'Robotics', 'combobox') == {'choice_identity':[{'key':'robotics','label':'Robotics'}]}
    page = browser.read()
    rows = [{**field,'options':field.get('options',[]),'missing':False,'human_completed':False} for field in page['fields']]
    approved = (rows,None,page['url'],page)
    assert browser.preflight_submit('Submit application', approved)['career_preflight']
    reader.command('fill','#search','Unselected search')
    with pytest.raises(Refused):
        browser.preflight_submit('Submit application', approved)
    reader.command('fill','#search','')
    reader.command('eval', 'document.querySelector("[data-automation-id=selectedItem]").dataset.key="different-identity";true')
    with pytest.raises(Refused):
        browser.preflight_submit('Submit application', approved)
    assert reader.command('eval', 'window.submits') == 0


def test_enter_only_prompt_stages_query_without_claiming_an_answer(reader, tmp_path, monkeypatch):
    html=(Path(__file__).with_name('fixtures') / 'recorded-prompt.html').read_text().replace('<div id="popup" role="listbox">','<div id="popup" role="listbox" hidden>')
    browser=prepared(reader,tmp_path,monkeypatch,html)
    result=browser.search_choices('Field of Study','Robotics')
    assert result['state']=='search-buffer-ready' and result['selected'] is False
    assert next(f for f in browser.read()['fields'] if f['name']=='Field of Study')['value']==''
    browser.prompt_action('Field of Study','commit',{'key':'robotics','label':'Robotics'})
    assert next(f for f in browser.read()['fields'] if f['name']=='Field of Study')['value']=='Robotics'
    assert reader.command('eval','window.submits')==0


def test_public_prompt_enter_commit_reads_back_exact_chip(reader, tmp_path, monkeypatch):
    browser = prepared(reader, tmp_path, monkeypatch)
    browser.search_choices('Field of Study', 'Robotics')
    browser.prompt_action('Field of Study','commit',{'key':'robotics','label':'Robotics'})
    assert next(f for f in browser.read()['fields'] if f['name']=='Field of Study')['value']=='Robotics'
    assert reader.command('eval','window.submits') == 0


def test_workflow_verification_binds_chip_key_even_when_visible_label_is_unchanged():
    from workflow import Workflow
    row={'name':'Study','type':'combobox','required':False,'value':'Robotics','options':[],
         'write':{'command':'inspect-prompt'},'compare':{'mode':'exact'},'choice_identity':[{'key':'one','label':'Robotics'}]}
    field=copy.deepcopy(row)
    field['choice_identity'][0]['key']='two'
    with pytest.raises(Refused) as error:
        Workflow.verify(None,[row],{'Study':field})
    assert error.value.code=='READBACK_MISMATCH'
    field=copy.deepcopy(row);field['choice']={'search':'Not selected'}
    with pytest.raises(Refused) as error:Workflow.verify(None,[row],{'Study':field})
    assert error.value.code=='FORM_CHANGED'


def test_workflow_prompt_actions_hold_personally_approved_contexts(system, monkeypatch):
    system.dispatch('pick','job-one',decision='approved')
    system.dispatch('fill','job-one')
    selection={'label':'Robotics','key':'robotics'}
    calls=[]
    monkeypatch.setattr(system.browser,'prompt_action',lambda *args:calls.append(args) or {'observed':True},raising=False)
    assert system.dispatch('prompt-option','job-one',name='Study',selection=selection)=={'observed':True}
    assert system.dispatch('prompt-commit','job-one',name='Study',selection=selection)=={'observed':True}
    rec=system.record('job-one');rec['ruling']['approved_at']='fixture-personal-approval';system.save(rec)
    with pytest.raises(Refused) as error:system.dispatch('prompt-option','job-one',name='Study',selection=selection)
    assert error.value.code=='APPROVAL_ACTIVE'
    assert calls==[('Study','option',selection),('Study','commit',selection)]


def test_prompt_cli_reads_one_exact_selection_file(tmp_path, monkeypatch):
    import json
    import career
    import workflow
    calls=[]
    class Entrance:
        def __init__(self, root):assert root==tmp_path
        def dispatch(self, action, pid, **body):calls.append((action,pid,body));return {'ok':True}
    monkeypatch.setattr(workflow,'Workflow',Entrance)
    selection={'label':'Robotics','key':'robotics'}
    file=tmp_path/'selection.json';file.write_text(json.dumps(selection))
    assert career.main(['--home',str(tmp_path),'prompt-option','job-one','Study','--selection-file',str(file)])==0
    assert calls==[('prompt-option','job-one',{'name':'Study','selection':selection})]
