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

from runtime import CODE, HOME, Refused, locked, now, read_json, slug, write_json

STAGES = ('gather', 'intake', 'scan', 'filter', 'curate', 'mail', 'remind')


def configuration(root):
    settings = read_json(Path(root) / 'settings.json', {})
    config = settings.get('daily_run', {})
    if not isinstance(config, dict):
        raise Refused('BAD_DAILY_SETTING', 'daily_run must be an object with explicit enabled stages.')
    for key in ('enabled', *STAGES):
        if key in config and not isinstance(config[key], bool):
            raise Refused('BAD_DAILY_SETTING', f'daily_run.{key} must be true or false.')
    from schedule import cadence
    cadence(config)
    if config.get('curate') and ('target' not in config or
            config['target'] is not None and (type(config['target']) is not int or config['target'] < 0)):
        raise Refused('DAILY_TARGET', 'Choose a daily target explicitly, or null for no target.')
    return config


def records(workflow):
    return [workflow.record(path.stem) for path in sorted((workflow.root / 'data/postings').glob('*.json'))]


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
    """Find links through the configured role and retain independent intake accounting."""
    from intake import status
    role = run_role(workflow, config, 'gather', records(workflow),
                    {'links': [{'url': 'public HTTPS posting URL', 'channel': 'enabled intake channel'}]})
    for result in role['results']:
        links = result.get('links')
        if not isinstance(links, list) or any(not isinstance(link, dict) for link in links):
            raise Refused('RUN_AGENT_PROTOCOL', 'Gather must return links with URLs and intake channels.')
        for link in links:
            enqueue(workflow.root, link.get('url'), link.get('channel', 'search'))
    with locked(workflow.root / '.forwarded-links', blocking=False):
        rows = forwarded_queue(workflow.root)
        return dict(pending=[dict(id=row['id'], url=row['url'], channel=row['channel'])
                             for row in rows if row['state'] != 'completed'], intake=status(workflow), role=role)


def run_role(workflow, config, stage, candidates, output_contract):
    """Use the same configured role entrance as every other agent-driven operation."""
    from orchestration import Orchestrator
    result = Orchestrator(workflow.root, settings=read_json(workflow.root / 'settings.json', {})).run_role(
        'run-agent', dict(stage=stage, target=config.get('target'), candidates=candidates,
                          output_contract=output_contract))
    if (not isinstance(result, dict) or result.get('state') not in ('completed', 'disabled')
            or not isinstance(result.get('results'), list)
            or any(not isinstance(row, dict) or row.get('ok') is False or row.get('error') for row in result['results'])):
        raise Refused('RUN_AGENT_PROTOCOL', 'The run agent returned no completed or disabled stage receipt.')
    return result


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
    from schedule import mail_due
    settings = read_json(workflow.root / 'settings.json', {}).get('mail', {})
    if not isinstance(settings, dict) or settings.get('enabled') is not True:
        raise Refused('MAIL_CONFIG', 'Enable the explicit read-only mail route before scheduling mail.')
    from mail import status
    instant = datetime.fromisoformat(config['_instant'])
    state = status(workflow.root)
    if not mail_due(settings, state, instant):
        return dict(state='not_due', events=[])
    result = poll(workflow.root, instant=instant)
    if result.get('state') != 'complete':
        raise Refused('MAIL_INCOMPLETE', 'Mail has remaining pages; its saved cursor will resume on the next run.')
    return result


def eligible_postings(workflow):
    """Return currently open candidates and the reasons other records are excluded."""
    from index import norm_url
    rows = records(workflow)
    def has_attempt(rec):
        return any((rec.get('submission') or {}).get(key) for key in ('attempted_at', 'clicked_at', 'confirmed_at')) or rec.get('applied_at')
    attempted = set()
    for rec in rows:
        if has_attempt(rec) or rec.get('status') in ('applied', 'interview', 'rejected', 'offer'):
            attempted.update(workflow.application_keys(rec))
    selected, excluded, seen = [], [], set()
    for rec in rows:
        keys = workflow.application_keys(rec)
        reason = None
        if rec.get('kind', 'job') != 'job':
            reason = 'not a job'
        elif rec.get('status') not in ('new','enriched','queued') or rec.get('closed') is True:
            reason = 'closed or outside the open pipeline'
        elif has_attempt(rec) or keys & attempted:
            reason = 'application already attempted'
        elif keys & seen:
            reason = 'duplicate'
        elif rec.get('relevance') is False:
            reason = 'marked irrelevant'
        if reason:
            excluded.append(dict(id=rec['id'], reason=reason))
        else:
            seen.update(keys or {norm_url(rec.get('url', ''))})
            selected.append(rec['id'])
    return selected, excluded


def filter_postings(workflow, config):
    """Remove closed, attempted and duplicate jobs; preserve user relevance judgments."""
    selected, excluded = eligible_postings(workflow)
    role = run_role(workflow, config, 'filter', [workflow.record(pid) for pid in selected], {'ids': ['relevant candidate ids']})
    if role['state'] != 'disabled':
        relevant = []
        for result in role['results']:
            ids = result.get('ids')
            if not isinstance(ids, list) or any(not isinstance(pid, str) or pid not in selected for pid in ids):
                raise Refused('RUN_AGENT_PROTOCOL', 'Filter must return ids from the supplied open candidates.')
            relevant.extend(ids)
        excluded.extend(dict(id=pid, reason='run agent relevance judgment') for pid in selected if pid not in relevant)
        selected = list(dict.fromkeys(relevant))
    result = dict(ids=selected, excluded=excluded, at=config['_instant'], role=role)
    write_json(workflow.root / 'data/daily-candidates.json', result)
    return result


