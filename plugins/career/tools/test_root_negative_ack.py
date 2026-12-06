"""Effect-first transport faults cannot become authoritative no-setter receipts."""
import environment
from copy import deepcopy

import pytest

from runtime import Refused
from test_native_text_limit import LimitBrowser,BASE


@pytest.mark.parametrize('code',['TEXT_LIMIT_CHANGED','FIELD_NOT_EMPTY'])
@pytest.mark.parametrize('shape',[
    'missing','none','zero','one','true','string-false','string-true','list','extra','extra-value','positive-with-code',
    'code-none','code-object','body-none','body-list'])
def test_malformed_ack_after_actual_setter_remains_unknown_without_retry(tmp_path,code,shape):
    browser=LimitBrowser(tmp_path);actual=browser.runner;originals=[];returned=[]
    def external_reply(argv):
        body=actual(argv)
        assert body==dict(verified=True,locator='#field',type='text',value='Next')
        assert browser.results[0]['setters']==1
        originals.append(deepcopy(body))
        malformed={'code':code}
        if shape in ('none','zero','one','true','string-false','string-true','list'):
            malformed['verified']={'none':None,'zero':0,'one':1,'true':True,'string-false':'false','string-true':'true','list':[]}[shape]
        elif shape in ('extra','extra-value'):
            malformed.update(verified=False,**({'detail':'Lost ACK'} if shape=='extra' else {'value':'Next'}))
        elif shape in ('code-none','code-object'):
            malformed.update(verified=False,code=None if shape=='code-none' else {})
        elif shape=='body-none':malformed=None
        elif shape=='body-list':malformed=[{'verified':False,'code':code}]
        elif shape=='positive-with-code':malformed=dict(body,code=code)
        returned.append(deepcopy(malformed));return malformed
    browser.runner=external_reply
    with pytest.raises(Refused) as error:
        browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=deepcopy(BASE))
    assert error.value.code=='ROOT_ACTION_FAILED'
    assert len(originals)==len(returned)==len(browser.evals)==len(browser.results)==1
    assert browser.results[0]['value']=='Next' and browser.results[0]['setters']==1
    assert browser.results[0]['events']==['input','change','blur'] and not browser.stock


@pytest.mark.parametrize('code',['TEXT_LIMIT_CHANGED','FIELD_NOT_EMPTY'])
def test_genuine_action_negative_ack_keeps_its_known_zero_setter_code(tmp_path,code):
    dom={'limit':dict(present=True,raw='21',property=21)} if code=='TEXT_LIMIT_CHANGED' else {'value':'late value'}
    browser=LimitBrowser(tmp_path,dom=dom)
    with pytest.raises(Refused) as error:
        browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=deepcopy(BASE))
    assert error.value.code==code
    assert browser.results[0]['receipt']==dict(verified=False,code=code)
    assert browser.results[0]['setters']==0 and browser.results[0]['events']==[]
    assert len(browser.evals)==1 and not browser.stock


def test_default_root_genuine_negative_retains_existing_sensitive_code(tmp_path):
    browser=LimitBrowser(tmp_path,selector={'roots':['#host'],'selector':'#field'},dom={'type':'password'})
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text')
    assert error.value.code=='SENSITIVE_FIELD'
    assert browser.results[0]['receipt']==dict(verified=False,code='SENSITIVE_FIELD')
    assert browser.results[0]['setters']==0 and not browser.results[0]['events']
