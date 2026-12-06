"""Native mutation admission at the actual writer boundary. Pure, no Chrome."""
import environment
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import os
from threading import Event
import pytest
from assessment_native import NativeAssessments
from followups import Followups
from runtime import Refused,RegularReader,locked,read_json,write_json
from test_assessment_mutation import VALUE
from test_assessment_recovery import history,boundary,app,source,message,source_definition
from test_assessment_ownership import answers
from test_followups import preview as reply_preview
from test_regular_reader import bounded
from worker_queue import company_reservations


@pytest.mark.parametrize('mode',['valid','malformed','raises'])
@pytest.mark.parametrize('new_aid',[False,True])
def test_running_mutation_admission_holds_person_cancel_and_same_resource_request(history,monkeypatch,mode,new_aid):
    h=history;h.mode=mode;prior,did=h.admit(monkeypatch);reader=RegularReader(h.root)
    entered,release=Event(),Event();runner=h.browser.runner
    def paused(argv):
        try:output=runner(argv)
        except Refused:
            if len(argv)>6 and argv[6]=='fill':entered.set();assert release.wait(5)
            raise
        if len(argv)>6 and argv[6]=='fill':entered.set();assert release.wait(5)
        return output
    h.browser.runner=paused
    with ThreadPoolExecutor(max_workers=1) as pool:
        task=pool.submit(prior.engine,did,assessment_answers=answers(h))
        assert entered.wait(5)
        try:
            # Freeze a real-effect regression: never satisfy the hold by skipping the write.
            assert len(h.writes)==1 and reader.json(h.owner.owner.path())['io']['state']=='running'
            assert reader.json(prior._attempt(did,'initial'))['state']=='running'
            aid=h.record['id']
            if new_aid:
                saved=h.followups.read_assessment_record(aid)
                fresh=h.followups.record_assessment(saved['source'],request='Same native resource, new owned aid',by='phone',context=saved['assessment'])
                aid=fresh['id'];h.owner.native.bind(aid,h.record['binding'],by='phone')
            shown=h.owner.native.preview_fill(aid)
            assert h.followups._request_slot(shown)==h.followups._request_slot(h.followups.plan(h.request['plan_id']))
            with pytest.raises(Refused):h.followups.cancel(h.request['id'],by='phone')
            with pytest.raises(Refused):h.followups.request(shown['id'],by='phone',displayed_digest=shown['digest'],request_nonce='must-not-issue-during-mutation')
            assert h.followups.status(h.request['id'])['state']=='pending'
        finally:release.set()
        actual=task.result(timeout=5)
    assert actual['state']==('filled' if mode=='valid' else 'uncertain')
    raw=h.followups.status(h.request['id'])
    assert raw['state']==('pending' if mode=='valid' else 'uncertain')
    assert reader.json(h.owner.owner.path())['io']['state']==('verified' if mode=='valid' else 'running')
    if mode!='valid':
        with pytest.raises(Refused):h.followups.request(shown['id'],by='phone',displayed_digest=shown['digest'],request_nonce='must-not-issue-after-unknown')
    assert len(h.writes)==1 and len(h.cli.calls)==1 and company_reservations(h.root)[0]['state']=='active'


def test_cancel_wins_first_actual_writer_has_zero_effect_and_no_mutation_intent(boundary):
    h=boundary
    cancelled=h.followups.cancel(h.request['id'],by='phone')
    with pytest.raises(Refused) as error:h.write()
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'
    assert h.followups.status(h.request['id'])==cancelled and 'fill_mutation' not in cancelled
    assert not h.writes and not h.owner.uncertain and 'io' not in h.observed


def test_exact_raw_request_never_rebinds_to_new_latest_even_same_assessment(boundary):
    h=boundary;plan=h.owner.native.preview_fill(h.record['id'])
    newer=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='new-explicit-choice')
    with pytest.raises(Refused) as error:h.write()
    assert error.value.code=='CURRENT_REQUEST_REQUIRED'
    assert not h.writes and not h.owner.uncertain
    assert 'fill_mutation' not in h.followups.status(h.request['id'])
    assert h.followups.status(newer['id'])['state']=='pending'


