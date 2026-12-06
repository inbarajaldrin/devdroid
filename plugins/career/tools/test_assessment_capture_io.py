"""Actual local recovery capture with hostile nested files and installed reader drift.

EngineEvidence emulates native process/readback boundaries; no browser is launched.
"""
import environment
from copy import deepcopy
import hashlib
import os

import pytest

from assessment_native import NativeAssessments
from company_work import CompanyWork
from runtime import Refused, RegularReader, read_json, write_json
from site_adapters import SiteAdapters
from test_assessment_mutation import Boundary, boundary
from test_assessment_ownership import history, engine
from test_assessment_recovery import filled, install_reader, no_native, submitted
from test_assessment_work import source_definition
from test_followups import app, source, message
from test_regular_reader import bounded
from worker_queue import company_reservations
from workflow import Workflow, digest


def capture(h, scope):
    return CompanyWork(h.root).assessment_recovery_evidence(scope, attempt_nonce='initial')


def fifo(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    os.mkfifo(path)


@pytest.mark.parametrize('target', [
    'attempt','pointer','observation','request','plan','assistance','binding','fill',
    'source-cache','request-latest','settings','profile','answers','earlier','writing',
    'lease','manifest','reader','automatic-notes','declared-notes','searches','field-rules','resolver','observer',
])
def test_every_nested_current_capture_read_refuses_fifo_without_blocking(filled, target):
    h, broker, scope, _ = filled
    native = h.owner.native
    helper = Workflow(h.root)
    source = h.followups.read_assessment_record(h.record['id'])['source']
    site = SiteAdapters().root/h.record['binding']['adapter_site']
    targets = {
        'attempt':broker._attempt(scope['dispatch_id'],'initial'),
        'pointer':broker._path(scope['dispatch_id'],'latest.json'),
        'observation':h.owner.owner.path(),
        'request':h.followups._request_path(h.request['id']),
        'plan':h.followups._path('plans',h.request['plan_id']+'.json'),
        'assistance':h.followups._path('assessments',h.record['id']+'.json'),
        'binding':native._path(h.record['id'],'binding'),
        'fill':native._path(h.record['id'],'fill'),
        'source-cache':h.followups._path('observations',digest([source['account'],source['message_id']])+'.json'),
        'request-latest':h.followups._path('latest.json'),
        'settings':h.root/'settings.json', 'profile':h.root/'profile.yml',
        'answers':helper.answer_path('saved.json'), 'earlier':helper.answer_path('earlier.json'),
        'writing':helper.writing_path(), 'lease':h.browser._path(h.browser.state['handle']),
        'manifest':site/'career.json', 'reader':site/'reader.js', 'automatic-notes':site/'NOTES.md',
        'declared-notes':site/'learning.md', 'searches':site/'searches.json',
        'field-rules':site/'fields.json', 'resolver':site/'resolver.py', 'observer':site/'observer.json',
    }
    manifest = read_json(site/'career.json')
    if target in ('declared-notes','searches','field-rules','resolver','observer'):
        layer = manifest['platform']
        if target == 'declared-notes':layer['notes']=['learning.md']
        elif target == 'searches':layer['searches']='searches.json'
        elif target == 'field-rules':layer['field_rules']='fields.json'
        elif target=='resolver':layer['field_resolver']=dict(version=1,company='explicit-company',arguments=[],files={'resolver.py':'a'*64})
        else:layer['observer_descriptor']=dict(path='observer.json',sha256='a'*64)
        write_json(site/'career.json',manifest)
    fifo(targets[target])
    bounded(lambda:capture(h,scope))
    assert company_reservations(h.root)[0]['state']=='active'
    assert len(h.cli.calls)==1 and len(h.writes)==1


def test_recovery_after_stat_fifo_replacement_uses_actual_nonblocking_descriptor(filled, monkeypatch):
    import runtime
    h, broker, scope, _ = filled
    target = broker._attempt(scope['dispatch_id'],'initial')
    assert target.is_file()
    original = os.open
    def swap(name, flags, *args, **kwargs):
        if name==target.name and kwargs.get('dir_fd') is not None:
            fifo(target)
        return original(name,flags,*args,**kwargs)
    monkeypatch.setattr(runtime.os,'open',swap)
    assert bounded(lambda:capture(h,scope))[1]=='LOCAL_RECORD'


@pytest.mark.parametrize('target',['posting','companies'])
def test_owned_application_company_capture_also_uses_same_regular_decoder(source_definition, monkeypatch, target):
    native, record, declared = source_definition
    root = native.root
    rec = dict(id='owned-role',company='Explicit Company')
    write_json(root/'data/postings/owned-role.json',rec)
    (root/'companies.yml').write_text('companies:\n  - name: Explicit Company\n    id: explicit-company\n')
    old = native.followups.read_assessment_record(record['id'])
    assistance = native.followups.record_assessment(old['source'],request='Owned role task',by='phone',context=old['assessment'])
    binding = dict(record['binding'],owned_application_id=rec['id'],company_revision=digest(dict(
        company='explicit-company',name=rec['company'],identity_revision=None)))
    record = native.bind(assistance['id'],binding,by='phone')
    h = Boundary((native,record,declared),monkeypatch)
    install_reader(h);monkeypatch.delattr(h.owner.owner,'knowledge')
    h.browser.evidence['definition']=h.owner.owner.definition(h.browser.page)[0]
    broker,did=h.admit(monkeypatch);engine(h,broker,did)
    scope=broker.workers.receipt(did)['scope']
    assert capture(h,scope)[2]['state']=='filled'
    fifo(root/('data/postings/owned-role.json' if target=='posting' else 'companies.yml'))
    bounded(lambda:capture(h,scope))


def test_artifact_byte_validation_uses_regular_descriptor_after_successful_stat(app, monkeypatch):
    import runtime
    target=app.root/'artifact.txt';target.write_bytes(b'Actual local bytes')
    files=[dict(path=target.name,name=target.name,sha256=hashlib.sha256(target.read_bytes()).hexdigest())]
    native=NativeAssessments(app.root,reader=RegularReader(app.root))
    native._files(files)
    original=os.open
    def swap(name,flags,*args,**kwargs):
        if name==target.name and kwargs.get('dir_fd') is not None:fifo(target)
        return original(name,flags,*args,**kwargs)
    monkeypatch.setattr(runtime.os,'open',swap)
    assert bounded(lambda:native._files(files))[1]=='LOCAL_RECORD'


def test_filled_requires_current_genuine_installed_reader_without_native_io(filled, monkeypatch):
    h,prior,scope,actual=filled
    assert capture(h,scope)[2]['state']=='filled'
    install_reader(h,'async(hashFiles,catalog,core)=>({...core})')
    assert h.owner.owner.definition(h.browser.page)[0]!=actual['snapshot']['definition']
    fresh=CompanyWork(h.root);no_native(h,fresh,monkeypatch)
    with pytest.raises(Refused) as error:fresh.assessment_recovery_evidence(scope,attempt_nonce='initial')
    assert error.value.code=='COMPANY_RESULT_STALE'
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual
    assert company_reservations(h.root)[0]['state']=='active'


@pytest.mark.parametrize('metadata',['changed-reader','manifest-fifo','reader-fifo'])
def test_confirmed_submission_keeps_historical_reader_without_current_metadata_io(filled, monkeypatch, metadata):
    h,prior,scope,actual,final=submitted(filled,monkeypatch)
    raw=deepcopy(h.followups.status(final['id']))
    site=SiteAdapters().root/h.record['binding']['adapter_site']
    if metadata=='changed-reader':install_reader(h,'async(hashFiles,catalog,core)=>({...core})')
    else:fifo(site/('career.json' if metadata=='manifest-fifo' else 'reader.js'))
    fresh=CompanyWork(h.root);no_native(h,fresh,monkeypatch)
    def recover():
        _,_,verified,entry=fresh.assessment_recovery_evidence(scope,attempt_nonce='initial')
        assert verified['state']=='submitted' and entry==raw
    bounded(recover,expected='accepted')
    assert read_json(prior._attempt(scope['dispatch_id'],'initial'))==actual
