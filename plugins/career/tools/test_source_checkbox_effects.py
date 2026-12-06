"""Nonretiring source-body effects through the public owned native checkbox writer.

Legacy files are exact .txt byte captures and are only parsed as AST data.
Only external process/grant delivery and explicit fixture faults are injected.
"""
import environment

import ast
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from test_form_reader import reader

TOOLS = Path(__file__).resolve().parent
FIXTURES = TOOLS / 'fixtures/native-checkbox-proof'
SOURCE_AST = '2cf452bf63b042b12184b9ba39605651ffbd94d65d15fcdbe6514a356e392957'
SOURCE_RAW = '3e9f5c353bec7b10b6236cf952ebd0823af300ebf0e8f31deb089209d8976f6c'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def source_receipt():
    receipt = read_json(FIXTURES / 'source-capture.json')
    assert receipt['retirement'] is False and len(receipt['snapshot_files']) == 43
    for filename, expected in receipt['source_files'].items():
        raw = (FIXTURES/'source'/(filename+'.txt')).read_bytes()
        assert sha(raw) == expected['capture_sha256']
        assert expected['raw_sha256'] == receipt['snapshot_files'][filename]
        lines = raw.splitlines(keepends=True)
        tree = ast.parse(raw)
        assert isinstance(tree.body[0], ast.Raise)
        for symbol, hashes in expected['symbols'].items():
            node = next(node for node in tree.body if getattr(node,'name',None) == symbol or
                        isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id == symbol for t in node.targets))
            assert sha(ast.unparse(node).encode()) == hashes['ast_sha256']
            assert sha(b''.join(lines[hashes['capture_start']-1:hashes['capture_end']])) == hashes['raw_sha256']
    assert receipt['source_files']['workday_page.py']['raw_sha256'] == SOURCE_RAW
    assert receipt['source_files']['workday_page.py']['symbols']['set_checkbox']['ast_sha256'] == SOURCE_AST
    return receipt


def core_closure():
    # Conservative closure: every local production Python/JS/JSON module, not a facility-name assertion.
    paths = [p for p in TOOLS.iterdir() if p.is_file() and p.suffix in ('.py','.js','.mjs','.json')
             and not p.name.startswith('test_') and p.name not in ('conftest.py','environment.py')]
    return {p.name:sha(p.read_bytes()) for p in sorted(paths)}


def test_full_source_ast_raw_and_caller_domain_capture_remain_data_only():
    receipt = source_receipt()
    tree = ast.parse((FIXTURES/'source/workday_page.py.txt').read_bytes())
    function = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'set_checkbox')
    assert [ast.unparse(d) for d in function.decorator_list] == ['guarded']
    assert {n.attr for n in ast.walk(function) if isinstance(n,ast.Attribute) and isinstance(n.ctx,ast.Load)} == {'get','check','read'}
    caller = ast.parse((FIXTURES/'source/apply_workday.py.txt').read_bytes())
    function = next(n for n in caller.body if isinstance(n,ast.FunctionDef) and n.name == 'fill_field')
    branch = next(n for n in function.body if isinstance(n,ast.If) and ast.unparse(n.test) == "w == 'checkbox'")
    assert ast.unparse(branch.body[0]).startswith('return WP.set_checkbox(p, f,')
    assert receipt['scope'] == 'native-checkbox-body-effects'
    page = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Page')
    target = next(n for n in page.body if isinstance(n,ast.FunctionDef) and n.name=='_target')
    expected = ast.parse("[ref['sel']] + (['--nth', str(ref['nth'])] if ref.get('nth') is not None else [])",mode='eval').body
    assert ast.dump(target.body[0].value)==ast.dump(expected)


