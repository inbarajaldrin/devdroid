# Source AST fixture only. Module execution is forbidden.
raise RuntimeError("Original source must never execute")

def fill_my_experience(p: WP.Page, ctx: dict, step: str) -> list[dict]:
    rows = []
    neutral = p.state().get('neutral')
    files = [f for f in p.fields() if f['widget'] == 'file']
    if files:
        ok, note = WP.replace_upload(p, files[0], str(ctx['resume']), neutral, fresh=True) if ctx['resume'] else (False, 'no resume')
        rows.append(make_row(step, 'Resume/CV', 'file', True, Path(str(ctx['resume'])).name if ok else None, f'resume ({ctx['resume_how']})', ok, note, field_key=files[0]['aid'] or 'input[type=file]'))
    else:
        rows.append(make_row(step, 'Resume/CV', 'file', True, None, f'resume ({ctx['resume_how']})', False, 'no file input on My Experience'))

    def by(aid, n):
        return next((f for f in p.fields() if f['aid'] == aid and f['aidNth'] == n), None)
    jobs = ctx['jobs']
    if jobs and (p.count(['formField-jobTitle']) or any(('work' in a['ctx'] or 'experience' in a['ctx'] for a in p.adds()))):
        have, why = WP.ensure_blocks(p, ['formField-jobTitle'], len(jobs), ['work', 'experience', 'employment'])
        if have < len(jobs):
            rows.append(make_row(step, 'work history', 'section', False, None, 'CV', False, f'only {have} of {len(jobs)} blocks: {why}'))
        for i, j in enumerate(jobs[:have]):
            src = f'CV: {j['source']}'
            for aid, name, val, vsrc in (('formField-jobTitle', 'job title', j['title'], src), ('formField-companyName', 'company', j['company'], src), ('formField-roleDescription', 'role description', j['description'], j.get('description_source') or src)):
                f = by(aid, i)
                if f:
                    ok, note = WP.set_text(p, f, val)
                    rows.append(_row_from(step, job_label(i, j, name), f, val if ok else None, ok, note, vsrc, wanted=val))
            if j['current'] and (f := by('formField-currentlyWorkHere', i)):
                ok, note = WP.set_checkbox(p, f, True)
                rows.append(_row_from(step, job_label(i, j, 'I currently work here'), f, 'Yes (ticked)' if ok else None, ok, note, src))
            end_nth = sum((1 for k in jobs[:i] if not k['current']))
            for aid, name, val, nth in (('formField-startDate', 'start date', j['start'], i), ('formField-endDate', 'end date', None if j['current'] else j['end'], end_nth)):
                f = by(aid, nth)
                if f and val:
                    ok, note = WP.set_date(p, f, val)
                    rows.append(_row_from(step, job_label(i, j, name), f, shown(p, f, val) if ok else None, ok, note, src, wanted=val))
    edus = ctx['education']
    anchors = ['formField-school', 'formField-schoolName']
    if edus and (p.count(anchors) or any(('education' in a['ctx'] for a in p.adds()))):
        have, why = WP.ensure_blocks(p, anchors, len(edus), ['education', 'school'])
        if have < len(edus):
            rows.append(make_row(step, 'education', 'section', False, None, 'profile: education', False, f'only {have} of {len(edus)} blocks: {why}'))
        for i, e in enumerate(edus[:have]):
            prof = ctx['profile']

            def erow(name, k, f, val, ok, note, shown_val):
                pk = f'education.{i}.{k}'
                differs = ok and shown_val != val
                return _row_from(step, edu_label(i, e, name), f, shown_val if ok else None, ok, f'{note} (profile says {val!r})' if differs else note, f'profile: {pk}', profile_key=pk if k != 'gpa' else None, profile_value=pval(prof, pk)[0], confirm=e['confirm'].get(k, False), wanted=val)
            school = by('formField-school', i) or by('formField-schoolName', i)
            if school and e['school']:
                if school['widget'] == 'multiselect':
                    cands = [c for c in (e.get('workday_name'), e['school'], e['school'].split(',')[0].strip()) if c]
                    ok, note = WP.pick_multiselect(p, school, cands[0], query=e.get('search_term') or e['school'].split(',')[0].strip(), strict=cands)
                else:
                    ok, note = WP.set_text(p, school, e['school'])
                rows.append(erow('school', 'school', school, e['school'], ok, note, shown(p, school, e['school'])))
            if e['degree'] and (f := by('formField-degree', i)):
                cands = degree_candidates(e['degree'], e.get('degree_alternatives'))
                ok, note = pick_strict_dropdown(p, f, cands)
                rows.append(erow('degree', 'degree', f, e['degree'], ok, note, shown(p, f, e['degree'])))
            fos = A.find_answer(ctx.get('answers'), 'Field of Study') if i == 0 else None
            if fos and (f := by('formField-fieldOfStudy', i)):
                ok, note = WP.pick_multiselect(p, f, fos, query=first_word(fos), strict=[fos])
                rows.append(_row_from(step, edu_label(i, e, 'field of study'), f, shown(p, f, fos) if ok else None, ok, note, 'answers file', wanted=fos))
            elif e['field'] and (f := by('formField-fieldOfStudy', i)):
                cands = field_candidates(e['field'], e.get('field_alternatives'))
                ok, note = WP.pick_multiselect(p, f, cands[0], query=first_word(e['field']), strict=cands)
                rows.append(erow('field of study', 'field', f, e['field'], ok, note, shown(p, f, e['field'])))
            if e['gpa'] and (f := by('formField-gradeAverage', i)):
                ok, note = WP.set_text(p, f, e['gpa'])
                rows.append(erow('GPA', 'gpa', f, e['gpa'], ok, note, e['gpa']))
            for aid, name, k in (('formField-firstYearAttended', 'first year attended', 'start'), ('formField-lastYearAttended', 'last year attended (or expected)', 'end')):
                if e[k] and (f := by(aid, i)):
                    y = str(e[k])[:4]
                    ok, note = WP.set_date(p, f, y)
                    rows.append(erow(name, k, f, y, ok, note, y))
    sk = by('formField-skills', 0)
    if sk:
        want = {x.lower() for x in ctx['skills']}
        for chip in WP.chips_of(sk):
            if not WP.skill_matches_any(chip, want):
                ok, note = WP.remove_chip(p, sk, chip)
                rows.append(make_row(step, f'skill removed: {chip}', 'multiselect', False, None if ok else chip, f'CV: {A.rel_career(SKILLS_TEX)}', ok, f'not on the sent CV; {note}', field_key='formField-skills'))
                sk = by('formField-skills', 0) or sk
    for s in ctx['skills'] if sk else []:
        ok, note = WP.skill(p, by('formField-skills', 0), s)
        rows.append(make_row(step, f'skill: {s}', 'multiselect', False, s if ok else None, f'CV: {A.rel_career(SKILLS_TEX)}', ok, note, field_key='formField-skills'))
    rows += fill_links(p, ctx, step)
    rows += fill_leftovers(p, ctx, step, {(r.get('field_key') or '').split('#')[0] for r in rows})
    return rows

FILLERS = {'my_information': fill_my_information, 'my_experience': fill_my_experience, 'questions': fill_questions, 'disclosures': fill_questions, 'self_id': fill_questions, 'unknown': fill_questions}

STEP_KINDS = [('create account|sign in', 'sign_in'), ('my information|personal information|contact information', 'my_information'), ('experience', 'my_experience'), ('questions|questionnaire', 'questions'), ('disclosures', 'disclosures'), ('self[- ]identif|disability', 'self_id'), ('^review', 'review')]

def page_kind(st: dict) -> str:
    if st.get('sign_in_wall'):
        return 'sign_in'
    if st.get('apply_manually'):
        return 'apply_popup'
    if (st.get('next_text') or '').strip().lower() == 'submit':
        return 'review'
    name = (st.get('step') or '').lower()
    for rx, kind in STEP_KINDS:
        if re.search(rx, name):
            return kind
    if st.get('apply') or st.get('continue_application'):
        return 'posting'
    if any(('assessment' in e.lower() for e in st.get('errors') or [])):
        return 'assessment'
    return 'unknown'