def curate(workflow, config):
    """The curator returns ranked summaries; only open candidates can reach Today."""
    candidates = read_json(workflow.root / 'data/daily-candidates.json', {})
    if candidates.get('at') != config['_instant']:
        raise Refused('DAILY_FILTER_REQUIRED', 'Run the filter stage before curating Today.')
    ids = candidates.get('ids', [])
    role = run_role(workflow, config, 'curate', [workflow.record(pid) for pid in ids],
                    {'items': [{'id': 'candidate id', 'summary': 'role summary', 'company_info': 'company context'}]})
    if role['state'] == 'disabled':
        return dict(state='disabled', items=[], role=role)
    items, seen = [], set()
    for result in role['results']:
        rows = result.get('items')
        if (not isinstance(rows, list) or any(not isinstance(item, dict) or item.get('id') not in ids
                or (not isinstance(item.get('summary'), str) or not item['summary'].strip()) or not isinstance(item.get('company_info'), (str, dict)) for item in rows)
                or len({item['id'] for item in rows}) != len(rows)):
            raise Refused('CURATOR_PROTOCOL', 'Curation must return unique candidate ids with summaries and company info.')
        for item in rows:
            if item['id'] not in seen:
                items.append(item)
                seen.add(item['id'])
    # Workers may have applied or the source may have closed during the role call.
    eligible, _ = eligible_postings(workflow)
    changed = [dict(id=item['id'], reason='candidate changed during curation') for item in items if item['id'] not in eligible]
    items = [item for item in items if item['id'] in eligible]
    if config['target'] is not None:
        items = items[:config['target']]
    result = dict(at=config['_instant'], target=config['target'], role=role, excluded=changed,
                  items=[dict(item, rank=rank) for rank, item in enumerate(items, 1)])
    # Today uses the same ordered batch as the web, phone and tap entrances.
    from batch import change
    with locked(workflow.root):
        published=[]
        for item in result['items']:
            with locked(workflow.root / '.application' / item['id'],blocking=False):
                record=workflow.record(item['id'])
                if record.get('status') not in ('new','enriched'):
                    result['excluded'].append(dict(id=item['id'],reason='candidate changed before publication'))
                    continue
                record['summary_ai']={**(record.get('summary_ai') or {}),'text':item['summary'],'at':config['_instant']}
                record['company_info']=item['company_info']
                workflow.save(record)
                published.append(item)
        result['items']=[dict(item,rank=rank)for rank,item in enumerate(published,1)]
        change(workflow,'set' if published else 'clear',
               items=[dict(id=item['id'],why=item['summary'])for item in published], note='Daily curated roles')
        write_json(workflow.root / 'data/today.json', result)
    return result


def remind(workflow, config):
    """Save one summary per local day; publish only through the chosen notification route."""
    from mail import summary
    from schedule import cadence
    from zoneinfo import ZoneInfo
    instant = datetime.fromisoformat(config['_instant'])
    day = instant.astimezone(ZoneInfo(cadence(config)['timezone'])).date().isoformat()
    path = workflow.root / 'data/daily-summary.json'
    previous = read_json(path, {})
    if previous.get('day') == day:
        return dict(state='already_recorded', day=day)
    today = read_json(workflow.root / 'data/today.json', dict(items=[]))
    since = previous.get('at')
    events = summary(workflow.root, since=since)
    result = dict(day=day, at=config['_instant'], today=today, mail=events, state='attempting')
    # Persist before publication: an uncertain send must never cause an automatic replay.
    write_json(path, result)
    text = f"Today: {len(today['items'])} roles; {len(events)} mail updates."
    if events:
        text += ' ' + '; '.join(f"{event['category']}: {event.get('subject', '')}" for event in events)
    result['notification'] = workflow.receipt(text, kind='daily-summary')
    from orchestration import Orchestrator
    result['coordinator'] = Orchestrator(workflow.root, agents=workflow.agents).event(
        'daily-summary',{'day':day,'summary':'data/daily-summary.json','today_count':len(today['items'])})
    result['state'] = 'recorded'
    write_json(path, result)
    return result


def scan(workflow, config):
    result = subprocess.run(['node', str(CODE / 'tools/scan.mjs')], cwd=workflow.root,
                            env=dict(os.environ, CAREER_HOME=str(workflow.root), CAREER_PYTHON=sys.executable),
                            check=False, timeout=300)
    if result.returncode:
        raise Refused('SCAN_FAILED', 'The configured company scan failed; completion was not advanced.')
    return {'scanned': True}


def adapters():
    return dict(gather=gather, intake=intake_links, scan=scan, filter=filter_postings,
                curate=curate, mail=read_mail, remind=remind)


def run_daily(root=HOME, *, workflow=None, steps=None, instant=None):
    """Fixed order; callbacks accept (workflow, config), and return JSON data or refuse.

    Callbacks may find, filter, curate, read mail and remind; none authorizes applying.
    Legacy prepare/submit settings have no corresponding stage or adapter.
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
    instant = instant or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        raise Refused('SCHEDULE_TIME', 'Use a timezone-aware daily instant.')
    at = instant.isoformat()
    config = dict(config, _instant=at)
    path = root / 'data/daily-run.json'
    with locked(root / '.daily-run', blocking=False):
        state = read_json(path, {})
        previous = {key: state[key] for key in ('attempted_at', 'completed_at', 'failed_at', 'steps', 'error') if key in state}
        state = dict(state, attempted_at=at, steps=[], history=[*state.get('history', []), previous] if previous else [])
        state.pop('error', None)
        write_json(path, state)
        for name in STAGES:
            enabled = config.get(name, False)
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
