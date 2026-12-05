"""OpenCLI eval against disposable loopback-only Chrome; all facts are synthetic."""
import hashlib
import json
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from root_actions import root_source, write_root_field
from runtime import Refused
from test_form_reader import reader


FIXTURE = '''<h1>Application</h1><form id="application">
<demo-field id="same"></demo-field><demo-field id="second"></demo-field>
<demo-field id="nested"></demo-field><demo-field id="closed"></demo-field>
<label>Ordinary field<input id="ordinary"></label><button>Submit application</button></form>
<script>
for (const id of ['same','second']) {
 const host=document.getElementById(id),root=host.attachShadow({mode:'open'});
 root.innerHTML='<label for="same">Preferred name</label><input id="same">';
}
const nested=document.getElementById('nested').attachShadow({mode:'open'});
nested.innerHTML='<demo-inner id="inner"></demo-inner>';
const inner=nested.querySelector('demo-inner').attachShadow({mode:'open'});
inner.innerHTML=`<label for="memo">Message</label><textarea id="memo"></textarea>
<label for="country">Country</label><select id="country"><option>Choose</option><option>Exampleland</option><option>Otherland</option></select>
<label for="resume">Resume</label><input type="file" id="resume" style="display:none">
<fieldset><legend>Office</legend><label><input type="radio" name="office" id="north" value="n">North</label><label><input type="radio" name="office" id="south" value="s">South</label></fieldset>
<fieldset><legend>Locations</legend><label><input type="checkbox" name="places" id="west">West</label><label><input type="checkbox" name="places" id="east">East</label></fieldset>
<label><input type="checkbox" id="available">Available weekends</label>
<label for="password">Password</label><input id="password" type="password">
<label for="code">Email verification code</label><input id="code" aria-label="Preferred name">
<label for="consent">I agree to the terms</label><input type="checkbox" id="consent">
<label for="legal">By typing your name you agree to this declaration</label><input id="legal">
<label for="account">Create account username</label><input id="account">
<button id="arbitrary">Continue</button>`;
document.getElementById('closed').attachShadow({mode:'closed'}).innerHTML='<input id="secret">';
document.addEventListener('input',event=>document.body.dataset.inputs=String(Number(document.body.dataset.inputs||0)+1));
document.addEventListener('change',event=>document.body.dataset.changes=String(Number(document.body.dataset.changes||0)+1));
</script>'''


class FixtureBrowser(OpenCLIBrowser):
    """Real command envelope; fixture runner binds the one owned loopback tab."""
    def __init__(self, fixture):
        super().__init__({}, runner=fixture.runner)
        self.fixture = fixture
        self.state = {'context':'fixture-context','handle':'owned-reader'}
    def _allowed(self):
        assert self.fixture.url.startswith(self.fixture.base + '/')
    def _runtime(self): return '/fixture/pinned/opencli'
    def _command(self, verb, *args):
        return super()._command(verb, *args, target=False)


def locator(selector, nested=False):
    return {'roots':['demo-field#nested','demo-inner#inner'] if nested else ['demo-field#same'], 'selector':selector}


def field(selector, kind='text', nested=False, **extra):
    return {'name':'Synthetic field', 'type':kind, 'locator':locator(selector,nested), **extra}


def deep_eval(reader, expression):
    return reader.command('eval','(() => {const dom=('+root_source()+')(document);return '+expression+';})()')