@pytest.fixture(scope='module')
def retained_proofs(tmp_path_factory):
    selected=os.environ.get('CAREER_CHECKBOX_PROOF_DIR')
    root=Path(selected).absolute() if selected else Path(tempfile.mkdtemp(prefix='career-checkbox-proof-')).resolve()
    assert not root.resolve().is_relative_to(tmp_path_factory.getbasetemp().resolve())
    assert not any(part.startswith('pytest-of-') for part in root.parts)
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    assert not list(root.glob('case-*.json')), 'Choose a new proof output directory for each run.'
    for filename in ('source-capture.json','ref-data.json','ref-observer.js'):
        shutil.copyfile(FIXTURES/filename,root/filename)
    shutil.copytree(FIXTURES/'source',root/'source')
    yield root
    paths=sorted(root.glob('case-*.json'))
    write_json(root/'run-manifest.json',dict(version=1,retirement=False,
        artifact_directory=str(root),case_files={p.name:sha(p.read_bytes()) for p in paths},
        source_capture_sha256=sha((root/'source-capture.json').read_bytes()),
        note='Artifacts retain asserted case observations. Overall pytest outcome is separate; no eligibility stamp.'))


@pytest.fixture
def owned_checkbox(reader, browser_dependencies, tmp_path, monkeypatch, retained_proofs, request):
    source = source_receipt()
    before_core = core_closure()
    entry = tmp_path/'sign-in.mjs';entry.write_text('// injected context/grant delivery only')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    html = (FIXTURES/'checkbox.html').read_text()
    calls=[]; armed={'mode':None}; browser=None; mapping={'request':None,'dispatch':None}
    observer=(FIXTURES/'ref-observer.js').read_text()
    def validate(data):
        envelope=reader.command('eval','''(() => {
          const bits=()=>Array.from(document.querySelectorAll('input[type=checkbox]')).map(el=>el.checked);
          const before=JSON.stringify([bits(),window.fixtureEffects]);
          const monitor=new MutationObserver(()=>{});monitor.observe(document,{subtree:true,attributes:true,childList:true,characterData:true});
          try {const result=(__REF_OBSERVER__)(__REQUEST_DATA__);return {result,dom_mutations:monitor.takeRecords().length,
            native_unchanged:before===JSON.stringify([bits(),window.fixtureEffects])};}
          finally {monitor.disconnect();}
        })()'''.replace('__REF_OBSERVER__',observer).replace('__REQUEST_DATA__',json.dumps(data)))
        assert envelope['dom_mutations']==0 and envelope['native_unchanged'] is True
        return envelope['result']
    def runner(argv):
        calls.append(deepcopy(argv))
        if argv[0]=='node' and len(argv)>2 and argv[2]=='context' and '--action' in argv:
            result = reader.runner(argv)
            if argv[argv.index('--action')+1]=='fill':
                if armed['mode']=='grant-revoked':
                    result=json.loads(result);result['data']['granted']=False;return json.dumps(result)
                if armed['mode']=='lease-drift':browser.state['tab']='foreign-fixture-tab'
            return result
        mutation = argv[0]!='node' and len(argv)>6 and argv[6] in ('check','uncheck','click','fill','type','keys','upload','select')
        if mutation and mapping['request'] is not None:
            checked=validate(mapping['request'])
            assert checked['supported'] and argv[7]==checked['core_locator']
            mapping['dispatch']=checked
        if mutation and armed['mode']=='driver-failure':
            raise Refused('FIXTURE_DRIVER_FAILURE','Injected failure before native mutation; never retry.')
        result = reader.runner(argv)
        if mutation:
            if armed['mode']=='lost-ack':
                raise Refused('FIXTURE_LOST_ACK','Native result lost at the external process boundary; never retry.')
            if armed['mode'] in ('remove','revert'):
                reader.command('eval','window.fixtureFault('+json.dumps(armed['mode'])+')')
        return result
    def mount(*, checked=False, variant=None, ref_kind='unique-id'):
        document = html.replace('name="updates"','name="updates" checked' if checked else 'name="updates"')
        target='<input type="checkbox" id="updates" name="updates" data-fixture-key="target">'
        if ref_kind!='unique-id':
            attrs='aria-label="Product updates"'+(' data-automation-id="checkboxOption"' if ref_kind=='aid-nth' else '')
            document=document.replace('id="updates" name="updates"',attrs+' name="updates"')
            decoy='<footer><form id="other-form"><label>Other preference<input type="checkbox" name="other"'+(' data-automation-id="checkboxOption"' if ref_kind=='aid-nth' else '')+'></label></form></footer>'
            document=document.replace('<form id="application">',decoy+'<form id="application">')
        if variant=='missing':document=document.replace(target,'')
        elif variant=='group':
            document=document.replace('<label for="updates">Product updates</label>\n    '+target,
                '<fieldset><legend>Product updates</legend><label for="updates">Email updates</label>'
                '<input type="checkbox" id="updates" name="updates" data-fixture-key="target"><label for="other">Other update</label>'
                '<input type="checkbox" id="other" name="updates" checked></fieldset>')
        elif variant=='submit':document=document.replace('type="checkbox" id="updates"','type="submit" value="Submit application" id="updates"')
        elif variant in ('password','otp'):
            document=document.replace('</form>',('<label>Account password<input type="password" value="fixture-sentinel"></label>'
                if variant=='password' else '<label>Verification code<input autocomplete="one-time-code" value="fixture-sentinel"></label>')+'</form>')
        reader(document)
    mount()
    browser=OpenCLIBrowser({'account':'synthetic','live_browser_writes':'Enabled'},root=tmp_path,runner=runner)
    browser.open(reader.url,'synthetic','example','source-checkbox')
    calls.clear()
    def observe():
        return reader.command('eval', '''(() => ({url:location.href,
          input:document.querySelector('[data-fixture-key=target]') ? {id:document.querySelector('[data-fixture-key=target]').id,
            tag:document.querySelector('[data-fixture-key=target]').tagName.toLowerCase(),type:document.querySelector('[data-fixture-key=target]').type,
            checked:document.querySelector('[data-fixture-key=target]').checked,connected:document.querySelector('[data-fixture-key=target]').isConnected} : null,
          other:document.querySelector('#other')?.checked ?? null,effects:window.fixtureEffects}))()''')
    def mutations():return [argv for argv in calls if argv[0]!='node' and len(argv)>6 and argv[6] in ('check','uncheck','click','fill','type','keys','upload','select')]
    def source_data(field, *, ref_mode='box', ref_kind='unique-id'):
        ref=deepcopy(read_json(FIXTURES/'ref-data.json')[ref_kind]);checked=field['value']=='Yes'
        option_text='Product updates' if ref_kind=='unique-id' else ''
        data=dict(key=0,aid='formField-productUpdates',aidNth=0,visible=True,widget='checkbox',
            value=(option_text or 'checked') if checked else '',label='Product updates',required=False,
            refs={'box':deepcopy(ref)} if ref_mode=='box' else {},options=[dict(text=option_text,ref=deepcopy(ref),checked=checked)])
        return dict(url=reader.url,source_field=data,core_field={key:field[key] for key in ('name','selector','form','type')})
    def bind(field, **kwargs):
        data=source_data(field,**kwargs);result=validate(data)
        assert result['supported'], result
        mapping['request']=data;mapping['dispatch']=None
        return result
    def prove(case, before, after, *, scope='source-produced-single-native-checkbox', refusal=None, ref_mode='box', binding=None, binding_after=None):
        if scope=='source-produced-single-native-checkbox':assert binding and binding['supported'] and mapping['dispatch']
        current_core=core_closure();assert current_core==before_core
        package=Path(browser_dependencies['opencli'])
        stock={str(p.relative_to(package)):sha(p.read_bytes()) for p in sorted((package/'dist').rglob('*.js'))}
        stock['package.json']=sha((package/'package.json').read_bytes())
        artifact=dict(version=1,case=case,scope=scope,retirement=False,source=source,
            source_function_ast_sha256=SOURCE_AST,core_closure=current_core,
            core_closure_sha256=sha(json.dumps(current_core,sort_keys=True,separators=(',',':')).encode()),
            fixture_sha256=sha((FIXTURES/'checkbox.html').read_bytes()),
            mapping_fixture_hashes={name:sha((FIXTURES/name).read_bytes()) for name in ('ref-data.json','ref-observer.js')},
            harness={name:sha((TOOLS/name).read_bytes()) for name in ('testing/opencli_local.mjs','testing/signin_display.py','test_form_reader.py','test_source_checkbox_effects.py')},
            stock_package_version=read_json(package/'package.json')['version'],stock_raw_closure=stock,
            owned_lease={k:browser.state.get(k) for k in ('handle','tab','account','site','context','origin')},
            source_ref_mode=ref_mode,before=before,after=after,
            source_field=binding.get('source_field') if binding else None,chosen_ref=binding.get('chosen_ref') if binding else None,
            source_target_argv=binding.get('source_target_argv') if binding else None,
            core_locator=binding.get('core_locator') if binding else None,guard_domain=binding.get('guard_domain') if binding else None,
            source_binding=binding,dispatch_binding=mapping['dispatch'],binding_after=binding_after,
            mutation_commands=mutations(),refusal=refusal,
            limits=['No source execution, live identity or site operation','Missing readback and group misuse are safe holds, not source semantic operability','Parent decides whole-binding eligibility; no converter/catalog stamp'])
        assert artifact['stock_package_version']=='2.0.3'
        artifact['nodeid']=request.node.nodeid
        write_json(retained_proofs/('case-'+sha(request.node.nodeid.encode())[:20]+'.json'),artifact)
        return artifact
    yield dict(browser=browser,mount=mount,observe=observe,mutations=mutations,calls=calls,armed=armed,prove=prove,reader=reader,
               bind=bind,source_data=source_data,validate=validate,mapping=mapping)
    assert core_closure()==before_core
    assert not reader.posts


