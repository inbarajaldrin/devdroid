# Frozen source fixture: AST input only; original module initialization must never run.
from __future__ import annotations

import re

import sys

from datetime import date

from pathlib import Path

HERE = Path(__file__).resolve().parent

import apply as A

import ats_form as F

import bamboohr_page as BH

import custom_apply as C

FIXTURES = HERE / 'fixtures' / 'bamboohr'

SPECS = [('^firstName$', 'name.first_name'), ('^lastName$', 'name.last_name'), ('^email$', 'contact.email'), ('^phone$', 'contact.phone'), ('^FabricTextField-\\d+$', '@date_available')]

LEAVE = re.compile('talent (pool|community|network)|future (job )?opportunit|marketing|newsletter', re.I)

def date_available(ctx: dict, f: dict) -> dict:
    """The first day of the month answers.start_availability names, as mm/dd/yyyy (the box's placeholder)."""
    if not re.search('date available|available (to start|start date)|start date', f['label'], re.I):
        return C.resolve_reuse(f['label'], f['widget'], [o['text'] for o in f.get('options') or []], ctx)
    v = str(A.pget(ctx['profile'], 'answers.start_availability')[0] or '')
    m = re.search('\\b(january|february|march|april|may|june|july|august|september|october|november|december)\\s+(20\\d\\d)\\b', v, re.I)
    if not m:
        return {'needs': 'answers.start_availability names no month and year'}
    month = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'].index(m.group(1).lower()) + 1
    d = date(int(m.group(2)), month, 1)
    return {'value': f'{d.month:02d}/{d.day:02d}/{d.year}', 'alternatives': [], 'confirm': False, 'profile_key': 'answers.start_availability', 'profile_value': v, 'source': 'profile: answers.start_availability (first day of its month, mm/dd/yyyy)'}

def highest_finished(profile: dict, items: list[str]) -> str | None:
    """The menu item for his highest FINISHED degree (in-progress ones are not obtained): the item at that level,
    a 'Science' one first (his degrees are a B.Tech and an MS)."""
    done = [e for e in profile.get('education') or [] if not e.get('in_progress')]
    names = [str((e.get('degree') or {}).get('value') if isinstance(e.get('degree'), dict) else e.get('degree')) for e in done]
    best = max([C.level_of(n) or 0 for n in names] or [0])
    at = [i for i in items if C.level_of(i) == best]
    return next((i for i in at if re.search('science|engineering|technology', i, re.I)), at[0] if at else None)

def menu_rows(p, ctx: dict, st: dict, plan_only: bool) -> list[dict]:
    rows = []
    for m in st.get('menus') or []:
        f = {'label': m['label'], 'widget': 'select', 'required': m['required'], 'fid': 'menu:' + m['menu'], 'aid': m['menu'], 'options': [], 'value': m.get('value') or '', 'refs': {}}
        if plan_only:
            res = {'needs': 'a menu: read when filled'} if re.search('education', m['label'], re.I) else F.decide(SITE, ctx, f)
            r = C.make_row(F.STEP, m['label'], 'select', m['required'], res.get('value'), res.get('source'), True, 'planned (dry run): open the menu and pick', field_key=f['fid'])
            r.update(status='planned (dry run): ' + (f'would pick {res['value']!r}' if res.get('value') else 'read the menu'), verified=False)
            rows.append(r)
            continue
        ok, note, items = BH.pick_menu(p, m, '\x00', None)
        f['options'] = [{'text': i} for i in items]
        if re.search('highest education', m['label'], re.I):
            v = highest_finished(ctx['profile'], items)
            res = {'value': v, 'alternatives': [], 'confirm': False, 'profile_key': 'education', 'source': 'profile: education (highest finished degree; the PhD is in progress)'} if v else {'needs': f'no item at his highest finished degree in {items[:10]}'}
        else:
            res = F.decide(SITE, ctx, f)
        if 'needs' in res or 'blank' in res:
            why = res.get('needs') or res.get('blank')
            rows.append(F.need_row(f, why) if m['required'] else C.make_row(F.STEP, m['label'], 'select', False, None, None, None, f'optional ({why})', field_key=f['fid']))
            continue
        ok, note, _ = BH.pick_menu(p, m, str(res['value']).split('|')[0], res.get('alternatives'))
        r = C.make_row(F.STEP, m['label'], 'select', m['required'], p.menu_value(m['menu']) if ok else None, res.get('source'), ok, note, field_key=f['fid'], confirm=bool(res.get('confirm')))
        r['options'] = items
        if res.get('profile_key'):
            r['profile_key'] = res['profile_key']
        rows.append(r)
    return rows

def extra(p, ctx: dict, st: dict, fields: list[dict], plan_only: bool) -> tuple[list[dict], list[dict]]:
    left = []
    if st.get('recaptcha_box'):
        left.append({'label': "I'm not a robot (reCAPTCHA)", 'value': '', 'step': F.STEP, 'why': 'the user ticks it at submit; the harness never touches a CAPTCHA'})
    return (menu_rows(p, ctx, p.state(), plan_only), left)

def resume_shown(st: dict, name: str) -> bool:
    r = st.get('resume') or {}
    return bool(r.get('stored')) and name in (r.get('shown') or '')

SITE = F.Site(ats='bamboohr', name='BambooHR', page_cls=BH.BambooPage, form_url=BH.application_url, specs=SPECS, upload=BH.upload_resume, cookies=lambda p, st: None, resume_shown=resume_shown, fixtures={'real': FIXTURES / 'real_lunaroutpost_390.html'}, leave=LEAVE, extra=extra, special={'@date_available': date_available}, submit_text='Submit Application')

raise RuntimeError("Original source fixture must never execute")
