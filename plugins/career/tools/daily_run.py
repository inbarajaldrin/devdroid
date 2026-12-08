#!/usr/bin/env python3
"""Run the fixed daily workflow in an explicitly enabled, writable career workspace."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from runtime import CODE, HOME, Refused, locked, now, read_json, slug, write_json

STAGES = ('gather', 'intake', 'scan', 'filter', 'curate', 'mail', 'remind')


def configuration(root, *, settings=None):
    settings = read_json(Path(root) / 'settings.json', {}) if settings is None else settings
    if not isinstance(settings, dict):
        raise Refused('BAD_DAILY_SETTING', 'Daily settings must be an object.')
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
    sources = search_sources(workflow, config)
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
                             for row in rows if row['state'] != 'completed'], intake=status(workflow), role=role, sources=sources)


def source_inventory(root):
    """Resolve only chosen sources; adapter files own queries and site knowledge."""
    from site_adapters import SiteAdapters, identifier
    settings = read_json(root / 'settings.json', {})
    chosen = settings.get('sources', [])
    if not isinstance(chosen, list):
        raise Refused('SOURCES_CONFIG', 'Choose sources as names or source objects in settings.sources.')
    result = []
    for item in chosen:
        row = dict(name=item) if isinstance(item, str) else dict(item) if isinstance(item, dict) else None
        if row is None or not isinstance(row.get('enabled', True), bool):
            raise Refused('SOURCES_CONFIG', 'Each chosen source needs a name or adapter and an optional boolean enabled.')
        name = re.sub(r'[^a-z0-9]+', '-', str(row.get('name', '')).lower()).strip('-')
        channel = {'forwarded-links': 'forwarded'}.get(name, name)
        if not row.get('adapter') and (channel == 'forwarded' or channel in settings.get('intake_channels', {})):
            result.append(dict(row, kind='intake', channel=channel, enabled=row.get('enabled', True)))
            continue
        adapter = row.get('adapter') or name
        identifier(adapter)
        row.update(adapter=adapter)
        if row.get('enabled') is not False:
            row['knowledge'] = SiteAdapters().describe(adapter, company=row.get('company'))
        row['enabled'] = row.get('enabled', row.get('knowledge', {}).get('enabled', True))
        result.append(row)
    return result


def source_cadence(value):
    """Translate preserved source intervals into the shared scheduler contract."""
    if value is None:
        return {}
    if isinstance(value, dict):
        from schedule import cadence
        cadence(value)
        return value
    if isinstance(value, str):
        match = re.fullmatch(r'every ([1-9][0-9]*) (hour|day|week)s?', value)
        seconds = {'hour': 3600, 'day': 86400, 'week': 604800}
        if value in ('daily', 'hourly', 'weekly'):
            return {'interval_seconds': {'daily': 86400, 'hourly': 3600, 'weekly': 604800}[value]}
        if match:
            return {'interval_seconds': int(match[1]) * seconds[match[2]]}
    raise Refused('SOURCES_CADENCE', 'Choose a source interval in scheduler settings; the preserved interval cannot be interpreted.')


def search_sources(workflow, config):
    """Run saved OpenCLI searches and queue observed links without application authority."""
    from site_adapters import SiteAdapters
    from schedule import due
    from workflow import digest
    from intake import safe_url
    settings = read_json(workflow.root / 'settings.json', {})
    instant = datetime.fromisoformat(config['_instant'])
    path = workflow.root / '.private/search-sources.json'
    state = read_json(path, {})
    receipts = []
    for source in source_inventory(workflow.root):
        if source.get('kind') == 'intake':
            receipts.append(dict(channel=source['channel'], state='intake_only'))
            continue
        row = dict(adapter=source['adapter'], company=source.get('company'))
        if not source['enabled']:
            receipts.append(dict(row, state='disabled'))
            continue
        knowledge = source['knowledge']
        capability = knowledge.get('capabilities', {}).get('search', {})
        if capability.get('status') == 'unsupported':
            receipts.append(dict(row, state='manual', notes=knowledge['notes']))
            continue
        queries = knowledge['searches']
        if not queries:
            raise Refused('SOURCES_QUERY', 'Choose saved queries in this source adapter before enabling its scheduled search.')
        channel = slug(source.get('channel', 'search'))
        if settings.get('intake_channels', {}).get(channel, {}).get('enabled') is not True:
            receipts.append(dict(row, state='intake_disabled', channel=channel))
            continue
        options = source_cadence(source.get('cadence', (settings.get('source_cadence') or {}).get('platforms')))
        key = digest([row, queries])
        previous = state.get(key, {})
        failed = bool(previous.get('error') or previous.get('attempted_at') != previous.get('completed_at'))
        if not due(options, previous.get('attempted_at'), instant, failed=failed):
            receipts.append(dict(row, state='not_due'))
            continue
        checkpoint = dict(row, attempted_at=config['_instant'], queries=[], channel=channel)
        state[key] = checkpoint
        write_json(path, state)
        try:
            for query in queries:
                receipt = SiteAdapters().invoke(source['adapter'], 'search', query['arguments'], company=source.get('company'))
                jobs = receipt['result']
                if isinstance(jobs, dict) and jobs.get('ok') is True:
                    jobs = jobs.get('data')
                if not isinstance(jobs, list) or any(not isinstance(job, dict) or not isinstance(job.get('title'), str) for job in jobs):
                    raise Refused('SOURCES_RECEIPT', 'Source search must return observed posting title and URL rows.')
                links = []
                for job in jobs:
                    url = safe_url(job.get('url'))
                    queued = enqueue(workflow.root, url, channel)
                    with locked(workflow.root / '.forwarded-links', blocking=False):
                        queue = forwarded_queue(workflow.root)
                        target = next(item for item in queue if item['id'] == queued['id'])
                        target['evidence'] = dict(adapter=source['adapter'], query=query['query'], posting=job)
                        write_json(workflow.root / 'data/forwarded-links.json', queue)
                    links.append(queued['id'])
                checkpoint['queries'].append(dict(query=query['query'], links=links))
                write_json(path, state)
            checkpoint['completed_at'] = config['_instant']
        except Exception as error:
            checkpoint['error'] = dict(code=getattr(error, 'code', 'SOURCES_FAILED'), error=str(error))
            write_json(path, state)
            raise
        write_json(path, state)
        receipts.append(dict(checkpoint, state='completed'))
    return receipts


def run_role(workflow, config, stage, candidates, output_contract):
    """Use the same configured role entrance as every other agent-driven operation."""
    from orchestration import Orchestrator
    settings = read_json(workflow.root / 'settings.json', {})
    import yaml
    companies = workflow.root / 'companies.yml'
    context = dict(profile=workflow.profile() if (workflow.root / 'profile.yml').is_file() else None, target_roles=settings.get('target_roles'),
                   targets=settings.get('targets'), target_companies=settings.get('target_companies'),
                   sources=source_inventory(workflow.root), source_cadence=settings.get('source_cadence'),
                   companies=yaml.safe_load(companies.read_text()) if companies.is_file() else {})
    result = Orchestrator(workflow.root, settings=settings).run_role(
        'run-agent', dict(stage=stage, target=config.get('target'), candidates=candidates,
                          output_contract=output_contract, **context))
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
                receipt = add(workflow, row['url'], channel=row['channel'], evidence=row.get('evidence'))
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
    from schedule import choices, mail_due
    everything = read_json(workflow.root / 'settings.json', {})
    settings = everything.get('mail', {})
    if not isinstance(settings, dict):
        raise Refused('MAIL_CONFIG', 'Mail settings must be an object.')
    if settings.get('enabled') is not True:
        # Check mail is switched off: the run does its other stages and reads no mail.
        return dict(state='disabled', events=[])
    from mail import status
    instant = datetime.fromisoformat(config['_instant'])
    state = status(workflow.root)
    schedule_state = read_json(workflow.root / 'data/schedule.json', {})
    since = choices(workflow.root, everything, configuration(workflow.root, settings=everything),
                    schedule_state if isinstance(schedule_state, dict) else {}, instant)['mail']
    if not mail_due(settings, state, instant, since=since):
        return dict(state='not_due', events=[])
    result = poll(workflow.root, instant=instant)
    if result.get('state') != 'complete':
        raise Refused('MAIL_INCOMPLETE', 'Mail has remaining pages; its saved cursor will resume on the next run.')
    return result


def eligible_postings(workflow, *, today=None):
    """Return open, undecided candidates the person's rules keep, in code rank order, and why others are excluded."""
    from curation import shortlist
    result = shortlist(workflow, target=None, today=today)
    return result['ranked'], [dict(id=row['id'], reason=row['reason']) for row in result['excluded']]


