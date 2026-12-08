"""Current person actions: exact preview, private request, immediate coordinator event."""
from copy import deepcopy

from current_requests import CurrentRequests, consent_terms, fingerprint
from runtime import PERSON_BY, Refused, locked, read_json, slug


def posting_notes(rec):
    """The run agent's notes on the posting (its summary flags: pay, deadline, authorization), as daily.holds
    lists them. They are shown with the tap or the approved preview and covered by it. A reviewer's
    posting warning (`preview_notes`) is not a note: it always holds until he resolves it."""
    return list(dict.fromkeys(str(value) for value in ((rec.get('summary_ai') or {}).get('flags') or [])))


def _person(by):
    if by not in PERSON_BY:
        raise Refused('CURRENT_REQUEST_REQUIRED', 'Make this current request in the app or personally in a terminal.')


def _ids(workflow, ids):
    if not isinstance(ids, list) or not ids or any(not isinstance(pid, str) for pid in ids):
        raise Refused('REQUEST_SELECTION', 'Name the selected applications.')
    ids = [slug(pid) for pid in ids]
    if len(set(ids)) != len(ids):
        raise Refused('REQUEST_SELECTION', 'Name each application once.')
    for pid in ids:
        workflow.record(pid)
    return ids


def _dispatcher(workflow, dispatcher):
    if dispatcher is not None:
        if not callable(dispatcher):
            raise Refused('COORDINATOR_DELIVERY', 'Configure an explicit action dispatcher.')
        return dispatcher
    from roles import RoleCatalog
    from orchestration import Orchestrator
    RoleCatalog(workflow.root).get('coordinator', require_ready=True)
    return Orchestrator(workflow.root).event


def preview(workflow, ids=None):
    """The seen token binds selected IDs, mode, material and any proposed content shown."""
    if ids is None:
        from batch import load
        ids = [item['id'] for item in load(workflow.root)['items']
               if workflow.record(item['id']).get('status') in ('new', 'enriched')]
        if not ids:
            return dict(mode=read_json(workflow.root / 'settings.json', {}).get('review_mode', 'two_tap'), items=[], seen=None)
    ids = _ids(workflow, ids)
    mode = read_json(workflow.root / 'settings.json', {}).get('review_mode', 'two_tap')
    if mode not in ('two_tap', 'one_tap'):
        raise Refused('REVIEW_MODE', 'Choose one_tap or two_tap in saved settings.')
    items = []
    for pid in ids:
        rec = workflow.record(pid)
        plan = read_json(workflow.adir(pid) / 'plan.json', {})
        content = plan.get('approved_content') if isinstance(plan, dict) else None
        material = workflow.material_digest(rec)
        concrete = (isinstance(content, dict) and content.get('complete') is True
                    and isinstance(content.get('rows'), list) and bool(content['rows'])
                    and all(isinstance(row, dict) and isinstance(row.get('name'), str) and row['name'].strip()
                            and 'value' in row for row in content['rows'])
                    and content.get('url') == ((rec.get('posting') or {}).get('apply_url') or rec.get('url'))
                    and plan.get('material_digest') == material)
        items.append(dict(id=pid, record=rec, approved_content=deepcopy(content) if concrete else None,
                          material_digest=material))
    shown = dict(mode=mode, items=items)
    return dict(shown, seen=fingerprint(shown))


def _deliver(workflow, request, event, dispatch):
    requests = CurrentRequests(workflow.root)
    ids = list(request['applications'])
    applications = []
    for pid in ids:
        rec = workflow.record(pid)
        applications.append(dict(id=pid, site=rec.get('site'),
            url=(rec.get('posting') or {}).get('apply_url') or rec.get('url')))
    payload = dict(ids=ids, applications=applications, intent=request['intent'])
    try:
        receipt = dispatch(event, payload, current_request_id=request['id'])
    except (Refused, OSError) as error:
        receipt = dict(ok=False, state='delivery_failed', error=dict(
            code=error.code if isinstance(error, Refused) else 'COORDINATOR_DELIVERY',
            message='Coordinator delivery was not confirmed. Inspect this request before retrying.'))
    if not isinstance(receipt, dict) or receipt.get('ok') is not True or receipt.get('state') != 'queued':
        for pid in ids:
            requests.finish(request['id'], pid, state='held', reason='Coordinator delivery was not confirmed')
        return dict(request_id=request['id'], applications=[dict(id=pid, state='held') for pid in ids],
                    state='delivery_failed', delivery=receipt)
    return dict(request_id=request['id'], applications=[dict(id=pid, state='queued') for pid in ids],
                state='queued', mode='one_tap' if request['intent'] == 'apply' else 'two_tap', delivery=receipt)


