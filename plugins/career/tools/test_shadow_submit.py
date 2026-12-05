"""Guarded-submit template on synthetic, loopback-only open-shadow DOM.

Production composition replaces __DOM_ROOTS__, __READER__ and __APPROVED__.
This test injects the same pure root source directly to exercise the standalone
template independently of Python browser integration. The fixture reader exposes
actual native values through the guard's page contract; it contains no guard logic.
"""
import hashlib
import json
from pathlib import Path

import pytest

from root_actions import root_source, write_root_field
from test_form_reader import reader
from test_root_actions import FixtureBrowser


FIXTURE = '''<h1>Application</h1><demo-shell id="shell"></demo-shell>
<script>
const shell=document.querySelector('demo-shell').attachShadow({mode:'open'});
shell.innerHTML=`<style>:host{display:block}demo-field,demo-fields,demo-submit{display:block;margin:8px}</style>
<form id="application"><h2>Application</h2><demo-field id="same"></demo-field><demo-fields id="answers"></demo-fields><demo-submit id="send"></demo-submit></form>`;
const name=shell.querySelector('demo-field').attachShadow({mode:'open'});
name.innerHTML='<label for="same">Preferred name</label><input data-field="Preferred name" id="same" required value="Example Person">';
const answers=shell.querySelector('demo-fields').attachShadow({mode:'open'});
answers.innerHTML=`<label for="country">Country</label><select id="country" data-field="Country" required><option value="">Choose</option><option value="example" selected>Exampleland</option><option value="other">Otherland</option></select>
<fieldset><legend>Office</legend><label><input type="radio" data-field="Office" name="office" id="north" value="n" required checked>North</label><label><input type="radio" name="office" id="south" value="s">South</label></fieldset>
<fieldset><legend>Locations</legend><label><input type="checkbox" data-field="Locations" data-kind="multiselect" name="places" id="west" required checked>West</label><label><input type="checkbox" name="places" id="east" required>East</label></fieldset>
<label for="resume">Resume</label><input id="resume" data-field="Resume" type="file" style="display:none">
<label for="memo">Message</label><textarea data-field="Message" id="memo">Synthetic message</textarea>`;
const send=shell.querySelector('demo-submit').attachShadow({mode:'open'});
send.innerHTML='<style>button{width:180px;height:44px}</style><demo-button id="inner"></demo-button>';
const inner=send.querySelector('demo-button').attachShadow({mode:'open'});
inner.innerHTML='<style>button{width:180px;height:44px}</style><button id="send" data-submit type="button"><demo-icon></demo-icon></button>';
inner.querySelector('demo-icon').attachShadow({mode:'open'}).innerHTML='<span>Submit application</span>';
inner.querySelector('button').addEventListener('click',()=>document.body.dataset.clicks=String(Number(document.body.dataset.clicks||0)+1));
</script>'''


# Explicit test-only reader, independently observing the live fixture's native
# elements. A post-snapshot event lets tests expose races in the submit guard.
READER = r'''(async (hashFiles=true) => {
  const dom=(__DOM_ROOTS__)(document);
  const text=el=>(el?.innerText || el?.textContent || '').replace(/\s+/g,' ').trim();
  const path=el=>{const result=dom.locator(el);return result.roots.length?result:result.selector;};
  const fields=[];
  for(const el of dom.all('[data-field]')) {
    const type=el.dataset.kind || (el.tagName==='SELECT'?'select':el.tagName==='TEXTAREA'?'textarea':el.type);
    const field={name:el.dataset.field,type,required:el.required,options:[],context:el.dataset.context || '',selector:path(el),human_only:el.dataset.human==='true',compare:{mode:'exact'}};
    if(type==='radio' || type==='multiselect') {
      const group=dom.all('input').filter(other=>dom.root(other)===dom.root(el) && other.name===el.name);
      const label=other=>Array.from(other.labels).map(text).join(' ');
      field.options=group.map(label);field.option_selectors=Object.fromEntries(group.map(other=>[label(other),path(other)]));
      field.value=group.filter(other=>other.checked).map(label).join('; ');
      field.write={command:type==='radio'?'check':'toggle-options',...(type==='radio'?{option:true}:{})};
    } else if(type==='select') {
      field.options=Array.from(el.options).map(text);field.value=el.value?text(el.selectedOptions[0]):'';field.write={command:'select'};
    } else if(type==='file') {
      field.value=el.files?.[0]?.name || '';field.upload_native=true;field.write={command:'upload'};
      if(hashFiles && el.files.length===1) field.sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await el.files[0].arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('');
    } else if(type==='checkbox') {
      field.value=el.checked?'Yes':'No';field.write={command:'check'};
    } else {field.value=el.value;field.write={command:'fill'};}
    fields.push(field);
  }
  const button=dom.all('[data-submit]')[0];
  const submit_control={name:'Submit application',selector:path(button),form:path(dom.closest(button,'form')),enabled:!button.disabled,tag:'button',in_form:true};
  const page={url:location.href,heading:'Application',submission_terms:'',fields,safety_fields:structuredClone(fields),safety_controls:[],submit_control,unreadable:[],errors:[],challenge:false,signed_out:false,blocked:false,account_creation:false,confirmation:null};
  document.dispatchEvent(new CustomEvent('fixture:read',{detail:{hashFiles,page}}));
  return page;
})'''


