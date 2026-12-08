"""User-selected review recommendations and validated reviewer pass receipts.

Role enabled/count settings control execution. require_reviewer controls its gate;
reviewer_flags, box_approval and grounding control optional preview holds.
rereview_drafted_text and rereview_on_refill select when a refill runs new passes.
"""
from __future__ import annotations

from orchestration import Orchestrator
from roles import RoleCatalog
from runtime import Refused, now, read_json

DEFAULTS = dict(require_reviewer=True, reviewer_flags=True, box_approval=True,
                grounding=True, posting_flags=True, rereview_drafted_text=True, rereview_on_refill=False)


def configuration(settings):
    selected = settings.get('review_policy', {})
    if not isinstance(selected, dict) or any(key in selected and type(selected[key]) is not bool for key in DEFAULTS):
        raise Refused('REVIEW_POLICY', 'Review policy choices must be an object with boolean review switches.')
    return {**DEFAULTS, **selected}


def selection(root):
    return RoleCatalog(root, read_json(root / 'settings.json', {})).get('reviewer')


def drafted_text_hold(settings, reviewer_enabled):
    """Whether a long drafted answer waits for the person's own approval of that draft.

    Yes, at review_min_words words or more (25 by default). In one-tap mode the person can instead
    let the reviewer role cover drafted text (settings `one_tap_drafts: "reviewer"`); a reviewer flag
    on a draft still holds, and without an enabled reviewer the hold stays. The default is "person"
    (held for him) until Aldrin decides (2026-12-08).
    """
    settings = settings or {}
    return not (settings.get('review_mode') == 'one_tap' and settings.get('one_tap_drafts') == 'reviewer'
                and reviewer_enabled)


def needs_approval(box, policy, reviewer_enabled, threshold, *, drafts=True):
    """Evaluate optional holds using current choices, including on existing previews.

    drafts is drafted_text_hold(...) for the current settings.
    """
    held_flags = any(flag.get('source') == 'workflow' or reviewer_enabled and policy['reviewer_flags']
                     for flag in box.get('flags', []))
    return policy['box_approval'] and bool(box.get('requires_person') or box.get('removed') or held_flags or
        policy['grounding'] and box.get('draft_note') or drafts and box.get('custom') and
        box.get('source') not in ('reused', 'person answer') and len(str(box.get('value', '')).split()) >= threshold)


def identity(role):
    from workflow import digest
    return digest({key: role.get(key) for key in ('name', 'app', 'model', 'reasoning_effort', 'count', 'enabled', 'prompt')})


def receipt(role, *, state, passes=None):
    return dict(state=state, requested_role='reviewer', role=role['name'], app=role.get('app'),
                model=role.get('model'), reasoning_effort=role.get('reasoning_effort'),
                count=role['count'], identity=identity(role), passes=passes or [])


def execute(workflow, material, fill, role):
    """Run the configured number of passes through the production role entrance."""
    result = Orchestrator(workflow.root, agents=workflow.agents).run_role('reviewer', dict(material, filled_form=fill))
    if result.get('state') != 'completed' or len(result.get('results', [])) != role['count']:
        raise Refused('REVIEW_OUTPUT', 'The reviewer configuration changed during review; refill with the current choices.')
    known = {row['name'] for row in fill['rows']}
    aliases = {}
    from workflow import normalize
    for row in fill['rows']:
        for label in (row['name'], row.get('label'), row['name'].split(' / ')[-1]):
            if isinstance(label, str) and label.strip():
                aliases.setdefault(normalize(label.rstrip('* ')), row['name'])
    flags, notes, passes = {}, [], []
    for number, output in enumerate(result['results'], 1):
        if not isinstance(output, dict) or not isinstance(output.get('flags'), dict):
            raise Refused('REVIEW_OUTPUT', 'The reviewer must return flags keyed by the fields it reviewed.')
        observed_notes = output.get('notes', [])
        if not isinstance(observed_notes, list) or any(not isinstance(note, dict) or not isinstance(note.get('label'), str)
                or not isinstance(note.get('text'), str) for note in observed_notes):
            raise Refused('REVIEW_OUTPUT', 'Reviewer notes need a label and text.')
        matched = {}
        for name, values in output['flags'].items():
            exact = name if name in known else aliases.get(normalize(str(name).rstrip('* ')))
            if exact is None:
                raise Refused('REVIEW_OUTPUT', 'The reviewer flagged a field that is not on the form: ' + str(name)[:80])
            if not isinstance(values, list) or any(not isinstance(flag, dict) or flag.get('severity') not in ('warn', 'block')
                    or not isinstance(flag.get('text'), str) or not flag['text'].strip() for flag in values):
                raise Refused('REVIEW_OUTPUT', 'Invalid reviewer flags.')
            # External reviewers cannot impersonate the workflow's own notices.
            matched.setdefault(exact, []).extend(dict(severity=flag['severity'], text=flag['text']) for flag in values)
        for name, values in matched.items():
            flags.setdefault(name, []).extend(values)
        notes.extend(observed_notes)
        passes.append(dict(number=number, completed_at=now(), flags=matched, notes=observed_notes))
    if identity(selection(workflow.root)) != identity(role):
        raise Refused('REVIEW_OUTPUT', 'The reviewer configuration changed during review; refill with the current choices.')
    return flags, notes, receipt(role, state='completed', passes=passes)
