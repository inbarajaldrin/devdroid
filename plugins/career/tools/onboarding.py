"""Resumable career interview. Answers are proposals, never application authority.

Interview adapters use plan/answer; neither starts a model, browser, service or submit.
State lives in .private/onboarding.json. A separate explicit
onboarding_apply.configure call applies reviewed choices to runtime files.
Learning-offer delivery uses the existing coordinator transport, with no apply request.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from uuid import uuid4

from runtime import Refused, locked, material_root, now, read_json, write_json

ROLE_NAMES = ('coordinator', 'run-agent', 'worker', 'drafter', 'reviewer', 'curator')
CV_STRATEGIES = ('as-is', 'latex', 'master', 'per-role', 'per-application', 'custom')
STEPS = (
    ('cv_curation', 'CV curation'), ('profile', 'Profile facts'),
    ('voice_claims', 'Voice and claims'), ('targets', 'Targets'),
    ('sources', 'Sources'), ('volume', 'Volume'), ('review_policy', 'Review policy'),
    ('notifications', 'Notifications'), ('daily_run', 'Daily run'),
    ('mail', 'Mail watching'), ('phone', 'Phone app'),
)


def _field(name, prompt, kind, *, choices=None, recommendation=None):
    result = dict(name=name, prompt=prompt, type=kind)
    if choices is not None:
        result['choices'] = list(choices)
    if recommendation is not None:
        result['recommendation'] = recommendation
    return result


QUESTIONS = {
    'intake_resume': [
        _field('resume', 'Which resume should we start with?', 'text'),
        _field('update_resume', 'Would you like to update it?', 'boolean'),
        _field('convert_latex', 'Would you like to convert it to LaTeX?', 'boolean'),
        _field('all_upfront', 'Set everything up before trying one job?', 'boolean'),
    ],
    'intake_roles': [_field('roles', 'What types of roles do you plan to apply to?', 'texts')],
    'intake_companies': [_field('companies', 'Which companies interest you? An empty list leaves this open.', 'texts')],
    'cv_curation': [
        _field('strategy', 'Choose as-is, LaTeX, one master, versions per role, agent tailoring per application, or your own approach.', 'text', choices=CV_STRATEGIES),
        _field('instructions', 'What should your agent fix, preserve or tailor?', 'string'),
    ],
    'profile': [_field('facts', 'Confirm resume-derived facts. Include country-specific work permission, visa, permit or sponsorship facts where relevant; leave unknowns null.', 'object')],
    'voice_claims': [_field('instructions', 'How should answers sound, and what claims or approved wording should your agent use?', 'string')],
    'targets': [_field('targets', 'Confirm roles, companies, locations and any filters you want.', 'object')],
    'sources': [_field('sources', 'Which searches, company pages, feeds or forwarded links should your agent use?', 'texts')],
    'volume': [_field('daily_target', 'What daily target would keep you motivated? Null leaves it unset.', 'optional_positive_integer')],
    'review_policy': [
        _field('learning_window', 'Offer one tap after how many consecutive filled applications need no new answers and have no reviewer flags?', 'positive_integer', recommendation=10),
        _field('workers', 'How many workers at once?', 'positive_integer', recommendation=3),
        _field('same_site_workers', 'How many workers may fill on the same site at once?', 'positive_integer', recommendation=1),
        _field('review', 'Choose reviewer frequency, evidence, re-fill review, disabled or merged roles, and other policy preferences.', 'object'),
    ],
    'notifications': [_field('preferences', 'Where should updates go, and what should ping straight away?', 'object')],
    'daily_run': [_field('schedule', 'Choose whether to run, how often, at what time and time zone; one summary per day is recommended.', 'object')],
    'mail': [_field('preferences', 'Choose mail watching, frequency, urgent replies, and reply/calendar/assessment assistance. Existing users retain their watcher position; new users start at their oldest known open application.', 'object')],
    'phone': [_field('choice', 'Would you like the iPhone app? Reuse Apple signing and a paired device if already set up.', 'text', choices=('yes', 'later', 'no'))],
    'tour_offer': [_field('choice', 'Want to try submitting to one job to see how it works? Start on the web with your chosen CV.', 'text', choices=('try', 'later', 'skip'))],
    'tour_job': [
        _field('job', 'Give one job link, or ask your agent to find one from your targets.', 'text'),
        _field('roles', 'Confirm app, model, reasoning effort and count for all six roles before starting.', 'roles'),
    ],
    'tour_result': [
        _field('outcome', 'Record the guided application outcome after the workflow returns.', 'text', choices=('submitted', 'paused', 'skipped')),
        _field('application_id', 'Which application was used? Empty is allowed only when skipped.', 'string'),
    ],
    'continue_setup': [_field('continue', 'Continue with sources, volume, review policy, notifications, daily run, mail and phone?', 'boolean')],
}


def _path(home):
    root = material_root(home)
    path = root / '.private/onboarding.json'
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise Refused('ONBOARDING_PATH', 'Onboarding state must stay inside the career workspace.')
    return root, path


def _initial():
    return {'version': 1, 'revision': 0, 'answers': {}, 'review_mode': 'two_tap',
            'learning_window': 10, 'learning': [], 'role_choices': {}}


def _load(path):
    try:
        state = read_json(path)
    except (ValueError, OSError) as error:
        raise Refused('ONBOARDING_STATE', 'Cannot read onboarding state; restore the saved file.') from error
    if state is None:
        if path.exists():
            raise Refused('ONBOARDING_STATE', 'Onboarding state must be an object.')
        state = _initial()
        # A moved user arrives with the tap mode they already chose; learning starts on two taps only for new users.
        saved = read_json(path.parent.parent / 'settings.json', {})
        if isinstance(saved, dict) and saved.get('review_mode') in ('two_tap', 'one_tap'):
            state['review_mode'] = saved['review_mode']
        return state
    if (not isinstance(state, dict) or state.get('version') != 1
            or type(state.get('revision')) is not int or state['revision'] < 0
            or not isinstance(state.get('answers'), dict)
            or not isinstance(state.get('learning'), list)
            or type(state.get('learning_window')) is not int or state['learning_window'] < 1
            or state.get('review_mode') not in ('two_tap', 'one_tap')
            or not isinstance(state.get('role_choices'), dict)):
        raise Refused('ONBOARDING_STATE', 'Unsupported or invalid onboarding state; restore it before continuing.')
    for flag in ('review_mode_requested', 'learning_window_requested'):
        if flag in state and type(state[flag]) is not bool:
            raise Refused('ONBOARDING_STATE', 'Explicit preference request markers must be booleans.')
    if 'one_tap_offer' in state:
        offer = state['one_tap_offer']
        if (not isinstance(offer, dict) or offer.get('state') not in ('dispatching', 'queued', 'delivery_failed') or
                not isinstance(offer.get('attempt_id'), str) or not offer['attempt_id'] or
                not isinstance(offer.get('payload'), dict)):
            raise Refused('ONBOARDING_STATE', 'Preserve and inspect the learning-offer delivery receipt.')
    for entry in state['learning']:
        if (not isinstance(entry, dict) or not isinstance(entry.get('application_id'), str)
                or type(entry.get('needed_new_answers')) is not bool
                or type(entry.get('reviewer_flagged')) is not bool
                or ('filled' in entry and type(entry['filled']) is not bool)):
            raise Refused('ONBOARDING_STATE', 'Invalid saved learning observation.')
    for step, values in state['answers'].items():
        try:
            _validate(step, values)
        except Refused as error:
            raise Refused('ONBOARDING_STATE', 'Invalid saved onboarding answers.') from error
    if state['role_choices']:
        _roles(state['role_choices'])
    return state


def _next(state):
    answers = state['answers']
    for step in ('intake_resume', 'intake_roles', 'intake_companies'):
        if step not in answers:
            return step
    for index, (step, _) in enumerate(STEPS):
        if step not in answers:
            return step
        if index == 3 and not answers['intake_resume']['all_upfront']:
            tour = _tour_next(answers)
            if tour:
                return tour
            if 'continue_setup' not in answers or not answers['continue_setup']['continue']:
                return 'continue_setup'
    if answers['intake_resume']['all_upfront']:
        return _tour_next(answers)
    return None


def _tour_next(answers):
    if 'tour_offer' not in answers:
        return 'tour_offer'
    if answers['tour_offer']['choice'] == 'try':
        for step in ('tour_job', 'tour_result'):
            if step not in answers:
                return step
    return None


def _canonical_roles(values):
    values = copy.deepcopy(values)
    if isinstance(values, dict):
        for choice in values.values():
            if isinstance(choice, dict) and 'effort' in choice:
                if 'reasoning_effort' in choice and choice['effort'] != choice['reasoning_effort']:
                    raise Refused('ONBOARDING_ROLES', 'Conflicting reasoning effort answers.')
                choice['reasoning_effort'] = choice.pop('effort')
    _roles(values)
    return values


def _roles(values):
    if not isinstance(values, dict) or set(values) != set(ROLE_NAMES):
        raise Refused('ONBOARDING_ROLES', 'Explicit choices are required for all six roles.')
    for role, choice in values.items():
        if (not isinstance(choice, dict)
                or set(choice) != {'app', 'model', 'reasoning_effort', 'count', 'confirmed'}
                or any(not isinstance(choice.get(key), str) or not choice[key].strip() for key in ('app', 'model', 'reasoning_effort'))
                or type(choice.get('count')) is not int or choice['count'] < 0
                or choice.get('confirmed') is not True):
            raise Refused('ONBOARDING_ROLES', f'Confirm app, model, reasoning effort and count for {role}; count 0 disables a role.')


def _questions(step, state):
    fields = copy.deepcopy(QUESTIONS.get(step, []))
    if step == 'review_policy':
        fields.append(_field('roles', 'Confirm app, model, reasoning effort and count for coordinator, run agent, worker, drafter, reviewer and curator. Count 0 disables a role.', 'roles'))
    return fields


def _validate(step, values):
    if step not in QUESTIONS or not isinstance(values, dict):
        raise Refused('ONBOARDING_ANSWER', 'Choose a known onboarding step and an answers object.')
    fields = _questions(step, {})
    if set(values) != {field['name'] for field in fields}:
        raise Refused('ONBOARDING_ANSWER', 'Answer every listed field; unknown fields are not accepted.')
    for field in fields:
        value = values[field['name']]
        kind = field['type']
        valid = {
            'text': isinstance(value, str) and bool(value.strip()) if isinstance(value, str) else False,
            'string': isinstance(value, str),
            'texts': isinstance(value, list) and all(isinstance(item, str) and bool(item.strip()) for item in value) if isinstance(value, list) else False,
            'boolean': type(value) is bool,
            'object': isinstance(value, dict),
            'positive_integer': type(value) is int and value > 0 if type(value) is int else False,
            'optional_positive_integer': value is None or (type(value) is int and value > 0),
            'roles': True,
        }[kind]
        if not valid or ('choices' in field and value not in field['choices'] and not (step == 'cv_curation' and field['name'] == 'strategy')):
            raise Refused('ONBOARDING_ANSWER', 'Invalid answer for ' + field['name'] + '.')
        if kind == 'roles':
            _canonical_roles(value)
    if step == 'tour_result' and values['outcome'] != 'skipped' and not values['application_id'].strip():
        raise Refused('ONBOARDING_ANSWER', 'Record the guided application id for a submitted or paused tour.')
    try:
        json.dumps(values, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise Refused('ONBOARDING_ANSWER', 'Answers must be finite JSON data.') from error


def _view(state):
    step = _next(state)
    clean = 0
    for entry in reversed(state['learning']):
        if not entry.get('filled', True):
            continue
        if entry['needed_new_answers'] or entry['reviewer_flagged']:
            break
        clean += 1
    paused = step == 'continue_setup' and state['answers'].get(step) == {'continue': False}
    return {'version': 1, 'revision': state['revision'],
            'status': 'paused' if paused else 'complete' if step is None else 'in-progress',
            'next_step': step, 'questions': _questions(step, state),
            'ordered_steps': [{'id': key, 'title': title} for key, title in STEPS],
            'saved_answers': copy.deepcopy(state['answers']),
            'role_choices': copy.deepcopy(state['role_choices']),
            'review_mode': state['review_mode'], 'learning_window': state['learning_window'],
            'clean_applications': clean,
            'offer_one_tap': state['review_mode'] == 'two_tap' and clean >= state['learning_window'],
            'one_tap_offer': copy.deepcopy(state.get('one_tap_offer')),
            'cv_documents': copy.deepcopy(state.get('cv_documents')),
            'tour': {'client': 'web', 'requested': state['answers'].get('tour_offer', {}).get('choice') == 'try',
                     'job': state['answers'].get('tour_job', {}).get('job'),
                     'outcome': state['answers'].get('tour_result')},
            'submission_authority': False}


def plan(home):
    """Read the current interview and its exact answer fields without writing."""
    _, path = _path(home)
    return _view(_load(path))


def _cv_packet(root, state, selection, by):
    if (not isinstance(selection,dict) or not set(selection).issubset(
            {'suggestion_id','guidance_id','accepted_paths','seen','source'})
            or not {'accepted_paths','seen'}.issubset(selection)):
        raise Refused('CV_SETUP_SEEN','Confirm the observed CV receipt IDs, exact seen map and selected fact paths.')
    import cv_setup
    packet=cv_setup.attachment(root,expected_revision=state['revision'],by=by,**selection)
    # Onboarding configures its already confirmed intake copy. An old or
    # unrelated technical receipt cannot replace that current source silently.
    current=cv_setup._source(root)
    binding=packet['cv_documents']['source_binding']
    if any(current[key]!=binding[key] for key in ('path','sha256')):
        raise Refused('CV_SETUP_SOURCE_CHANGED','Extract the currently confirmed resume intake copy before applying its facts or strategy.')
    return packet


def _store_answer(state, step_id, values):
    values=copy.deepcopy(values)
    if step_id in ('review_policy','tour_job') and isinstance(values,dict) and 'roles' in values:
        values['roles']=_canonical_roles(values['roles'])
    _validate(step_id,values)
    state['answers'][step_id]=values
    if 'roles' in values and step_id in ('review_policy','tour_job'):
        state['role_choices']=copy.deepcopy(values['roles'])
    if step_id=='review_policy':state['learning_window']=values['learning_window']


def _bind_cv_profile(state,selection,by):
    if selection.get('suggestion_id') is not None and selection.get('accepted_paths'):
        from onboarding_apply import _digest
        reference={key:copy.deepcopy(selection[key]) for key in ('suggestion_id','accepted_paths')}
        reference['seen']={'suggestion':selection['seen']['suggestion']}
        if 'source' in selection:reference['source']=selection['source']
        state['cv_profile']={'version':1,'selection':reference,'confirmed_by':by,
                             'answer_digest':_digest(state['answers']['profile'])}


def answer(home, step_id, values, *, expected_revision=None, cv_documents=None, by=None):
    """Save only the current step; stale revisions and out-of-order answers refuse.

    A paused continue_setup may be answered again. tour_result is the caller's
    recorded outcome, not verification of submission; the workflow owns proof.
    """
    root, path = _path(home)
    with locked(root):
        state = _load(path)
        _revision(state, expected_revision)
        if step_id != _next(state):
            raise Refused('ONBOARDING_ORDER', 'Answer the current onboarding step first.')
        if cv_documents is not None:
            packet=_cv_packet(root,state,cv_documents,by)
            if 'profile_answer' in packet:
                if step_id!='profile':raise Refused('ONBOARDING_ORDER','Confirm CV-derived facts in the profile step.')
                from onboarding_apply import _merge
                values=_merge(packet['profile_answer'],values or {'facts':{}})
            state['cv_documents']={'selection':copy.deepcopy(cv_documents),'confirmed_by':by,**packet['cv_documents']}
        _store_answer(state,step_id,values)
        if cv_documents is not None and step_id=='profile':_bind_cv_profile(state,cv_documents,by)
        return _save(path, state)


def select_cv(home, selection, *, expected_revision, by):
    """Confirm guidance alone, or the current profile's quoted fact selection."""
    root,path=_path(home)
    with locked(root):
        state=_load(path)
        _revision(state,expected_revision)
        packet=_cv_packet(root,state,selection,by)
        if 'profile_answer' in packet:
            if _next(state)!='profile':raise Refused('ONBOARDING_ORDER','Confirm CV-derived facts in the profile step.')
            _store_answer(state,'profile',packet['profile_answer'])
            _bind_cv_profile(state,selection,by)
        state['cv_documents']={'selection':copy.deepcopy(selection),'confirmed_by':by,**packet['cv_documents']}
        return _save(path,state)


