"""Three pure reader/DATA nodes; supplied native inventory is not DOM discovery."""
import environment
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from site_adapter_import import Source, _page_program, _extension, reader_extensions
from site_adapters import normalizer_source
from site_entry_bindings import link_reader_parts, render_link_bindings
from runtime import Refused

HERE=Path(__file__).parent
FIXTURE=HERE/'fixtures/link-reader-parts'
OLD=HERE/'fixtures/workday-links'
sha=lambda value:hashlib.sha256(value).hexdigest()


@pytest.fixture(autouse=True)
def no_native(monkeypatch,request):
    activity={"allowed_children":[],"denied":[]}
    get=pytest.FixtureRequest.getfixturevalue
    def fixture(request,name):
        if 'reader' in name or 'journey' in name or name=='browser_dependencies':
            activity['denied'].append('fixture:'+name)
            pytest.fail('PURE_FIXTURE_BAN: '+name)
        return get(request,name)
    monkeypatch.setattr(pytest.FixtureRequest,'getfixturevalue',fixture)
    popen=subprocess.Popen
    def process(argv,*args,**kwargs):
        # This shard can start only its read-only VM stand-in, never Chrome,
        # a sign-in bridge, shell, Python source program or native fixture.
        if (not isinstance(argv,list) or len(argv)!=2 or Path(argv[0]).name!='node' or
                Path(argv[1]).resolve()!= (FIXTURE/'observe.mjs').resolve()):
            activity['denied'].append('process:'+str(argv[0] if isinstance(argv,list) else argv))
            pytest.fail('PURE_PROCESS_BAN: unexpected executable/arguments')
        activity['allowed_children'].append([str(a) for a in argv])
        return popen(argv,*args,**kwargs)
    monkeypatch.setattr(subprocess,'Popen',process)
    yield activity
    request.node.user_properties.append(('pure_activity',json.dumps(activity,sort_keys=True)))


@pytest.fixture
def source(tmp_path):
    root=tmp_path/'inert';root.mkdir()
    for name in ('apply','apply_workday','workday_page'):
        original=(FIXTURE if name=='workday_page' else OLD)/(name+'.py.txt')
        (root/(name+'.py')).write_bytes(original.read_bytes())
    return root



def inventory(extra_row=False):
    fields=[dict(name=name,selector='#'+key,form='#application',type='text',required=False,value=value,
        write={'command':'fill'},compare={'mode':'exact'}) for key,name,value in [
        ('li','LinkedIn',''),('url1','Website 1','https://portfolio.invalid/me'),
        ('url2','Website 2','https://unrelated.invalid/keep'),('outside','Other question','Retain outside')]]
    add=dict(name='Add another website',visible_name='Add another website',accessible_name='Add another website',
        selector='#add',form='#application',type='button',tag='button',enabled=True,non_submitting=False,evidence='')
    entries=[dict(name='Website '+str(i),selector='#row'+str(i),field_selectors=['#url'+str(i)],save_control=None) for i in (1,2)]
    if extra_row:
        fields.append(dict(name='Website 3',selector='#url3',form='#application',type='text',required=False,value='',write={'command':'fill'},compare={'mode':'exact'}))
        entries.append(dict(name='Website 3',selector='#row3',field_selectors=['#url3'],save_control=None))
    return dict(url='https://fixture.invalid/application',text='assigned by DOM stand-in',
        step={'id':'experience','label':'My Experience'},ready=True,unknown=[],unreadable=[],errors=[],
        signed_out=False,challenge=False,blocked=False,fields=fields,
        controls=[{k:v for k,v in add.items() if k not in ('non_submitting','evidence')},
            dict(name='Submit application',visible_name='Submit application',accessible_name='Submit application',
                 selector='#submit',type='submit',tag='button',enabled=True)],
        repeaters=[dict(name='Websites',selector='#websites',entries=entries,add_control=add)])


def observe(source,core=None,**variant):
    parts=link_reader_parts(Source(source),'workday')
    assert not parts['pending']
    program=_page_program(Source(source),'workday_page',_observation_transform=parts['observation_transform'])
    # Existing importer seams, manually composed; no conversion/registration.
    extension=_extension(program,reader_extensions(parts['reader_extension']))
    reply=subprocess.run(['node',str(FIXTURE/'observe.mjs')],input=json.dumps(dict(
        core=core if core is not None else inventory(variant.get('extra_row',False)),
        extension=extension,normalizer=normalizer_source(),**variant)),text=True,capture_output=True,timeout=10)
    assert reply.returncode==0,reply.stderr
    value=json.loads(reply.stdout)
    assert 'error' not in value,value
    assert value['writes']==[]
    return value


def capture(result):
    return result['page']['site_state']['entry_observations']['links']


def stable(result):
    # Attestation can add only observation annotations, never native inventory.
    before=deepcopy(result['before']);after=deepcopy(result['page'])
    before['site_state']['entry_observations']['links'].pop('holds',None)
    after['site_state']['entry_observations']['links'].pop('holds',None)
    after['site_state']['entry_observations']['links'].pop('attestation',None)
    for index,group in enumerate(after['repeaters']):
        old=before['repeaters'][index]
        if 'observed_complete' not in old:group.pop('observed_complete',None)
        for key in ('non_submitting','evidence'):
            if key in old['add_control']:group['add_control'][key]=old['add_control'][key]
            else:group['add_control'].pop(key,None)
    assert after==before