@pytest.mark.parametrize('initial,on',[(False,True),(True,False),(True,True),(False,False)])
@pytest.mark.parametrize('ref_mode',['box','first-option-fallback'])
def test_entire_permitted_checkbox_body_effects_and_fresh_native_readback(owned_checkbox,initial,on,ref_mode):
    case=owned_checkbox;case['mount'](checked=initial)
    browser=case['browser'];browser.open(case['reader'].url,'synthetic','example','source-checkbox-case')
    before=case['observe']();case['calls'].clear()
    field=next(f for f in browser.read()['fields'] if f['name']=='Product updates')
    assert field['type']=='checkbox' and field['value']==('Yes' if initial else 'No')
    binding=case['bind'](field,ref_mode=ref_mode)
    assert binding['chosen_ref']['sel']=='#updates' and binding['source_target_argv']==['#updates']
    assert binding['native']['same_element'] and binding['guard_domain']['source_guard_permits_this_domain']
    browser.fill('Product updates','Yes' if on else 'No','checkbox')
    actual=browser.read()['fields'][0];after=case['observe']()
    assert actual['name']=='Product updates' and actual['value']==('Yes' if on else 'No')
    assert after['input']['checked'] is on and after['input']['connected']
    assert [argv[6] for argv in case['mutations']()]==['check' if on else 'uncheck']
    assert len(after['effects']['clicks'])==(0 if initial==on else 1) and after['effects']['submits']==0
    binding_after=case['validate'](case['source_data'](actual,ref_mode=ref_mode))
    assert binding_after['supported'] and binding_after['native']['checked'] is on
    case['prove']('checkbox-'+ref_mode,before,after,ref_mode=ref_mode,binding=binding,binding_after=binding_after)


