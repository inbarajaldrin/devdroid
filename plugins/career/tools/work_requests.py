"""Execute one opaque current request through isolated workflows and the real queue."""
from pathlib import Path

from current_requests import CurrentRequests, consent_terms, fingerprint
from runtime import PERSON_BY, Refused, assert_writable, locked, now, read_json, slug, write_json
from worker_queue import WorkerQueue
from workspace import Workspace, application_dir
from work_request_store import WorkRequestStore

DONE = {'filled', 'submitted'}
RESTORE = {'NO_ACTIVE_FORM', 'TAB_MISSING', 'SESSION_LOST', 'BRIDGE_NOT_RUNNING'}


def execute_followup(root, request_id):
    """Route an already issued Followups request to its closed executor."""
    from followups import Followups
    followups = Followups(root)
    request = followups.status(request_id)
    plan = followups.plan(request['plan_id'])
    if plan['action'] in ('fill-assessment','submit-assessment'):
        from work_request_store import route_native_request
        return execute(root,route_native_request(root,request_id))
    return followups.execute(request_id)


def _attempted(root, record):
    intent = read_json(application_dir(root, record) / 'submit-intent.json', {})
    return bool((record.get('submission') or {}).get('attempted_at') or intent.get('attempted_at')
                or record.get('status') in ('applied', 'under_review', 'interview', 'offer', 'rejected', 'submission_unconfirmed'))


def _error(code):
    return dict(code=code, message='Inspect this application and its current request; execution is not retried.')


def _finish_pending(requests, request_id, pid, state):
    requests.finish(request_id,pid,state=state,only_pending=True)


def _fill(workflow, pid, receipt):
    before = fingerprint([workflow.fill(pid), workflow.review(pid)])
    completed = False
    try:
        result = workflow.dispatch('fill', pid)
        completed = True
        return result
    finally:
        # Observe before any one-tap box decision can resolve a question or flag.
        try:
            fill = workflow.fill(pid)
            review = workflow.review(pid)
            observed = bool(fill and fill.get('posting_id') == pid and review.get('fill_digest')
                            and (completed or before != fingerprint([fill, review])))
            import questions
            needed = bool(observed and any(row.get('missing') for row in fill.get('rows', [])))
            for question in questions.list_q(workflow.question_paths()):
                target = question.get('applies_to') or {}
                if ((question.get('posting_id') or target.get('posting_id')) == pid and
                        (target.get('form_question') or target.get('form_facts') or target.get('entry_fact'))):
                    # Answering or closing a requested fact cannot make this
                    # application retroactively require no personal input.
                    needed = True
            if observed or needed:
                flagged = any(flag.get('severity') in ('warn', 'block')
                    for box in review.get('boxes', []) for flag in box.get('flags', [])) if observed else False
                filled = bool(completed and observed and fill.get('complete') is True and review.get('coverage_complete') is True)
                from onboarding import record_learning, deliver_learning_offer
                record_learning(workflow.root, pid, needed_new_answers=needed, reviewer_flagged=flagged, filled=filled)
                receipt['learning'] = dict(recorded=True, needed_new_answers=needed, reviewer_flagged=flagged, filled=filled)
                receipt['learning']['offer'] = deliver_learning_offer(workflow) if filled else {'state':'not-complete'}
        except Exception as error:
            receipt['learning_error'] = _error(error.code if isinstance(error, Refused) else 'LEARNING_FAILED')


def _holds(workflow, pid, entry):
    """daily.holds, less the posting notes the person's one tap was shown with this application.

    A one-tap entry records the posting's notes (pay, deadline, authorization notes)
    from the screen that was tapped; those were covered by the tap. A note added later,
    and every other hold, still holds."""
    import daily
    # A two-tap submit entry records the notes shown with the approved preview (CurrentRequests.snapshot).
    covered = set((entry.get('tapped') or {}).get('notes') or entry.get('notes') or [])
    return [reason for reason in daily.holds(workflow, pid) if reason not in covered]