def test_exact_source_gate_and_existing_composition(source,tmp_path,request,monkeypatch):
    parts=link_reader_parts(Source(source),'workday')
    assert set(parts)=={'observation_transform','reader_extension','evidence','pending'}
    assert parts['pending']==[] and parts['observation_transform'] and parts['reader_extension']
    assert link_reader_parts(Source(source),'lever')==dict(observation_transform=None,reader_extension=None,evidence=[],pending=[])
    pins=json.loads((FIXTURE/'source-pins.json').read_text())
    assert parts['evidence'][0]['reader_literals']=={name:value['sha256'] for name,value in pins['literals'].items()}
    assert sha((FIXTURE/'workday_page.py.txt').read_bytes())==pins['fixture_raw_sha256']
    state=next(node for node in ast.parse((FIXTURE/'workday_page.py.txt').read_text()).body
               if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='STATE' for t in node.targets))
    assert sha(ast.literal_eval(state.value).encode())==pins['literals']['STATE']['sha256']
    # Reconstruct pristine DATA input. Entire output and all old fixture bytes,
    # including its original symbol/literal evidence, must remain identical.
    old=tmp_path/'old';old.mkdir()
    identity=json.loads((FIXTURE/'data-identity.json').read_text())
    for name,expected in identity['old_fixture_files'].items():assert sha((OLD/name).read_bytes())==expected
    for file in OLD.glob('*.py.txt'):(old/file.name.removesuffix('.txt')).write_bytes(file.read_bytes())
    data=render_link_bindings(Source(old),'workday')
    assert sha(json.dumps(data,sort_keys=True,separators=(',',':')).encode())==identity['result_sha256']
    assert {name:sha(text.encode()) for name,text in data['files'].items()}==identity['generated_files']
    assert link_reader_parts(Source(old),'workday')['pending'] # missing STATE, no fallback
    raw=(source/'workday_page.py').read_text()
    changes=[('STATE',raw.replace('My Applications','Other applications') if 'My Applications' in raw else raw.replace('sign_in_wall','changed_wall')),
             ('ADDS',raw.replace('add-button','changed-button')),
             ('OPTIONS',raw.replace('promptLeafNode','changed-leaf')),
             ('binding',raw+'\nSTATE = lambda: {}\n')]
    cached=Source(source);cached.module('workday_page')
    for name,text in changes:
        assert text!=raw
        (source/'workday_page.py').write_text(text)
        denied=link_reader_parts(cached,'workday')
        assert denied['pending'] and denied['observation_transform'] is None and denied['reader_extension'] is None,name
    (source/'workday_page.py').write_text(raw)
    for shadow in ('json.py','re.pyc','copy/__init__.py'):
        path=source/shadow;path.parent.mkdir(exist_ok=True);path.write_text("raise RuntimeError('NEVER LOAD SOURCE')")
        assert link_reader_parts(Source(source),'workday')['pending']
        path.unlink()
    import site_adapter_import
    original=site_adapter_import._page_parts
    def changed(*args):
        value=original(*args)
        (source/'workday_page.py').write_text(raw+'\nSTATE = lambda: {}\n')
        return value
    with monkeypatch.context() as patch:
        patch.setattr(site_adapter_import,'_page_parts',changed)
        with pytest.raises(Refused) as caught:link_reader_parts(Source(source),'workday')
        assert caught.value.code=='ADAPTER_SOURCE_CHANGED'
    (source/'workday_page.py').write_text(raw)
    # These fail BEFORE loading a native fixture or starting a process.
    for forbidden in ('reader','journey','generated_journey','browser_dependencies'):
        with pytest.raises(pytest.fail.Exception,match='PURE_FIXTURE_BAN'):request.getfixturevalue(forbidden)
    with pytest.raises(pytest.fail.Exception,match='PURE_PROCESS_BAN'):
        subprocess.run(['/forbidden/Google Chrome','--headless'])
    with pytest.raises(pytest.fail.Exception,match='PURE_PROCESS_BAN'):
        subprocess.run(['/forbidden/python','original-source.py'])