@pytest.mark.parametrize('ref_kind',['aid-nth','tag-nth'])
@pytest.mark.parametrize('ref_mode',['box','first-option-fallback'])
def test_document_nth_source_ref_and_core_locator_resolve_the_same_native_input(owned_checkbox,ref_kind,ref_mode):
    case=owned_checkbox;case['mount'](ref_kind=ref_kind)
    browser=case['browser'];browser.open(case['reader'].url,'synthetic','example','source-checkbox-nth')
    before=case['observe']();case['calls'].clear()
    field=next(f for f in browser.read()['fields'] if f['name']=='Product updates')
    binding=case['bind'](field,ref_mode=ref_mode,ref_kind=ref_kind)
    assert binding['ref_branch']==ref_kind and binding['chosen_ref']['nth']==1
    assert binding['source_target_argv']==[binding['chosen_ref']['sel'],'--nth','1']
    browser.fill('Product updates','Yes','checkbox')
    actual=next(f for f in browser.read()['fields'] if f['name']=='Product updates')
    after=case['observe']();binding_after=case['validate'](case['source_data'](actual,ref_mode=ref_mode,ref_kind=ref_kind))
    assert actual['value']=='Yes' and after['input']['checked'] is True and len(after['effects']['clicks'])==1
    assert [argv[6] for argv in case['mutations']()]==['check'] and after['effects']['submits']==0
    assert case['reader'].command('eval','document.querySelector("#other-form input").checked') is False
    assert binding_after['supported']
    case['prove'](ref_kind,before,after,ref_mode=ref_mode,binding=binding,binding_after=binding_after)