def today(workflow, ids, *, by='web', seen=None, dispatcher=None):
    """The Today or Home tap: the person's current request naming exactly these applications.

    Two taps: a `fill` request; it never submits. One tap (saved review_mode
    one_tap, and the tap sends the `seen` token of the one-tap screen it was made
    on): an `apply` request. That request is the only authority for an automatic
    submit, and only for these applications, each after its own fill passes the
    reviewer with nothing held (see work_requests._perform). Proposed answer
    previews (plan.json) are shown when they exist but are not needed and never
    become the content that is sent: what is sent is the filled and reviewed form.
    """
    _person(by)
    ids = _ids(workflow, ids)
    dispatch = _dispatcher(workflow, dispatcher)
    with locked(workflow.root / '.private/tap-actions', blocking=False):
        shown = preview(workflow, ids)
        if seen is not None and seen != shown['seen']:
            raise Refused('STALE_APPROVAL', 'Today changed. Reload the selected application plans.')
        for item in shown['items']:
            if item['record'].get('status') not in ('new', 'enriched', 'approved', 'skipped'):
                raise Refused('STATE', 'Use the application preview to submit a filled application.')
        one_tap = shown['mode'] == 'one_tap' and seen is not None
        requests = CurrentRequests(workflow.root)
        # What the tap covered for each application: the posting's own notes shown with it
        # (pay, deadline, authorization notes), and a proposed plan's consent terms and
        # material when a plan was shown. All of it is inside the seen token.
        applications = ([dict(id=item['id'], tapped=dict(notes=posting_notes(item['record']),
                              material_digest=item['material_digest'] if item['approved_content'] else None,
                              terms=consent_terms(item['approved_content']) if item['approved_content'] else None))
                         for item in shown['items']] if one_tap else [dict(id=pid) for pid in ids])
        request = requests.issue(workflow, applications, by=by, intent='apply' if one_tap else 'fill')
        try:
            for pid in ids:
                workflow.dispatch('pick', pid, decision='approved', by=by)
        except Exception:
            for pid in ids:
                requests.finish(request['id'], pid, state='cancelled', reason='Application selection did not complete')
            raise
        return _deliver(workflow, request, 'apply-request', dispatch)


def submit(workflow, items, batch_digest, *, by='web', dispatcher=None):
    _person(by)
    dispatch = _dispatcher(workflow, dispatcher)
    with locked(workflow.root / '.private/tap-actions', blocking=False):
        import daily
        approved = daily.approve(workflow, items, batch_digest, by=by)
        requests = CurrentRequests(workflow.root)
        snapshots = [requests.snapshot(workflow, pid) for pid in approved['approved']]
        request = requests.issue(workflow, snapshots, by=by, intent='submit')
        return _deliver(workflow, request, 'submit-request', dispatch)


def single(workflow, pid, fill_digest, *, seen=None, by='web', dispatcher=None):
    _person(by)
    _ids(workflow, [pid])
    dispatch = _dispatcher(workflow, dispatcher)
    with locked(workflow.root / '.private/tap-actions', blocking=False):
        doc = workflow.preview(pid)
        if not isinstance(fill_digest, str) or not fill_digest or doc.get('fill_digest') != fill_digest:
            raise Refused('STALE_APPROVAL', 'The application changed. Reload its preview.')
        if seen is not None and doc.get('seen') != seen:
            raise Refused('STALE_APPROVAL', 'The reviewed application changed. Reload its preview.')
        import daily
        shown = daily.preview(workflow, [pid])
        approved = daily.approve(workflow, [dict(id=pid, seen=shown['items'][0]['seen'])], shown['batch_digest'], by=by)
        requests = CurrentRequests(workflow.root)
        request = requests.issue(workflow, [requests.snapshot(workflow, approved['approved'][0])], by=by, intent='submit')
        return _deliver(workflow, request, 'submit-request', dispatch)
