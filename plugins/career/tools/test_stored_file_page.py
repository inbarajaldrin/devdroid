"""Pure material field projection with the shared observer and native DOM reader."""
if __package__:
    from . import environment
else:
    import environment

import json
import re

import pytest

from reader_source import native_reader_source
from root_actions import root_source
from runtime import CODE
from site_adapter_import import Source
from site_stored_files import render_stored_files
from test_form_reader import reader


HTML = (CODE / 'tools/fixtures/stored-file-page.html').read_text()
PROJECT = (CODE / 'tools/stored-file-page.js').read_text()


@pytest.fixture(scope='module')
def descriptor():
    return render_stored_files(Source(CODE / 'fixtures/stored-files'), 'linkedin')['observer_descriptor']


def project(reader, descriptor, change='', initial=''):
    reader(HTML)
    expression = r'''(async()=>{
      const dom=(__ROOT__)(document), node=selector=>document.querySelector(selector);
      const readCards=(__OBSERVER__), native=(__NATIVE__), projection=(__PROJECT__);
      const config=__CONFIG__;
      __INITIAL__
      let core=await native(false,{},[]), observed=readCards('dialog',config,dom);
      let binding={version:1,enabled:true,material_role:'resume',name:'Resume',observer_sha256:__HASH__};
      __CHANGE__
      const freeze=value=>{if(value&&typeof value==='object'){Object.values(value).forEach(freeze);Object.freeze(value);}return value;};
      freeze(core);freeze(observed);freeze(binding);
      const before=JSON.stringify({core,observed,binding}), html=document.documentElement.outerHTML;
      const states=()=>dom.all('input').map(el=>({id:el.id,type:el.type,value:el.value,checked:el.checked,disabled:el.disabled,form:el.form?.id??null}));
      const state=JSON.stringify(states()), watcher=new MutationObserver(()=>{});
      watcher.observe(document,{subtree:true,childList:true,attributes:true,characterData:true});
      let page=null,error=null;
      try {page=projection(core,observed,binding,dom);} catch(caught){error={code:caught.code??null,message:caught.message};}
      const mutations=watcher.takeRecords().length;watcher.disconnect();
      const pure=before===JSON.stringify({core,observed,binding})&&html===document.documentElement.outerHTML&&state===JSON.stringify(states());
      const detached=page===null||page!==core&&page.fields!==core.fields&&page.unknown!==core.unknown;
      return {core,observed,binding,page,error,pure,detached,mutations,clicks:window.fixtureClicks};
    })()'''
    values={'ROOT':root_source(),'OBSERVER':descriptor['observer']['source'],
            'NATIVE':native_reader_source(),'PROJECT':PROJECT,'CONFIG':json.dumps(descriptor['config']),
            'HASH':json.dumps(descriptor['observer']['sha256']),'INITIAL':initial,'CHANGE':change}
    expression=re.sub(r'__(ROOT|OBSERVER|NATIVE|PROJECT|CONFIG|HASH|INITIAL|CHANGE)__',
                      lambda match:values[match.group(1)],expression)
    result=reader.command('eval',expression)
    assert result['pure'] and result['detached'] and result['mutations']==0 and result['clicks']==0, result
    assert not reader.posts
    return result


def file_field(result):
    assert result['error'] is None, result['error']
    return next(field for field in result['page']['fields'] if 'saved_file' in field)


def test_full_native_group_becomes_one_file_proxy_without_claiming_bytes(reader,descriptor):
    result=project(reader,descriptor)
    field=file_field(result)
    assert field['name']=='Resume' and field['material_role']=='resume' and field['value']=='CV.pdf'
    assert field['selector']==result['observed']['surface']['locator']
    assert field['type']=='file' and field['upload_native'] is False
    assert field['write']=={'command':'upload'} and field['compare']=={'mode':'exact'}
    assert field['required'] and len(field['saved_file']['observation']['cards'])==2
    assert [card['name'] for card in field['saved_file']['observation']['cards']]==['CV.pdf','CV.pdf']
    assert field['saved_file']==dict(version=1,material_role='resume',observer_sha256=descriptor['observer']['sha256'],observation=result['observed'])
    assert not {'sha256','upload_id','option_selectors','size','registry','receipt'} & field.keys()
    assert result['page']['controls']==result['core']['controls']
    assert result['page']['safety_fields']==result['core']['fields']
    assert any(field['name']=='Full name' for field in result['page']['fields'])
    assert any('radio' in item['reason'].lower() for item in result['core']['unknown'])
    assert not result['page']['unknown'] and not result['page']['unreadable']


