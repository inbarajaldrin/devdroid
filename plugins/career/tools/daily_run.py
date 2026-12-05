#!/usr/bin/env python3
"""Run the fixed daily workflow in an explicitly enabled, writable career workspace."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from runtime import CODE, HOME, PERSON_BY, Refused, locked, now, read_json, slug, write_json

STAGES = ('gather', 'intake', 'scan', 'mail', 'prepare', 'submit')


def configuration(root):
    settings = read_json(Path(root) / 'settings.json', {})
    config = settings.get('daily_run', {})
    if not isinstance(config, dict):
        raise Refused('BAD_DAILY_SETTING', 'daily_run must be an object with explicit enabled stages.')
    for key in ('enabled', *STAGES):
        if key in config and not isinstance(config[key], bool):
            raise Refused('BAD_DAILY_SETTING', f'daily_run.{key} must be true or false.')
    return config


def records(workflow):
    return [workflow.record(path.stem) for path in sorted((workflow.root / 'data/postings').glob('*.json'))]


def personally_approved(workflow, rec):
    from workflow import digest
    ruling = rec.get('ruling') or {}
    fill = workflow.fill(rec['id'])
    return bool(fill and ruling.get('submit_approved_at') and ruling.get('submit_approved_by') in PERSON_BY and
                ruling.get('submit_digest') == digest(fill) == workflow.review(rec['id']).get('fill_digest'))


def forwarded_queue(root):
    from intake import safe_url
    rows = read_json(Path(root) / 'data/forwarded-links.json', [])
    if (not isinstance(rows, list) or any(not isinstance(row, dict) or
            not isinstance(row.get('id'), str) or row.get('state') not in ('pending', 'running', 'failed', 'completed')
            for row in rows) or len({row['id'] for row in rows}) != len(rows)):
        raise Refused('BAD_FORWARDED_QUEUE', 'The forwarded-link queue needs unique ids and valid states.')
    for row in rows:
        safe_url(row.get('url'))
        slug(row.get('channel'))
    return rows


def enqueue(root, url, channel='forwarded'):
    """Save an explicitly forwarded link; this does not enable or run its channel."""
    from intake import safe_url
    from workflow import digest
    from runtime import material_root
    root = material_root(root)
    url, channel = safe_url(url), slug(channel)
    key = digest([channel, url])
    with locked(root / '.forwarded-links', blocking=False):
        rows = forwarded_queue(root)
        existing = next((row for row in rows if row['id'] == key), None)
        if existing:
            return existing
        row = dict(id=key, url=url, channel=channel, state='pending', queued_at=now())
        rows.append(row)
        write_json(root / 'data/forwarded-links.json', rows)
        return row


def gather(workflow, config):
    """Gather explicit queued links and channel accounting, without inventing goals."""
    from intake import status
    with locked(workflow.root / '.forwarded-links', blocking=False):
        rows = forwarded_queue(workflow.root)
        return dict(pending=[dict(id=row['id'], url=row['url'], channel=row['channel'])
                             for row in rows if row['state'] != 'completed'], intake=status(workflow))


def intake_links(workflow, config):
    from intake import add, status
    with locked(workflow.root / '.forwarded-links', blocking=False):
        path = workflow.root / 'data/forwarded-links.json'
        rows = forwarded_queue(workflow.root)
        processed = []
        for row in rows:
            if row['state'] == 'completed':
                continue
            row.update(state='running', attempted_at=now())
            write_json(path, rows)
            try:
                receipt = add(workflow, row['url'], channel=row['channel'])
                if not isinstance(receipt, dict) or receipt.get('state') not in ('accepted', 'duplicate'):
                    raise Refused('INTAKE_PROTOCOL', 'The intake entrance returned no accepted or duplicate receipt.')
            except Exception as error:
                row.update(state='failed', error=dict(code=getattr(error, 'code', 'INTAKE_FAILED'), error=str(error)))
                write_json(path, rows)
                raise
            row.update(state='completed', receipt=receipt, completed_at=now())
            row.pop('error', None)
            write_json(path, rows)
            processed.append(receipt)
        return dict(processed=processed, intake=status(workflow))


def read_mail(workflow, config):
    from mail import poll
    settings = read_json(workflow.root / 'settings.json', {}).get('mail', {})
    if not isinstance(settings, dict) or settings.get('enabled') is not True:
        raise Refused('MAIL_CONFIG', 'Enable the explicit read-only mail route before scheduling mail.')
    result = poll(workflow.root)
    if result.get('state') != 'complete':
        raise Refused('MAIL_INCOMPLETE', 'Mail has remaining pages; its saved cursor will resume on the next run.')
    return result


def prepare(workflow, config):
    """Prepare forms sequentially, parking only complete unapproved contexts."""
    workflow.settings = read_json(workflow.root / 'settings.json', {})
    active = read_json(workflow.root / 'data/active.json', {}).get('posting_id')
    candidates = [rec for rec in records(workflow) if rec.get('kind', 'job') == 'job' and
                  (rec['id'] == active or rec.get('status') in ('approved', 'ready') and
                   (rec.get('ruling') or {}).get('decision') == 'approved')]
    candidates.sort(key=lambda rec: rec['id'] != active)
    filled = None
    prepared = []
    fill_error = None
    for index, candidate in enumerate(candidates):
        target = workflow.record(candidate['id'])
        active = read_json(workflow.root / 'data/active.json', {}).get('posting_id')
        if active and active != target['id']:
            break
        if (target.get('submission') or {}).get('attempted_at'):
            break
        try:
            if not personally_approved(workflow, target) and (target.get('status') != 'ready' or not workflow.fill(target['id'])):
                workflow.dispatch('fill', target['id'])
                filled = target['id']
                prepared.append(filled)
            remaining = any(rec.get('status') != 'ready' or not workflow.fill(rec['id']) for rec in candidates[index + 1:])
            if (remaining and read_json(workflow.root / 'data/active.json', {}).get('posting_id') == target['id'] and
                    not personally_approved(workflow, workflow.record(target['id']))):
                workflow.dispatch('park', target['id'])
        except Refused as error:
            fill_error = error
            break
    from daily import preview
    shown = preview(workflow, ids=[rec['id'] for rec in candidates])
    result = dict(shown, filled=filled, prepared=prepared, active=read_json(workflow.root / 'data/active.json', {}).get('posting_id'))
    if fill_error:
        result['error'] = dict(code=fill_error.code, error=str(fill_error))
    write_json(workflow.root / 'data/daily-list.json', result)
    if fill_error:
        raise fill_error
    return result


def submit(workflow, config):
    """Only existing personal approval can enter the core submit guard."""
    from workflow import digest
    workflow.settings = read_json(workflow.root / 'settings.json', {})
    active = read_json(workflow.root / 'data/active.json', {}).get('posting_id')
    submitted, waiting = [], []
    candidates = records(workflow)
    candidates.sort(key=lambda rec: rec['id'] != active)
    approved = {rec['id']: (digest(workflow.fill(rec['id'])), digest(workflow.review(rec['id'])))
                for rec in candidates if rec.get('status') == 'ready' and personally_approved(workflow, rec)}
    for candidate in candidates:
        rec = workflow.record(candidate['id'])
        pid = rec['id']
        if rec.get('status') != 'ready' or (rec.get('submission') or {}).get('attempted_at'):
            continue
        if pid not in approved or not personally_approved(workflow, rec):
            waiting.append(dict(id=pid, reasons=['personal approval of the current fill is required']))
            continue
        if (digest(workflow.fill(pid)), digest(workflow.review(pid))) != approved[pid]:
            waiting.append(dict(id=pid, reasons=['the approved context changed during this run; review it again']))
            continue
        active = read_json(workflow.root / 'data/active.json', {}).get('posting_id')
        if active and active != pid:
            waiting.append(dict(id=pid, reasons=['another application owns the active form']))
            continue
        from daily import preview
        shown = preview(workflow, ids=[pid])['items'][0]
        reasons = [*shown['holds'], *shown['gate']]
        if reasons:
            waiting.append(dict(id=pid, reasons=reasons))
            continue
        if active != pid:
            try:
                workflow.dispatch('resume-approved', pid, fill_digest=approved[pid][0], review_digest=approved[pid][1])
            except Refused as error:
                if error.code not in ('STALE_APPROVAL', 'FORM_CHANGED', 'READBACK_MISMATCH', 'GATE', 'MATERIAL_CHANGED',
                                      'IDENTITY_OR_PAGE', 'FORM_BUSY', 'MISSING_FACT', 'SENSITIVE_FIELD', 'HUMAN_ACCOUNT',
                                      'HUMAN_SIGN_IN', 'STEP_CONTROL', 'FIELD_CONTRACT'):
                    raise
                waiting.append(dict(id=pid, reasons=[error.code + ': ' + str(error)]))
                continue
            # Restoration may discover a new warning or coordinator message.
            shown = preview(workflow, ids=[pid])['items'][0]
            if shown['holds'] or shown['gate']:
                waiting.append(dict(id=pid, reasons=[*shown['holds'], *shown['gate']]))
                continue
        # The core entrance rechecks identity, live read-back, approval and intent
        # before its only guarded click. Confirmation frees the next slot.
        workflow.dispatch('submit', pid)
        submitted.append(pid)
        active = read_json(workflow.root / 'data/active.json', {}).get('posting_id')
    return dict(submitted=submitted, waiting=waiting)


def scan(workflow, config):
    result = subprocess.run(['node', str(CODE / 'tools/scan.mjs')], cwd=workflow.root,
                            env=dict(os.environ, CAREER_HOME=str(workflow.root), CAREER_PYTHON=sys.executable),
                            check=False, timeout=300)
    if result.returncode:
        raise Refused('SCAN_FAILED', 'The configured company scan failed; completion was not advanced.')
    return {'scanned': True}


def adapters():
    return dict(gather=gather, intake=intake_links, scan=scan, mail=read_mail, prepare=prepare, submit=submit)


def run_daily(root=HOME, *, workflow=None, steps=None, instant=None):
    """Fixed order; callbacks accept (workflow, config), and return JSON data or refuse.

    Injection replaces an adapter, never stage ordering, consent or core guards.
    Each attempted stage and its error remain durable. Failed/uncertain runs never
    move completed_at; the next invocation starts again with current workspace state.
    """
    from runtime import assert_writable
    from runtime import material_root
    root = material_root(root)
    assert_writable(root)
    config = configuration(root)
    if not config.get('enabled', False):
        return dict(enabled=False, steps=[])
    if workflow is None:
        from workflow import Workflow
        workflow = Workflow(root)
    if Path(workflow.root).resolve() != root:
        raise Refused('DAILY_WORKSPACE', 'The workflow and daily runner must use the same workspace.')
    runner = adapters()
    if steps:
        if set(steps) - set(STAGES) or any(not callable(step) for step in steps.values()):
            raise Refused('BAD_DAILY_STEP', 'Inject callable adapters for fixed daily stages only.')
        runner.update(steps)
    at = (instant or datetime.now(timezone.utc)).isoformat()
    path = root / 'data/daily-run.json'
    with locked(root / '.daily-run', blocking=False):
        state = read_json(path, {})
        previous = {key: state[key] for key in ('attempted_at', 'completed_at', 'failed_at', 'steps', 'error') if key in state}
        state = dict(state, attempted_at=at, steps=[], history=[*state.get('history', []), previous] if previous else [])
        state.pop('error', None)
        write_json(path, state)
        for name in STAGES:
            enabled = config.get(name, name in ('prepare', 'submit'))
            row = dict(name=name, state='running' if enabled else 'disabled')
            state['steps'].append(row)
            write_json(path, state)
            if not enabled:
                continue
            try:
                result = runner[name](workflow, config)
                if isinstance(result, dict) and (result.get('ok') is False or result.get('failed') or result.get('error')):
                    raise Refused('DAILY_STEP_FAILED', f'The {name} adapter reported failure; inspect its saved receipt.')
                row.update(state='completed', result=result)
                write_json(path, state)
            except Exception as error:
                row.update(state='failed', code=getattr(error, 'code', 'DAILY_STEP_FAILED'), error=str(error))
                state.update(failed_at=at, error=dict(stage=name, code=row['code'], error=str(error)))
                write_json(path, state)
                if isinstance(error, Refused):
                    raise
                raise Refused('DAILY_STEP_FAILED', f'The {name} stage failed: {error}') from error
        state.update(completed_at=at)
        state.pop('failed_at', None)
        write_json(path, state)
        return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=HOME)
    commands = parser.add_subparsers(dest='command')
    commands.add_parser('run', help='Run the explicitly enabled fixed daily stages')
    command = commands.add_parser('enqueue', help='Queue a forwarded link without enabling its intake channel')
    command.add_argument('url')
    command.add_argument('--channel', default='forwarded')
    args = parser.parse_args(argv)
    result = enqueue(args.home, args.url, args.channel) if args.command == 'enqueue' else run_daily(args.home)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Refused as error:
        print(json.dumps({'ok': False, 'code': error.code, 'error': str(error)}))
        raise SystemExit(2)