def test_verified_mutation_keeps_pending_and_allows_facts_refill_and_person_cancel(boundary):
    h=boundary;h.write()
    raw=h.followups.status(h.request['id']);marker=raw['fill_mutation']
    assert raw['state']=='pending' and marker['state']=='verified' and marker['assessment_id']==h.record['id']
    assert not {'claimed_at','execution_started_at','intent','execution'} & set(raw)
    (h.root/'profile.yml').write_text('name: A changed confirmed fact\n')
    assert h.owner.native.pending(h.request['id'],h.record['id'],action='fill')['id']==h.request['id']
    cancelled=h.followups.cancel(h.request['id'],by='web')
    assert cancelled['state']=='cancelled' and cancelled['fill_mutation']==marker
    plan=h.owner.native.preview_fill(h.record['id'])
    fresh=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='known-new-refill')
    assert fresh['state']=='pending' and len(h.writes)==1


def test_old_handle_cannot_clear_a_newer_mutation_even_same_field(boundary,monkeypatch):
    h=boundary;captured=[];begin=h.owner.native.followups.begin_native_fill_mutation
    def capture(*args,**kwargs):
        token=begin(*args,**kwargs);captured.append(token);return token
    monkeypatch.setattr(h.owner.native.followups,'begin_native_fill_mutation',capture)
    h.write();old=captured[0]
    current=begin(h.request['id'],h.record['id'],binding_digest=h.record['binding_digest'],
                  field=h.field['name'],observation=h.observed)
    assert current.mutation_id!=old.mutation_id
    for token in (old,replace(current,mutation_id='a'*32),{'id':current.mutation_id}):
        with pytest.raises(Refused):h.followups.end_native_fill_mutation(token,observation=h.observed)
    assert h.followups.status(h.request['id'])['fill_mutation']['id']==current.mutation_id
    assert h.followups.status(h.request['id'])['fill_mutation']['state']=='running'
    h.followups.uncertain_native_fill_mutation(current,error_code='TEST_UNKNOWN')
    with pytest.raises(Refused):h.followups.end_native_fill_mutation(current,observation=h.observed)
    assert h.followups.status(h.request['id'])['state']=='uncertain'


@pytest.mark.parametrize('stage',['before-begin-record','after-begin-record','begin-observation','end-observation','end-record'])
def test_partial_persistence_never_releases_unresolved_mutation(boundary,monkeypatch,stage):
    import followups
    h=boundary;write=followups.write_json;request_path=h.followups._request_path(h.request['id'])
    observed_path=h.owner.owner.path()
    def fail(path,value):
        request=path==request_path
        state=(value.get('fill_mutation') or {}).get('state') if request else (value.get('io') or {}).get('state')
        if stage=='before-begin-record' and request and state=='running':raise OSError('Before durable admission.')
        if stage=='after-begin-record' and request and state=='running':write(path,value);raise OSError('After durable admission.')
        if stage=='begin-observation' and path==observed_path and state=='running':raise OSError('Observation unavailable.')
        if stage=='end-observation' and path==observed_path and state=='verified':raise OSError('Verified observation unavailable.')
        if stage=='end-record' and request and state=='verified':raise OSError('Verified record unavailable.')
        return write(path,value)
    monkeypatch.setattr(followups,'write_json',fail)
    with pytest.raises(OSError):h.write()
    raw=h.followups.status(h.request['id'])
    if stage=='before-begin-record':
        assert 'fill_mutation' not in raw and not h.writes and not h.owner.uncertain
        assert h.followups.cancel(h.request['id'],by='phone')['state']=='cancelled'
    else:
        assert raw['fill_mutation']['state'] in ('running','uncertain')
        assert len(h.writes)==(1 if stage.startswith('end-') else 0)
        assert h.owner.uncertain==stage.startswith('end-')
        with pytest.raises(Refused):h.followups.cancel(h.request['id'],by='phone')
        plan=h.owner.native.preview_fill(h.record['id'])
        with pytest.raises(Refused):h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='no-partial-replay')