@pytest.mark.parametrize('role',['resume','portfolio','cover_letter'])
def test_explicit_material_role_and_label_are_data(reader,descriptor,role):
    result=project(reader,descriptor,'binding.material_role='+json.dumps(role)+';binding.name="Chosen document";')
    field=file_field(result)
    assert field['name']=='Chosen document' and field['material_role']==role and field['saved_file']['material_role']==role


def test_hidden_radio_requires_its_actual_visible_label(reader,descriptor):
    result=project(reader,descriptor)
    assert file_field(result)['saved_file']['observation']['cards'][1]['ref']=={'selector':'#selected-label','tag':'label'}


def test_proxy_selector_survives_reordering_and_a_new_account_asset(reader,descriptor):
    first=file_field(project(reader,descriptor))
    change='''const group=node('#saved-group');group.prepend(node('#selected'));
      const card=node('#older').cloneNode(true);card.id='new-card';card.dataset.fileId='urn:fixture:new';
      const radio=card.querySelector('input');radio.id='new-radio';radio.required=false;
      card.querySelector('label').id='new-label';card.querySelector('label').htmlFor=radio.id;
      group.prepend(card);core=await native(false,{},[]);observed=readCards('dialog',config,dom);'''
    result=project(reader,descriptor,change)
    second=file_field(result)
    assert second['selector']==first['selector'] and len(second['saved_file']['observation']['cards'])==3
    assert {key:second.get(key) for key in ('section','context','visible_name')}=={key:first.get(key) for key in ('section','context','visible_name')}
    assert second['saved_file']['observation']['cards'][0]['id']=='urn:fixture:new'


def test_zero_selected_and_unknown_server_id_are_observations_not_byte_evidence(reader,descriptor):
    result=project(reader,descriptor,initial="node('#selected-radio').checked=false;node('#selected').removeAttribute('data-file-id');")
    field=file_field(result)
    assert field['value']=='' and field['saved_file']['observation']['cards'][1]['id'] is None


def test_only_consumed_unknowns_are_accounted_and_native_flags_survive(reader,descriptor):
    change='''const reason=core.unknown[0].reason;
      core.unknown.push({selector:'#full-name',reason},{selector:'#saved-group',reason:'Keep group uncertainty'});
      core.unreadable.push('Keep group uncertainty','Unrelated unreadable');
      core.challenge=true;core.signed_out=true;core.blocked=true;core.account_creation=true;
      core.errors.push('Keep error');core.blocking_surfaces=['#other-dialog'];
      core.safety_fields=[...core.fields,{name:'Reserved native evidence',human_only:true}];
      core.fields.find(field=>field.type==='radio').human_only=true;'''
    result=project(reader,descriptor,change)
    field=file_field(result)
    assert field['human_only'] is True
    assert {item['selector'] for item in result['page']['unknown']}=={'#full-name','#saved-group'}
    assert result['core']['unknown'][0]['reason'] in result['page']['unreadable']
    assert 'Keep group uncertainty' in result['page']['unreadable'] and 'Unrelated unreadable' in result['page']['unreadable']
    for key in ['challenge','signed_out','blocked','account_creation','errors','blocking_surfaces','safety_fields']:
        assert result['page'][key]==result['core'][key]
    assert result['page']['handled_selectors']
    assert all(item['field']=='Resume' for item in result['page']['handled_selectors'])


