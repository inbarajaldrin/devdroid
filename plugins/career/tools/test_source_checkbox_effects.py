"""Nonretiring source-body effects through the public owned native checkbox writer.

Legacy files are exact .txt byte captures and are only parsed as AST data.
Only external process/grant delivery and explicit fixture faults are injected.
"""
import environment

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path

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


@pytest.fixture
def owned_checkbox(reader, browser_dependencies, tmp_path, monkeypatch):
    source = source_receipt()
    before_core = core_closure()
    entry = tmp_path/'sign-in.mjs';entry.write_text('// injected context/grant delivery only')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    html = (FIXTURES/'checkbox.html').read_text()
    calls=[]; armed={'mode':None}; browser=None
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
        if mutation and armed['mode']=='driver-failure':
            raise Refused('FIXTURE_DRIVER_FAILURE','Injected failure before native mutation; never retry.')
        result = reader.runner(argv)
        if mutation:
            if armed['mode']=='lost-ack':
                raise Refused('FIXTURE_LOST_ACK','Native result lost at the external process boundary; never retry.')
            if armed['mode'] in ('remove','revert'):
                reader.command('eval','window.fixtureFault('+json.dumps(armed['mode'])+')')
        return result
    def mount(*, checked=False, variant=None):
        document = html.replace('name="updates"','name="updates" checked' if checked else 'name="updates"')
        if variant=='missing':document=document.replace('<input type="checkbox" id="updates" name="updates">','')
        elif variant=='group':
            document=document.replace('<label for="updates">Product updates</label>\n    <input type="checkbox" id="updates" name="updates">',
                '<fieldset><legend>Product updates</legend><label for="updates">Email updates</label>'
                '<input type="checkbox" id="updates" name="updates"><label for="other">Other update</label>'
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
          input:document.querySelector('#updates') ? {id:'updates',tag:document.querySelector('#updates').tagName.toLowerCase(),
            type:document.querySelector('#updates').type,checked:document.querySelector('#updates').checked,
            connected:document.querySelector('#updates').isConnected} : null,
          other:document.querySelector('#other')?.checked ?? null,effects:window.fixtureEffects}))()''')
    def mutations():return [argv for argv in calls if argv[0]!='node' and len(argv)>6 and argv[6] in ('check','uncheck','click','fill','type','keys','upload','select')]
    def prove(case, before, after, *, scope='source-produced-single-native-checkbox', refusal=None, ref_mode='box'):
        current_core=core_closure();assert current_core==before_core
        package=Path(browser_dependencies['opencli'])
        stock={str(p.relative_to(package)):sha(p.read_bytes()) for p in sorted((package/'dist').rglob('*.js'))}
        stock['package.json']=sha((package/'package.json').read_bytes())
        artifact=dict(version=1,case=case,scope=scope,retirement=False,source=source,
            source_function_ast_sha256=SOURCE_AST,core_closure=current_core,
            core_closure_sha256=sha(json.dumps(current_core,sort_keys=True,separators=(',',':')).encode()),
            fixture_sha256=sha((FIXTURES/'checkbox.html').read_bytes()),
            harness={name:sha((TOOLS/name).read_bytes()) for name in ('testing/opencli_local.mjs','testing/signin_display.py','test_form_reader.py','test_source_checkbox_effects.py')},
            stock_package_version=read_json(package/'package.json')['version'],stock_raw_closure=stock,
            owned_lease={k:browser.state.get(k) for k in ('handle','tab','account','site','context','origin')},
            source_ref_mode=ref_mode,before=before,after=after,
            mutation_commands=mutations(),refusal=refusal,
            limits=['No source execution, live identity or site operation','Missing readback and group misuse are safe holds, not source semantic operability','Parent decides whole-binding eligibility; no converter/catalog stamp'])
        assert artifact['stock_package_version']=='2.0.3'
        write_json(tmp_path/'effect-proof.json',artifact)
        return artifact
    yield dict(browser=browser,mount=mount,observe=observe,mutations=mutations,calls=calls,armed=armed,prove=prove,reader=reader)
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
    source_field={'widget':'checkbox','refs':({'box':{'id':'updates'}} if ref_mode=='box' else {}),'options':[{'ref':{'id':'updates'}}]}
    target=source_field['refs'].get('box') or source_field['options'][0]['ref']
    assert target['id']==before['input']['id'] and before['input']['type']=='checkbox'
    assert case['reader'].command('eval','document.querySelector('+json.dumps(field['selector'])+') === document.querySelector("#updates")') is True
    browser.fill('Product updates','Yes' if on else 'No','checkbox')
    actual=browser.read()['fields'][0];after=case['observe']()
    assert actual['name']=='Product updates' and actual['value']==('Yes' if on else 'No')
    assert after['input']['checked'] is on and after['input']['connected']
    assert [argv[6] for argv in case['mutations']()]==['check' if on else 'uncheck']
    assert len(after['effects']['clicks'])==(0 if initial==on else 1) and after['effects']['submits']==0
    case['prove']('checkbox-'+ref_mode,before,after,ref_mode=ref_mode)


@pytest.mark.parametrize('mode',['driver-failure','lost-ack','revert','remove'])
def test_native_failure_and_missing_readback_never_retry_or_claim_success(owned_checkbox,mode):
    case=owned_checkbox;browser=case['browser'];on=mode!='remove'
    case['mount'](checked=not on);browser.open(case['reader'].url,'synthetic','example','source-checkbox-failure')
    case['calls'].clear();before=case['observe']();case['armed']['mode']=mode
    with pytest.raises(Refused) as error:browser.fill('Product updates','Yes' if on else 'No','checkbox')
    case['armed']['mode']=None;after=case['observe']()
    assert len(case['mutations']())==1 and after['effects']['submits']==0
    assert len(after['effects']['clicks'])==(0 if mode=='driver-failure' else 1)
    if mode=='lost-ack':assert after['input']['checked'] is on and error.value.code=='FIXTURE_LOST_ACK'
    elif mode=='remove':assert after['input'] is None
    elif mode=='revert':assert after['input']['checked'] is not on
    case['prove'](mode,before,after,scope='safe-hold-missing-readback' if mode=='remove' else 'native-failure-no-retry',refusal=error.value.code)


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