def _perform(workflow, application, *, action, current_request_id, cancel_event, directory,
             receipt_path=None, finish_pending=True, assessment_answers=None):
    pid = application['id']
    path = receipt_path or directory / 'applications' / (pid + '.json')
    requests = WorkRequestStore(directory.parents[2])
    native = requests.kind(current_request_id) == 'assessment'
    receipt = dict(id=pid, state='running', started_at=now(), phase='selection')
    write_json(path, receipt)
    context_valid = False
    try:
        from assessment_work import AssessmentWork
        owned_id = workflow.target_id if isinstance(workflow, AssessmentWork) else getattr(workflow, 'posting_id', None)
        if (owned_id != pid or Path(workflow.root).resolve() != directory.parents[2]
                or native != isinstance(workflow, AssessmentWork)):
            raise Refused('APPLICATION_CONTEXT', 'Each worker must own this workspace and application.')
        context_valid = True
        request = requests.selection(current_request_id, pid, intent=action)
        entry = request['applications'][pid]
        if (not native and _attempted(workflow.root, workflow.record(pid))) or entry.get('claimed_at'):
            raise Refused('ALREADY_ATTEMPTED', 'Inspect the existing application attempt.')
        if cancel_event.is_set():
            receipt.update(state='cancelled')
            if finish_pending: _finish_pending(requests, current_request_id, pid, 'cancelled')
        elif native:
            receipt['phase'] = action; write_json(path, receipt)
            receipt.update(workflow.perform(action, current_request_id, answers=assessment_answers, cancel_event=cancel_event))
            if finish_pending:
                requests.project(current_request_id, pid, receipt, browser=workflow.browser)
        elif action == 'fill':
            receipt['phase'] = 'fill'; write_json(path, receipt)
            _fill(workflow, pid, receipt)
            receipt.update(state='filled', status=workflow.record(pid)['status'], needs_preview=True)
            if finish_pending: _finish_pending(requests, current_request_id, pid, 'completed')
        else:
            if action == 'apply':
                # One tap. The tap (an `apply` request the person made now, naming this
                # application) is the only authority, and only if this fill leaves
                # nothing for the person. Every hold below leaves the application
                # filled and waiting: open questions in Questions, everything else
                # under Ready to send for the person's own decision.
                receipt['phase'] = 'fill'; write_json(path, receipt)
                _fill(workflow, pid, receipt)
                requests.selection(current_request_id, pid, intent='apply')
                import questions
                for question in questions.list_q(workflow.question_paths()):
                    target = question.get('posting_id') or (question.get('applies_to') or {}).get('posting_id')
                    if target == pid and (question.get('status') == 'open' or question.get('needs_reading')):
                        raise Refused('WORK_REQUEST_HOLD', 'A new question needs the person’s answer.')
                from review_policy import configuration
                policy = configuration(read_json(workflow.root / 'settings.json', {}))
                if policy['reviewer_flags'] and any(flag.get('severity') in ('warn', 'block') and flag.get('source') != 'workflow'
                       for box in workflow.review(pid).get('boxes', []) for flag in box.get('flags', [])):
                    raise Refused('WORK_REQUEST_HOLD', 'The application reviewer raised a flag.')
                # The tap approves no answer for the person. A box still pending
                # after the review (a proposed fact, a changed or removed box, a
                # grounding note, a long draft with no reviewer) needs the person.
                if any(box.get('state') != 'approved' or box.get('needs_apply')
                       for box in workflow.review(pid).get('boxes', [])):
                    raise Refused('WORK_REQUEST_HOLD', 'An answer needs the person’s decision before sending.')
                # Consents the tap did not cover: a box the agent ticked on its own
                # judgment (not from the person's answers or profile), consent terms
                # that differ from a proposed plan shown on the tap screen, and
                # material that changed after the tap.
                fill = workflow.fill(pid)
                if any(row.get('type') == 'checkbox' and row.get('value') == 'Yes' and row.get('source') == 'draft'
                       for row in fill.get('rows', [])):
                    raise Refused('WORK_REQUEST_HOLD', 'The agent ticked a box the person has not answered before.')
                tapped = entry.get('tapped') or {}
                if tapped.get('terms') is not None and tapped['terms'] != consent_terms(workflow.approval_content(fill)):
                    raise Refused('WORK_REQUEST_HOLD', 'The consent terms differ from the ones shown at the tap.')
                if tapped.get('material_digest') is not None and tapped['material_digest'] != workflow.material_digest(workflow.record(pid)):
                    raise Refused('WORK_REQUEST_HOLD', 'The profile or resume changed after the plan shown at the tap.')
                if _holds(workflow, pid, entry):
                    raise Refused('WORK_REQUEST_HOLD', 'Resolve the new application questions or review flags.')
                # Fix the exact filled and reviewed form this tap submits. Any later
                # change to the answers, the review or the material refuses below,
                # at the claim and inside the browser's final check.
                requests.bind(workflow, current_request_id, pid)
                workflow.dispatch('approve-submit', pid, by=request['by'],
                                  fill_digest=CurrentRequests.snapshot(workflow, pid)['fill_digest'])
            else:
                requests.validate(workflow, current_request_id, pid)
                try:
                    workflow.active(pid)
                except Refused as error:
                    if error.code not in RESTORE:
                        raise
                    receipt['phase'] = 'restore'; write_json(path, receipt)
                    workflow.dispatch('resume-approved', pid, fill_digest=entry['fill_digest'],
                                      review_digest=entry['review_digest'])
            requests.validate(workflow, current_request_id, pid)
            if _holds(workflow, pid, entry):
                raise Refused('WORK_REQUEST_HOLD', 'Resolve the application questions or review flags.')
            if cancel_event.is_set():
                raise Refused('WORK_REQUEST_CANCELLED', 'Execution was cancelled before submission.')
            receipt['phase'] = 'submit'; write_json(path, receipt)
            workflow.dispatch('submit', pid, current_request_id=current_request_id)
            outcome = workflow.record(pid)
            if (requests.read(current_request_id)['applications'][pid].get('state') != 'completed'
                    or outcome.get('status') != 'applied' or not outcome.get('submission', {}).get('confirmed_at')):
                raise Refused('WORK_REQUEST_OUTCOME', 'Submission has no confirmed completed outcome.')
            receipt.update(state='submitted', status=outcome['status'])
    except Exception as error:
        entry = requests.execution_entry(current_request_id, pid)
        uncertain = entry.get('state') in ('claimed', 'dispatching', 'uncertain') or bool(entry.get('claimed_at'))
        try:
            uncertain = uncertain or (context_valid and (workflow.uncertain if native else _attempted(workflow.root, workflow.record(pid))))
        except Exception:
            uncertain = uncertain or receipt['phase'] == 'submit'
        receipt.update(state='uncertain' if uncertain else 'held', error=_error(
            error.code if isinstance(error, Refused) else 'WORKER_FAILED'))
        if native and uncertain:
            requests.freeze_uncertain(current_request_id, pid, receipt)
        if finish_pending: _finish_pending(requests, current_request_id, pid, 'uncertain' if uncertain else 'held')
    receipt['finished_at'] = now()
    write_json(path, receipt)
    return receipt