def test_raw_observation_contract(source):
    for opened in (False,True):
        result=observe(source,open=opened)
        raw=result['observation']['state'];links=raw['entry_observations']['links']
        assert raw['form_fields']==4
        assert links['adds'][0]['ctx']=='add another website'
        assert links['adds'][0]['ref']['sel']=='#add' and links['adds'][0]['ref']['nth'] is None
        assert [o['text'] for o in links['options']['options']]==(['Choice A','Choice B'] if opened else [])
        assert links['options']['no_items'] is False
        assert result['page']['site_state']['form_fields']==raw['form_fields']
        # Exactly one ADDS and one OPTIONS call per composed read. Shared
        # discovery scans '*', not these literal source observation selectors.
        reads=[r['selector'] for r in result['reads'] if r['root']=='document']
        assert reads.count('[data-automation-id="add-button"]')==1
        assert reads.count('[data-automation-id="promptLeafNode"]')==1
        assert reads.count('[data-automation-id="promptOption"]')==1
        assert reads.count('[data-automation-id="menuItem"]')==1
        assert reads.count('[role="option"]')==1
        assert result['page']['fields']==result['before']['fields']
        assert result['page']['text']==result['before']['text']
        stable(result)
    before=observe(source);after=observe(source,extra_row=True)
    assert before['page']['site_state']['form_fields']==4 and after['page']['site_state']['form_fields']==5
    assert len(after['page']['repeaters'][0]['entries'])==3
    # Two independent captured inventories, not an accepted Add transition.
    for result in (before,after):
        links=capture(result)
        assert not any(key in links for key in ('count_valid','counter_valid','transition_valid','permit','ready'))


def test_attest_existing_inventory_only(source):
    result=observe(source)
    assert capture(result)['holds']==[]
    assert capture(result)['attestation']['completion']['mode']=='inline'
    assert result['page']['repeaters'][0]['observed_complete'] is True
    assert result['page']['repeaters'][0]['add_control']['non_submitting'] is True
    stable(result)
    variants=['absent','mixed','zero','unowned','renamed','missing-save','control-inventory','control-tag','unknown','auth',
        'duplicate-id','formaction','submit-add','disabled-add','extra-entry-field','save','hidden','foreign-add',
        'mixed-dom','source-value','source-nth','source-add-role','missing-capture','body-drift','opacity','inert','aria-hidden','wrong-form','credential-dom']
    for damage in variants:
        core=inventory();option={}
        if damage=='absent':core['repeaters']=[]
        elif damage=='mixed':core['repeaters'].append(dict(name='Other',selector='#other',entries=[],add_control={}))
        elif damage=='zero':core['repeaters'][0]['entries']=[]
        elif damage=='unowned':core['repeaters'][0]['entries'][0]['field_selectors']=['#outside']
        elif damage=='renamed':core['repeaters'][0]['entries'][0]['name']='Other name'
        elif damage=='missing-save':core['repeaters'][0]['entries'][0].pop('save_control')
        elif damage=='control-inventory':core['controls']=core['controls'][1:]
        elif damage=='control-tag':core['repeaters'][0]['add_control']['tag']='input'
        elif damage=='unknown':core['unknown']=[{'selector':'#unread','reason':'Unread required control'}]
        elif damage=='auth':core.update(signed_out=True,challenge=True)
        elif damage=='wrong-form':core['fields'][1]['form']='#wrong-form'
        elif damage=='credential-dom':
            core['fields'][3].update(type='password',value='',human_only=True)
            core['signed_out']=True
            option={'change':damage}
        else:option={'change':damage}
        held=observe(source,core,**option)
        assert capture(held)['holds'] and all(h['code']=='ADAPTER_LINK_OBSERVATION' for h in capture(held)['holds']),damage
        assert held['page']['repeaters']==held['before']['repeaters'],damage
        assert held['page']['fields']==held['before']['fields'] and held['page']['controls']==held['before']['controls'],damage
        assert held['page']['unknown']==held['before']['unknown'] and held['page']['signed_out']==held['before']['signed_out'],damage
        if damage!='missing-capture':stable(held)
        if damage=='credential-dom':assert 'PRIVATE_SENTINEL_NOT_FOR_METADATA' not in json.dumps(held)


@pytest.mark.parametrize('given_kind,dom_kind,omit_type,expected',[
    ('text','text',False,True),
    ('text','text',True,True),  # Actual input.type default; no attribute fallback in product.
    ('textarea','textarea',False,True),
    ('text','email',False,False),
    ('text','tel',False,False),
    ('text','number',False,False),
    ('textarea','text',False,False),
    ('text','textarea',False,False),
    ('text','url',False,False),
    ('url','url',False,False),  # Pinned source FIELD does not expose type=url.
    ('number','number',False,False),
])
def test_scalar_dom_kind_matches_given_contract(source,given_kind,dom_kind,omit_type,expected):
    core=inventory()
    field=next(f for f in core['fields'] if f['selector']=='#url1')
    field['type']=given_kind
    original=deepcopy(core)
    result=observe(source,core,dom_kind=dom_kind,omit_dom_type=omit_type)
    assert core==original
    row=next(f for f in result['observation']['fields'] if f['aid']=='formField-websiteAddress')
    assert result['writes']==[]
    if dom_kind!='url':
        facts=row['refs']['input']['facts']
        assert facts['tag']==('textarea' if dom_kind=='textarea' else 'input')
        assert facts['type']==(None if omit_type or dom_kind=='textarea' else dom_kind)
        assert row['value']==original['fields'][1]['value']
    if expected:
        assert capture(result)['holds']==[]
        assert result['page']['repeaters'][0]['observed_complete'] is True
    else:
        assert capture(result)['holds']
        assert all(item['code']=='ADAPTER_LINK_OBSERVATION' for item in capture(result)['holds'])
        assert result['page']['repeaters']==result['before']['repeaters']
    stable(result)