def _revision(state, expected):
    if expected is not None and (type(expected) is not int or expected != state['revision']):
        raise Refused('ONBOARDING_STALE', 'Onboarding changed; read the current plan and try again.')


def _save(path, state):
    state['revision'] += 1
    state['updated_at'] = now()
    write_json(path, state)
    return _view(state)


def record_learning(home, application_id, *, needed_new_answers, reviewer_flagged, filled=True):
    """Keep sticky observations and order applications by their first completed fill.

    Call once each fill/reviewer result is known, including early entry questions.
    Incomplete observations preserve facts but do not enter the clean-fill window.
    Updates retain any observed new answers or flags. Re-filling after an answer
    cannot turn that application into evidence that no answer was needed.
    """
    if (not isinstance(application_id, str) or not application_id.strip()
            or type(needed_new_answers) is not bool or type(reviewer_flagged) is not bool or type(filled) is not bool):
        raise Refused('ONBOARDING_LEARNING', 'Record an application id and explicit learning/review booleans.')
    root, path = _path(home)
    with locked(root):
        state = _load(path)
        entry = dict(application_id=application_id, needed_new_answers=needed_new_answers, reviewer_flagged=reviewer_flagged, filled=filled)
        for index, previous in enumerate(state['learning']):
            if previous['application_id'] == application_id:
                entry['needed_new_answers'] |= previous['needed_new_answers']
                entry['reviewer_flagged'] |= previous['reviewer_flagged']
                entry['filled'] |= previous.get('filled', True)
                if filled and not previous.get('filled', True):
                    state['learning'].pop(index)
                    state['learning'].append(entry)
                else:
                    state['learning'][index] = entry
                break
        else:
            state['learning'].append(entry)
        return _save(path, state)