def test_duplicate_ids_nested_scope_and_composed_events(reader):
    reader(FIXTURE)
    browser=FixtureBrowser(reader)
    expected=locator('input#same')
    assert deep_eval(reader,"dom.locator(dom.resolve("+json.dumps(expected)+"))")==expected
    receipt=write_root_field(browser,field('input#same'),'Example Person')
    assert receipt['verified'] and receipt['value']=='Example Person'
    assert deep_eval(reader,"dom.resolve({roots:['demo-field#second'],selector:'input#same'}).value")==''
    assert deep_eval(reader,"dom.resolve('#ordinary').value")==''
    assert deep_eval(reader,"dom.all('input#same').length")==2
    assert deep_eval(reader,"dom.contains(document.querySelector('form'),dom.resolve("+json.dumps(expected)+"))")
    assert deep_eval(reader,"dom.closest(dom.resolve("+json.dumps(expected)+"),'form').id")=='application'
    assert reader.command('eval','[document.body.dataset.inputs,document.body.dataset.changes]')==['1','1']
    write_root_field(browser,field('textarea#memo','textarea',True),'Synthetic message')
    assert deep_eval(reader,'dom.resolve('+json.dumps(locator('textarea#memo',True))+').value')=='Synthetic message'


def test_exact_choices_and_unrecorded_group_refusal(reader):
    reader(FIXTURE);browser=FixtureBrowser(reader)
    select=field('select#country','select',True,options=['Choose','Exampleland','Otherland'])
    assert write_root_field(browser,select,'Exampleland')['value']=='Exampleland'
    with pytest.raises(Refused,match='verified'):write_root_field(browser,select,'Missingland')
    with pytest.raises(Refused) as error:write_root_field(browser,{**select,'options':['Exampleland']},'Exampleland')
    assert error.value.code=='FIELD_CONTRACT'
    radio=field('input#north','radio',True,options=['North','South'],option_selectors={'North':locator('input#north',True),'South':locator('input#south',True)})
    assert write_root_field(browser,radio,'South')['value']=='South'
    multi=field('input#west','multiselect',True,options=['West','East'],option_selectors={'West':locator('input#west',True),'East':locator('input#east',True)})
    assert write_root_field(browser,multi,'East; West')['value']=='West; East'
    assert write_root_field(browser,multi,'East')['value']=='East'
    assert write_root_field(browser,field('input#available','checkbox',True),'Yes')['value']=='Yes'
    deep_eval(reader,"dom.resolve({roots:['demo-field#nested','demo-inner#inner'],selector:'input#north'}).parentElement.insertAdjacentHTML('beforeend','<input type=radio name=office value=unrecorded>')")
    with pytest.raises(Refused) as error:write_root_field(browser,radio,'North')
    assert error.value.code=='FIELD_CONTRACT'
    assert deep_eval(reader,'dom.resolve('+json.dumps(locator('input#south',True))+').checked') is True


def test_real_file_bytes_identity_and_processing_mismatch(reader,tmp_path):
    reader(FIXTURE);browser=FixtureBrowser(reader)
    data=b'%PDF-1.4\nSynthetic fixture bytes\x00\xff\n%%EOF\n';path=tmp_path/'synthetic.pdf';path.write_bytes(data)
    upload=field('input#resume','file',True)
    receipt=write_root_field(browser,upload,str(path))
    assert receipt['name']==path.name and receipt['size']==len(data) and receipt['sha256']==hashlib.sha256(data).hexdigest()
    assert 'base64' not in receipt
    assert deep_eval(reader,'dom.resolve('+json.dumps(upload['locator'])+').files[0] instanceof File') is True
    # A native handler replacing a file with the same name cannot fake byte proof.
    reader.command('eval',"(() => {const dom=("+root_source()+")(document);const input=dom.resolve("+json.dumps(upload['locator'])+"); input.addEventListener('change',()=>{const dt=new DataTransfer();dt.items.add(new File(['different bytes'],'synthetic.pdf'));input.files=dt.files;},{once:true});return true;})()")
    with pytest.raises(Refused) as error:write_root_field(browser,upload,str(path))
    assert error.value.code=='UPLOAD_RECEIPT'
    # Events replacing an input invalidate its receipt even when values agree.
    reader.command('eval',"document.querySelector('#ordinary').addEventListener('input',event=>{const copy=event.target.cloneNode();copy.value=event.target.value;event.target.replaceWith(copy)},{once:true});true")
    with pytest.raises(Refused) as error:write_root_field(browser,{'name':'Ordinary field','type':'text','selector':'#ordinary'},'Example')
    assert error.value.code=='READBACK_MISMATCH'


