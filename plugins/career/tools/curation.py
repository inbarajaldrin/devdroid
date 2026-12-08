#!/usr/bin/env python3
"""The code part of curating Today: who is a candidate, what the rules exclude, the order and the size.

The daily run's filter and curate stages call `shortlist`; the run agent then adds its own relevance
judgment and ranking, and its accepted items become `data/batch.json` (Jobs' "New for you"). Nothing
here reads the web, calls an agent, changes a posting or grants any approval.

Steps, each counted in the result:
  candidates   job postings still open and undecided (status new or enriched, no application attempt)
  relevance    the person's exclusions and work type (settings.targets), companies.yml title, domain and
               location filters, and stored judgments (a summary judged off-target). The title words a
               posting must contain apply only while it has no stored fit judgment. The person's earlier
               picks skip this step.
  dedup        closed postings (marked closed, a dead link, a deadline passed) and duplicates of an
               attempted application or of a better-ranked candidate (the same link, or a recorded variant)
  ranked       the person's earlier picks first, then stored fit, urgency (recomputed today), a company
               they target, newest first
  batch        the first `target` ranked candidates (no target: all of them)

`python3 tools/curation.py --home WORKSPACE [--target N] [--json]` prints the same steps without writing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path

import yaml

from runtime import HOME, Refused, material_root, read_json

OPEN = ('new', 'enriched')
FIT_ORDER = {'direct': 0, 'adjacent': 1}
CLOSED_LIVENESS = ('expired', 'closed', 'removed', 'gone', 'dead', 'not_found')
STEPS = ('candidates', 'relevance', 'dedup', 'ranked', 'batch')


def _words(value):
    if isinstance(value, str):
        value = value.splitlines() if '\n' in value else [value]
    return [str(item).strip().lower() for item in value or [] if str(item).strip()]


def rules(root, settings):
    """The person's own filters: settings.targets and companies.yml (as the scanner reads them)."""
    path = Path(root) / 'companies.yml'
    try:
        config = yaml.safe_load(path.read_text()) if path.is_file() else {}
    except (yaml.YAMLError, OSError) as error:
        raise Refused('COMPANIES_FORMAT', 'companies.yml must be readable YAML before curating.') from error
    config = config if isinstance(config, dict) else {}
    targets = settings.get('targets') if isinstance(settings.get('targets'), dict) else {}
    def title_filter(key):
        value = config.get(key) if isinstance(config.get(key), dict) else {}
        return {name: _words(value.get(name)) for name in ('positive', 'negative', 'domain')}
    companies = {}
    for row in config.get('companies') or []:
        if isinstance(row, dict) and isinstance(row.get('name'), str):
            companies[row['name'].strip().lower()] = row
    location = config.get('location_filter') if isinstance(config.get('location_filter'), dict) else {}
    return dict(exclusions=_words(targets.get('exclusions')), work_type=targets.get('work_type'),
                internship=title_filter('title_filter'), fulltime=title_filter('title_filter_fulltime'),
                locations=_words(location.get('exclude')), companies=companies)


def person_pick(rec):
    """An earlier pick of the person's own (kept through a move); it still needs a fresh tap (Q6)."""
    imported = rec.get('career_import') if isinstance(rec.get('career_import'), dict) else {}
    legacy = imported.get('legacy_ruling') if isinstance(imported.get('legacy_ruling'), dict) else {}
    if imported.get('legacy_status') == 'approved' or legacy.get('decision') == 'approved':
        return 'You approved this before the move'
    if 'Today batch' in str(legacy.get('by') or ''):
        return 'You ticked this before the move'
    return None


def _track(rec):
    track = str(rec.get('track') or '').lower()
    return 'fulltime' if track in ('fulltime', 'full-time', 'full_time') else 'internship'


def _fit(rec):
    summary = rec.get('summary_ai') if isinstance(rec.get('summary_ai'), dict) else {}
    return str(summary.get('fit') or '').lower() or None