def test_unrelated_native_credential_and_explicit_human_only_are_preserved(reader,descriptor):
    initial='''const input=document.createElement('input');input.id='password';input.type='password';
      const label=document.createElement('label');label.htmlFor=input.id;label.textContent='Password';
      node('.jobs-easy-apply-content').append(label,input);'''
    result=project(reader,descriptor,initial=initial)
    file_field(result)
    before=next(field for field in result['core']['fields'] if field['selector']=='#password')
    after=next(field for field in result['page']['fields'] if field['selector']=='#password')
    assert before==after and after['human_only'] is True


def test_disabled_binding_needs_no_observation_and_preserves_inventory(reader,descriptor):
    result=project(reader,descriptor,'binding.enabled=false;observed=null;')
    assert result['error'] is None and result['page']==result['core']


def test_unproved_section_and_context_are_not_proxy_identity(reader,descriptor):
    result=project(reader,descriptor,"const radio=core.fields.find(field=>field.type==='radio');radio.section='CV.pdf';radio.context='Changing card context';radio.visible_name='CV.pdf';")
    field=file_field(result)
    assert not {'section','context','visible_name'} & field.keys()
    assert any(field.get('context')=='Changing card context' for field in result['page']['safety_fields'])


CASES=[
    ('missing-radio','observed.cards.pop();'),
    ('extra-native-radio',"const input=document.createElement('input');input.type='radio';input.name='stored-document';node('#application-dialog').append(input);"),
    ('same-group-outside-surface',"const input=document.createElement('input');input.type='radio';input.name='stored-document';node('#application').append(input);"),
    ('different-native-name',"node('#selected-radio').name='another';"),
    ('empty-native-name',"document.querySelectorAll('input[type=radio]').forEach(input=>input.name='');"),
    ('foreign-form',"node('#selected-radio').setAttribute('form','absent');"),
    ('omitted-real-form','observed.surface.form=null;'),
    ('missing-form',"observed.surface.form={roots:[],selector:'#gone'};"),
    ('wrong-surface',"observed.surface.locator=dom.locator(node('#saved-group'));"),
    ('closed-dialog',"node('#application-dialog').open=false;"),
    ('hidden-container',"node('#selected').hidden=true;"),
    ('unowned-container',"observed.cards[1].container=dom.locator(node('#saved-group'));"),
    ('ref-another-radio',"node('#selected-label').htmlFor='older-radio';"),
    ('hidden-ref',"node('#selected-label').hidden=true;"),
    # A hidden radio drawn by its visible label is a valid reference; with no visible label it is not.
    ('hidden-input-ref',"observed.cards[1].ref={selector:'#selected-radio',tag:'input'};node('#selected-label').hidden=true;"),
    ('stale-selected',"node('#older-radio').checked=true;"),
    ('duplicate-control','observed.cards[0].control=structuredClone(observed.cards[1].control);'),
    ('duplicate-container','observed.cards[0].container=structuredClone(observed.cards[1].container);'),
    ('changed-server-id',"node('#selected').dataset.fileId='changed';"),
    ('role-radio',"const input=node('#older-radio');input.type='checkbox';input.setAttribute('role','radio');"),
    ('truncated','observed.truncated=true;'),
    ('unknown-completeness','delete observed.truncated;'),
    ('challenge','observed.challenge=true;'),
    ('signed-out','observed.signed_out=true;'),
    ('stale-url',"observed.url+='?changed';"),
    ('account-scope',"observed.scope='account';"),
    ('field-name-collision',"core.fields.find(field=>field.name==='Full name').name='Resume';"),
    ('human-nonradio-proxy',"core.fields.find(field=>field.type==='radio').type='password';"),
    ('disabled-selection',"node('#selected-radio').disabled=true;"),
    ('unknown-binding-role',"binding.material_role='other';"),
    ('missing-observer-pin','delete binding.observer_sha256;'),
    ('unknown-binding-field','binding.extra=true;'),
]


@pytest.mark.parametrize('name,change',CASES,ids=[name for name,_ in CASES])
def test_incomplete_or_stale_binding_holds_without_mutation(reader,descriptor,name,change):
    result=project(reader,descriptor,change)
    assert result['page'] is None and result['error']['code']=='STORED_FILE_PROJECTION', result