def test_unproved_source_ref_data_is_unsupported_without_claiming_a_core_hold(owned_checkbox):
    case=owned_checkbox;browser=case['browser'];field=browser.read()['fields'][0]
    before=case['observe']();case['calls'].clear();rejections={}
    for fault in ('shape','index','facts','selector','form','group-domain','url'):
        data=case['source_data'](field)
        ref=data['source_field']['refs']['box']
        if fault=='shape':ref.pop('facts')
        elif fault=='index':ref['nth']=9
        elif fault=='facts':ref['facts']['tag']='button'
        elif fault=='selector':ref['sel']='['
        elif fault=='form':data['core_field']['form']='form#missing'
        elif fault=='group-domain':data['source_field']['widget']='checkbox_group'
        else:data['url']+='?stale'
        result=case['validate'](data)
        assert result['supported'] is False
        rejections[fault]=result['reason']
    after=case['observe']()
    assert before==after and not case['mutations']()
    case['prove']('source-binding-unsupported',before,after,scope='unsupported-source-binding-data',
                  binding=dict(supported=False,unsupported_cases=rejections))


@pytest.mark.parametrize('mode',['driver-failure','lost-ack','revert','remove'])
def test_native_failure_and_missing_readback_never_retry_or_claim_success(owned_checkbox,mode):
    case=owned_checkbox;browser=case['browser'];on=mode!='remove'
    case['mount'](checked=not on);browser.open(case['reader'].url,'synthetic','example','source-checkbox-failure')
    binding=case['bind'](browser.read()['fields'][0])
    case['calls'].clear();before=case['observe']();case['armed']['mode']=mode
    with pytest.raises(Refused) as error:browser.fill('Product updates','Yes' if on else 'No','checkbox')
    case['armed']['mode']=None;after=case['observe']()
    assert len(case['mutations']())==1 and after['effects']['submits']==0
    assert len(after['effects']['clicks'])==(0 if mode=='driver-failure' else 1)
    if mode=='lost-ack':assert after['input']['checked'] is on and error.value.code=='FIXTURE_LOST_ACK'
    elif mode=='remove':assert after['input'] is None
    elif mode=='revert':assert after['input']['checked'] is not on
    case['prove'](mode,before,after,scope='safe-hold-missing-readback' if mode=='remove' else 'native-failure-no-retry',refusal=error.value.code,binding=binding)


@pytest.mark.parametrize('mode',['missing','group','submit','password','otp','grant-revoked','lease-drift'])
def test_missing_ambiguous_sensitive_or_unowned_target_holds_without_native_write(owned_checkbox,mode):
    case=owned_checkbox;browser=case['browser']
    if mode not in ('grant-revoked','lease-drift'):
        case['mount'](variant=mode)
        # Bind only the already owned fixture URL; secret values are never proof material.
        browser.state['origin']=browser.state['choice_url']=case['reader'].url
    before=case['observe']();saved=deepcopy(browser.state);case['calls'].clear()
    if mode in ('grant-revoked','lease-drift'):case['armed']['mode']=mode
    with pytest.raises(Refused) as error:browser.fill('Product updates','Yes','checkbox')
    case['armed']['mode']=None
    assert not case['mutations']()
    browser.state=saved
    after=case['observe']()
    assert before['input']==after['input'] and after['effects']['clicks']==[] and after['effects']['submits']==0
    if mode=='group':assert after['other'] is True
    case['prove'](mode,before,after,scope='safe-hold-outside-source-single-checkbox-domain',refusal=error.value.code)