def relevance(rec, found):
    """Why the person's rules exclude this posting, or None."""
    title = str(rec.get('title') or '').lower()
    company = str(rec.get('company') or '').lower()
    place = str(rec.get('location') or '').lower()
    for word in found['exclusions']:
        if word in title or word in company or word in place:
            return f'your exclusion "{word}"'
    work = str(found['work_type'] or '').lower()
    if work and ('intern' in work) != (_track(rec) == 'internship'):
        return 'not the work type you chose'
    words = found[_track(rec)]
    negative = next((word for word in words['negative'] if word in title), None)
    if negative:
        return f'title filter: "{negative}"'
    # The scanner's title words decide only postings nobody has judged yet; a stored fit judgment decides the rest.
    if words['positive'] and _fit(rec) not in FIT_ORDER and not any(word in title for word in words['positive']):
        return 'title filter: none of your title words'
    row = found['companies'].get(company) or {}
    if row.get('require_domain') is True and not any(word in title for word in words['domain']):
        return 'title filter: none of your domain words (this company requires one)'
    if place and not re.fullmatch(r'\d+ locations', place):
        hit = next((word for word in found['locations'] if word in place), None)
        if hit:
            return f'location filter: "{hit}"'
    if _fit(rec) == 'off-target':
        return 'judged off-target'
    return None


def urgency(rec, today, settings):
    from urgency import compute
    return compute(rec.get('posting') or {}, today, settings)


def closed(rec, urgent):
    if rec.get('closed') is True:
        return 'marked closed'
    live = rec.get('liveness') if isinstance(rec.get('liveness'), dict) else {}
    if str(live.get('result') or '').lower() in CLOSED_LIVENESS:
        return 'link no longer live'
    if str(urgent.get('reason', '')).startswith('deadline ') and urgent.get('days_left') is not None and urgent['days_left'] < 0:
        return urgent['reason']
    return None


def _ordinal(value):
    try:
        return dt.date.fromisoformat(str(value)[:10]).toordinal()
    except ValueError:
        return 0


def rank_key(row):
    rec, urgent = row['record'], row['urgency']
    from urgency import LEVELS
    days = urgent.get('days_left')
    return (0 if row['pick'] else 1, FIT_ORDER.get(_fit(rec), 2), LEVELS.index(urgent['level']),
            days if isinstance(days, int) and days >= 0 else 10 ** 6,
            0 if row['target_company'] else 1, -_ordinal(rec.get('first_seen')), rec['id'])


def brief(rec, row=None):
    """What the run agent reads for one candidate: the stored facts and judgments, not the whole record."""
    summary = rec.get('summary_ai') if isinstance(rec.get('summary_ai'), dict) else {}
    posting = rec.get('posting') if isinstance(rec.get('posting'), dict) else {}
    out = dict(id=rec['id'], company=rec.get('company'), title=rec.get('title'), location=rec.get('location'),
               track=rec.get('track'), source=rec.get('source'), first_seen=rec.get('first_seen'),
               fit=summary.get('fit'), summary=str(summary.get('text') or '')[:600] or None,
               flags=summary.get('flags'), deadline=posting.get('deadline'), pay=posting.get('pay'))
    if row:
        out.update(code_rank=row.get('rank'), urgency=row['urgency'].get('level'), your_pick=row.get('pick'))
    return {key: value for key, value in out.items() if value not in (None, '', [], {})}