def set_review_mode(home, mode, *, requested_by_user, expected_revision=None):
    """Save an explicit preference, including an early one-tap request.

    This never creates a current submission request or an application approval.
    The adapter must establish that requested_by_user reflects the user's choice.
    """
    root, path = _path(home)
    with locked(root):
        state = _load(path)
        _revision(state, expected_revision)
        _review_preferences(state, {'review_mode': mode}, requested_by_user=requested_by_user)
        return _save(path, state)


def _review_preferences(state, values, *, requested_by_user):
    """Update the existing learning state while the caller holds the workspace lock."""
    for key, value in values.items():
        if key == 'review_mode':
            if requested_by_user is not True or value not in ('one_tap', 'two_tap'):
                raise Refused('ONBOARDING_REVIEW_MODE', 'Changing review mode needs the user’s explicit request.')
        elif key == 'learning_window':
            if requested_by_user is not True or type(value) is not int or value < 1:
                raise Refused('ONBOARDING_LEARNING', 'Choose a positive learning window explicitly.')
        else:
            raise Refused('ONBOARDING_REVIEW_MODE', 'Choose review mode or the learning window.')
    for key, value in values.items():
        state[key] = value
        state[key + '_requested'] = True


def deliver_learning_offer(workflow):
    """Ask the coordinator to offer one tap once; never switch or retry delivery."""
    root, path = _path(workflow.root)
    with locked(root):
        state = _load(path)
        if state.get('one_tap_offer'):
            return copy.deepcopy(state['one_tap_offer'])
        view = _view(state)
        if not view['offer_one_tap']:
            return {'state':'not-eligible'}
        payload = dict(clean_applications=view['clean_applications'], learning_window=view['learning_window'],
            review_mode='two_tap', onboarding_revision=state['revision'],
            message='Offer the person a choice to keep two taps or switch to one tap. Explain that one tap fills and submits only the applications they currently name; questions and reviewer flags follow their configured review preferences. Do not invent unknown personal facts, switch preferences or create an application request without their explicit choice.')
        offer = dict(attempt_id=uuid4().hex, state='dispatching', attempted_at=now(), payload=payload)
        state['one_tap_offer'] = offer
        _save(path, state)  # Persist before /ask: lost acknowledgement must not resend.
    from orchestration import Orchestrator
    try:
        result = Orchestrator(root, agents=workflow.agents).event('one-tap-offer', payload)
    except Exception as error:
        result = dict(ok=False, state='delivery_failed', error=dict(
            code=error.code if isinstance(error, Refused) else 'COORDINATOR_DELIVERY',
            message='Inspect the existing learning-offer attempt before any manual recovery.'))
    with locked(root):
        state = _load(path)
        if state.get('one_tap_offer', {}).get('attempt_id') != offer['attempt_id']:
            raise Refused('ONBOARDING_STATE', 'Learning-offer delivery state changed; inspect its receipt.')
        offer = dict(state['one_tap_offer'], state=result['state'], delivery=result, finished_at=now())
        state['one_tap_offer'] = offer
        _save(path, state)
        return copy.deepcopy(offer)


def set_learning_window(home, window, *, requested_by_user, expected_revision=None):
    """Adjust the learning recommendation after setup without discarding observations."""
    root, path = _path(home)
    with locked(root):
        state = _load(path)
        _revision(state, expected_revision)
        _review_preferences(state, {'learning_window': window}, requested_by_user=requested_by_user)
        return _save(path, state)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('plan')
    save = sub.add_parser('answer')
    save.add_argument('step_id')
    save.add_argument('--answers-file', type=Path, required=True)
    save.add_argument('--revision', type=int)
    args = parser.parse_args(argv)
    try:
        if args.command == 'plan':
            result = plan(args.home)
        else:
            try:
                values = json.loads(args.answers_file.read_text())
            except (ValueError, OSError) as error:
                raise Refused('ONBOARDING_ANSWER', 'Cannot read a JSON answers file.') from error
            result = answer(args.home, args.step_id, values, expected_revision=args.revision)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Refused as error:
        print(json.dumps({'ok': False, 'code': error.code, 'error': str(error)}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
