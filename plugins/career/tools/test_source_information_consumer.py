"""Public policy DATA and real Workflow against a NON-NATIVE conditional model.

The component models the pending conditional API; it proves no DOM/CAS behavior.
"""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest
import yaml

import integrations
import questions
from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from site_adapters import OPENCLI_VERSION, SiteAdapters, resolver_descriptor
from test_site_companies import public_runtime
from test_source_information_policy import policy_program
from test_workflow import Browser, system
from workflow import digest

LABEL='Email Address'


class ConditionalModel(Browser,OpenCLIBrowser):
    """Python component model ONLY; not a native setter or CAS proof."""
    def __init__(self,root):
        Browser.__init__(self);self.root=root
        self.state=dict(handle='fixture',tab='owned-tab',account='demo',site='example',context='component',
                        origin=self.url,purpose='application',posting_id='job-one')
        self.fields=[dict(name=LABEL,id='actual-email-input',selector='#actual-email-input',type='email',
            required=True,value='',options=[],write={'command':'fill'},compare={'mode':'exact'})]
        self.source_aid='formField-emailAddress';self.page_changes={};self.before_conditional=None
        self.conditional=[];self.lost_ack=False;self.allowed=True
        self.on_read=None;self.reads=0
        self.runner=lambda argv:None  # Lease capture only; this model has no native command transport.

    def read(self):
        self.reads+=1
        if self.on_read:self.on_read(self.reads)
        page=Browser.read(self);page['safety_fields']=deepcopy(page['fields'])
        page['controls']=[deepcopy(page['submit_control'])];page['submission_terms']='Original terms'
        page['site_fields']=[dict(key=self.source_aid,aid=self.source_aid,aidNth=0,label=LABEL,widget='text',
            value=self.fields[0]['value'],required=True,options=[],refs={'input':{'sel':'#actual-email-input','nth':None,
                'facts':{'tag':'input','type':self.fields[0]['type'],'id':'actual-email-input'}}})]
        # Model only the existing reader's eight persisted semantic additions.
        rules=read_json(self.root/'answers/labels.json',{})
        for item in page['fields']:
            for key in ('scope','meaning','profile_key','disposition','resume','material_role','subject','value_map'):
                if key in rules.get(item['name'],{}):item[key]=deepcopy(rules[item['name']][key])
        page.update(deepcopy(self.page_changes));return page

    def fill(self,name,value,kind,*,only_if_empty=False):
        if not self.allowed:raise Refused('DENIED_SITE_GRANT','Component grant denied')
        if only_if_empty:
            self.conditional.append((name,value,kind))
            field=next(item for item in self.fields if item['name']==name);expected=field['value']
            if not isinstance(expected,str) or expected.strip():raise Refused('FIELD_NOT_EMPTY','Component nonblank value')
            if self.before_conditional:self.before_conditional()
            if field['value']!=expected:raise Refused('FIELD_NOT_EMPTY','Component expected-value mismatch')
        receipt=Browser.fill(self,name,value,kind)
        if self.lost_ack:raise Refused('ROOT_ACTION_FAILED','Component acknowledgement unknown')
        if only_if_empty:
            return dict(verified=True,locator=deepcopy(field['selector']),type=kind,value=field['value'])
        return receipt if receipt is not None else {'ok':True}