def shortlist(workflow, *, target=None, today=None, settings=None):
    """Apply the person's rules to every stored posting and return the ranked, sized shortlist."""
    root = Path(workflow.root)
    settings = read_json(root / 'settings.json', {}) if settings is None else settings
    if target is not None and (type(target) is not int or target < 0):
        raise Refused('DAILY_TARGET', 'Choose a daily target explicitly, or null for no target.')
    today = today or dt.date.today()
    found = rules(root, settings)
    records = [workflow.record(path.stem) for path in sorted((root / 'data/postings').glob('*.json'))]
    def attempted(rec):
        return (any((rec.get('submission') or {}).get(key) for key in ('attempted_at', 'clicked_at', 'confirmed_at'))
                or rec.get('applied_at') or rec.get('status') in ('applied', 'interview', 'rejected', 'offer'))
    applied_keys = set()
    for rec in records:
        if attempted(rec):
            applied_keys |= workflow.application_keys(rec)
    excluded, rows = [], []
    for rec in records:
        reason = None
        if rec.get('kind', 'job') != 'job':
            reason = 'not a job (' + str(rec.get('kind')) + ')'
        elif rec.get('status') not in OPEN:
            reason = 'decided or closed: ' + str(rec.get('status'))
        elif attempted(rec):
            reason = 'application already attempted'
        elif (rec.get('ruling') or {}).get('decision') in ('skip', 'skipped', 'approved'):
            reason = 'decided: ' + str(rec['ruling']['decision'])
        if reason:
            excluded.append(dict(id=rec['id'], step='candidates', reason=reason))
            continue
        rows.append(dict(record=rec, pick=person_pick(rec)))
    counts = dict(records=len(records), candidates=len(rows))
    kept = []
    for row in rows:
        reason = None if row['pick'] else relevance(row['record'], found)
        if reason or row['record'].get('relevance') is False:
            excluded.append(dict(id=row['record']['id'], step='relevance', reason=reason or 'marked irrelevant'))
        else:
            kept.append(row)
    counts['relevance'] = len(kept)
    for row in kept:
        row['urgency'] = urgency(row['record'], today, settings)
        row['target_company'] = str(row['record'].get('company') or '').strip().lower() in found['companies']
    kept.sort(key=rank_key)
    ranked, seen = [], set()
    for row in kept:
        rec = row['record']
        keys = workflow.application_keys(rec)
        reason = closed(rec, row['urgency'])
        if not reason and keys & applied_keys:
            reason = 'duplicate of an application already sent'
        if not reason and keys & seen:
            reason = 'duplicate of a better-ranked posting'
        if reason:
            excluded.append(dict(id=rec['id'], step='dedup', reason=reason))
            continue
        seen |= keys
        ranked.append(row)
    counts['dedup'] = counts['ranked'] = len(ranked)
    chosen = ranked if target is None else ranked[:target]
    counts['batch'] = len(chosen)
    for rank, row in enumerate(ranked, 1):
        row['rank'] = rank
    items = [dict(id=row['record']['id'], rank=row['rank'], pick=row['pick'], fit=_fit(row['record']),
                  urgency=row['urgency']['level'], why=row['pick'] or str(((row['record'].get('summary_ai') or {}).get('text')) or '').strip() or None)
             for row in ranked]
    return dict(today=today.isoformat(), target=target, counts=counts, items=items[:len(chosen)],
                ranked=[item['id'] for item in items], excluded=excluded,
                briefs={row['record']['id']: brief(row['record'], row) for row in ranked})


def table(result):
    counts, target = result['counts'], result['target']
    rows = [('Stored postings', counts['records']), ('Candidates (open, undecided jobs)', counts['candidates']),
            ('After relevance and exclusions', counts['relevance']), ('After dedup and closed', counts['dedup']),
            ('Batch' + (f' (target {target})' if target is not None else ' (no target)'), counts['batch'])]
    lines = ['| Step | Count |', '| --- | --- |'] + [f'| {name} | {n} |' for name, n in rows]
    reasons = {}
    for row in result['excluded']:
        reason = re.sub(r'^deadline \S+ passed$', 'deadline passed', row['reason'])
        key = (row['step'], re.sub(r'"[^"]*"', '"…"', reason) if reason.startswith(('title', 'location', 'your')) else reason)
        reasons[key] = reasons.get(key, 0) + 1
    lines += ['', '| Removed at | Reason | Count |', '| --- | --- | --- |']
    lines += [f'| {step} | {reason} | {n} |' for (step, reason), n in sorted(reasons.items(), key=lambda kv: (STEPS.index(kv[0][0]), -kv[1]))]
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--home', type=Path, default=HOME)
    parser.add_argument('--target', type=int, help='batch size (default: the saved daily target)')
    parser.add_argument('--today', type=dt.date.fromisoformat)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    root = material_root(args.home)
    from workflow import Workflow
    settings = read_json(root / 'settings.json', {})
    target = args.target if args.target is not None else settings.get('daily_target')
    result = shortlist(Workflow(root), target=target, today=args.today, settings=settings)
    if args.json:
        print(json.dumps({key: value for key, value in result.items() if key != 'briefs'}, ensure_ascii=False, indent=2))
    else:
        print(table(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