def _today(config):
    from schedule import cadence
    from zoneinfo import ZoneInfo
    return datetime.fromisoformat(config['_instant']).astimezone(ZoneInfo(cadence(config)['timezone'])).date()


def filter_postings(workflow, config):
    """Remove closed, attempted and duplicate jobs; preserve user relevance judgments."""
    from curation import shortlist
    code = shortlist(workflow, target=None, today=_today(config))
    selected = code['ranked']
    excluded = [dict(id=row['id'], reason=row['reason'], step=row['step']) for row in code['excluded']]
    role = run_role(workflow, config, 'filter', [code['briefs'][pid] for pid in selected], {'ids': ['relevant candidate ids']})
    if role['state'] != 'disabled':
        relevant = []
        for result in role['results']:
            ids = result.get('ids')
            if not isinstance(ids, list) or any(not isinstance(pid, str) or pid not in selected for pid in ids):
                raise Refused('RUN_AGENT_PROTOCOL', 'Filter must return ids from the supplied open candidates.')
            relevant.extend(ids)
        excluded.extend(dict(id=pid, reason='run agent relevance judgment', step='agent') for pid in selected if pid not in relevant)
        kept = set(relevant)
        selected = [pid for pid in selected if pid in kept]
    counts = dict(code['counts'], agent=len(selected))
    result = dict(ids=selected, excluded=excluded, at=config['_instant'], counts=counts, role=role)
    write_json(workflow.root / 'data/daily-candidates.json', result)
    return result


