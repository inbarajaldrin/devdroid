"""Native routing and late metadata reopens use actual regular-FD reads. No Chrome."""
import environment
import os

import pytest

from followups import Followups
from runtime import Refused,RegularReader
from test_assessment_mutation import boundary,source_definition,app,source,message
from test_assessment_native import native,filled as component_filled
from test_regular_reader import bounded
from workflow import digest


def make_fifo(path):
    path.unlink(missing_ok=True)
    os.mkfifo(path)


@pytest.mark.parametrize('edge',[
    'initial-plan','repeated-plan','nonce-prior','after-guard-prior','native-source',
    'cancel-initial','cancel-repeated','cancel-plan','finish-initial','finish-idempotent','finish-plan',
])
def test_actual_native_routing_and_reopens_refuse_replaced_fifo(boundary,monkeypatch,edge):
    h=boundary;fup=h.followups
    shown=h.owner.native.preview_fill(h.record['id'])
    raw=fup._request_path(h.request['id']);plan=fup._path('plans',shown['id']+'.json')
    nonce='person-fill' if edge=='nonce-prior' else 'new-person-choice-safe-read'
    operation=lambda:fup.request(shown['id'],by='phone',displayed_digest=shown['digest'],request_nonce=nonce)
    if edge.startswith('cancel-'):operation=lambda:fup.cancel(h.request['id'],by='phone')
    if edge.startswith('finish-'):
        operation=lambda:fup.finish_native(h.request['id'],h.record['id'],state='held',receipt={'state':'held'})
    if edge in ('initial-plan','cancel-plan'):
        make_fifo(plan)
    elif edge in ('cancel-initial','finish-initial'):
        make_fifo(raw)
    elif edge=='finish-idempotent':
        operation();make_fifo(raw)
    elif edge=='repeated-plan':
        actual=Followups.plan;reads=[]
        def repeated(self,identifier,**kwargs):
            if identifier==shown['id']:
                reads.append(identifier)
                if len(reads)==2:make_fifo(plan)
            return actual(self,identifier,**kwargs)
        monkeypatch.setattr(Followups,'plan',repeated)
    elif edge=='nonce-prior':
        actual=Followups._read_json;reads=[]
        def nonce_read(self,path,default=None,**kwargs):
            value=actual(self,path,default,**kwargs)
            if path==raw and value is not None and not reads:
                reads.append(path);make_fifo(raw)
            return value
        monkeypatch.setattr(Followups,'_read_json',nonce_read)
    elif edge=='after-guard-prior':
        actual=fup._native_fill_guard
        def checked(current):actual(current);make_fifo(raw)
        monkeypatch.setattr(fup,'_native_fill_guard',checked)
    elif edge=='native-source':
        source=fup.read_assessment_record(h.record['id'])['source']
        cached=fup._path('observations',digest([source['account'],source['message_id']])+'.json')
        actual=fup._validate
        def validation(current):make_fifo(cached);return actual(current)
        monkeypatch.setattr(fup,'_validate',validation)
    elif edge in ('cancel-repeated','finish-plan'):
        actual=Followups.status;reads=[]
        def status(self,identifier,**kwargs):
            value=actual(self,identifier,**kwargs)
            if identifier==h.request['id'] and not reads:
                reads.append(identifier);make_fifo(raw if edge=='cancel-repeated' else plan)
            return value
        monkeypatch.setattr(Followups,'status',status)
    assert bounded(operation)[1]=='LOCAL_RECORD'
    assert not h.writes


@pytest.mark.parametrize('operation',['request','cancel','finish'])
def test_routing_checks_actual_open_after_successful_regular_stat(boundary,monkeypatch,operation):
    import runtime
    h=boundary;fup=h.followups;shown=h.owner.native.preview_fill(h.record['id'])
    target=fup._path('plans',shown['id']+'.json') if operation=='request' else fup._request_path(h.request['id'])
    assert target.is_file()
    actual=os.open
    def swapped(name,flags,*args,**kwargs):
        if name==target.name and kwargs.get('dir_fd') is not None:
            assert flags & os.O_NONBLOCK and flags & os.O_NOFOLLOW
            make_fifo(target)
        return actual(name,flags,*args,**kwargs)
    monkeypatch.setattr(runtime.os,'open',swapped)
    invoke={
        'request':lambda:fup.request(shown['id'],by='phone',displayed_digest=shown['digest'],request_nonce='actual-open-race'),
        'cancel':lambda:fup.cancel(h.request['id'],by='phone'),
        'finish':lambda:fup.finish_native(h.request['id'],h.record['id'],state='held',receipt={'state':'held'}),
    }[operation]
    assert bounded(invoke)[1]=='LOCAL_RECORD' and not h.writes


@pytest.mark.parametrize('operation',['claim','begin'])
def test_existing_final_component_metadata_uses_safe_native_owner(native,operation):
    fup,owner,browser,record,initial=native
    component_filled(native)
    plan=owner.preview_submit(record['id'])
    final=fup.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='person-final-io-control')
    lease=owner.snapshot(record['id'])['browser']
    if operation=='begin':fup.claim_native(final['id'],record['id'],browser_lease=lease)
    make_fifo(fup._request_path(final['id']))
    call=fup.claim_native if operation=='claim' else fup.begin_native
    assert bounded(lambda:call(final['id'],record['id'],browser_lease=lease))[1]=='LOCAL_RECORD'


def test_optional_readers_preserve_parser_validator_and_normal_idempotent_cancel_outcomes(boundary):
    h=boundary;fup=h.followups;reader=RegularReader(h.root)
    shown=h.owner.native.preview_fill(h.record['id'])
    assert fup.plan(shown['id'])==fup.plan(shown['id'],reader=reader)==shown
    assert fup.status(h.request['id'])==fup.status(h.request['id'],reader=reader)==h.request
    # Real exact nonce retry returns the existing raw record; no new request or effect.
    assert fup.request(shown['id'],by='phone',displayed_digest=shown['digest'],request_nonce='person-fill')==h.request
    cancelled=fup.cancel(h.request['id'],by='phone')
    assert cancelled['state']=='cancelled' and cancelled['cancelled_by']=='phone'
    assert fup.status(h.request['id'],reader=reader)==cancelled
    assert not h.writes