@pytest.fixture
def consumer(system,tmp_path,monkeypatch,public_runtime,policy_program):
    _,_,rendered=policy_program
    directory=Path.home()/'.opencli/clis/workday';directory.mkdir(parents=True)
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    descriptor={**rendered['field_resolver'],'version':2,'arguments':['--helper','resolve-field-policy'],
        'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}
    write_json(directory/'career.json',dict(version=1,opencli=OPENCLI_VERSION,site='workday',
        platform=dict(version=1,commands={},field_resolver=descriptor),
        companies={'answer-bindings':dict(version=1,commands={'detail':rendered['command']})}))
    (directory/'package.json').write_text('{"type":"module"}')
    calls=[];hooks={'after':None,'reply':None}
    def run(argv,**kwargs):
        calls.append(deepcopy(argv));result=subprocess.run(argv,text=True,capture_output=True,timeout=20)
        if result.returncode:
            error=json.loads(result.stderr);raise Refused(error['code'],error['error'])
        payload=json.loads(result.stdout)
        if argv[argv.index('--helper')+1]=='resolve-field-policy':
            if hooks['reply']:hooks['reply'](payload['data'])
            if hooks['after']:hooks['after']()
        return json.dumps(payload)
    monkeypatch.setattr(integrations,'run',run)
    system.browser=ConditionalModel(system.root)
    profile=system.profile();profile['contact'].update(email='profile@example.invalid',phone='+1 555 123 4567')
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    rec=system.record('job-one');rec['adapter']='workday';system.save(rec)
    system.browser.url=rec['url'];system.browser.state['origin']=rec['url']
    system.dispatch('pick','job-one',decision='approved');system.prepare_materials(system.record('job-one'))
    def fill():
        with monkeypatch.context() as patch:
            patch.setattr(system,'active',lambda pid:None)
            return system._fill_page(system.record('job-one'),system.browser.read(),rec['url'],None)
    return system,directory,calls,hooks,fill


@pytest.mark.parametrize('actual',['','   ','profile@example.invalid','other@example.invalid'])
def test_exact_raw_policy_conditional_write_or_retained_readback(consumer,actual):
    owner,_,calls,_,fill=consumer;owner.browser.fields[0]['value']=actual
    rows,_=fill();row=rows[0]
    policy_calls=[call for call in calls if call[call.index('--helper')+1]=='resolve-field-policy']
    assert len(policy_calls)==1
    sent=json.loads(policy_calls[0][policy_calls[0].index('--input')+1])['field']
    snapshot=json.loads(policy_calls[0][policy_calls[0].index('--context')+1])
    assert sent==snapshot['fields'][0] and 'meaning' not in sent
    policy=row['source_information']['response']['write_policy']
    assert policy['spec']['only_if_empty'] is True and row['wanted']=='profile@example.invalid'
    if not actual.strip():
        assert owner.browser.conditional==[(LABEL,'profile@example.invalid','email')]
        assert owner.browser.writes==[(LABEL,'profile@example.invalid','email')] and row['verified']
    else:
        assert not owner.browser.writes and not owner.browser.conditional
        assert row['value']==actual and row['verified']==(actual==row['wanted'])
    if actual=='other@example.invalid':
        assert row['missing'] and row['profile_key'] is None and 'unexplained' in row['source']
        owner.missing_questions(owner.record('job-one'),[row])
        assert any(q['applies_to'].get('form_question')==LABEL for q in questions.list_q(owner.question_paths(),'open'))
    assert not owner.browser.clicks
    changed=deepcopy(row);changed['source_information']['response']['write_policy']['spec']['note']='Changed policy'
    assert digest(changed)!=digest(row)


def test_missing_profile_preserves_nonblank_unsourced_value_and_asks(consumer):
    owner,_,_,_,fill=consumer;profile=owner.profile();profile['contact'].pop('email')
    (owner.root/'profile.yml').write_text(yaml.safe_dump(profile));owner.browser.fields[0]['value']='existing@example.invalid'
    rows,_=fill();row=rows[0]
    assert row['value']=='existing@example.invalid' and row['missing'] and not row['verified']
    assert row['wanted'] is None and not owner.browser.writes


def test_actual_questions_reply_suppresses_source_policy_on_requested_resume(consumer):
    owner,_,calls,_,fill=consumer;owner.browser.fields[0]['value']='other@example.invalid'
    rows,_=fill();owner.missing_questions(owner.record('job-one'),[rows[0]])
    q=next(q for q in questions.list_q(owner.question_paths(),'open') if q['applies_to'].get('form_question')==LABEL)
    questions.answer(owner.question_paths(),q['id'],'person-chosen@example.invalid',by='phone')
    owner.prepare_materials(owner.record('job-one'))  # The public fill entrance refreshes record-scoped material too.
    calls.clear();rows,_=fill()
    assert not calls and rows[0]['value']=='person-chosen@example.invalid' and rows[0]['verified']
    assert 'source_information' not in rows[0] and not owner.browser.conditional


def test_policy_metadata_remains_in_existing_whole_fill_review_and_request_digests(consumer):
    from current_requests import CurrentRequests
    owner,_,_,_,fill=consumer;rows,page=fill()
    captured=dict(posting_id='job-one',rows=rows,complete=True,url=page['url'])
    write_json(owner.adir('job-one')/'form_fill.json',captured)
    review=dict(fill_digest=digest(captured),boxes=deepcopy(rows))
    write_json(owner.adir('job-one')/'review.json',review)
    before=CurrentRequests.snapshot(owner,'job-one')
    captured['rows'][0]['source_information']['response']['write_policy']['spec']['note']='Changed raw policy'
    review['boxes'][0]=deepcopy(captured['rows'][0])
    write_json(owner.adir('job-one')/'form_fill.json',captured);write_json(owner.adir('job-one')/'review.json',review)
    after=CurrentRequests.snapshot(owner,'job-one')
    assert before['fill_digest']!=after['fill_digest'] and before['review_digest']!=after['review_digest']
    assert before['approved_content']==after['approved_content']  # Existing projection is intentionally unchanged.


@pytest.mark.parametrize('mode',['mapping','person','cache','ask-each','prior','human','file','observed-map'])
def test_explicit_person_choices_suppress_v2_policy(consumer,mode):
    owner,_,calls,_,fill=consumer;field=owner.browser.fields[0]
    if mode=='mapping':write_json(owner.answer_path('labels.json',write=True),{LABEL:dict(disposition='profile',profile_key='contact.email')})
    elif mode=='person':owner.remember_answer('job-one',LABEL,'person-choice@example.invalid','phone',field=field)
    elif mode in ('cache','ask-each'):
        classified=owner.classify(field,owner.material(owner.record('job-one')))
        key=owner.cache_key(classified,owner.record('job-one'),personal=True)
        write_json(owner.answer_path('saved.json',write=True),{key:dict(value='Ask me every time' if mode=='ask-each' else 'cached@example.invalid',personal=True)})
    elif mode=='prior':write_json(owner.adir('job-one')/'review.json',dict(fill_digest='component prior review',boxes=[dict(name=LABEL,value='edited@example.invalid',source='user edit',options=[])]))
    elif mode=='human':field.update(human_completed=True,value='human@example.invalid')
    elif mode=='observed-map':
        write_json(owner.answer_path('labels.json',write=True),{LABEL:dict(origin='classifier',disposition='profile',profile_key='contact.email')})
        field['value_map']={'profile@example.invalid':'mapped@example.invalid'}
    else:
        field.update(name='Resume',type='file',write={'command':'upload'},material_role='resume',resume=True)
    rows,_=fill()
    assert not calls and 'source_information' not in rows[0]


def test_credential_and_explicit_human_only_fields_never_query_policy(consumer):
    owner,_,calls,_,fill=consumer
    owner.browser.fields[0]['type']='password'
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='SENSITIVE_FIELD' and not calls and not owner.browser.writes
    owner.browser.fields[0].update(type='email',human_only=True)
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='SENSITIVE_FIELD' and not calls and not owner.browser.writes


def test_component_grant_refusal_propagates_without_retry(consumer):
    owner,_,_,hooks,fill=consumer
    hooks['after']=lambda:setattr(owner.browser,'allowed',False)
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='DENIED_SITE_GRANT' and not owner.browser.writes and not owner.browser.conditional


@pytest.mark.parametrize('change,code',[
    ('terms','FORM_CHANGED'),('site-fields','FORM_CHANGED'),('safety','FORM_CHANGED'),
    ('unknown','FORM_UNREADABLE'),('auth','HUMAN_SIGN_IN'),('lease','IDENTITY_OR_PAGE'),
    ('profile','MATERIAL_CHANGED'),('record','MATERIAL_CHANGED'),('helper','ADAPTER_RESOLVER_CHANGED'),
    ('person','PERSONAL_ANSWER_CHANGED'),('late-value','FORM_CHANGED'),('semantic','FORM_CHANGED')])
def test_helper_drift_holds_before_any_write(consumer,change,code):
    owner,directory,calls,hooks,fill=consumer
    def mutate():
        if change=='terms':owner.browser.page_changes['submission_terms']='Late terms'
        elif change=='site-fields':owner.browser.source_aid='formField-other'
        elif change=='safety':owner.browser.page_changes['safety_fields']=[]
        elif change=='unknown':owner.browser.page_changes['unreadable']=['Uninspected new control']
        elif change=='auth':owner.browser.blocked=True
        elif change=='lease':owner.browser.state['tab']='other-tab'
        elif change=='profile':
            profile=owner.profile();profile['contact']['email']='late@example.invalid';(owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
        elif change=='record':
            rec=owner.record('job-one');rec['description']='Changed source';owner.save(rec)
        elif change=='helper':(directory/'bound-answers.py').write_text('# Changed helper')
        elif change=='person':owner.remember_answer('job-one',LABEL,'new-person@example.invalid','phone',field=owner.browser.fields[0])
        elif change=='semantic':
            fields=deepcopy(owner.browser.fields);fields[0]['meaning']='Different present meaning'
            owner.browser.page_changes['fields']=fields
        else:owner.browser.fields[0]['value']='late@example.invalid'
    hooks['after']=mutate
    with pytest.raises(Refused) as error:fill()
    assert error.value.code==code
    assert calls and not owner.browser.writes and not owner.browser.conditional


def test_late_conditional_value_and_unknown_ack_model_never_retry(consumer):
    owner,_,_,_,fill=consumer
    owner.browser.before_conditional=lambda:owner.browser.fields[0].update(value='race@example.invalid')
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='FIELD_NOT_EMPTY' and len(owner.browser.conditional)==1 and not owner.browser.writes
    owner.browser.before_conditional=None;owner.browser.fields[0]['value']='';owner.browser.lost_ack=True
    with pytest.raises(Refused) as error:fill()
    assert error.value.code=='ROOT_ACTION_FAILED' and len(owner.browser.writes)==1


@pytest.mark.parametrize('change,code',[
    ('value-only',None),('identity','FORM_CHANGED'),('terms','FORM_CHANGED'),
    ('source-ref','FORM_CHANGED'),('source-fact','FORM_CHANGED'),('safety','FORM_CHANGED'),
    ('control','FORM_CHANGED'),('other-field','FORM_CHANGED'),('profile','MATERIAL_CHANGED'),
    ('person','PERSONAL_ANSWER_CHANGED'),('record','MATERIAL_CHANGED'),('lease','IDENTITY_OR_PAGE'),
    ('helper','ADAPTER_RESOLVER_CHANGED'),('ack-locator','READBACK_MISMATCH'),
    ('ack-type','READBACK_MISMATCH'),('ack-value','READBACK_MISMATCH'),('ack-verified','READBACK_MISMATCH')])
def test_postwrite_effect_keeps_the_entire_frozen_contract(consumer,change,code):
    owner,directory,_,_,fill=consumer;browser=owner.browser;write=browser.fill;receipts=[]
    if change=='other-field':
        browser.fields.append(dict(name='Other email',selector='#other-email',type='email',value='untouched',
            required=False,options=[],write={'command':'fill'},compare={'mode':'exact'}))
    def write_then_change(name,value,kind,*,only_if_empty=False):
        receipt=write(name,value,kind,only_if_empty=only_if_empty)
        assert only_if_empty and receipt['verified'] is True
        receipts.append(deepcopy(receipt))
        if change=='identity':browser.fields[0].update(id='replacement',selector='#replacement')
        elif change=='terms':browser.page_changes['submission_terms']='Changed after write'
        elif change in ('source-ref','source-fact','safety','control'):
            page=browser.read()
            if change=='source-ref':page['site_fields'][0]['refs']['input']['facts']['id']='different-source-input'
            elif change=='source-fact':page['site_fields'][0]['unaccounted_fact']='New source fact'
            elif change=='safety':page['safety_fields'][0]['unaccounted_fact']='New native fact'
            else:page['controls'][0]['enabled']=False
            for key in ('site_fields','safety_fields','controls'):browser.page_changes[key]=page[key]
        elif change=='other-field':browser.fields[1]['value']='unwanted collateral edit'
        elif change=='profile':
            profile=owner.profile();profile['contact']['email']='changed@example.invalid'
            (owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
        elif change=='person':owner.remember_answer('job-one',LABEL,'person-after-write@example.invalid','phone',field=browser.fields[0])
        elif change=='record':
            rec=owner.record('job-one');rec['description']='Changed after write';owner.save(rec)
        elif change=='lease':browser.state['tab']='changed-after-write'
        elif change=='helper':(directory/'bound-answers.py').write_text('# changed after write')
        elif change.startswith('ack-'):
            key=change.removeprefix('ack-');receipt[key]=False if key=='verified' else 'wrong'
        return receipt
    browser.fill=write_then_change
    if code:
        with pytest.raises(Refused) as error:fill()
        assert error.value.code==code
    else:
        rows,_=fill()
        assert rows[0]['verified'] and rows[0]['source_information']['write_receipt']==receipts[0]
    assert len(receipts)==1 and len(browser.conditional)==1
    assert browser.writes==[(LABEL,'profile@example.invalid','email')] and not browser.clicks


@pytest.mark.parametrize('change,code',[
    ('terms','FORM_CHANGED'),('identity','FORM_CHANGED'),('person','PERSONAL_ANSWER_CHANGED'),
    ('lease','IDENTITY_OR_PAGE'),('helper','ADAPTER_RESOLVER_CHANGED')])
def test_final_read_cannot_replace_the_checked_source_frame(consumer,change,code):
    owner,directory,_,_,fill=consumer;browser=owner.browser
    def mutate(number):
        if number!=5:return  # Initial/helper/prewrite/postwrite/final reads.
        if change=='terms':browser.page_changes['submission_terms']='Changed at final read'
        elif change=='identity':browser.fields[0].update(id='late-replacement',selector='#late-replacement')
        elif change=='person':owner.remember_answer('job-one',LABEL,'late-person@example.invalid','phone',field=browser.fields[0])
        elif change=='lease':browser.state['tab']='changed-at-final-read'
        else:(directory/'bound-answers.py').write_text('# changed at final read')
    browser.on_read=mutate
    with pytest.raises(Refused) as error:fill()
    assert error.value.code==code
    assert browser.writes==[(LABEL,'profile@example.invalid','email')] and len(browser.conditional)==1


@pytest.mark.parametrize('mode',['simple','source-mirror','compound','compound-mirror','collateral'])
def test_mixed_person_write_keeps_source_frame_and_accounts_only_exact_plaintext(consumer,monkeypatch,mode):
    owner,_,calls,_,fill=consumer;browser=owner.browser
    other=dict(name='Alternate email',id='other-email',selector='#other-email',type='email',value='',required=True,
               options=[],write={'command':'fill'},compare={'mode':'exact'})
    if mode=='compound':other['write']={'command':'type'}
    browser.fields.append(other)
    profile=owner.profile();profile['contact']['other_email']='chosen-other@example.invalid'
    (owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
    write_json(owner.answer_path('labels.json',write=True),{'Alternate email':dict(origin='person',
        disposition='profile',profile_key='contact.other_email')})
    original_read=ConditionalModel.read
    def read(view):
        page=original_read(view)
        if mode in ('source-mirror','compound-mirror'):
            refs={'input':{'sel':'#other-email','nth':None,'facts':{'tag':'input','type':'email'}}}
            if mode=='compound-mirror':refs['other']={'sel':'#unproved-control','nth':None}
            page['site_fields'].append(dict(aid='observed-other',value=view.fields[1]['value'],refs=refs))
        return page
    monkeypatch.setattr(ConditionalModel,'read',read)
    write=ConditionalModel.fill
    def fill_effect(view,name,value,kind,*,only_if_empty=False):
        receipt=write(view,name,value,kind,only_if_empty=only_if_empty)
        if name=='Alternate email' and mode=='collateral':view.page_changes['submission_terms']='Changed by mixed write'
        return receipt
    monkeypatch.setattr(ConditionalModel,'fill',fill_effect)
    if mode in ('compound','compound-mirror','collateral'):
        with pytest.raises(Refused) as error:fill()
        assert error.value.code=={'compound':'ADAPTER_INFORMATION_UNSUPPORTED',
            'compound-mirror':'ADAPTER_CONTEXT_REQUIRED','collateral':'FORM_CHANGED'}[mode]
    else:
        rows,_=fill()
        assert all(row['verified'] for row in rows)
        assert rows[1]['value']=='chosen-other@example.invalid' and 'source_information' not in rows[1]
    if mode=='compound-mirror':
        # The strict public DATA ownership gate refuses the unobserved extra
        # reference before even the first source write; keep that earlier gate.
        assert not browser.writes and not browser.conditional
        return
    expected=[(LABEL,'profile@example.invalid','email')]
    if mode not in ('compound','compound-mirror'):expected.append(('Alternate email','chosen-other@example.invalid','email'))
    assert browser.writes==expected and len(browser.conditional)==1
    policy=[call for call in calls if call[call.index('--helper')+1]=='resolve-field-policy']
    assert len(policy)==1 and json.loads(policy[0][policy[0].index('--input')+1])['field']['name']==LABEL


@pytest.mark.parametrize('mode',['value-only','terms','lease','capture-drift'])
def test_unconditional_source_text_uses_one_captured_view_for_fill_and_readback(consumer,monkeypatch,mode):
    owner,_,_,_,fill=consumer;browser=owner.browser
    browser.source_aid='formField-legalName--firstName';browser.fields[0]['type']='text'
    profile=owner.profile();profile['name']={'first_name':'Chosen First'}
    (owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
    observed=[];write=ConditionalModel.fill;read=ConditionalModel.read
    def captured_write(view,name,value,kind,*,only_if_empty=False):
        assert view is not browser and not only_if_empty
        observed.append(('write',view.state['tab']))
        result=write(view,name,value,kind,only_if_empty=only_if_empty)
        if mode=='terms':view.page_changes['submission_terms']='Changed after unconditional write'
        elif mode=='lease':browser.state['tab']='foreign-parent-tab'
        return result
    def captured_read(view):
        if view is not browser:observed.append(('read',view.state['tab']))
        return read(view)
    monkeypatch.setattr(ConditionalModel,'fill',captured_write)
    monkeypatch.setattr(ConditionalModel,'read',captured_read)
    if mode=='capture-drift':
        capture=browser._lease_view
        def changed_capture():
            browser.state['tab']='foreign-at-capture'
            return capture()
        monkeypatch.setattr(browser,'_lease_view',changed_capture)
    if mode=='value-only':
        rows,_=fill()
        assert rows[0]['verified'] and rows[0]['wanted']=='Chosen First'
        assert ('read','owned-tab') in observed
    else:
        with pytest.raises(Refused) as error:fill()
        assert error.value.code==('FORM_CHANGED' if mode=='terms' else 'IDENTITY_OR_PAGE')
    if mode=='capture-drift':
        assert not observed and not browser.writes and not browser.conditional
        return
    assert observed[0]==('write','owned-tab') and all(tab=='owned-tab' for _,tab in observed)
    assert browser.writes==[(LABEL,'Chosen First','text')] and not browser.conditional


@pytest.mark.parametrize('change',['person','lease'])
def test_late_read_changes_are_rechecked_immediately_before_write(consumer,change):
    owner,_,_,_,fill=consumer;owner.browser.reads=0
    def mutate(number):
        if number!=3:return
        if change=='person':owner.remember_answer('job-one',LABEL,'late-person@example.invalid','phone',field=owner.browser.fields[0])
        else:owner.browser.state['tab']='late-tab'
    owner.browser.on_read=mutate
    with pytest.raises(Refused) as error:fill()
    assert error.value.code==('PERSONAL_ANSWER_CHANGED' if change=='person' else 'IDENTITY_OR_PAGE')
    assert not owner.browser.writes and not owner.browser.conditional


@pytest.mark.parametrize('change',['cascade','type-command','nontext','choice','compound','tamper-spec','missing-spec'])
def test_unproved_policy_or_writer_never_falls_back(consumer,change):
    owner,_,_,hooks,fill=consumer;field=owner.browser.fields[0]
    if change=='cascade':owner.browser.source_aid='formField-source'
    elif change=='type-command':field['write']={'command':'type'}
    elif change=='nontext':field['type']='select'
    elif change=='choice':field['choice']={'requires_search':True}
    elif change=='compound':field['write']['parts']=[{'selector':'#other'}]
    else:
        def mutate(data):
            if change=='missing-spec':data.pop('write_policy')
            else:data['write_policy']['spec']['only_if_empty']='true'
        hooks['reply']=mutate
    # The source cascade has a known value, so it cannot degrade to flat text.
    profile=owner.profile();profile['answers']={'how_heard':'Careers'};(owner.root/'profile.yml').write_text(yaml.safe_dump(profile))
    with pytest.raises(Refused) as error:fill()
    assert error.value.code in ('ADAPTER_INFORMATION_UNSUPPORTED','ADAPTER_INFORMATION_RECEIPT')
    assert not owner.browser.writes


@pytest.mark.parametrize('technical_checkpoint',[False,True])
def test_source_confirmation_stays_questions_without_selecting_default_phone_type(consumer,technical_checkpoint):
    owner,_,_,_,fill=consumer;owner.browser.source_aid='formField-phoneType'
    owner.browser.fields[0].update(type='combobox',write={'command':'inspect-choice'},choice={'requires_search':False})
    if technical_checkpoint:
        write_json(owner.adir('job-one')/'plan.json',dict(material_digest=owner.material_digest(owner.record('job-one')),
            rows=[dict(name=LABEL,value='Mobile',source='adapter data',missing=False)]))
    rows,_=fill();row=rows[0]
    assert row['missing'] and row['wanted']=='Mobile' and not owner.browser.writes
    assert row['source_information']['response']['write_policy']['spec']['confirm'] is True


@pytest.mark.parametrize('kind,args',[(None,['--helper','resolve-field-policy']),('entry_resolver',['--helper','resolve-field-policy']),
    ('field_resolver',['--helper','resolve-field']),('field_resolver',['--helper','resolve-field-policy','--extra'])])
def test_v2_descriptor_is_field_only_and_exact(tmp_path,kind,args):
    path=tmp_path/'helper.py';path.write_text('DATA only')
    desc=dict(version=2,company='answer-bindings',arguments=args,files={'helper.py':hashlib.sha256(path.read_bytes()).hexdigest()})
    with pytest.raises(Refused) as error:resolver_descriptor(tmp_path,desc,kind=kind)
    assert error.value.code=='ADAPTER_RESOLVER_FORMAT'