def reader_source():
    return READER.replace('__DOM_ROOTS__',root_source())


def submit_source(approved, source=None):
    return (Path(__file__).with_name('submit-page.js').read_text()
            .replace('__DOM_ROOTS__',root_source())
            .replace('__READER__',source or reader_source())
            .replace('__APPROVED__',json.dumps(approved)))


def evaluate(reader, expression):
    return reader.command('eval','(() => {const dom=('+root_source()+')(document);return '+expression+';})()')


def prepare(reader,tmp_path):
    reader(FIXTURE)
    page=reader.command('eval',reader_source()+'(true)')
    file=tmp_path/'synthetic.pdf';data=b'%PDF-1.4\nSynthetic guarded-submit bytes\x00\xff\n%%EOF\n';file.write_bytes(data)
    upload=next(field for field in page['fields'] if field['type']=='file')
    write_root_field(FixtureBrowser(reader),upload,str(file))
    page=reader.command('eval',reader_source()+'(true)')
    rows=[{**field,'missing':False,'human_completed':False} for field in page['fields']]
    for row in rows:
        if row['type']=='file':row.update(upload_name=file.name,upload_sha256=hashlib.sha256(data).hexdigest(),value='')
    approved={'rows':rows,'url':page['url'],'contract':page,'handle':'shadow-'+reader.url.rsplit('/',1)[-1],'nonce':'synthetic-shadow-nonce','dry_run':False}
    return approved


def clicks(reader):
    return reader.command('eval','Number(document.body.dataset.clicks || 0)')


def after_snapshot(reader, script, hashed=False):
    reader.command('eval',"(() => {const dom=("+root_source()+")(document);document.addEventListener('fixture:read',event=>{if(event.detail.hashFiles!=="+json.dumps(hashed)+")return;"+script+"});return true;})()")


def assert_refused(reader,approved,code='FORM_CHANGED',source=None):
    assert reader.command('eval',submit_source(approved,source))=={'career_submit':False,'code':code}
    assert clicks(reader)==0
    assert reader.command('eval','sessionStorage.getItem('+json.dumps('career:submit:'+approved['handle'])+')') is None


