"""The public fill journey drives observed Add/fill/Save through real owned Chrome."""
import environment
import hashlib
import json
from pathlib import Path
import subprocess

import pytest
import yaml

import integrations
import questions
from integrations import OpenCLIBrowser
from runtime import CODE, Refused, read_json, write_json
from site_adapters import OPENCLI_VERSION
from test_form_reader import reader
from test_site_companies import public_runtime
from test_workflow import Agents, Text, make_system
from workflow import Workflow


HTML = '''<h1>Application</h1><form id="application" onsubmit="event.preventDefault();window.finalClicks++">
<fieldset id="work"><legend>Work history</legend>
<fieldset id="entry1"><legend>Entry 1</legend>
<label for="title1">Entry 1 title</label><input id="title1" required>
<label for="employer1">Entry 1 employer</label><input id="employer1" required>
<button type="button" id="save1" onclick="this.disabled=true;window.saves++">Save entry</button></fieldset>
<button type="button" id="add" onclick="addEntry()">Add another</button></fieldset>
<button type="submit">Submit application</button></form><script>
window.adds=0;window.saves=0;window.finalClicks=0;
function addEntry(){const i=document.querySelectorAll('#work>fieldset').length+1;
 const f=document.createElement('fieldset');f.id='entry'+i;
 f.innerHTML='<legend>Entry '+i+'</legend><label for="title'+i+'">Entry '+i+' title</label><input id="title'+i+'" required>'+
 '<label for="employer'+i+'">Entry '+i+' employer</label><input id="employer'+i+'" required>'+
 '<button type="button" id="save'+i+'" onclick="this.disabled=true;window.saves++">Save entry</button>';
 document.querySelector('#work').insertBefore(f,document.querySelector('#add'));window.adds++;}
</script>'''

READER = '''async(hashes,catalog,core)=>{
 for(const group of core.repeaters){
  group.observed_complete=group.selector==='#work' && group.entries.length===document.querySelectorAll('#work>fieldset').length;
  for(const control of [group.add_control,...group.entries.map(e=>e.save_control)].filter(Boolean)){
   const el=document.querySelector(control.selector);
   const expected=control.selector==='#add'?'addEntry()':'this.disabled=true;window.saves++';
   if(el?.type==='button' && el.getAttribute('onclick')===expected){control.non_submitting=true;control.evidence='Recorded loopback handler with bounded entry mutation';}
  }
 }return core;
}'''

RESOLVER = '''import {cli} from '@jackwener/opencli/registry';
cli({site:'entry-fixture',name:'entries',browser:false,access:'read',description:'Known fixture entry mappings',
 args:[{name:'helper',type:'string'},{name:'input',type:'string'},{name:'context',type:'string'}],func:async args=>{
 const {page}=JSON.parse(args.input);
 return {version:1,holds:[],groups:page.repeaters.map(g=>({selector:g.selector,profile_path:'work_history',observed_complete:g.observed_complete,
 entries:g.entries.map((e,i)=>({selector:e.selector,item_index:i,save:e.save_control,
 fields:e.field_selectors.map(selector=>({selector,item_path:selector.startsWith('#title')?'title':'employer'}))}))}))};}});
'''