def fresh_same_resource(h):
    saved=h.followups.read_assessment_record(h.record['id'])
    aid=h.followups.record_assessment(saved['source'],request='A different aid for the same native resource',
        by='phone',context=saved['assessment'])['id']
    bound=h.owner.native.bind(aid,h.record['binding'],by='phone')
    plan=h.owner.native.preview_fill(aid)
    return bound,plan


@pytest.mark.parametrize('new_aid',[False,True])
def test_legacy_cancelled_running_observation_blocks_already_new_latest_without_rewriting_it(boundary,new_aid):
    h=boundary;cancelled=h.followups.cancel(h.request['id'],by='phone')
    bound,plan=fresh_same_resource(h) if new_aid else (h.record,h.owner.native.preview_fill(h.record['id']))
    newer=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='already-issued-before-upgrade')
    # A saved pre-protocol interrupted observation, not a claim of a new native effect.
    write_json(h.owner.owner.path(),dict(h.observed,io={'state':'running','field':h.field['name']}))
    latest=read_json(h.followups._path('latest.json'));new_raw=h.followups.status(newer['id'])
    for action in (
        lambda:h.followups.cancel(newer['id'],by='phone'),
        lambda:h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='cannot-hide-old-unknown'),
        lambda:h.followups.begin_native_fill_mutation(newer['id'],bound['id'],binding_digest=bound['binding_digest'],
            field=h.field['name'],observation=dict(version=1,binding_digest=bound['binding_digest'])),
    ):
        with pytest.raises(Refused) as error:action()
        assert error.value.code=='FOLLOWUP_ALREADY_ATTEMPTED'
    assert h.followups.status(h.request['id'])==cancelled and h.followups.status(newer['id'])==new_raw
    assert read_json(h.followups._path('latest.json'))==latest and not h.writes
    # The actual engine's existing freeze path may record unknown despite old cancellation.
    h.owner.native.finalize(h.request['id'],h.record['id'],state='uncertain',receipt=dict(id=h.record['id'],state='uncertain'))
    unknown=h.followups.status(h.request['id'])
    assert unknown['state']=='uncertain' and unknown['cancelled_by']==cancelled['cancelled_by']
    assert unknown['cancelled_at']==cancelled['finished_at']
    assert h.followups.status(newer['id'])==new_raw and read_json(h.followups._path('latest.json'))==latest
    with pytest.raises(Refused):h.followups.begin_native_fill_mutation(newer['id'],bound['id'],binding_digest=bound['binding_digest'],
        field=h.field['name'],observation=dict(version=1,binding_digest=bound['binding_digest']))


@pytest.mark.parametrize('state',['running','uncertain','malformed'])
def test_existing_request_marker_guard_is_resource_wide_even_after_latest_advance(boundary,state):
    h=boundary;cancelled=h.followups.cancel(h.request['id'],by='phone')
    bound,plan=fresh_same_resource(h)
    newer=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='known-new-row')
    # Saved old protocol record with its exact canonical old aid/binding.
    marker=dict(version=1,id='a'*32,assessment_id=h.record['id'],binding_digest=h.record['binding_digest'],
        field=h.field['name'],state=state,started_at='saved-start',finished_at='saved-end')
    write_json(h.followups._request_path(h.request['id']),dict(cancelled,fill_mutation=marker))
    before=read_json(h.followups._request_path(newer['id']))
    with pytest.raises(Refused):h.followups.begin_native_fill_mutation(newer['id'],bound['id'],binding_digest=bound['binding_digest'],
        field=h.field['name'],observation=dict(version=1,binding_digest=bound['binding_digest']))
    assert read_json(h.followups._request_path(newer['id']))==before and not h.writes


