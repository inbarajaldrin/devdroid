"""Frozen menu leases and AST bindings on recorded transports, without Chrome."""
import environment
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from types import MethodType
from unittest.mock import patch

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused
from site_adapter_import import Source, _menu_observation, _page_program
from test_button_menu_component import Component, WANTED, projected, reader_program


@pytest.mark.parametrize('phase,key,click_count,error',[
    ('raw-read','tab',0,'BUTTON_MENU_UNCERTAIN'),
    ('grant','context',0,'BUTTON_MENU_UNCERTAIN'),
    ('atomic-reply','origin',1,'BUTTON_MENU_UNCERTAIN'),
    ('open-invocation','tab',1,'BUTTON_MENU_UNCERTAIN'),
    ('settle','purpose',1,'BUTTON_MENU_UNCERTAIN'),
    ('close-reply','context',2,'BUTTON_MENU_UNCERTAIN'),
    ('finally','tab',2,'BUTTON_MENU_UNCERTAIN'),
])
def test_one_lease_survives_every_menu_phase(reader_program,tmp_path,monkeypatch,phase,key,click_count,error):
    _,program=reader_program
    browser=Component(tmp_path/'component',program)
    original=deepcopy(browser.state)
    browser.settings['account']=original['account']
    browser._runtime=lambda:'/fixture/opencli'
    browser._command=MethodType(OpenCLIBrowser._command,browser)
    field=browser._raw_read()['fields'][-1]
    events=[];changed=[]

    def change():
        if not changed:
            browser.state[key]='changed-'+key
            changed.append(True)

    read=Component._raw_read
    def raw_read(view):
        result=read(view)
        if phase=='raw-read' and view is not browser:change()
        return result
    monkeypatch.setattr(Component,'_raw_read',raw_read)
    grant=Component.authorize_write
    def authorize(view,**kwargs):
        result=grant(view,**kwargs)
        if phase=='grant':change()
        return result
    monkeypatch.setattr(Component,'authorize_write',authorize)
    settle=Component.wait_settled
    def settled(view,**kwargs):
        result=settle(view,**kwargs)
        if phase=='settle':change()
        return result
    monkeypatch.setattr(Component,'wait_settled',settled)

    def runner(argv):
        verb=argv[6];events.append(dict(verb=verb,tab=argv[argv.index('--tab')+1],
            context=argv[2],handle=argv[5],target=argv[7] if verb=='click' else None))
        if verb=='eval':
            observed=browser.evaluate(argv[7]);result=observed['checked']
            assert observed['check_error'] is None and result.get('invoked') is True
            ordinal=sum(row['verb']=='eval' for row in events)
            # A process reply now follows the owned DOM invocation, rather
            # than authorizing a later stock click. Keep both counts explicit.
            if (phase in ('atomic-reply','open-invocation') and ordinal==1 or
                    phase in ('close-reply','finally') and ordinal==2):change()
        else:
            raise AssertionError('The atomic menu mode cannot dispatch a stock click')
        return json.dumps(dict(ok=True,data=result))
    browser.runner=runner
    with pytest.raises(Refused) as held:
        browser._inspect_choice(field,choose='No such degree' if phase=='finally' else None)
    assert held.value.code==error
    assert changed and browser.state[key]=='changed-'+key
    assert all(event['verb']=='eval' for event in events)
    assert len(browser.clicks())==click_count
    assert all(event['tab']==original['tab'] and event['context']==original['context'] and
        event['handle']==original['handle'] for event in events)
    assert browser.state['choice_catalog']=={}  # A failed view cannot publish its checked cache.
    assert browser.value=='–Select–' and browser.opened==(click_count==1)


def test_success_hands_back_only_checked_cache_and_preserves_already_set_zero_effect(reader_program,tmp_path):
    _,program=reader_program;browser=Component(tmp_path/'component',program)
    original=deepcopy(browser.state)
    browser._inspect_choice(browser._raw_read()['fields'][-1],choose=WANTED)
    assert browser.clicks()==['#education-button','#degree-2']
    cache=browser.state['choice_catalog']
    assert cache['#education-button']['kind']=='button-menu'
    assert {key:value for key,value in browser.state.items() if key!='choice_catalog'}=={
        key:value for key,value in original.items() if key!='choice_catalog'}
    before=browser.clicks()
    browser._inspect_choice(browser._raw_read()['fields'][-1],choose=WANTED)
    assert browser.clicks()==before and browser.state['choice_catalog']==cache


@pytest.mark.parametrize('module,extra',[
    ('apply_bamboohr','menu_rows = lambda *args, **kwargs: []'),
    ('apply_bamboohr','from unknown_module import menu_rows'),
    ('apply_bamboohr','import unknown_module as menu_rows'),
    ('apply_bamboohr','from unknown_module import *'),
    ('apply_bamboohr','captured = [menu_rows]'),
    ('apply_bamboohr','def capture(fn=menu_rows):\n    return fn'),
    ('apply_bamboohr',"globals()['menu_rows'] = None"),
    ('bamboohr_page','CAPTURE = MENU'),
    ('form_page','BASE_CAPTURE = (BASE,)'),
])
def test_changed_live_module_environment_withholds_only_optional_transform(reader_program,module,extra):
    source,_=reader_program
    baseline=_page_program(Source(source),'bamboohr_page')
    path=source/(module+'.py');path.write_text(path.read_text()+'\n'+extra+'\n')
    with patch('subprocess.Popen',side_effect=AssertionError('Source binding is AST-only')):
        model=Source(source)
        assert _menu_observation(model,'bamboohr_page') is None
        assert _page_program(model,'bamboohr_page')==baseline


def test_reviewed_original_three_module_closure_is_admitted_only_as_data():
    supplied=os.environ.get('CAREER_BAMBOO_CODE_CACHE_ROOT')
    if not supplied:pytest.skip('Explicit reviewed source snapshot required; never discover personal sources')
    root=Path(supplied)
    assert hashlib.sha256((root/'snapshot.json').read_bytes()).hexdigest()==(
        'e4137aecdeb151e8e2d65024356514c2d7ea924d5daf48957b9fd932aa9cc0aa')
    expected={
        'apply_bamboohr':'2f2b26606a0bf116c27d341ba62fb7417406d16612ec1208d25014cf2ff4cfbb',
        'form_page':'9ca046d072dce5555f068f3f1940d2a502cb544126cad4ee289bbf32ca4dd7a8',
        'bamboohr_page':'2e86671f14d5ac3d570436f2195f6af0d9c862c67d429aee0e0afa8a4f4afdd6'}
    for module,sha in expected.items():
        assert hashlib.sha256((root/'tools'/(module+'.py')).read_bytes()).hexdigest()==sha
    with patch('subprocess.Popen',side_effect=AssertionError('Source binding is AST-only')):
        model=Source(root/'tools')
        baseline=_page_program(model,'bamboohr_page')
        assert _menu_observation(model,'bamboohr_page') is not None
        assert _page_program(model,'bamboohr_page')==baseline