@pytest.fixture
def journey(tmp_path, monkeypatch, reader, public_runtime):
    home=tmp_path/'adapter-home';monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    site=home/'.opencli/clis/entry-fixture';site.mkdir(parents=True)
    (site/'reader.js').write_text(READER);(site/'entries.js').write_text(RESOLVER)
    write_json(site/'package.json',{'type':'module'})
    write_json(site/'career.json',dict(version=1,opencli=OPENCLI_VERSION,site='entry-fixture',
        platform=dict(version=1,commands={},reader=dict(path='reader.js',sha256=hashlib.sha256(READER.encode()).hexdigest()),
            entry_resolver=dict(version=1,enabled=True,company='entry-bindings',arguments=['--helper','resolve-entries'],
                context_schema={'required':['profile']},files={'entries.js':hashlib.sha256(RESOLVER.encode()).hexdigest()})),
        companies={'entry-bindings':dict(version=1,commands={'detail':dict(name='entries',site='entry-fixture',browser=False,transport='public',help='Resolve current fixture entries')})}))
    base=make_system(tmp_path)
    profile=base.profile();profile['work_history']=[dict(title='Engineer',employer='First Co'),dict(title='Developer',employer='Second Co')]
    (tmp_path/'profile.yml').write_text(yaml.safe_dump(profile))
    settings=read_json(tmp_path/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled')
    write_json(tmp_path/'settings.json',settings)
    observed=reader(HTML)
    assert observed['repeaters'] and observed['repeaters'][0]['name']=='Work history'
    rec=base.record('job-one');rec.update(url=reader.url,adapter='entry-fixture');base.save(rec)
    def data_run(argv,**kwargs):
        assert 'site-adapter-public.mjs' in argv[1]
        result=subprocess.run(argv,text=True,capture_output=True)
        assert result.returncode==0,result.stderr
        return result.stdout
    monkeypatch.setattr(integrations,'run',data_run)
    browser=OpenCLIBrowser(settings,root=tmp_path,runner=reader.runner)
    workflow=Workflow(tmp_path,browser=browser,agents=Agents(),text=Text())
    workflow.dispatch('pick','job-one',decision='approved')
    return workflow,reader


def test_actual_journey_adds_fills_and_saves_all_entries_without_submit(journey):
    workflow,reader=journey
    workflow.dispatch('fill','job-one')
    fill=workflow.fill('job-one')
    assert fill['complete'] and {row['value']for row in fill['rows']}=={'Engineer','First Co','Developer','Second Co'}
    assert all(row['verified']for row in fill['rows'])
    assert reader.command('eval','[window.adds,window.saves,window.finalClicks]')==[1,2,0]
    progress=read_json(workflow.adir('job-one')/'entry-progress.json')
    assert len(next(iter(progress['steps'].values()))['saved'])==2
    assert not (workflow.root/'.private/current-requests').exists()


def test_lost_add_receipt_is_observed_without_repeating_add_on_requested_resume(journey):
    workflow,reader=journey
    original=workflow.browser.runner;lost=False
    def run(argv):
        nonlocal lost
        raw=original(argv)
        if not lost and 'click' in argv and '#add' in argv:
            lost=True
            raise Refused('FIXTURE_LOST_RECEIPT','The fixture lost one response after Add')
        return raw
    workflow.browser.runner=run
    with pytest.raises(Refused,match='lost one response'):
        workflow.dispatch('fill','job-one')
    assert reader.command('eval','[window.adds,window.finalClicks]')==[1,0]
    progress=read_json(workflow.adir('job-one')/'entry-progress.json')
    assert next(iter(progress['steps'].values()))['after']['action']=='add'
    workflow.dispatch('fill','job-one')  # A separate explicit resume; the prior Add is not replayed.
    assert workflow.fill('job-one')['complete']
    assert reader.command('eval','[window.adds,window.saves,window.finalClicks]')==[1,2,0]


@pytest.mark.parametrize('choice',['profile','ask'])
def test_entry_fill_preserves_explicit_person_mapping_or_waits_for_their_reply(journey,choice):
    workflow,reader=journey
    profile=workflow.profile();profile['preferred_title']='Preferred title'
    (workflow.root/'profile.yml').write_text(yaml.safe_dump(profile))
    write_json(workflow.answer_path('labels.json',write=True),{'Entry 1 title':dict(disposition=choice,
        profile_key='preferred_title',scope='application',meaning='My chosen entry title')})
    if choice=='ask':
        with pytest.raises(Refused) as error:workflow.dispatch('fill','job-one')
        assert error.value.code=='ENTRY_PLAN_HOLD'
        assert reader.command('eval','[window.adds,window.saves,document.querySelector("#title1").value]')==[0,0,'']
        q=next(q for q in questions.list_q(workflow.question_paths()) if (q.get('applies_to')or{}).get('entry_field'))
        questions.answer(workflow.question_paths(),q['id'],'Preferred title',by='phone',apply_now=False)
    workflow.dispatch('fill','job-one')
    assert next(row for row in workflow.fill('job-one')['rows'] if row['name']=='Entry 1 title')['value']=='Preferred title'
    assert workflow.profile()['work_history'][0]['title']=='Engineer'
    assert reader.command('eval','[window.adds,window.saves,window.finalClicks]')==[1,2,0]

@pytest.mark.parametrize('choice',['profile','answer'])
def test_explicit_choice_resolves_missing_source_fact_before_entry_question(journey,choice):
    workflow,reader=journey
    profile=workflow.profile();profile['work_history'][0].pop('title');profile['preferred_title']='Preferred title'
    (workflow.root/'profile.yml').write_text(yaml.safe_dump(profile))
    if choice=='profile':
        write_json(workflow.answer_path('labels.json',write=True),{'Entry 1 title':dict(disposition='profile',
            profile_key='preferred_title',scope='application',meaning='My selected entry title')})
    else:
        q=questions.add(workflow.question_paths(),topic='application',title='Chosen title',question='Which title?',posting_id='job-one',
            applies_to={'posting_id':'job-one','form_question':'Entry 1 title'})
        questions.answer(workflow.question_paths(),q['id'],'Preferred title',by='phone',apply_now=False)
    adapter=Path.home()/'.opencli/clis/entry-fixture'
    source=(adapter/'entries.js').read_text().replace('const {page}=JSON.parse(args.input);', '''const {page}=JSON.parse(args.input),context=JSON.parse(args.context);
 if(!context.profile.work_history[0].title){
  const group=page.repeaters[0],entry=group.entries[0],field=page.fields.find(f=>f.selector==='#title1');
  return {version:1,groups:[],holds:[{code:'ADAPTER_ENTRY_FACT_REQUIRED',profile_key:'work_history.0.title',type:'text',
   profile_path:'work_history',item_index:0,selector:field.selector,group_selector:group.selector,entry_selector:entry.selector,
   binding:{selector:field.selector,item_path:'title'},field}]};
 }''')
    (adapter/'entries.js').write_text(source)
    manifest=read_json(adapter/'career.json');manifest['platform']['entry_resolver']['files']['entries.js']=hashlib.sha256(source.encode()).hexdigest()
    write_json(adapter/'career.json',manifest)
    workflow.dispatch('fill','job-one')
    assert next(row for row in workflow.fill('job-one')['rows'] if row['name']=='Entry 1 title')['value']=='Preferred title'
    assert 'title' not in workflow.profile()['work_history'][0], 'Invocation projection must preserve the source profile'
    assert not [q for q in questions.list_q(workflow.question_paths()) if q['status']=='open' and (q.get('applies_to')or{}).get('entry_fact')]
    assert reader.command('eval','[window.adds,window.saves,window.finalClicks]')==[1,2,0]
