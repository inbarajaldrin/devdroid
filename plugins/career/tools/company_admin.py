"""Personal company-actor choices; these are not company-agent browser tools."""
from copy import deepcopy
from contextlib import ExitStack, contextmanager
from pathlib import Path

from company_work import CompanyWork
from current_requests import fingerprint
from runtime import PERSON_BY, Refused, RegularReader, locked, read_json, write_json
from workspace import company_gate
from worker_queue import company_reservations, close_company


class CompanyAdmin:
    def __init__(self, root, *, broker=None):
        self.root=Path(root).expanduser().resolve()
        self.broker=broker or CompanyWork(self.root)
        if self.broker.root!=self.root:
            raise Refused('COMPANY_SCOPE','Administrative choices belong to one workspace.')
        self.reader=RegularReader(self.root)

    def _recovery_read(self,path,default=None):
        try:return self.reader.json(path,default)
        except (OSError,ValueError,TypeError):
            raise Refused('COMPANY_RESULT_UNVERIFIED','Inspect malformed local recovery evidence without replaying work.') from None

    @contextmanager
    def _recovery_gate(self,dispatch_id):
        initial=self.broker.workers.receipt(dispatch_id,reader=self.reader)
        scope=initial['scope']
        native=self.broker.requests.kind(scope['current_request_id'])=='assessment'
        with ExitStack() as gates:
            if native:gates.enter_context(company_gate(self.root,scope['company_key']))
            gates.enter_context(locked(self.broker._attempt(dispatch_id,'initial').parent,blocking=False))
            if self.broker.workers.receipt(dispatch_id,reader=self.reader)['scope']!=scope:
                raise Refused('COMPANY_RESULT_STALE','The owned recovery scope changed while acquiring its gates.')
            yield

    def _native_recovery_idle(self,scope):
        from work_request_store import WorkRequestStore
        workers=self.broker.workers
        record=workers._read(workers._file('dispatches',scope['dispatch_id']),reader=self.reader)
        actor=workers._read(workers._file('companies',scope['company_key']),reader=self.reader)
        if (not record or record.get('scope')!=scope or record.get('version')!=2 or not actor
                or actor.get('active')!=scope['dispatch_id'] or record.get('actor_epoch')!=actor.get('epoch')
                or actor.get('company_key')!=scope['company_key']
                or actor.get('company_revision')!=scope['company_revision']):
            raise Refused('COMPANY_SCOPE_INACTIVE','This exact company and private actor epoch no longer own the historical result.')
        for row in company_reservations(self.root):
            if (row['state']=='active' and row['scope']['company_key']==scope['company_key']
                    and row['scope']!=scope):
                raise Refused('COMPANY_RECOVERY_ACTIVE','Reconcile the company’s other active work before this recovery.')
        requests=WorkRequestStore(self.root,reader=self.reader)
        for request_id,pid,action in requests.unsettled():
            if (request_id,pid,action)==(scope['current_request_id'],scope['application_id'],scope['action']):continue
            if requests.owned(request_id,pid,action)['company_key']==scope['company_key']:
                raise Refused('COMPANY_RECOVERY_ACTIVE','Resolve the company’s other unsettled request before this recovery.')

    def _idle(self, key):
        if any(row['state']=='active' and row['scope']['company_key']==key
               for row in company_reservations(self.root)):
            raise Refused('COMPANY_TRANSITION_ACTIVE','Reconcile the company’s actual work and reservation before transitioning.')
        requests=self.broker.requests
        for request_id,pid,action in requests.unsettled():
            if self.broker.owned(request_id,pid,action)['company_key']==key:
                raise Refused('COMPANY_TRANSITION_ACTIVE','Resolve the company’s unsettled current request before transitioning.')

    def transition_preview(self, company_key, *, choice):
        with company_gate(self.root,company_key):
            self._idle(company_key)
            return self.broker.workers.transition_preview(company_key,choice=choice)

    def _confirmation(self, plan, by, kind):
        if by not in PERSON_BY:
            raise Refused('PERSON_APPROVAL','Personally confirm this exact company choice.')
        record=dict(version=1,kind=kind,by=by,plan_digest=plan['digest'])
        identifier=fingerprint(record)
        path=self.broker._path('confirmations',identifier+'.json')
        read=self._recovery_read if kind=='company-recovery' else read_json
        previous=read(path)
        if previous is not None and previous!=record:
            raise Refused('COMPANY_TRANSITION_AUTHORITY','The saved personal confirmation changed.')
        if previous is None:write_json(path,record)
        if read(path)!=record:
            raise Refused('COMPANY_TRANSITION_AUTHORITY','The exact personal confirmation is unavailable.')
        return identifier

    def transition_apply(self, plan, *, by):
        if by not in PERSON_BY or not isinstance(plan,dict):
            raise Refused('PERSON_APPROVAL','Personally confirm the displayed company transition plan.')
        plan=deepcopy(plan)
        with company_gate(self.root,plan.get('company_key')):
            def authorize(shown):
                if shown!=plan:
                    raise Refused('COMPANY_TRANSITION_AUTHORITY','The transition differs from the displayed plan.')
                self._idle(shown['company_key'])
                identifier=self._confirmation(shown,by,'company-transition')
                return dict(version=1,kind='person-confirmed',plan_digest=shown['digest'],
                    company_key=shown['company_key'],choice=shown['choice'],authorization_id=identifier)
            return self.broker.workers.transition_apply(plan,authorize_transition=authorize)

    def _recovery_actual(self,scope,nonce):
        broker=self.broker
        if broker.requests.kind(scope['current_request_id'])=='assessment':
            try:
                self._native_recovery_idle(scope)
                return broker.assessment_recovery_evidence(scope,attempt_nonce=nonce)
            except (OSError,ValueError,TypeError,KeyError,AttributeError):
                raise Refused('COMPANY_RESULT_UNVERIFIED','Inspect malformed local recovery membership without replaying work.') from None
        from workflow import Workflow
        broker.reservation(scope)
        request=broker.requests.read(scope['current_request_id'])
        entry=request['applications'][scope['application_id']]
        latest=read_json(broker._path(scope['dispatch_id'],'latest.json'))
        if latest!={'nonce':nonce}:
            raise Refused('COMPANY_RESULT_STALE','The latest actual attempt changed after inspection.')
        attempt=read_json(broker._attempt(scope['dispatch_id'],nonce))
        if not isinstance(attempt,dict) or attempt.get('state') not in ('filled','submitted','held','cancelled'):
            raise Refused('COMPANY_RESULT_UNVERIFIED','Recovery requires an existing nonuncertain terminal engine receipt.')
        workflow=Workflow(self.root,posting_id=scope['application_id'])
        if attempt['state']=='filled':workflow.verified_materials(workflow.record(scope['application_id']))
        result={'attempt_nonce':nonce}
        verified=broker.verify_result(scope,result,workflow=workflow)
        if attempt['state']=='submitted':
            submitted=broker.submission_snapshot(workflow,scope)
            if (not entry.get('execution_started_at') or not entry.get('execution')
                    or (submitted['submission'] or {}).get('current_request_id')!=scope['current_request_id']
                    or attempt.get('submission_snapshot')!=submitted):
                raise Refused('COMPANY_RESULT_UNVERIFIED','No exact consumed final-action and confirmation proof matches the terminal receipt.')
        if read_json(self.root/'settings.json',{})!=workflow.settings:
            raise Refused('COMPANY_RESULT_STALE','Settings changed while verifying the historical result.')
        evidence=dict(attempt=fingerprint(attempt),request=fingerprint(request),settings=fingerprint(workflow.settings),
            latest_request=read_json(broker.requests.directory/'latest.json',{}).get(scope['application_id']),
            verified=fingerprint(verified))
        return evidence,result,verified,entry

    def _recovery_capture(self,dispatch_id):
        record=self.broker.workers.receipt(dispatch_id,reader=self.reader)
        if record.get('verified'):
            if record.get('error',{}).get('code')=='COMPANY_JOURNAL_CALLBACK':
                raise Refused('COMPANY_JOURNAL_CALLBACK','Inspect the recorded projection failure without replaying its callback.')
            raise Refused('COMPANY_RESULT_RECORDED','Inspect the actual result projection; do not replay its publication.')
        scope=record['scope']
        latest=self._recovery_read(self.broker._path(dispatch_id,'latest.json'))
        if not isinstance(latest,dict) or set(latest)!={'nonce'}:
            raise Refused('COMPANY_RESULT_UNVERIFIED','No latest actual engine attempt is available.')
        native=self.broker.requests.kind(scope['current_request_id'])=='assessment'
        owned=self.broker.owned(scope['current_request_id'],scope['application_id'],scope['action'],
            **({'reader':self.reader} if native else {}))
        if any(owned[key]!=scope[key] for key in ('company_key','company_revision','site')):
            raise Refused('COMPANY_SCOPE_STALE','The current record no longer belongs to this historical scope.')
        evidence,result,verified,entry=self._recovery_actual(scope,latest['nonce'])
        plan=dict(version=1,kind='company-recovery',root=str(self.root),dispatch_id=dispatch_id,
            company_key=scope['company_key'],nonce=latest['nonce'],state=verified['state'],
            scope_digest=fingerprint(scope),dispatch_digest=fingerprint(record),evidence_digest=fingerprint(evidence),
            request_state=entry['state'],current_request=evidence['latest_request']==scope['current_request_id'])
        if native:
            plan.update(target_kind='assessment',source_current_state=evidence['source_current_state'])
            if evidence['kind']=='native-assessment-cancellation':
                plan.update(reconciliation_kind=evidence['reconciliation_kind'],prior_work_state=evidence['prior_work_state'])
        plan['digest']=fingerprint(plan)
        return plan,scope,result,evidence

    def recovery_preview(self,dispatch_id):
        with self._recovery_gate(dispatch_id):
            return self._recovery_capture(dispatch_id)[0]

    def recovery_apply(self,plan,*,by):
        if by not in PERSON_BY or not isinstance(plan,dict) or plan.get('root')!=str(self.root):
            raise Refused('PERSON_APPROVAL','Personally confirm this exact historical result recovery.')
        if (type(plan.get('version')) is not int or plan['version']!=1 or plan.get('kind')!='company-recovery'
                or fingerprint({key:value for key,value in plan.items() if key!='digest'})!=plan.get('digest')):
            raise Refused('COMPANY_RESULT_STALE','Use the exact displayed historical recovery plan.')
        plan=deepcopy(plan);dispatch_id=plan.get('dispatch_id')
        with self._recovery_gate(dispatch_id):
            outcome_path=self.broker._path(dispatch_id,'recovery.json')
            outcome=self._recovery_read(outcome_path)
            if outcome is not None:
                if (not isinstance(outcome,dict) or set(outcome)!={'version','plan','receipt'} or outcome.get('version')!=1
                        or not isinstance(outcome.get('receipt'),dict) or outcome.get('plan')!=plan):
                    raise Refused('COMPANY_RESULT_STALE','A different recovery is already recorded; inspect it.')
                actual=self.broker.workers.receipt(dispatch_id,reader=self.reader)
                saved=outcome['receipt']
                if (not actual.get('verified') or actual.get('state') not in ('completed','held','cancelled')
                        or actual.get('error',{}).get('code')=='COMPANY_JOURNAL_CALLBACK'
                        or any(actual.get(key)!=saved.get(key) for key in ('scope','result','work_receipt'))):
                    raise Refused('COMPANY_RESULT_UNVERIFIED','The recorded recovery no longer matches actual result evidence.')
                close_company(self.root,actual['scope'])
                return deepcopy(saved)
            current,scope,result,evidence=self._recovery_capture(dispatch_id)
            if current!=plan:
                raise Refused('COMPANY_RESULT_STALE','The actual result, request or settings changed after preview.')
            self._confirmation(plan,by,'company-recovery')
            def verify(owned,submitted):
                if owned!=scope or submitted!=result:
                    raise Refused('COMPANY_RESULT_UNVERIFIED','Recovery must use its exact existing attempt and scope.')
                fresh,_,verified,_=self._recovery_actual(owned,plan['nonce'])
                if fresh!=evidence:
                    raise Refused('COMPANY_RESULT_STALE','The historical result evidence changed before publication.')
                return verified
            kwargs={'reader':self.reader} if self.broker.requests.kind(scope['current_request_id'])=='assessment' else {}
            receipt=self.broker.workers.recover_result(scope,result,verify_recovery=verify,**kwargs)
            write_json(outcome_path,dict(version=1,plan=plan,receipt=receipt))
            close_company(self.root,scope)
            return receipt