@pytest.mark.parametrize('selector,kind',[
    ('input#password','text'),('input#code','text'),('button#arbitrary','text')])
def test_dom_safety_cannot_be_bypassed_by_benign_field_metadata(reader,selector,kind):
    reader(FIXTURE);browser=FixtureBrowser(reader)
    with pytest.raises(Refused) as error:write_root_field(browser,field(selector,kind,True),'Yes' if kind=='checkbox' else 'Example')
    assert error.value.code in ('SENSITIVE_FIELD','ROOT_ACTION_UNSUPPORTED')
    assert reader.command('eval','document.body.dataset.changes || "0"')=='0'


@pytest.mark.parametrize('selector,kind,value', [
    ('input#consent','checkbox','Yes'),('input#legal','text','Fixture Person'),('input#account','text','fixture-user')])
def test_native_legal_and_account_values_can_be_filled(reader, selector, kind, value):
    reader(FIXTURE)
    receipt = write_root_field(FixtureBrowser(reader), field(selector, kind, True), value)
    assert receipt['verified'] and receipt['value'] == value
    assert reader.command('eval','document.body.dataset.changes') == '1'


def test_identity_number_is_fillable_unless_user_reserves_it(reader):
    page = reader('<form><label>Social security number<input id=identity></label></form>')
    field = page['fields'][0]
    assert not field['human_only']
    assert write_root_field(FixtureBrowser(reader), field, 'Fixture identifier')['value'] == 'Fixture identifier'
    with pytest.raises(Refused):
        write_root_field(FixtureBrowser(reader), {**field, 'human_only': True}, 'Changed identifier')


def test_explicit_user_human_only_prevents_native_write(reader):
    reader(FIXTURE)
    with pytest.raises(Refused) as error:
        write_root_field(FixtureBrowser(reader), field('input#legal', human_only=True, nested=True), 'Fixture Person')
    assert error.value.code == 'SENSITIVE_FIELD'
    assert reader.command('eval','document.body.dataset.changes || "0"') == '0'


@pytest.mark.parametrize('attributes', [
    'type=password', 'autocomplete=one-time-code', 'autocomplete=current-password',
    'autocomplete=new-password', 'aria-label="Email verification code"', 'name=verification_code',
])
def test_native_authentication_cannot_be_hidden_by_benign_request_metadata(reader, attributes):
    page = reader('<form><label>Response<input id=response ' + attributes + '></label></form>')
    assert page['fields'][0]['human_only']
    with pytest.raises(Refused) as error:
        write_root_field(FixtureBrowser(reader), {'name':'Response','type':'text','selector':'#response'}, 'Fixture input')
    assert error.value.code == 'SENSITIVE_FIELD'
    assert reader.command('eval', 'document.querySelector("input").value') == ''


def test_ambiguous_closed_roots_changed_type_and_mismatch_refuse(reader):
    reader(FIXTURE);browser=FixtureBrowser(reader)
    for loc,code in [({'roots':['demo-field'],'selector':'input'},'ROOT_AMBIGUOUS'),
                     ({'roots':['demo-field#closed'],'selector':'input#secret'},'ROOT_INACCESSIBLE'),
                     ({'roots':['demo-field#same'],'selector':'#absent'},'ROOT_AMBIGUOUS')]:
        with pytest.raises(Refused) as error:write_root_field(browser,{'name':'Synthetic','type':'text','locator':loc},'Example')
        assert error.value.code==code
    with pytest.raises(Refused) as error:write_root_field(browser,field('input#same','textarea'),'Example')
    assert error.value.code=='FIELD_CONTRACT'
    reader.command('eval',"document.querySelector('#ordinary').addEventListener('input',event=>event.target.value='normalized');true")
    with pytest.raises(Refused) as error:write_root_field(browser,{'name':'Ordinary field','type':'text','selector':'#ordinary'},'Example')
    assert error.value.code=='READBACK_MISMATCH'
    assert reader.command('eval','document.body.dataset.changes')=='1'


