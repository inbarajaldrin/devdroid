#!/usr/bin/env python3
"""Produce requested answer previews from an observed schema, without visiting a site."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit, urlunsplit

from field_policy import upload_field
from runtime import HOME, Refused, assert_writable, locked, now, read_json, slug, write_json
from workflow import Workflow, digest


class PlanningBrowser:
    """An in-memory control adapter. Its read-back is never live verification."""
    def __init__(self, page):
        self.page = deepcopy(page)
        self.page.update(planning=True, identity_verified=False)

    def read(self):
        return deepcopy(self.page)

    def fill(self, name, value, kind):
        fields = [field for field in self.page['fields'] if field['name'] == name]
        if len(fields) != 1:
            raise Refused('FIELD_CONTRACT', 'The planning schema needs an exact unique control name.')
        field = fields[0]
        if upload_field(field):
            raw = Path(value).read_bytes()
            field.update(value=Path(value).name, sha256=hashlib.sha256(raw).hexdigest())
            return dict(name=field['value'], sha256=field['sha256'])
        field['value'] = value

    def open(self, *args, **kwargs):
        raise Refused('PROPOSAL_READ_ONLY', 'A proposal never opens a browser or visits a site.')

    def submit(self, *args, **kwargs):
        raise Refused('PROPOSAL_READ_ONLY', 'A proposal cannot submit an application.')


class PlanningWorkflow(Workflow):
    """Use the real value engine with scratch application artifacts and memory read-back."""
    def __init__(self, workflow, pid, directory):
        # Keep the real profile, saved answers, wording, chosen agents and material policy.
        super().__init__(workflow.root, browser=PlanningBrowser({'fields': []}),
                         agents=workflow.agents, text=workflow.text, posting_id=pid)
        self.directory = Path(directory)
        self.artifact_prefix = workflow.artifact(pid)
        self.material_owner = workflow

    def verified_materials(self, rec, *, roles=None):
        return self.material_owner.verified_materials(rec, roles=roles)

    def adir(self, pid):
        if pid != self.posting_id:
            raise Refused('APPLICATION_CONTEXT', 'This planner owns only its requested application.')
        return self.directory

    def artifact(self, pid, name=''):
        if pid != self.posting_id:
            raise Refused('APPLICATION_CONTEXT', 'This planner owns only its requested application.')
        return str(Path(self.artifact_prefix) / name)

    def page(self, page, url, **kwargs):
        if not isinstance(page, dict) or page.get('planning') is not True or page.get('identity_verified') is not False:
            raise Refused('PROPOSAL_SCHEMA', 'Planning validates an observed schema, not a live page identity.')
        # The selector already validated the template's recorded identity and complete
        # read-back. This private copy lets the core validate its field/control schema.
        return super().page(dict(page, identity_verified=True), url, **kwargs)

    def verify(self, rows, fields):
        # Reuse the core's exact structural/value checks on a copy. Do not attest to
        # live read-back on the real rows or publish a synthetic form_fill.json.
        super().verify(deepcopy(rows), fields)
        for row in rows:
            row.update(verified=False, status='planned', verification='memory-only')


def _url(rec):
    return (rec.get('posting') or {}).get('apply_url') or rec.get('url')


def _layer(workflow, rec):
    company = workflow.company(rec)
    return (company.get('adapter') or rec.get('adapter') or rec.get('site'),
            company.get('adapter_company') or rec.get('adapter_company') or rec.get('company'),
            workflow.proof_site(rec))


def _rebase(value, origin, target):
    """Only posting-relative URLs have observed mechanics that can be transplanted."""
    if not isinstance(value, str) or not Workflow.posting_destination(origin, value):
        raise Refused('PROPOSAL_SCHEMA', 'The observed step does not have a posting-relative URL.')
    old, current, new = urlsplit(origin), urlsplit(value), urlsplit(target)
    # Query-driven navigation cannot safely rename a role identifier by analogy.
    if old.query != new.query and (old.query or new.query):
        raise Refused('PROPOSAL_SCHEMA', 'Observe this posting before proposing query-dependent navigation.')
    return urlunsplit((new.scheme, new.netloc, new.path.rstrip('/') + current.path[len(old.path.rstrip('/')):],
                       current.query, current.fragment))


def _schema(workflow, template_id):
    try:
        rec, fill = workflow.record(template_id), workflow.fill(template_id)
    except (OSError, ValueError, TypeError) as error:
        raise Refused('PROPOSAL_TEMPLATE', 'The observed schema is unreadable; preserve it and request a new preview.') from error
    if (not fill or fill.get('complete') is not True or not fill.get('rows')
            or not isinstance(fill.get('steps'), list) or not fill['steps']
            or fill.get('url') != _url(rec) or not fill.get('proof_site')
            or not isinstance(fill.get('account'), str) or not fill['account'].strip()
            or fill.get('proof_site') != workflow.proof_site(rec)
            or 'submission_terms' not in fill or not isinstance(fill['submission_terms'], str)
            or not isinstance(fill.get('submit_control'), dict)
            or any(row.get('verified') is not True or row.get('missing') for row in fill['rows'])):
        raise Refused('PROPOSAL_TEMPLATE', 'Choose a previously observed, verified and complete application schema.')
    step_rows = []
    for step in fill['steps']:
        if (not isinstance(step, dict) or not isinstance(step.get('id'), str) or not step['id']
                or not isinstance(step.get('label'), str) or not isinstance(step.get('heading'), str)
                or not isinstance(step.get('rows'), list) or 'prefix' not in step
                or not isinstance(step.get('submission_terms'), str)):
            raise Refused('PROPOSAL_SCHEMA', 'The observed schema must include every step, heading and terms.')
        if step.get('next_control'):
            control = step['next_control']
            if (not isinstance(control, dict) or control.get('non_submitting') is not True or not control.get('evidence')
                    or not isinstance(control.get('name'), str) or not control['name'] or control.get('enabled') is not True):
                raise Refused('PROPOSAL_SCHEMA', 'The observed navigation needs an explicit non-submitting contract.')
        step_rows.extend(step['rows'])
    final = fill['steps'][-1]
    if (final.get('next_control') or final.get('submit_control') != fill['submit_control']
            or not isinstance(fill['submit_control'].get('name'), str) or not fill['submit_control']['name']
            or fill['submit_control'].get('enabled') is not True or final['submission_terms'] != fill['submission_terms']
            or step_rows != fill['rows'] or len({step['id'] for step in fill['steps']}) != len(fill['steps'])):
        raise Refused('PROPOSAL_SCHEMA', 'The template must cover its complete final control and every observed field.')
    return rec, fill


def _template(workflow, rec, template_id):
    if template_id is not None:
        template_id = slug(template_id)
        if template_id == rec['id']:
            raise Refused('PROPOSAL_TEMPLATE', 'Use an already observed application as the template for a fresh posting.')
        return _schema(workflow, template_id)
    candidates = []
    layer = _layer(workflow, rec)
    if any(not isinstance(part, str) or not part.strip() for part in layer):
        raise Refused('PROPOSAL_TEMPLATE', 'Choose an explicit observed template when this posting has no complete adapter/company/site identity.')
    for path in sorted((workflow.root / 'data/postings').glob('*.json')):
        if path.stem == rec['id']:
            continue
        try:
            source = workflow.record(path.stem)
            if _layer(workflow, source) != layer:
                continue
            source, fill = _schema(workflow, path.stem)
            candidates.append((source, fill))
        except Refused:
            continue
    if not candidates:
        raise Refused('PROPOSAL_TEMPLATE', 'No verified complete schema matches this adapter, company layer and proof site. Request a live preview.')
    return max(candidates, key=lambda pair: (pair[1].get('filled_at', ''), pair[0]['id']))


def _page(step, origin, target):
    fields = []
    # Structural metadata only. An earlier applicant answer, completed personal
    # action, file value or verification can never seed a new application's facts.
    keys = ('type', 'required', 'options', 'write', 'compare', 'context', 'section', 'choice_identity', 'id', 'aid', 'native_name', 'field_path', 'material_role', 'resume')
    for row in step['rows']:
        field = {key: deepcopy(row[key]) for key in keys if key in row}
        field.update(name=row.get('field_name', row['name']), value='', human_completed=False)
        binding=row.get('schema_binding')
        if binding:
            field['selector']=deepcopy(binding['selector'])
            if binding.get('key'):field['key']=binding['key']
        fields.append(field)
    page = dict(url=_rebase(step['url'], origin, target), step=dict(id=step['id'], label=step['label']),
                heading=step['heading'], fields=fields, submission_terms=step['submission_terms'])
    for key in ('next_control', 'submit_control'):
        control = deepcopy(step.get(key))
        if control and control.get('href'):
            control['href'] = _rebase(control['href'], origin, target)
        page[key] = control
    return page


def _inputs(workflow, rec):
    return digest([workflow.material_digest(rec, include_rules=False),
                   read_json(workflow.answer_path('saved.json'), {}), workflow.earlier_answers(),
                   read_json(workflow.root / 'settings.json', {}), workflow.question_answers(rec['id'])])


def _upload(path, raw):
    assert_writable(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.proposal-', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _fresh(workflow, pid):
    rec = workflow.record(pid)
    if (rec.get('kind', 'job') != 'job' or rec.get('status') not in ('new', 'enriched', 'approved', 'skipped')
            or rec.get('submission') or workflow.fill(pid) or workflow.active_state(pid)):
        raise Refused('PROPOSAL_STATE', 'Use the real application preview for an existing fill, active form or attempted application.')
    if (not _url(rec) or not isinstance(workflow.proof_site(rec), str) or not workflow.proof_site(rec).strip()
            or not isinstance(workflow.settings.get('account'), str)
            or not workflow.settings['account'].strip()):
        raise Refused('PROPOSAL_STATE', 'Choose the posting, verified site and account before requesting an answer preview.')
    return rec


def propose(workflow, pid, *, template_id=None):
    """Produce a concrete requested preview or an explicit needs_preview receipt.

    Only local application artifacts and normal classifier learning are written.
    No browser, review, approval, question delivery, coordinator or submit is run.
    Actual application execution must still match CurrentRequests byte for byte.
    """
    pid = slug(pid)
    assert_writable(workflow.root)
    application_lock = workflow.root / '.application' / pid
    scratch = workflow.root / '.private/proposal-runs'
    if not application_lock.resolve().is_relative_to(workflow.root.resolve()) or not scratch.resolve().is_relative_to(workflow.root.resolve()):
        raise Refused('WORKSPACE_PATH', 'Proposal state must stay inside this workspace.')
    with locked(application_lock, blocking=False):
        workflow.settings = read_json(workflow.root / 'settings.json', {})
        rec = _fresh(workflow, pid)
        path = workflow.adir(pid) / 'plan.json'
        state = dict(version=1, id=pid, state='planning', live_verified=False, generated_at=now(),
                     rows=[], approved_content=None, source_template=None, questions=[])
        write_json(path, state)
        try:
            source, observed = _template(workflow, rec, template_id)
            state['source_template'] = dict(id=source['id'], fill_digest=digest(observed),
                layer=list(_layer(workflow, source)), explicit=template_id is not None)
            workflow.ensure_materials(rec)
            before = _inputs(workflow, rec)
            scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.TemporaryDirectory(dir=scratch, prefix='preview-') as directory:
                planner = PlanningWorkflow(workflow, pid, directory)
                definition=planner.application_schema(rec,_url(rec))
                rows, steps = [], []
                for step in observed['steps']:
                    page=_page(step, observed['url'], _url(rec))
                    if definition and definition.policy:
                        native_key=definition.policy['prefill']['key_source']
                        if any(native_key not in field for field in page['fields']):
                            raise Refused('PROPOSAL_SCHEMA','Refresh the observed template with its actual native definition keys before proposing this source policy.')
                    if definition:page=definition.observe(page)
                    browser = PlanningBrowser(page)
                    planner.browser = browser
                    planned, after = planner._fill_page(rec, browser.read(), browser.read()['url'], step['prefix'],schema=definition)
                    rows.extend(planned)
                    steps.append({**{key: deepcopy(step[key]) for key in ('id', 'label', 'heading', 'prefix')},
                        'url': after['url'], 'rows': planned, 'next_control': after.get('next_control'),
                        'submit_control': after.get('submit_control'), 'submission_terms': after['submission_terms']})
                if definition:definition.require_coverage()
                if _inputs(workflow, rec) != before or workflow.record(pid) != rec or workflow.fill(source['id']) != observed:
                    raise Refused('MATERIAL_CHANGED', 'The facts, saved answers, posting or observed template changed while planning.')
                state['rows'] = rows
                missing = [row for row in rows if row.get('missing') or row.get('draft_note')]
                if missing:
                    state.update(state='needs_preview', code='MISSING_FACT', questions=[
                        dict(name=row['name'], question='Supply or confirm the answer for this application.',
                             reason=row.get('draft_note') or 'No current fact or saved answer covers this field.') for row in missing])
                else:
                    material = workflow.material_digest(rec)
                    fill = dict(url=_url(rec), account=workflow.settings['account'], site=workflow.proof_site(rec),
                        proof_site=workflow.proof_site(rec), country=workflow.country(rec), material_digest=material,
                        review_min_words=workflow.threshold(), complete=True, rows=rows, steps=steps,
                        submit_control=steps[-1]['submit_control'], submission_terms=steps[-1]['submission_terms'])
                    if definition:fill['schema']=definition.receipt()
                    uploads = []
                    for row in rows:
                        if not upload_field(row) or not row.get('upload_sha256'):
                            continue
                        name = Path(row['file_link']).name
                        raw = (Path(directory) / 'uploads' / name).read_bytes()
                        if hashlib.sha256(raw).hexdigest() != row['upload_sha256']:
                            raise Refused('UPLOAD_RECEIPT', 'The planned upload preview changed.')
                        target = workflow.adir(pid) / 'uploads' / name
                        if not target.parent.resolve().is_relative_to(workflow.adir(pid).resolve()):
                            raise Refused('WORKSPACE_PATH', 'Upload previews must stay inside this application.')
                        _upload(target, raw)
                        uploads.append(dict(name=row['upload_name'], sha256=row['upload_sha256'], file=row['file_link']))
                    state.update(state='proposed', material_digest=material, steps=steps, uploads=uploads,
                                 approved_content=workflow.approval_content(fill))
            state.setdefault('material_digest', workflow.material_digest(rec))
        except Refused as error:
            state.update(state='needs_preview', code=error.code, reason=str(error), approved_content=None)
        except Exception:
            state.update(state='needs_preview', code='PROPOSAL_FAILED', approved_content=None,
                         reason='Proposal generation failed. Inspect the local dependency before requesting another preview.')
            write_json(path, state)
            raise
        write_json(path, state)
        return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=HOME)
    parser.add_argument('pid')
    parser.add_argument('--template-id')
    args = parser.parse_args(argv)
    print(json.dumps(propose(Workflow(args.home), args.pid, template_id=args.template_id), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Refused as error:
        print(json.dumps(dict(ok=False, code=error.code, error=str(error))))
        raise SystemExit(2)
