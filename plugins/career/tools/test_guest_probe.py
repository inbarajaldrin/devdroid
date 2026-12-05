if __package__:
    from . import environment
else:
    import environment
import json
import pytest
from integrations import OpenCLIBrowser
from runtime import Refused, write_json


def test_disposable_guest_is_owned_but_never_signed_in_or_submittable(tmp_path, monkeypatch):
    entry=tmp_path/'sign-in.mjs';entry.write_text('// fixture');monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    file=tmp_path/'accounts.json'
    write_json(file, {'accounts':{'probe-forms':{'bridge':{'profileDir':str(tmp_path/'profile'),'port':19340,'disposable':True}}}})
    calls=[]
    def run(argv):
        calls.append(argv)
        if argv[1].endswith('browser-runtime.mjs'):
            data={'binary':'/fixture/opencli','version':'2.0.3'}
        elif 'bridge' in argv:
            data={'name':'probe-forms','port':19340,'pid':123,'contextId':'owned-probe'}
        elif 'open' in argv:
            data={'page':'owned-tab'}
        else:
            data={'url':'https://employer.invalid/apply','fields':[],'controls':[],'unreadable':[]}
        return json.dumps({'ok':True,'data':data})
    browser=OpenCLIBrowser({'account':'probe-forms','live_browser_writes':'Enabled'},root=tmp_path,runner=run)
    page=browser.open_guest('https://employer.invalid/apply','probe-forms',file,'probe-forms')
    assert page['identity_verified'] is False
    assert not any('check' in c for c in calls)
    with pytest.raises(Refused,match='guest probe'):
        browser.bind('probe-forms')
    browser.bind_guest('probe-forms')
    for dry_run in (True,False):
        with pytest.raises(Refused,match='submission is disabled'):
            browser._submission_guard('Submit',([],None,'https://employer.invalid/apply',{}),dry_run=dry_run)


def test_guest_refuses_personal_profiles_and_accounts(tmp_path):
    browser=OpenCLIBrowser({},root=tmp_path,runner=lambda *a:pytest.fail('No external call allowed'))
    with pytest.raises(Refused):browser._guest_proof('jobs',tmp_path/'accounts.json')
    with pytest.raises(Refused):browser._guest_proof('probe-forms',tmp_path.parent/'outside.json')
    file=tmp_path/'accounts.json'
    write_json(file,{'accounts':{'probe-forms':{'bridge':{'profileDir':str(tmp_path.parent/'outside')}}}})
    with pytest.raises(Refused):browser._guest_proof('probe-forms',file)
