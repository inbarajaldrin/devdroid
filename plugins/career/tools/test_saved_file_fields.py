"""Pure host proof checks use real preparation and registry code; native IO is injected."""
import environment
from copy import deepcopy
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from runtime import CODE,Refused,write_json
from saved_file_fields import inputs,checked,attestations,key,lease
from site_adapter_import import Source
from site_stored_files import render_stored_files
from stored_files import StoredFiles
from test_material_workflow import selected
from test_workflow import system
from test_stored_files import BrowserBoundary


@pytest.fixture
def bound(selected,monkeypatch):
    owner,paths=selected
    rec=owner.record('job-one');rec.update(url='https://www.linkedin.com/jobs/view/fixture/',site='personal-linkedin')
    owner.save(rec);owner.dispatch('prepare-materials','job-one',roles=['resume'])
    rec=owner.record('job-one')
    rendered=render_stored_files(Source(CODE/'fixtures/stored-files'),'linkedin')
    descriptor=rendered['observer_descriptor'];binding=rendered['stored_file_binding']
    monkeypatch.setattr(owner,'adapter_knowledge',lambda rec:dict(stored_file_binding=binding,observer_descriptor=descriptor))
    browser=OpenCLIBrowser(owner.settings,root=owner.root,runner=lambda *a:pytest.fail('Host proof checking has no native IO.'))
    browser.state=dict(handle='owned-application',tab='owned-tab',account=owner.settings['account'],site=rec['site'],
        context='owned-fixture-context',origin=rec['url'],posting_id=rec['id'],purpose='application')
    owner.browser=browser
    context=dict(site=rec['site'],account=owner.settings['account'],proof=browser.state['context'])
    external=BrowserBoundary();external.current=context
    store=StoredFiles(owner.root)
    requested,source=inputs(owner,rec,'resume')
    store.ensure(source['path'],context,external);external.scope='dialog'
    chosen=store.choose(source['path'],context,external)
    locator=lambda css:dict(roots=[],selector=css)
    dom=dict(scope='dialog',url=rec['url'],surface=dict(kind='dialog',locator=locator('#dialog'),form=locator('#application')),
        asset=chosen['card'],ref=dict(selector='#radio',tag='input'),control=locator('#radio'),container=locator('#card'))
    proof=dict(version=1,posting_id=rec['id'],url=rec['url'],step=dict(id='resume-step',label='Resume'),
        field=dict(name=binding['name'],selector=locator('#dialog'),material_role='resume',observer_sha256=binding['observer_sha256']),
        descriptor_sha256=descriptor['sha256'],requested=requested,receipt=chosen,dom=dom)
    browser.state['saved_file_selections']={key(proof):dict(proof=proof,browser=lease(browser))}
    return owner,rec,browser,proof,paths,store,external


def test_ready_source_alias_stays_exact_while_reader_attestation_contains_no_local_path_or_authority(bound):
    owner,rec,browser,proof,paths,store,external=bound
    requested,source=checked(owner,rec,browser,proof)
    assert requested['path']==rec['materials']['resume_pdf'] and source['path']==str(paths['resume'])
    assert requested['sha256']==source['sha256'] and requested['path']!=source['path']
    before=store.path.read_bytes();actions=deepcopy(external.actions)
    result=attestations(owner,rec,browser)
    assert result[0]['sha256']==requested['sha256'] and result[0]['receipt_id']==proof['receipt']['id']
    assert 'path' not in result[0] and 'requested' not in result[0] and 'context' not in result[0]
    assert str(owner.root) not in str(result)
    assert store.path.read_bytes()==before and external.actions==actions


@pytest.mark.parametrize('change',['local-source','staged','account','site','posting','tab','descriptor','receipt','selection','asset','surface'])
def test_changed_host_proof_cannot_produce_an_attestation(bound,change):
    owner,rec,browser,proof,paths,_,_=bound
    if change=='local-source':paths['resume'].write_bytes(b'%PDF-1.4\nChanged source\n%%EOF\n')
    elif change=='staged':Path(proof['requested']['path']).write_bytes(b'%PDF-1.4\nChanged prepared\n%%EOF\n')
    elif change in ('account','site','tab'):browser.state[change]='other'
    elif change=='posting':browser.state['posting_id']='other'
    elif change=='descriptor':proof['descriptor_sha256']='0'*64
    elif change=='receipt':proof['receipt']['id']='unowned'
    elif change=='selection':proof['receipt']['selection']['scope']='account'
    elif change=='asset':proof['dom']['asset']={**proof['dom']['asset'],'id':'different-owned-asset'}
    else:proof['dom']['surface']['locator']['selector']='#other-dialog'
    with pytest.raises(Refused):attestations(owner,rec,browser)


def test_disabled_binding_leaves_prior_selection_data_inert(bound,monkeypatch):
    owner,rec,browser,_,_,_,_=bound
    knowledge=deepcopy(owner.adapter_knowledge(rec));knowledge['stored_file_binding']['enabled']=False
    monkeypatch.setattr(owner,'adapter_knowledge',lambda rec:knowledge)
    assert attestations(owner,rec,browser)==[]


@pytest.mark.parametrize('member',['selector','control','container','form','ref'])
def test_malformed_native_binding_is_a_typed_host_hold(bound,member):
    owner,rec,browser,proof,_,_,_=bound
    if member=='selector':proof['field']['selector']=proof['dom']['surface']['locator']=False
    elif member=='form':proof['dom']['surface']['form']=False
    elif member=='ref':proof['dom']['ref']['selector']=False
    else:proof['dom'][member]=False
    with pytest.raises(Refused) as error:attestations(owner,rec,browser)
    assert error.value.code=='STORED_FILE_BINDING'