def curate(workflow, config):
    """The curator returns ranked summaries; only open candidates can reach Today."""
    candidates = read_json(workflow.root / 'data/daily-candidates.json', {})
    if candidates.get('at') != config['_instant']:
        raise Refused('DAILY_FILTER_REQUIRED', 'Run the filter stage before curating Today.')
    ids = candidates.get('ids', [])
    from curation import shortlist
    briefs = shortlist(workflow, target=None, today=_today(config))['briefs']
    role = run_role(workflow, config, 'curate', [briefs.get(pid) or {'id': pid} for pid in ids],
                    {'items': [{'id': 'candidate id', 'summary': 'role summary', 'company_info': 'company context'}]})
    if role['state'] == 'disabled':
        return dict(state='disabled', items=[], role=role)
    items, seen, dropped = [], set(), []
    for result in role['results']:
        rows = result.get('items')
        if not isinstance(rows, list) or any(not isinstance(item, dict) for item in rows):
            raise Refused('CURATOR_PROTOCOL', 'Curation must return an ordered items list.')
        for item in rows:
            pid = item.get('id')
            if pid not in ids:
                # An id the agent made up or mistyped never reaches Today; the rest of its order stands.
                dropped.append(dict(id=str(pid), reason='not a supplied candidate'))
                continue
            if pid in seen:
                continue
            summary = item.get('summary') if isinstance(item.get('summary'), str) and item['summary'].strip() else None
            info = item.get('company_info') if isinstance(item.get('company_info'), (str, dict)) and item['company_info'] else None
            items.append(dict(id=pid, summary=summary, company_info=info, by='agent'))
            seen.add(pid)
    # Candidates the agent kept at the filter stage but did not place follow in code rank order.
    items += [dict(id=pid, summary=None, company_info=None, by='code') for pid in ids if pid not in seen]
    # Workers may have applied or the source may have closed during the role call.
    eligible, _ = eligible_postings(workflow, today=_today(config))
    changed = [dict(id=item['id'], reason='candidate changed during curation') for item in items if item['id'] not in eligible]
    items = [item for item in items if item['id'] in eligible]
    if config['target'] is not None:
        items = items[:config['target']]
    result = dict(at=config['_instant'], target=config['target'], role=role, excluded=changed + dropped,
                  counts=dict(candidates.get('counts') or {}, curated=sum(item['by'] == 'agent' for item in items)),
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
                # A stored summary or company note stays unless the agent wrote a new one.
                if item['summary']:
                    record['summary_ai']={**(record.get('summary_ai') or {}),'text':item['summary'],'at':config['_instant']}
                if item['company_info']:
                    record['company_info']=item['company_info']
                if item['summary'] or item['company_info']:
                    workflow.save(record)
                stored=(record.get('summary_ai') or {}).get('text') if isinstance(record.get('summary_ai'),dict) else None
                from curation import person_pick
                item['why']=' '.join(str(item['summary'] or stored or person_pick(record) or 'Picked by the daily run').split())[:600]
                published.append(item)
        result['items']=[dict(item,rank=rank)for rank,item in enumerate(published,1)]
        result['counts']['batch']=len(published)
        change(workflow,'set' if published else 'clear',
               items=[dict(id=item['id'],why=item['why'])for item in published], note='Daily curated roles')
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
    if config.get('_browser_display') is not None:
        result['browser_display'] = config['_browser_display']
    # Persist before publication: an uncertain send must never cause an automatic replay.
    write_json(path, result)
    text = f"Today: {len(today['items'])} roles; {len(events)} mail updates."
    if events:
        text += ' ' + '; '.join(f"{event['category']}: {event.get('subject', '')}" for event in events)
    from browser_display import notice
    display_notice = notice(config.get('_browser_display'))
    if display_notice:
        text += ' ' + display_notice
    elif (config.get('_browser_display') or {}).get('status') == 'unverified':
        text += ' Jobs browser display is unverified; inspect sign-in on its holder.'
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


def browser_display(workflow):
    """Daily diagnostics never launch a browser or confer application authority."""
    observe = getattr(workflow.browser, 'account_display', None)
    if not callable(observe):
        return None
    try:
        return observe()
    except Refused as error:
        codes = {'CHROME_NO_DISPLAY', 'CHROME_DISPLAY_RECEIPT',
                 'CHROME_DISPLAY_CONTEXT', 'CHROME_DISPLAY_ACCOUNT'}
        return dict(status='unverified', code=error.code if error.code in codes else 'CHROME_DISPLAY_UNAVAILABLE')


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
        previous = {key: state[key] for key in ('attempted_at', 'completed_at', 'failed_at', 'steps', 'error', 'browser_display') if key in state}
        state = dict(state, attempted_at=at, steps=[], history=[*state.get('history', []), previous] if previous else [])
        display = browser_display(workflow)
        state.pop('browser_display', None)
        if display is not None:
            state['browser_display'] = config['_browser_display'] = display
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