def test_exact_shadow_file_preflight_click_once_and_deep_hit(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    preflight={**approved,'dry_run':True}
    assert reader.command('eval',submit_source(preflight))=={'career_preflight':True,'nonce':approved['nonce']}
    assert clicks(reader)==0
    assert reader.command('eval',submit_source(approved))=={'career_submit':True,'clicked':True,'click_method':'guarded-dom','nonce':approved['nonce']}
    assert clicks(reader)==1
    assert reader.command('eval',submit_source(approved))=={'career_submit':False,'code':'ALREADY_ATTEMPTED'}
    assert clicks(reader)==1
    assert reader.posts==[]


@pytest.mark.parametrize('script',[
    "dom.all('input[data-field]')[0].value='Changed Person';",
    "dom.all('select')[0].selectedIndex=2;",
    "dom.all('input[type=radio]')[1].checked=true;",
    "dom.all('input[type=checkbox]')[1].checked=true;",
    "dom.all('textarea')[0].value='Changed message';",
    "dom.all('input[data-field]')[0].disabled=true;",
    "dom.all('input[data-field]')[0].type='password';",
    "dom.all('button')[0].setAttribute('aria-disabled','true');",
    "dom.root(dom.all('button')[0]).host.setAttribute('inert','');",
    "dom.root(dom.all('input[data-field]')[0]).append(document.createElement('input'));",
    "const el=dom.all('input[data-field]')[0];const copy=el.cloneNode();copy.value=el.value;el.replaceWith(copy);",
    "const el=dom.all('button')[0];const copy=el.cloneNode(true);el.replaceWith(copy);",
])
def test_stale_deep_native_controls_refuse_after_final_snapshot(reader,tmp_path,script):
    approved=prepare(reader,tmp_path)
    after_snapshot(reader,script)
    assert_refused(reader,approved)


@pytest.mark.parametrize('hashed',[True,False])
def test_native_shadow_file_identity_cannot_change_across_reads(reader,tmp_path,hashed):
    approved=prepare(reader,tmp_path)
    after_snapshot(reader,"const el=dom.all('input[type=file]')[0],dt=new DataTransfer();dt.items.add(new File(['tampered bytes'],'synthetic.pdf'));el.files=dt.files;",hashed)
    assert_refused(reader,approved)


def test_same_bytes_file_replacement_still_refuses_identity(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    after_snapshot(reader,"const el=dom.all('input[type=file]')[0],dt=new DataTransfer();dt.items.add(new File([el.files[0]],el.files[0].name));el.files=dt.files;")
    assert_refused(reader,approved)


def test_native_hash_rejects_forged_reader_hash_for_tampered_bytes(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    expected=next(row['upload_sha256'] for row in approved['rows'] if row['type']=='file')
    evaluate(reader,"(() => {const el=dom.all('input[type=file]')[0],dt=new DataTransfer();dt.items.add(new File(['tampered bytes'],'synthetic.pdf'));el.files=dt.files;return true;})()")
    source='(async hashFiles=>{const page=await '+reader_source()+'(hashFiles);for(const field of page.fields)if(field.type==="file")field.sha256='+json.dumps(expected)+';return page;})'
    assert_refused(reader,approved,source=source)


@pytest.mark.parametrize('position',['light','shadow'])
def test_shadow_submit_obscured_in_either_root_refuses(reader,tmp_path,position):
    approved=prepare(reader,tmp_path)
    evaluate(reader,"(() => {const overlay=document.createElement('div');overlay.style.cssText='position:fixed;inset:0;background:white;z-index:2147483647';"+("document.body" if position=='light' else "dom.root(dom.all('button')[0])")+".append(overlay);return true;})()")
    assert_refused(reader,approved,'SUBMIT_OBSCURED')


def test_deep_invalid_native_field_is_a_form_error(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    evaluate(reader,"(dom.all('input[data-field]')[0].value='',true)")
    assert_refused(reader,approved,'FORM_ERRORS')


def test_light_dom_reader_keeps_existing_submit_behavior_with_root_composition(reader):
    page=reader('''<h1>Application</h1><form onsubmit="event.preventDefault();document.body.dataset.clicks=String(Number(document.body.dataset.clicks||0)+1)"><label>Email<input type="email" value="example@example.test" required></label><button>Submit application</button></form>''')
    rows=[{**field,'options':field.get('options',[]),'missing':False,'human_completed':False} for field in page['fields']]
    approved={'rows':rows,'url':page['url'],'contract':page,'handle':'light-'+reader.url.rsplit('/',1)[-1],'nonce':'synthetic-light-nonce'}
    from reader_source import native_reader_source
    source=native_reader_source()
    assert reader.command('eval',submit_source(approved,source))['career_submit'] is True
    assert clicks(reader)==1
    assert reader.command('eval',submit_source(approved,source))['code']=='ALREADY_ATTEMPTED'


@pytest.mark.parametrize('behavior',["throw new Error('fixture blocked storage')",'return undefined'])
def test_storage_refusal_still_prevents_shadow_click(reader,tmp_path,behavior):
    approved=prepare(reader,tmp_path)
    reader.command('eval',"Storage.prototype.setItem=function(){"+behavior+"};true")
    assert_refused(reader,approved,'SUBMIT_STORAGE')


def test_filename_and_additional_native_files_cannot_replace_byte_proof(reader,tmp_path):
    for mode in ('rename','additional'):
        approved=prepare(reader,tmp_path)
        evaluate(reader,"(() => {const el=dom.all('input[type=file]')[0],dt=new DataTransfer();dt.items.add(new File([el.files[0]],"+json.dumps('other.pdf' if mode=='rename' else 'synthetic.pdf')+"));"+("dt.items.add(new File(['extra'],'extra.pdf'));" if mode=='additional' else '')+"el.files=dt.files;return true;})()")
        assert_refused(reader,approved)


@pytest.mark.parametrize('mutation',[
    "page.challenge=true", "page.signed_out=true", "page.blocked=true", "page.confirmation='Received'",
    "page.unreadable=['Unknown control']", "page.errors=['Required answer']", "page.heading='Changed'", "page.submission_terms='Changed terms'",
    "page.fields[0].human_only=true", "page.safety_fields[0].human_only=true", "page.safety_controls=[{tag:'button',in_form:true,name:'Verify authentication code'}]",
    "page.safety_controls=[{tag:'button',in_form:true,name:'Explicit user control',human_only:true}]",
    "page.fields[0].context='Changed'", "page.fields[0].write={command:'type'}", "page.fields[0].compare={mode:'digits'}", "page.fields.pop()",
    "page.fields.find(field=>field.type==='file').upload_pending=true", "page.fields.find(field=>field.type==='file').upload_id=hashFiles?'one':'two'",
])
def test_existing_submit_gates_remain_closed_for_shadow_fields(reader,tmp_path,mutation):
    approved=prepare(reader,tmp_path)
    source='(async hashFiles=>{const page=await '+reader_source()+'(hashFiles);'+mutation+';return page;})'
    assert_refused(reader,approved,'FORM_ERRORS' if 'page.errors=' in mutation else 'FORM_CHANGED',source)


def test_closed_ambiguous_and_stale_root_locators_refuse(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    bad={'roots':['demo-shell#shell','demo-submit#send','demo-button#missing'],'selector':'button#send'}
    approved['contract']['submit_control']['selector']=bad
    assert_refused(reader,approved)
    approved=prepare(reader,tmp_path)
    evaluate(reader,"(() => {const host=document.createElement('demo-closed');host.id='closed';document.body.append(host);host.attachShadow({mode:'closed'}).innerHTML='<button>Submit application</button>';return true;})()")
    approved['contract']['submit_control']['selector']={'roots':['#closed'],'selector':'button'}
    assert_refused(reader,approved)
    approved=prepare(reader,tmp_path)
    evaluate(reader,"(() => {const host=document.createElement('demo-shell');host.id='shell';document.body.append(host);return true;})()")
    assert_refused(reader,approved)


def approve_extra(reader,approved,source):
    page=reader.command('eval',source+'(true)')
    files={row['name']:row for row in approved['rows'] if row['type']=='file'}
    approved['rows']=[files.get(field['name'],{**field,'options':field.get('options',[]),'missing':False,'human_completed':field.get('human_completed',False)}) for field in page['fields']]
    approved['contract']=page


@pytest.mark.parametrize('state',['unchanged','disabled','replaced'])
def test_choose_option_container_keeps_reader_contract_with_string_locators(reader,tmp_path,state):
    approved=prepare(reader,tmp_path)
    reader.command('eval',"document.body.insertAdjacentHTML('beforeend','<div id=answer><button id=yes type=button aria-pressed=true>Yes</button><button id=no type=button aria-pressed=false>No</button></div>');true")
    source='''(async hashFiles=>{const page=await BASE(hashFiles),el=document.querySelector('#answer');
      page.fields.push({name:'Available weekends',type:'radio',required:false,options:['Yes','No'],context:'',selector:'#answer',value:el.querySelector('[aria-pressed=true]')?.textContent || '',write:{command:'choose-option',option:true},option_selectors:{Yes:'#yes',No:'#no'},compare:{mode:'exact'}});return page;})'''.replace('BASE',reader_source())
    approve_extra(reader,approved,source)
    approved['dry_run']=True
    if state!='unchanged':
        if state=='disabled':reader.command('eval',"document.querySelector('#yes').disabled=true;true")
        else:after_snapshot(reader,"const el=document.querySelector('#yes');el.replaceWith(el.cloneNode(true));")
        assert_refused(reader,approved,source=source)
    else:
        assert reader.command('eval',submit_source(approved,source))=={'career_preflight':True,'nonce':approved['nonce']}
        assert clicks(reader)==0


@pytest.mark.parametrize('disabled',['none','container','part'])
def test_composite_date_container_and_member_disabled_checks(reader,tmp_path,disabled):
    approved=prepare(reader,tmp_path)
    reader.command('eval',"document.body.insertAdjacentHTML('beforeend','<fieldset id=date><legend>Start date</legend><label>Month<input id=month value=11></label><label>Year<input id=year value=2026></label></fieldset>');true")
    source='''(async hashFiles=>{const page=await BASE(hashFiles),group=document.querySelector('#date');
      page.fields.push({name:'Start date',type:'date-parts',required:false,options:[],context:'',selector:'#date',value:group.querySelector('#year').value+'-'+group.querySelector('#month').value.padStart(2,'0'),part_values:[group.querySelector('#month').value,group.querySelector('#year').value],date_parts_valid:true,write:{command:'date-parts',parts:[{unit:'month',selector:'#month',command:'fill'},{unit:'year',selector:'#year',command:'fill'}]},compare:{mode:'exact'}});return page;})'''.replace('BASE',reader_source())
    approve_extra(reader,approved,source)
    approved['dry_run']=True
    if disabled!='none':
        after_snapshot(reader,"document.querySelector("+json.dumps('#date' if disabled=='container' else '#month')+").disabled=true;")
        assert_refused(reader,approved,source=source)
    else:
        assert reader.command('eval',submit_source(approved,source))=={'career_preflight':True,'nonce':approved['nonce']}
        assert clicks(reader)==0


def test_completed_personal_checkbox_matches_structural_shadow_locator(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    evaluate(reader,"(() => {dom.root(dom.all('select')[0]).append(Object.assign(document.createElement('label'),{innerHTML:'<input data-field=Consent type=checkbox data-human=true checked>I agree to the terms'}));return true;})()")
    source='''(async hashFiles=>{const page=await BASE(hashFiles);page.fields.find(field=>field.name==='Consent').human_completed=true;return page;})'''.replace('BASE',reader_source())
    approve_extra(reader,approved,source)
    approved['dry_run']=True
    assert reader.command('eval',submit_source(approved,source))=={'career_preflight':True,'nonce':approved['nonce']}
    assert clicks(reader)==0


def composite_case(reader,tmp_path,kind):
    approved=prepare(reader,tmp_path)
    markup=('<fieldset id="date"><legend>Start date</legend><label>Month<input id="month" value="11"></label><label>Year<input id="year" value="2026"></label></fieldset>' if kind=='date' else
            '<div id="answer"><button id="yes" type="button" aria-pressed="true">Yes</button><button id="no" type="button" aria-pressed="false">No</button></div>')
    evaluate(reader,"(() => {const host=document.createElement('demo-composite');dom.root(dom.all('select')[0]).append(host);host.attachShadow({mode:'open'}).innerHTML="+json.dumps(markup)+";return true;})()")
    extra=r'''const dom=(ROOTS)(document),path=el=>{const p=dom.locator(el);return p.roots.length?p:p.selector;};
      const group=dom.all('#date,#answer')[0];
      if(group.id==='date') {
        const members=['month','year'].map(unit=>group.querySelector('#'+unit));
        const part_values=members.map(el=>el.value);
        const parts=members.map((el,index)=>({unit:['month','year'][index],selector:path(el),command:'fill'}));
        page.fields.push({name:'Start date',selector:path(group),type:'date-parts',required:false,options:[],context:'',
          value:part_values.every(value=>!value)?'':part_values[1]+'-'+part_values[0].padStart(2,'0'),part_values,date_parts_valid:true,write:{command:'date-parts',parts},compare:{mode:'exact'}});
      } else {
        const buttons=Array.from(group.querySelectorAll('button'));
        page.fields.push({name:'Available weekends',selector:path(group),type:'radio',required:false,options:['Yes','No'],context:'',
          value:buttons.find(el=>el.getAttribute('aria-pressed')==='true')?.textContent || '',option_selectors:Object.fromEntries(buttons.map(el=>[el.textContent,path(el)])),
          choice_identity:{prompt:'synthetic-weekend-question'},write:{command:'choose-option',option:true},compare:{mode:'exact'}});
      }'''.replace('ROOTS',root_source())
    source='(async hashFiles=>{const page=await '+reader_source()+'(hashFiles);'+extra+'return page;})'
    approve_extra(reader,approved,source)
    return approved,source


def stale_final_reader(source,script):
    """Mutate only after the complete final composite snapshot already exists."""
    return '(async hashFiles=>{const page=await '+source+'(hashFiles);if(!hashFiles){const dom=('+root_source()+')(document);'+script+'}return page;})'


@pytest.mark.parametrize('dry_run',[True,False])
@pytest.mark.parametrize('kind,script',[
    ('date',"dom.all('#month')[0].value='12';"),
    ('date',"dom.all('#year')[0].value='2027';"),
    ('date',"const member=dom.all('#month')[0];member.replaceWith(member.cloneNode());"),
    ('choice',"dom.all('#yes')[0].setAttribute('aria-pressed','false');dom.all('#no')[0].setAttribute('aria-pressed','true');"),
    ('choice',"dom.all('#no')[0].setAttribute('aria-pressed','true');"),
    ('choice',"dom.all('#yes')[0].setAttribute('aria-pressed','false');"),
    ('choice',"dom.all('#yes')[0].removeAttribute('aria-pressed');"),
    ('choice',"dom.all('#yes')[0].textContent='Changed answer';"),
])
def test_composite_values_mutated_after_final_reader_never_create_intent_or_click(reader,tmp_path,dry_run,kind,script):
    approved,source=composite_case(reader,tmp_path,kind)
    approved['dry_run']=dry_run
    assert_refused(reader,approved,source=stale_final_reader(source,script))


@pytest.mark.parametrize('kind',['date','choice'])
def test_unchanged_composite_snapshot_preflights_then_clicks_once(reader,tmp_path,kind):
    approved,source=composite_case(reader,tmp_path,kind)
    assert reader.command('eval',submit_source({**approved,'dry_run':True},source))=={'career_preflight':True,'nonce':approved['nonce']}
    assert clicks(reader)==0
    assert reader.command('eval',submit_source(approved,source))['career_submit'] is True
    assert clicks(reader)==1
    assert reader.command('eval',submit_source(approved,source))['code']=='ALREADY_ATTEMPTED'
    assert clicks(reader)==1


@pytest.mark.parametrize('mutation',[
    'delete field.part_values;',
    'field.part_values=["11"];',
    'field.part_values=[11,"2026"];',
    'field.part_values=["12","2026"];',
    'field.date_parts_valid=false;',
])
def test_composite_raw_value_contract_must_match_actual_native_parts(reader,tmp_path,mutation):
    approved,source=composite_case(reader,tmp_path,'date')
    source='(async hashFiles=>{const page=await '+source+'(hashFiles);const field=page.fields.find(field=>field.type==="date-parts");'+mutation+'return page;})'
    assert_refused(reader,approved,source=source)


@pytest.mark.parametrize('phase',['approved','earlier'])
def test_choice_prompt_identity_matches_both_approval_and_hash_read(reader,tmp_path,phase):
    approved,source=composite_case(reader,tmp_path,'choice')
    if phase=='approved':
        next(row for row in approved['rows'] if row['name']=='Available weekends')['choice_identity']={'prompt':'another-question'}
    else:
        source='(async hashFiles=>{const page=await '+source+'(hashFiles);if(hashFiles)page.fields.find(field=>field.name==="Available weekends").choice_identity={prompt:"another-question"};return page;})'
    assert_refused(reader,approved,source=source)


@pytest.mark.parametrize('shadow',[False,True])
@pytest.mark.parametrize('dry_run',[True,False])
def test_legal_text_mutated_after_final_reader_refuses(reader,tmp_path,shadow,dry_run):
    approved=prepare(reader,tmp_path)
    evaluate(reader,"(() => {const paragraph=document.createElement('p');paragraph.id='terms';paragraph.textContent='By submitting you agree to the original notice.';"+("dom.root(dom.all('select')[0])" if shadow else 'document.body')+".append(paragraph);return true;})()")
    source='(async hashFiles=>{const page=await '+reader_source()+'(hashFiles);const dom=('+root_source()+')(document);page.submission_terms=dom.all("#terms")[0].textContent;return page;})'
    approve_extra(reader,approved,source)
    approved['dry_run']=dry_run
    assert_refused(reader,approved,source=stale_final_reader(source,"dom.all('#terms')[0].textContent='By submitting you agree to binding arbitration and a background check.';"))


@pytest.mark.parametrize('script',[
    "const label=dom.all('input[data-field]')[0].labels[0];label.firstChild.data='I agree to binding arbitration';",
    "dom.all('input[data-field]')[0].setAttribute('aria-label','I agree to the terms');",
    "const el=dom.all('input[data-field]')[0];el.setAttribute('aria-label','Temporary legal meaning');el.removeAttribute('aria-label');",
    "dom.all('input[data-field]')[0].labels[0].className='changed-visibility';",
    "dom.all('input[data-field]')[0].labels[0].style.visibility='hidden';",
])
def test_metadata_records_across_open_roots_refuse_before_intent(reader,tmp_path,script):
    approved=prepare(reader,tmp_path)
    assert_refused(reader,approved,source=stale_final_reader(reader_source(),script))


def test_new_open_root_after_final_reader_cannot_escape_observer_set(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    reader.command('eval',"document.body.append(document.createElement('demo-late'));true")
    assert_refused(reader,approved,source=stale_final_reader(reader_source(),"document.querySelector('demo-late').attachShadow({mode:'open'}).innerHTML='<p>By submitting you agree to new terms.</p>';"))


def test_mutation_during_hash_read_remains_a_refusal_after_final_read(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    after_snapshot(reader,"dom.all('input[data-field]')[0].setAttribute('title','Changed meaning');",hashed=True)
    assert_refused(reader,approved)


def test_final_gate_drains_mutations_from_synchronous_storage_probe(reader,tmp_path):
    approved=prepare(reader,tmp_path)
    reader.command('eval',"(() => {const original=Storage.prototype.setItem;Storage.prototype.setItem=function(key,value){if(key.includes(':probe:'))document.querySelector('h1').textContent='Changed application';return original.call(this,key,value);};return true;})()")
    assert_refused(reader,approved)


@pytest.mark.parametrize('reader_error',[False,True])
def test_guard_disconnects_observer_after_success_or_read_error(reader,tmp_path,reader_error):
    approved=prepare(reader,tmp_path)
    # Track lifecycle without adding a page global or changing native behavior.
    reader.command('eval',"(() => {const observe=MutationObserver.prototype.observe,disconnect=MutationObserver.prototype.disconnect;const tracked=new WeakSet();MutationObserver.prototype.observe=function(...args){if(!tracked.has(this)){tracked.add(this);document.body.dataset.guardObserved='yes';}return observe.apply(this,args);};MutationObserver.prototype.disconnect=function(){if(tracked.has(this))document.body.dataset.guardDisconnected='yes';return disconnect.call(this);};return true;})()")
    source='(async ()=>{throw new Error("synthetic read failure");})' if reader_error else reader_source()
    receipt=reader.command('eval',submit_source({**approved,'dry_run':True},source))
    assert receipt==({'career_submit':False,'code':'FORM_CHANGED'} if reader_error else {'career_preflight':True,'nonce':approved['nonce']})
    assert reader.command('eval','document.body.dataset.guardDisconnected')=='yes'
    assert clicks(reader)==0


@pytest.mark.parametrize('control', ['I agree to the terms', 'Certify answers', 'Create account', 'Electronic signature'])
def test_legal_and_account_metadata_do_not_override_exact_approved_preflight(reader, tmp_path, control):
    approved = prepare(reader, tmp_path)
    source = '(async hashFiles=>{const page=await ' + reader_source() + '(hashFiles);page.account_creation=true;page.safety_controls=[{tag:"button",in_form:true,name:' + json.dumps(control) + '}];return page;})'
    assert reader.command('eval', submit_source({**approved, 'dry_run': True}, source)) == {
        'career_preflight': True, 'nonce': approved['nonce']}
    assert clicks(reader) == 0
    changed = source.replace('page.account_creation=true;', 'page.account_creation=true;page.submission_terms="Changed consent terms";')
    assert_refused(reader, approved, source=changed)
