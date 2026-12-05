"""Installed source metadata reaches the owned reader without claiming file bytes."""
import environment
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from integrations import OpenCLIBrowser
from runtime import CODE, Refused, read_json, write_json
from site_adapter_import import Source, convert
from site_adapters import normalizer_source
from test_form_reader import reader
from test_site_companies import public_runtime


@pytest.fixture(autouse=True)
def runtime(public_runtime):
    return public_runtime


def install_adapter(tmp_path,monkeypatch,*,change='',enabled=True):
    home=tmp_path/'home';monkeypatch.setattr(Path,'home',lambda:home)
    source=tmp_path/'source';source.mkdir()
    shutil.copyfile(CODE/'fixtures/stored-files/linkedin_page.py',source/'linkedin_page.py')
    clis=home/'.opencli/clis';convert(source,clis)
    form=read_json(CODE/'tools/fixtures/site-state/form.json')
    site=Source(source).constant('linkedin_page','LI_JS')
    extension=('async(hashes,catalog,core)=>{'+form['BASE']+site+
        'const page=('+normalizer_source()+')(core,{platform:"linkedin",state:{},fields:('+form['FIELDS']+')()});'+
        change+';return page;}')
    directory=clis/'linkedin';(directory/'reader.js').write_text(extension)
    manifest=read_json(directory/'career.json')
    manifest['platform']['reader']=dict(path='reader.js',sha256=hashlib.sha256(extension.encode()).hexdigest())
    manifest['platform']['stored_file_binding']['enabled']=enabled
    write_json(directory/'career.json',manifest)
    return directory


def installed(reader,tmp_path,monkeypatch,*,change='',enabled=True):
    install_adapter(tmp_path,monkeypatch,change=change,enabled=enabled)
    html=(CODE/'tools/fixtures/stored-file-page.html').read_text()
    html=html.replace('<form id="application">\n  <dialog open id="application-dialog">',
        '<dialog open id="application-dialog">\n  <form id="application">').replace('  </dialog>\n</form>',
        '  </form>\n</dialog>')
    reader(html)
    entry=tmp_path/'sign-in.mjs';entry.write_text('// Owned fixture context')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    settings=dict(account='synthetic',live_browser_writes='Enabled')
    write_json(tmp_path/'settings.json',settings)
    write_json(tmp_path/'data/postings/fixture.json',dict(id='fixture',adapter='linkedin',site='linkedin'))
    browser=OpenCLIBrowser(settings,root=tmp_path,runner=reader.runner)
    browser.state=dict(handle='owned-reader',tab=reader.env['CAREER_FIXTURE_TARGET'],context='fixture-context',
        account='synthetic',site='linkedin',origin=reader.url,posting_id='fixture',purpose='application')
    return browser


def test_installed_binding_composes_with_captured_linkedin_fields_without_byte_authority(reader,tmp_path,monkeypatch):
    browser=installed(reader,tmp_path,monkeypatch)
    page=browser._raw_read()
    assert not page['unreadable'],page['unreadable']
    proxy=next(field for field in page['fields'] if field.get('saved_file'))
    assert proxy['name']=='Resume' and proxy['material_role']=='resume'
    assert proxy['selector']==proxy['saved_file']['observation']['surface']['locator']
    assert len(proxy['saved_file']['observation']['cards'])==2
    assert not {'sha256','upload_id','receipt'} & proxy.keys()
    assert any(field['name']=='Full name' for field in page['fields'])
    assert not any(field.get('saved_file') for field in page['safety_fields'])
    assert page['handled_selectors'] and not page['unknown']
    assert reader.command('eval','window.fixtureClicks')==0 and not reader.posts
    # A saved group can never fall into the root writer or filename shortcut.
    import root_actions
    monkeypatch.setattr(root_actions,'write_root_field',lambda *a,**kw:pytest.fail('The material proxy is not a native file input.'))
    original=browser._command
    def command(verb,*args,**kw):
        assert verb not in ('upload','click','check','fill','type')
        return original(verb,*args,**kw)
    monkeypatch.setattr(browser,'_command',command)
    with pytest.raises(Refused) as error:browser._fill('Resume',str(tmp_path/'CV.pdf'),'file')
    assert error.value.code=='MATERIAL_RECEIPT'
    assert reader.command('eval','window.fixtureClicks')==0


@pytest.mark.parametrize('change',[
    'page.fields=page.fields.filter(f=>!f.saved_file)',
    'delete page.fields.find(f=>f.saved_file).saved_file',
    'page.fields.find(f=>f.saved_file).type="radio"',
    'page.fields.find(f=>f.saved_file).value="Different.pdf"',
])
def test_workspace_cannot_discard_or_reinterpret_projected_contract(reader,tmp_path,monkeypatch,change):
    browser=installed(reader,tmp_path,monkeypatch,change=change)
    with pytest.raises(Refused):browser._raw_read()
    result=reader.command('eval','(async()=>{try{await ('+browser._reader()+')(true,{});return null;}'+
        'catch(error){return {code:error.code,message:error.message};}})()')
    assert result['code']=='STORED_FILE_PROJECTION' and 'changed the saved-file contract' in result['message']
    assert reader.command('eval','window.fixtureClicks')==0 and not reader.posts


def test_disabled_binding_preserves_native_unknown_radio_inventory(reader,tmp_path,monkeypatch):
    browser=installed(reader,tmp_path,monkeypatch,enabled=False)
    page=browser._raw_read()
    assert not any(field.get('saved_file') for field in page['fields'])
    assert page['unreadable'] and page['unknown']
    assert reader.command('eval','window.fixtureClicks')==0 and not reader.posts


def test_nonresume_application_step_is_not_forced_into_a_saved_file_field(reader,tmp_path,monkeypatch):
    browser=installed(reader,tmp_path,monkeypatch)
    reader.command('eval','document.querySelector("#saved-group").remove();true')
    page=browser._raw_read()
    assert not any(field.get('saved_file') for field in page['fields'])
    assert not page['unreadable'] and any(field['name']=='Full name' for field in page['fields'])
    assert reader.command('eval','window.fixtureClicks')==0 and not reader.posts


def test_empty_but_explicitly_truncated_saved_list_is_not_an_ordinary_step(reader,tmp_path,monkeypatch):
    browser=installed(reader,tmp_path,monkeypatch)
    reader.command('eval','document.querySelector("#saved-group").remove();'+
        'document.querySelector("section").insertAdjacentHTML("beforeend",\'<button type="button">Show more resumes</button>\');true')
    with pytest.raises(Refused):browser._raw_read()
    result=reader.command('eval','(async()=>{try{await ('+browser._reader()+')(true,{});return null;}'+
        'catch(error){return {code:error.code};}})()')
    assert result['code']=='STORED_FILE_PROJECTION'
    assert reader.command('eval','window.fixtureClicks')==0 and not reader.posts
