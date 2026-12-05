"""Actual source metadata, native account upload, owned selection and final request guard."""
import environment
from copy import deepcopy
import json
from pathlib import Path

import pytest

from current_requests import CurrentRequests
from integrations import OpenCLIBrowser
from runtime import Refused,read_json,write_json
from test_form_reader import reader
from test_site_companies import public_runtime
from test_saved_file_reader import install_adapter
from test_stored_file_assets import NativeBoundary,APP
from test_workflow import make_system,seed


@pytest.fixture
def application(reader,public_runtime,tmp_path,monkeypatch,browser_dependencies):
    install_adapter(tmp_path,monkeypatch,change="if(document.querySelector('[data-fixture-confirmation=saved-file]') && !document.querySelector('form')) page.confirmation='Owned fixture application received';")
    owner=make_system(tmp_path)
    record=owner.record('job-one');record.update(url=APP,adapter='linkedin',site='personal-linkedin')
    owner.save(record)
    entry=tmp_path/'sign-in.mjs';entry.write_text('// Fresh fixture-owned sign-in boundary')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    boundary=NativeBoundary(reader,tmp_path,browser_dependencies['opencli'])
    # The fixture server retains native attachment radios on its final form.
    # Its submit event records one actual DOM click and returns local confirmation.
    source=boundary.helper.read_text().replace("r.id='uploaded-radio';","r.id='uploaded-radio-'+a.id.replace(/[^a-z0-9]/gi,'-');")
    source=source.replace('</script>`;',"""document.querySelector('#application')?.addEventListener('submit',event=>{
      event.preventDefault();sessionStorage.fixtureFinalCount=String(Number(sessionStorage.fixtureFinalCount||0)+1);
      localStorage.fixtureFinalCount=String(Number(localStorage.fixtureFinalCount||0)+1);
      document.body.innerHTML='<h1 data-fixture-confirmation=saved-file>Application received. Reference FIXTURE-1.</h1>';
    });</script>`;""")
    boundary.helper.write_text(source)
    settings=read_json(tmp_path/'settings.json');settings['timing']={'settle_stable_seconds':.01,'poll_seconds':.01}
    write_json(tmp_path/'settings.json',settings)
    owner.settings=settings;owner.browser=OpenCLIBrowser(settings,root=tmp_path,runner=boundary)
    yield owner,boundary
    for handle,tab in read_json(boundary.sessions,{}).items():
        cleanup=OpenCLIBrowser(settings,root=tmp_path,runner=boundary);cleanup.state=dict(handle=handle,tab=tab)
        boundary.command(cleanup,'tab','close',tab)
    assert not reader.posts
    assert all(request['method']=='GET' for request in read_json(Path(str(boundary.sessions)+'.requests'),[]))


def fill(owner):
    owner.dispatch('pick','job-one',decision='approved')
    owner.dispatch('fill','job-one')
    row=next(row for row in owner.fill('job-one')['rows'] if row.get('material_role')=='resume')
    assert row['verified'] and row['stored_file']['receipt']['verified_upload']
    assert row['stored_file']['requested']['path']==row['value']
    assert row['stored_file']['receipt']['material']['path']==owner.settings['resume_pdf']
    assert row['stored_file']['requested']['sha256']==row['upload_sha256']
    return row


def request(owner,pid='job-one'):
    owner.dispatch('approve-submit',pid,by='phone',fill_digest=owner.review(pid)['fill_digest'])
    requests=CurrentRequests(owner.root)
    return requests.issue(owner,[requests.snapshot(owner,pid)],by='phone')['id']


def test_real_fill_uploads_before_first_application_load_then_selects_and_submits_once(application):
    owner,boundary=application
    row=fill(owner)
    assert boundary.count('upload')==1 and not owner.record('job-one').get('submission')
    requests=read_json(Path(str(boundary.sessions)+'.requests'),[])
    first_app=next(index for index,item in enumerate(requests) if item['url']==APP)
    assert any('application-settings' in item['url'] for item in requests[:first_app])
    observed=owner.browser.read();field=next(field for field in observed['fields'] if field.get('saved_file'))
    assert field['sha256']==row['upload_sha256'] and field['upload_id']==row['stored_file']['receipt']['id']
    actual=owner.browser.state['tab']
    request_id=request(owner)
    owner.dispatch('submit','job-one',current_request_id=request_id)
    assert owner.record('job-one')['status']=='applied'
    ledger=CurrentRequests(owner.root).read(request_id)['applications']['job-one']
    assert ledger['state']=='completed' and ledger['execution_started_at'] and ledger['browser']['tab']==actual
    assert boundary.count('upload')==1
    # A different application prepares its own immutable path, but selects the
    # same original ready PDF and owned account asset without uploading again.
    second=APP.replace('123456','123457')
    seed(owner,'job-two',adapter='linkedin');record=owner.record('job-two')
    record.update(url=second,site='personal-linkedin',title='Another engineering role');owner.save(record)
    owner.dispatch('pick','job-two',decision='approved');owner.dispatch('fill','job-two')
    another=next(row for row in owner.fill('job-two')['rows'] if row.get('stored_file'))
    assert another['value']!=row['value'] and another['stored_file']['receipt']['id']==row['stored_file']['receipt']['id']
    assert boundary.count('upload')==1 and not owner.record('job-two').get('submission')
    assert boundary.command(owner.browser,'eval','Number(localStorage.fixtureFinalCount||0)')==1


@pytest.mark.parametrize('change',['asset','source-bytes','after-claim'])
def test_stale_saved_file_cannot_cross_exact_current_request_final_guard(application,change):
    owner,boundary=application
    row=fill(owner);request_id=request(owner)
    browser=owner.browser
    def mutate():
        prior=boundary.command(browser,'eval',"(()=>{const card=document.querySelector('input[type=radio]:checked').closest('[data-file-id]');const previous=card.dataset.fileId;card.dataset.fileId='urn:changed:same-name';return previous;})()")
        assert prior==row['stored_file']['receipt']['card']['id']
    if change=='asset':mutate()
    elif change=='source-bytes':Path(owner.settings['resume_pdf']).write_bytes(b'%PDF-1.4\nChanged current source\n%%EOF\n')
    else:
        def before(argv):
            if argv[6]=='eval' and 'const careerApproved = ' in argv[7] and '"dry_run": false' in argv[7]:
                boundary.before=None;mutate()
        boundary.before=before
    with pytest.raises(Refused):owner.dispatch('submit','job-one',current_request_id=request_id)
    assert boundary.command(browser,'eval','Number(sessionStorage.fixtureFinalCount||0)')==0
    assert boundary.count('upload')==1
    ledger=CurrentRequests(owner.root).read(request_id)['applications']['job-one']
    assert ledger['state']!='completed'