@pytest.mark.parametrize('target',['request','plan','observation'])
def test_new_mutation_guard_reads_special_files_without_blocking(boundary,target):
    h=boundary
    path={'request':h.followups._request_path(h.request['id']),
          'plan':h.followups._path('plans',h.request['plan_id']+'.json'),
          'observation':h.owner.owner.path()}[target]
    path.unlink(missing_ok=True);os.mkfifo(path)
    bounded(lambda:h.followups.begin_native_fill_mutation(h.request['id'],h.record['id'],
        binding_digest=h.record['binding_digest'],field=h.field['name'],observation=h.observed))
    assert not h.writes


def test_journal_guard_filters_unrelated_records_before_owned_source_or_material_reads(boundary,monkeypatch):
    h=boundary;native=h.owner.native
    for i in range(3):
        saved=h.followups.read_assessment_record(h.record['id'])
        aid=h.followups.record_assessment(saved['source'],request='Unrelated native target '+str(i),by='phone',context=saved['assessment'])['id']
        native.bind(aid,dict(h.record['binding'],url='https://other.example.invalid/task/'+str(i)),by='phone')
        plan=native.preview_fill(aid)
        h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='other-native-'+str(i))
    for i in range(2):
        saved=h.followups.read_assessment_record(h.record['id'])['source']
        plan=reply_preview(h.followups,saved,content='Known local reply '+str(i))
        h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='other-mail-'+str(i))
    records=list(h.followups._path('requests').glob('*.json'));assert len(records)==6
    plan=h.followups.plan(h.request['plan_id']);counts=dict(status=0,plan=0,owned=0,observations=0)
    status,load,owned,read=Followups.status,Followups.plan,NativeAssessments.ownership,RegularReader.json
    def status_count(*args,**kwargs):counts['status']+=1;return status(*args,**kwargs)
    def plan_count(*args,**kwargs):counts['plan']+=1;return load(*args,**kwargs)
    def owned_count(owner,aid):counts['owned']+=1;assert aid==h.record['id'];return owned(owner,aid)
    def read_count(reader,path,*args,**kwargs):
        if path==h.owner.owner.path():counts['observations']+=1
        return read(reader,path,*args,**kwargs)
    def forbidden(*args,**kwargs):pytest.fail('The journal guard must not scan current profile/material/files.')
    monkeypatch.setattr(Followups,'status',status_count);monkeypatch.setattr(Followups,'plan',plan_count)
    monkeypatch.setattr(NativeAssessments,'ownership',owned_count);monkeypatch.setattr(RegularReader,'json',read_count)
    monkeypatch.setattr(NativeAssessments,'_facts',forbidden);monkeypatch.setattr(Followups,'known_facts',forbidden)
    with locked(h.followups._path()):h.followups._native_fill_guard(plan)
    assert counts==dict(status=7,plan=7,owned=1,observations=1),counts
    print('GUARD_RECORD_COUNTS',len(records),counts)


@pytest.mark.parametrize('negative',[False,True])
def test_whole_existing_toggle_writer_subcommands_share_one_private_mutation(boundary,negative):
    import json
    h=boundary
    h.field.update(type='select',write={'command':'toggle-options'},options=['Alpha','Beta','Gamma'],
        option_selectors={value:'#'+value for value in ('Alpha','Beta','Gamma')},value='Alpha')
    original=h.browser.runner;markers=[]
    def runner(argv):
        if len(argv)>6 and argv[6] in ('check','uncheck'):
            assert h.owner.uncertain and read_json(h.owner.owner.path())['io']['state']=='running'
            record=h.followups.status(h.request['id'])
            assert record['state']=='pending' and record['fill_mutation']['state']=='running'
            markers.append(record['fill_mutation']['id']);h.writes.append(deepcopy(argv))
            selected=set(h.field['value'].split('; ')) if h.field['value'] else set()
            option=argv[7][1:]
            if argv[6]=='check':selected.add(option)
            else:selected.discard(option)
            h.field['value']='; '.join(value for value in h.field['options'] if value in selected)
            return 'not-json' if negative and len(markers)==2 else json.dumps({'ok':True,'data':{}})
        return original(argv)
    h.browser.runner=runner
    if negative:
        with pytest.raises(Refused) as error:h.owner._write(h.field,'Beta; Gamma',h.observed,request_id=h.request['id'])
        assert error.value.code=='BROWSER_PROTOCOL' and len(markers)==2
        assert h.followups.status(h.request['id'])['state']=='uncertain' and h.owner.uncertain
    else:
        h.owner._write(h.field,'Beta; Gamma',h.observed,request_id=h.request['id'])
        assert len(markers)==3 and h.field['value']=='Beta; Gamma' and not h.owner.uncertain
        assert h.followups.status(h.request['id'])['fill_mutation']['state']=='verified'
    assert len(set(markers))==1


