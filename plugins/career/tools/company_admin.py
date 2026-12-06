"""Personal company-actor choices; these are not company-agent browser tools."""
from copy import deepcopy
from pathlib import Path

from company_work import CompanyWork
from current_requests import fingerprint
from runtime import PERSON_BY, Refused, read_json, write_json
from workspace import company_gate
from worker_queue import company_reservations


class CompanyAdmin:
    def __init__(self, root, *, broker=None):
        self.root=Path(root).expanduser().resolve()
        self.broker=broker or CompanyWork(self.root)
        if self.broker.root!=self.root:
            raise Refused('COMPANY_SCOPE','Administrative choices belong to one workspace.')

    def _idle(self, key):
        if any(row['state']=='active' and row['scope']['company_key']==key
               for row in company_reservations(self.root)):
            raise Refused('COMPANY_TRANSITION_ACTIVE','Reconcile the company’s actual work and reservation before transitioning.')
        requests=self.broker.requests
        for pid,request_id in read_json(requests.directory/'latest.json',{}).items():
            request=requests.read(request_id)
            if request['applications'].get(pid,{}).get('state') not in ('pending','claimed','uncertain'):
                continue
            if self.broker.owned(request_id,pid,request['intent'])['company_key']==key:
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
        previous=read_json(path)
        if previous is not None and previous!=record:
            raise Refused('COMPANY_TRANSITION_AUTHORITY','The saved personal confirmation changed.')
        if previous is None:write_json(path,record)
        if read_json(path)!=record:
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