def _complete(root, request, directory, receipt):
    previous_state, previous_applications = receipt.get('state'), receipt.get('applications')
    requests = WorkRequestStore(root)
    from worker_queue import company_reservations
    reservations = {row['scope']['application_id']:row for row in company_reservations(root)
                    if row['scope']['current_request_id'] == request['id']}
    applications = []
    for pid in request['applications']:
        item = read_json(directory / 'applications' / (pid + '.json'), dict(id=pid, state='pending'))
        if pid in reservations:
            reservation = reservations[pid]
            from company_work import CompanyWork
            company = CompanyWork(root).workers.receipt(reservation['scope']['dispatch_id'])
            if company['scope'] != reservation['scope']:
                raise Refused('WORKER_ADMISSION','The durable company receipt differs from its admission scope.')
            if company.get('verified') and (reservation['state'] == 'closed' or company['state'] == 'uncertain'):
                item = company['work_receipt']
            else:
                state = 'queued' if company['state'] in ('queued','completed') else 'uncertain'
                item = dict(id=pid,state=state,company_scope=company['scope'],error=_error(
                    'COMPANY_WORK_ACTIVE' if state=='queued' else 'COMPANY_OUTCOME_UNCERTAIN'))
            write_json(directory/'applications'/(pid+'.json'),item)
        if item.get('state') in ('running', 'pending'):
            entry = requests.read(request['id'])['applications'][pid]
            uncertain = item['state'] == 'running' or entry.get('state') in ('claimed', 'uncertain') or entry.get('claimed_at')
            item.update(state='uncertain' if uncertain else 'held',
                        finished_at=now(), error=_error('WORK_REQUEST_INTERRUPTED'))
            write_json(directory / 'applications' / (pid + '.json'), item)
            _finish_pending(requests, request['id'], pid, 'uncertain' if item['state'] == 'uncertain' else 'held')
        applications.append(item)
    states = {item['state'] for item in applications}
    state = ('running' if 'queued' in states else 'completed' if states <= DONE else 'uncertain' if 'uncertain' in states else
             'partial' if states & DONE else 'held')
    receipt.update(state=state, applications=applications)
    if state == 'running': receipt.pop('finished_at',None)
    elif state != previous_state or applications != previous_applications or not receipt.get('finished_at'):
        receipt['finished_at']=now()
    write_json(directory / 'receipt.json', receipt)
    return receipt


