"""Engine-owned application authority for the shared native submission guard.

This module validates existing authority and consumes its last native boundary.
It cannot issue a request, claim work, create intent, click or confirm submission.
"""
from runtime import Refused, read_json


def resolve_final(browser, context, *, dry_run):
    """Resolve only built-in authority; caller data cannot install an authorizer."""
    if context is None and dry_run:
        return None
    if not isinstance(context, dict):
        raise Refused('CURRENT_REQUEST_REQUIRED', 'Only the current exact application request can submit.')
    if 'kind' in context and context['kind'] != 'application':
        raise Refused('FINAL_KIND', 'This native final target kind has no engine-owned capability.')
    return ApplicationFinalCapability(browser, context, dry_run=dry_run)


class ApplicationFinalCapability:
    """Delegate application checks to their existing owners, in their existing order."""
    def __init__(self, browser, context, *, dry_run):
        from current_requests import CurrentRequests
        from workflow import Workflow
        pid, request_id = context.get('posting_id'), context.get('current_request_id')
        if not pid or (browser.state or {}).get('posting_id') != pid:
            raise Refused('APPLICATION_CONTEXT', 'The request must own this application browser context.')
        self.browser, self.context, self.dry_run = browser, context, dry_run
        self.pid, self.request_id = pid, request_id
        self.owner = Workflow(browser.root, browser=browser, posting_id=pid)
        self.requests = CurrentRequests(browser.root)

    def _validate(self):
        self.requests.validate(self.owner, self.request_id, self.pid,
                               state='pending' if self.dry_run else 'claimed')

    def _gate(self):
        missing = self.owner.gate(self.pid, attempt_request=self.request_id if not self.dry_run else None)
        if missing:
            raise Refused('GATE', '; '.join(missing))

    def validate_context(self):
        self._validate()
        if self.context != self.owner.submit_context(self.pid, self.request_id):
            raise Refused('STALE_REQUEST', 'The authorized browser, answers, review or material changed.')
        if not self.dry_run:
            intent = read_json(self.owner.adir(self.pid) / 'submit-intent.json', {})
            if intent.get('current_request_id') != self.request_id or not intent.get('attempted_at'):
                raise Refused('CURRENT_REQUEST_REQUIRED', 'The engine must record this exact attempt before submission.')

    def validate_approved(self, approved):
        rows, prefix, url, contract = approved
        saved = self.owner.fill(self.pid)['steps'][-1]
        if (rows, prefix, url, contract) != (saved['rows'], saved.get('prefix'), saved['url'], saved):
            raise Refused('STALE_REQUEST', 'The guarded comparison must use the exact current application rows and terms.')
        from saved_file_fields import verify_rows
        verify_rows(self.owner, self.owner.record(self.pid), self.browser, self.owner.fill(self.pid)['rows'])

    def pre_execute(self, url):
        self._validate()
        filled = self.owner.fill(self.pid)
        self.owner.application_schema(self.owner.record(self.pid), url, saved=filled.get('schema'),
                                      compare=True, definition_url=filled['url'])
        self._validate()
        self._gate()

    def before_dispatch(self, browser_lease):
        self._validate()
        self._gate()
        if not self.dry_run:
            self.requests.begin_action(self.owner, self.request_id, self.pid, browser=browser_lease)