@pytest.mark.parametrize('value',[None,{},{'version':False},['running']])
def test_malformed_marker_does_not_become_an_absent_legacy_marker(boundary,value):
    h=boundary;record=h.followups.status(h.request['id']);record['fill_mutation']=value
    write_json(h.followups._request_path(h.request['id']),record)
    with pytest.raises(Refused):h.write()
    assert not h.writes and not h.owner.uncertain
    with pytest.raises(Refused):h.followups.cancel(h.request['id'],by='phone')


@pytest.mark.parametrize('damage',['native-envelope','native-marker','mail-target'])
def test_unassociable_unrelated_metadata_is_held_before_expensive_proof(boundary,monkeypatch,damage):
    h=boundary
    if damage=='mail-target':
        saved=h.followups.read_assessment_record(h.record['id'])['source']
        plan=reply_preview(h.followups,saved)
        row=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='mail-row')
    else:
        saved=h.followups.read_assessment_record(h.record['id'])
        aid=h.followups.record_assessment(saved['source'],request='Other native resource',by='phone',context=saved['assessment'])['id']
        h.owner.native.bind(aid,dict(h.record['binding'],url='https://other.example.invalid/task'),by='phone')
        plan=h.owner.native.preview_fill(aid)
        row=h.followups.request(plan['id'],by='phone',displayed_digest=plan['digest'],request_nonce='other-row')
    if damage=='native-marker':
        row['fill_mutation']=None
    else:
        body={k:deepcopy(v) for k,v in plan.items() if k not in ('id','digest')}
        body['target'].pop('assessment_id' if damage=='native-envelope' else 'thread_id')
        # Deliberately malformed private artifact with a valid content digest.
        saved=h.followups._persist_plan(body)
        row.update(plan_id=saved['id'],plan_digest=saved['digest'],target=saved['target'])
    write_json(h.followups._request_path(row['id']),row)
    with pytest.raises(Refused):h.followups.cancel(h.request['id'],by='phone')
    assert not h.writes


@pytest.mark.parametrize('stage',['grant','read'])
def test_pre_dispatch_refusal_preserves_zero_effect_and_absent_request_mutation(boundary,monkeypatch,stage):
    h=boundary
    def refused(*args,**kwargs):raise Refused('BROWSER_CONTEXT','Before actual dispatch.')
    monkeypatch.setattr(h.browser,'authorize_write' if stage=='grant' else 'read',refused)
    with pytest.raises(Refused) as error:h.write()
    assert error.value.code=='BROWSER_CONTEXT'
    assert 'fill_mutation' not in h.followups.status(h.request['id']) and 'io' not in h.observed
    assert not h.writes and not h.owner.uncertain


def test_bad_json_admission_is_typed_and_never_dispatches(boundary):
    h=boundary;h.followups._request_path(h.request['id']).write_text('not json')
    with pytest.raises(Refused) as error:h.write()
    assert error.value.code=='FOLLOWUP_OUTCOME_UNCERTAIN' and not h.writes and not h.owner.uncertain