def test_frames_are_not_traversed_and_no_globals_are_created(reader):
    reader(FIXTURE+'<iframe srcdoc="&lt;input id=inside&gt;"></iframe>');browser=FixtureBrowser(reader)
    before=reader.command('eval','Object.keys(window).sort()')
    assert deep_eval(reader,"dom.all('input#inside').length")==0
    with pytest.raises(Refused) as error:write_root_field(browser,{'name':'Synthetic','type':'text','locator':{'roots':['iframe'],'selector':'input'}},'Example')
    assert error.value.code=='ROOT_INACCESSIBLE'
    write_root_field(browser,field('input#same'),'Example')
    assert reader.command('eval','Object.keys(window).sort()')==before


def test_hidden_disabled_and_unrecorded_widgets_refuse(reader):
    reader(FIXTURE);browser=FixtureBrowser(reader)
    for attribute in ('disabled','readonly','hidden'):
        reader.command('eval',"document.querySelector('#ordinary').setAttribute("+json.dumps(attribute)+",'');true")
        with pytest.raises(Refused) as error:write_root_field(browser,{'name':'Ordinary field','type':'text','selector':'#ordinary'},'Example')
        assert error.value.code=='FIELD_UNAVAILABLE'
        reader.command('eval',"document.querySelector('#ordinary').removeAttribute("+json.dumps(attribute)+");true")
    reader.command('eval',"document.querySelector('#ordinary').setAttribute('role','combobox');true")
    with pytest.raises(Refused) as error:write_root_field(browser,{'name':'Ordinary field','type':'text','selector':'#ordinary'},'Example')
    assert error.value.code=='ROOT_ACTION_UNSUPPORTED'
    assert reader.command('eval','document.body.dataset.changes || "0"')=='0'


@pytest.mark.parametrize('html,protected',[
    ('<form aria-label="Sign in"><label>Email<input id="target" type="email"></label></form>', False),
    ('<form><label>Preferred name<input id="pin"></label></form>', True),
    ('<form><label>Sign here<input id="target"></label></form>', False),
    ('<form><label>Selection<select id="target"><option>Choose</option><option>I accept</option></select></label></form>', False),
])
def test_only_authentication_identity_requires_personal_action_in_actual_dom(reader,html,protected):
    reader(html);browser=FixtureBrowser(reader)
    kind='select' if '<select' in html else 'email' if 'type="email"' in html else 'text'
    current={'name':'Synthetic field','type':kind,'selector':'#pin' if 'id="pin"' in html else '#target','options':['Choose','I accept'] if kind=='select' else []}
    if protected:
        with pytest.raises(Refused) as error:write_root_field(browser,current,'Example')
        assert error.value.code=='SENSITIVE_FIELD'
    else:
        assert write_root_field(browser,current,'Choose' if kind=='select' else 'Example')['verified']


def test_bad_receipt_and_personal_metadata_refuse_before_eval():
    class Browser:
        def _command(self,*args):raise AssertionError('A personal action reached eval')
    with pytest.raises(Refused) as error:write_root_field(Browser(),field('input#same',name='Email verification code'),'Example')
    assert error.value.code=='SENSITIVE_FIELD'
    class ForgedBrowser:
        def _command(self,*args):return {'verified':True,'locator':locator('input#same'),'type':'text','value':'other'}
    with pytest.raises(Refused) as error:write_root_field(ForgedBrowser(),field('input#same'),'Example')
    assert error.value.code=='READBACK_MISMATCH'
    with pytest.raises(Refused) as error:write_root_field(Browser(),field('input#resume','file',True),None)
    assert error.value.code=='UPLOAD_REQUIRED'
    class BrokenDependency:
        def _command(self,*args):raise RuntimeError('private argument payload')
    with pytest.raises(Refused) as error:write_root_field(BrokenDependency(),field('input#same'),'Example')
    assert error.value.code=='ROOT_ACTION_FAILED'
    assert 'private' not in str(error.value) and error.value.__suppress_context__