def execute(root, request_id, *, workflow_factory=None, queue=None, agent_runner=None):
    """Run once. queue is an optional WorkerQueue constructor, never an agent fallback.

    workflow_factory(application) must return Workflow(root, posting_id=id), with
    external adapters injected when needed. Repeated calls only read receipts;
    interrupted execution is retained without retrying any application. agent_runner
    may replace the stock /ask subprocess boundary, never completion verification.
    """
    root = Path(root).expanduser().resolve()
    assert_writable(root)
    requests = WorkRequestStore(root)
    request = requests.read(request_id)
    if request.get('by') not in PERSON_BY or request.get('intent') not in ('fill', 'submit', 'apply') or not request.get('applications'):
        raise Refused('CURRENT_REQUEST_REQUIRED', 'Execute a current named user request.')
    for pid in request['applications']:
        slug(pid)
    directory = requests.execution_directory(request_id)
    with locked(directory, blocking=False):
        try:
            saved = read_json(directory / 'receipt.json')
        except (OSError, ValueError) as error:
            raise Refused('WORK_REQUEST_RECEIPT', 'Inspect the unreadable execution receipt; do not repeat this request.') from error
        if saved is not None:
            if (not isinstance(saved, dict) or saved.get('version') != 1 or saved.get('request_id') != request_id
                    or saved.get('intent') != request['intent'] or (saved.get('state') != 'running' and
                    [item.get('id') for item in saved.get('applications', [])] != list(request['applications']))):
                raise Refused('WORK_REQUEST_RECEIPT', 'Inspect the invalid execution receipt; do not repeat this request.')
            from worker_queue import company_reservations
            reconcile = saved.get('state') == 'running' or (saved.get('state') == 'uncertain' and any(
                row['scope']['current_request_id'] == request_id for row in company_reservations(root)))
            return _complete(root, request, directory, saved) if reconcile else saved
        receipt = dict(version=1, request_id=request_id, intent=request['intent'], state='running', started_at=now())
        write_json(directory / 'receipt.json', receipt)
        from company_work import CompanyWork
        from integrations import Agents
        broker = CompanyWork(root,agents=Agents(read_json(root/'settings.json',{}),root=root,message_runner=agent_runner),
                             workflow_factory=workflow_factory)
        workspace = Workspace(root)
        applications = []
        for pid, entry in request['applications'].items():
            path = directory / 'applications' / (pid + '.json')
            attempted = False
            try:
                requests.selection(request_id, pid, intent=request['intent'])
                if requests.kind(request_id) == 'application':
                    source = workspace.data / 'postings' / (pid + '.json')
                    if not source.resolve().is_relative_to(workspace.root):
                        raise Refused('WORKSPACE_PATH', 'The posting must stay in this workspace.')
                    rec = read_json(source)
                    if not isinstance(rec, dict) or rec.get('id') != pid:
                        raise Refused('NOT_FOUND', 'No such posting.')
                    attempted = _attempted(root, rec)
                    if not isinstance(rec.get('site'), str) or not rec['site'].strip():
                        raise Refused('WORKER_APPLICATION', 'This application needs an explicit adapter site.')
                else:
                    attempted = bool(entry.get('execution_started_at'))
                if entry.get('claimed_at') or attempted:
                    raise Refused('ALREADY_ATTEMPTED', 'Inspect the existing attempt.')
                applications.append(broker.owned(request_id,pid,request['intent']))
            except (Refused, OSError, ValueError) as error:
                uncertain = entry.get('state') in ('claimed', 'uncertain') or bool(entry.get('claimed_at')) or attempted
                write_json(path, dict(id=pid, state='uncertain' if uncertain else 'held',
                    finished_at=now(), error=_error(error.code if isinstance(error, Refused) else 'WORKSPACE_RECORD')))
                _finish_pending(requests, request_id, pid, 'uncertain' if uncertain else 'held')
        if requests.kind(request_id) == 'assessment':
            from assessment_work import AssessmentWork
            original_factory = workflow_factory
            workflow_factory = ((lambda application: original_factory(dict(application, kind='assessment')))
                                if original_factory else (lambda application: AssessmentWork(root, application['id'])))
        elif workflow_factory is None:
            from workflow import Workflow
            workflow_factory = lambda application: Workflow(root, posting_id=application['id'])
        def callback(workflow, application, **kwargs):
            broker.bind(workflow, application['id'], kind=requests.kind(request_id))
            company = broker.dispatch(application,current_request_id=request_id,
                                              action=kwargs['action'])
            while True:
                if company.get('verified') and company['state'] != 'uncertain':
                    # Reconcile scheduling after a lost finish reply; no engine IO.
                    try:
                        return broker.finish(company['scope']['dispatch_id'],company['result'])['work_receipt']
                    except Refused as error:
                        if error.code != 'BUSY': raise
                if company['state'] in ('held','uncertain','cancelled'):
                    return dict(id=application['id'],state='uncertain',company_scope=company['scope'],
                                error=_error(company.get('error',{}).get('code','COMPANY_OUTCOME_UNCERTAIN')))
                if kwargs['cancel_event'].wait(.05):
                    return dict(id=application['id'],state='uncertain',company_scope=company['scope'],
                                error=_error('COMPANY_CANCELLATION_PENDING'))
                company = broker.workers.receipt(company['scope']['dispatch_id'])
        try:
            if applications:
                scheduler = (queue or WorkerQueue)(root, action_callback=callback, workflow_factory=workflow_factory)
                result = scheduler.run(applications, action=request['intent'], current_request_id=request_id)
                receipt['policy'] = result.get('policy')
                for item in result['applications']:
                    path = directory / 'applications' / (item['id'] + '.json')
                    if not path.exists() and item['state'] in ('failed', 'cancelled', 'held'):
                        write_json(path, dict(id=item['id'], state='cancelled' if item['state'] == 'cancelled' else 'held',
                            finished_at=now(), error=_error(item.get('error', {}).get('code', 'WORK_REQUEST_CANCELLED'))))
                        _finish_pending(requests, request_id, item['id'], 'cancelled' if item['state'] == 'cancelled' else 'held')
        except Exception as error:
            receipt['error'] = _error(error.code if isinstance(error, Refused) else 'WORKER_FAILED')
        except BaseException:
            _complete(root, request, directory, receipt)
            raise
        return _complete(root, request, directory, receipt)
