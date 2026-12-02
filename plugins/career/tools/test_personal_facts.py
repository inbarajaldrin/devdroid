"""Personal facts: synthetic dependencies and workspace data."""
import copy
import json
from pathlib import Path
import pytest
import yaml
import questions
from runtime import Refused, read_json, write_json
from test_workflow import Agents, Browser, Text, MATERIAL, ready, seed, system
from workflow import Workflow
from integrations import run as dependency_run
from testing.workflow_fakes import paths, profile_answer, ChoiceBrowser

@pytest.mark.parametrize('label', ['Describe a race condition you debugged', 'Explain OAuth authorization',
                                  'Describe an advisable optimization', 'How did you embrace change?'])
def test_technical_questions_are_drafted_not_person_fact_substrings(system, label):
    system.browser.fields.append({'name': label, 'type': 'textarea', 'required': True, 'value': ''})
    system.dispatch('pick', 'job-one', decision='approved')
    try: system.dispatch('fill', 'job-one')
    except Refused: pass
    assert any(role == 'drafter' and context['field']['name'] == label for role, context in system.agents.tasks)


@pytest.mark.parametrize('label', ['Do you have the right to work?', 'Are you eligible to work?', '18 or older',
                                  'Hispanic or Latino', 'Have you been convicted?', 'Work permit', 'Pronouns'])
def test_unknown_personal_facts_never_go_to_a_drafter(system, label):
    system.browser.fields.append({'name': label, 'type': 'text', 'required': True, 'value': ''})
    system.dispatch('pick', 'job-one', decision='approved')
    try: system.dispatch('fill', 'job-one')
    except Refused: pass
    assert not any(role == 'drafter' and context['field']['name'] == label for role, context in system.agents.tasks)


def test_authorization_is_country_scoped_and_reused_without_an_extra_step(system):
    label = 'Are you legally authorized to work in this country?'
    profile_answer(system, label, {'value': 'Yes', 'country': 'US'})
    record = system.record('job-one'); record['country'] = 'US'; system.save(record)
    system.browser.fields.append({'name': label, 'type': 'text', 'required': True, 'value': ''})
    system.dispatch('pick', 'job-one', decision='approved')
    review = system.dispatch('fill', 'job-one')
    box = next(box for box in review['boxes'] if box['name'] == label)
    assert box['state'] == 'approved'
    system.dispatch('box', 'job-one', name=label, decision='approve')
    system.dispatch('box', 'job-one', name='Why this role?', decision='approve')
    system.dispatch('approve-submit', 'job-one', fill_digest=system.review('job-one')["fill_digest"])
    system.dispatch('submit', 'job-one')
    seed(system, 'job-two')
    record = system.record('job-two'); record.update(country='DE', url='https://careers.example.org/job/2'); system.save(record)
    system.dispatch('pick', 'job-two', decision='approved')
    try: system.dispatch('fill', 'job-two')
    except Refused as error: assert error.code == 'MISSING_FACT'
    else:
        box = next(box for box in system.review('job-two')['boxes'] if box['name'] == label)
        assert box['state'] == 'pending' and box['value'] != 'Yes'


def test_unknown_optional_dropdown_is_left_untouched(system):
    system.browser = ChoiceBrowser()
    system.browser.fields.append({'name': 'Gender', 'type': 'select', 'required': False, 'options': ['Woman','Man','Decline'], 'value': ''})
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    assert not [row for row in system.browser.writes if row[0] == 'Gender']
    assert not questions.list_q(paths(system))


def test_declared_country_alternative_matches_an_exact_option(system):
    system.browser = ChoiceBrowser()
    system.browser.fields.append({'name': 'Country', 'type': 'select', 'required': True, 'options': ['United States','Canada'], 'value': ''})
    profile = yaml.safe_load((system.root/'profile.yml').read_text())
    profile['location'] = {'country': {'value': 'USA', 'alternatives': ['United States']}}
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    system.dispatch('pick', 'job-one', decision='approved')
    system.dispatch('fill', 'job-one')
    assert next(f['value'] for f in system.browser.fields if f['name'] == 'Country') == 'United States'


def test_unmatched_choice_has_a_questions_recovery_path(system):
    system.browser = ChoiceBrowser()
    system.browser.fields.append({'name': 'Country', 'type': 'select', 'required': True, 'options': ['United States','Canada'], 'value': ''})
    profile = yaml.safe_load((system.root/'profile.yml').read_text()); profile['location']={'country':'USA'}
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    system.dispatch('pick', 'job-one', decision='approved')
    with pytest.raises(Refused) as error: system.dispatch('fill', 'job-one')
    assert error.value.code == 'MISSING_FACT'
    inbox = questions.list_q(paths(system), 'open'); assert len(inbox) == 1
    questions.answer(paths(system), inbox[0]['id'], 'United States', by='phone')
    system.dispatch('fill', 'job-one')
    assert next(f['value'] for f in system.browser.fields if f['name'] == 'Country') == 'United States'


def test_persons_country_fact_survives_profile_edit_without_submission(system):
    label='Do you need visa sponsorship?'
    rec=system.record('job-one');rec['country']='US';system.save(rec)
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused,match='facts'):system.dispatch('fill','job-one')
    q=next(q for q in questions.list_q(paths(system)) if q['applies_to'].get('form_question'))
    questions.answer(paths(system),q['id'],'Yes',by='phone')
    # No approval or submission of this job is required to remember the person's fact.
    system.dispatch('release','job-one')
    profile=yaml.safe_load((system.root/'profile.yml').read_text());profile['contact']['phone']='555-0109'
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    seed(system,'job-two');rec=system.record('job-two');rec['country']='US';system.save(rec)
    system.dispatch('pick','job-two',decision='approved')
    review=system.dispatch('fill','job-two')
    box=next(b for b in review['boxes'] if b['name']==label)
    assert box['value']=='Yes' and box['state']=='approved'
    system.dispatch('release','job-two')
    seed(system,'job-three');rec=system.record('job-three');rec['country']='CA';system.save(rec)
    system.dispatch('pick','job-three',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-three')
    assert next(b for b in system.review('job-three')['boxes'] if b['name']==label)['value'] != 'Yes'


def test_confirmed_profile_memory_survives_unrelated_edits_but_essays_do_not(system):
    profile_answer(system,'Preferred contact method','Email')
    fact={'name':'Preferred contact method','options':[]}
    essay={'name':'Why this role?','options':[]}
    fact.update(disposition='profile',profile_key='standard_answers.Preferred contact method',scope='person',meaning='preferred contact method')
    fact_key=system.cache_key(fact,system.record('job-one'));essay_key=system.cache_key(essay,system.record('job-one'))
    profile=yaml.safe_load((system.root/'profile.yml').read_text());profile['contact']['phone']='555-0110'
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    assert system.cache_key(fact,system.record('job-one'))==fact_key
    assert system.cache_key(essay,system.record('job-one'))!=essay_key


def test_changed_fact_answer_invalidates_a_reviewed_fill(system):
    label='Do you require sponsorship?'
    rec=system.record('job-one');rec['country']='US';system.save(rec)
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=next(q for q in questions.list_q(paths(system)) if q['applies_to'].get('form_question'))
    questions.answer(paths(system),q['id'],'No',by='phone')
    system.dispatch('fill','job-one')
    for box in system.review('job-one')['boxes']:
        if box['state']!='approved':system.dispatch('box','job-one',name=box['name'],decision='approve')
    assert not system.gate('job-one')
    questions.answer(paths(system),q['id'],'Yes',by='phone')
    assert system.gate('job-one')


@pytest.mark.parametrize('label',['Are you a citizen of this country?','Your nationality','Permanent resident?',
                                  'Are you permitted to work here?','Are you at least 18 years old?'])
def test_person_fact_synonyms_are_not_drafted(system,label):
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    try:system.dispatch('fill','job-one')
    except Refused:pass
    assert not any(role=='drafter' and context['field']['name']==label for role,context in system.agents.tasks)


@pytest.mark.parametrize('label',['I accept the privacy policy','I acknowledge the disclosure','I certify these answers'])
def test_consent_synonyms_are_never_ticked_even_from_a_profile(system,label):
    profile_answer(system,label,'Yes')
    system.browser.fields.append({'name':label,'type':'checkbox','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    assert not any(name==label for name,*_ in system.browser.writes)


def test_changing_a_jobs_country_invalidates_authorization_and_its_approval(system):
    label='Do you need sponsorship?'
    rec=system.record('job-one');rec['country']='US';system.save(rec)
    profile_answer(system,label,{'value':'Yes','country':'US'})
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved');system.dispatch('fill','job-one')
    system.dispatch('box','job-one',name='Why this role?',decision='approve')
    system.dispatch('box','job-one',name=label,decision='approve')
    system.dispatch('approve-submit','job-one', fill_digest=system.review('job-one')["fill_digest"])
    rec=system.record('job-one');rec['country']='DE';system.save(rec)
    assert system.gate('job-one')
    system.dispatch('release','job-one')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    box=next(b for b in system.review('job-one')['boxes'] if b['name']==label)
    assert box['state']=='pending' and box['value']!='Yes'


def test_country_change_reuses_the_question_thread_without_reusing_old_facts(system):
    label='Do you need sponsorship?'
    rec=system.record('job-one');rec['country']='US';system.save(rec)
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=questions.list_q(paths(system))[0]
    questions.answer(paths(system),q['id'],'Yes',by='phone')
    system.dispatch('fill','job-one');system.dispatch('release','job-one')
    rec=system.record('job-one');rec['country']='DE';system.save(rec)
    assert label.casefold() not in system.question_answers('job-one')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    inbox=questions.list_q(paths(system));assert len(inbox)==1 and inbox[0]['status']=='open'
    assert inbox[0]['applies_to']['country']=='DE'
    assert [role for role,_ in system.agents.tasks].count('reviewer')==1


def test_personal_facts_reuse_across_roles_without_becoming_new_questions(system):
    label='Pronouns'
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=questions.list_q(paths(system))[0]
    questions.answer(paths(system),q['id'],'They/them',by='phone')
    resumed=system.dispatch('fill','job-one')
    assert next(b for b in resumed['boxes'] if b['name']==label)['state']=='approved'
    system.dispatch('release','job-one')
    seed(system,'job-two');rec=system.record('job-two');rec.update(company='Other Example',title='Different role');system.save(rec)
    system.dispatch('pick','job-two',decision='approved');review=system.dispatch('fill','job-two')
    fact=next(b for b in review['boxes'] if b['name']==label)
    assert fact['value']=='They/them' and fact['state']=='approved'
    assert len(questions.list_q(paths(system)))==1


def test_person_answer_stays_with_the_role_and_survives_unrelated_profile_edit(system):
    label='Which laboratory would you prefer for this role?'
    original=system.agents.task
    def task(role,context):
        if role=='drafter' and context['field']['name']==label:return {'value':None,'evidence':[]}
        return original(role,context)
    system.agents.task=task
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=questions.list_q(paths(system))[0];questions.answer(paths(system),q['id'],'Lab A',by='web')
    system.dispatch('release','job-one')
    profile=yaml.safe_load((system.root/'profile.yml').read_text());profile['contact']['phone']='555-0111'
    (system.root/'profile.yml').write_text(yaml.safe_dump(profile))
    seed(system,'same-role');rec=system.record('same-role');rec['url']=system.record('job-one')['url'];system.save(rec)
    system.dispatch('pick','same-role',decision='approved');review=system.dispatch('fill','same-role')
    assert next(b for b in review['boxes'] if b['name']==label)['value']=='Lab A'
    system.dispatch('release','same-role')
    seed(system,'different-role');system.dispatch('pick','different-role',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','different-role')
    assert next(b for b in system.review('different-role')['boxes'] if b['name']==label)['value']!='Lab A'


def test_unknown_job_country_asks_context_instead_of_reasking_a_known_fact(system):
    label='Do you need sponsorship?'
    profile_answer(system,label,{'value':'Yes','country':'US'})
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=questions.list_q(paths(system))[0]
    assert q['applies_to'].get('job_country') and label not in q.get('context','')
    assert [role for role,_ in system.agents.tasks].count('reviewer')==1
    assert questions.answer(paths(system),q['id'],'US',by='web').get('applied')
    review=system.dispatch('fill','job-one')
    assert next(b for b in review['boxes'] if b['name']==label)['value']=='Yes'
    assert next(b for b in review['boxes'] if b['name']==label)['state']=='approved'
    assert len(questions.list_q(paths(system)))==1


def test_explicit_same_polarity_alias_reuses_country_fact_without_asking(system):
    label='Require sponsorship?'
    rec=system.record('job-one');rec['country']='US';system.save(rec)
    system.browser.fields.append({'name':label,'type':'select','required':True,'options':['Yes','No'],'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=questions.list_q(paths(system))[0];questions.answer(paths(system),q['id'],'No',by='web')
    system.dispatch('release','job-one')
    field=next(f for f in system.browser.fields if f['name']==label)
    field.update(name='Do you need visa sponsorship?',options=['No','Yes'])
    seed(system,'job-two');rec=system.record('job-two');rec['country']='US';system.save(rec)
    system.dispatch('pick','job-two',decision='approved');review=system.dispatch('fill','job-two')
    box=next(b for b in review['boxes'] if b['name']==field['name'])
    assert box['value']=='No' and box['state']=='approved' and len(questions.list_q(paths(system)))==1


def test_role_specific_profile_reply_is_not_a_global_fact(system):
    reply='A reply about a different vacancy.'
    profile_answer(system,'Why this role?',reply)
    system.dispatch('pick','job-one',decision='approved');review=system.dispatch('fill','job-one')
    assert next(b for b in review['boxes'] if b['name']=='Why this role?')['value']!=reply
    seed(system,'job-two')
    field={'name':'Why this role?'}
    assert system.cache_key(field,system.record('job-one'))!=system.cache_key(field,system.record('job-two'))


def test_manual_answer_waits_for_country_then_reuses_without_asking_again(system):
    label='Do you need sponsorship?'
    system.browser.fields.append({'name':label,'type':'text','required':True,'value':''})
    system.dispatch('pick','job-one',decision='approved')
    with pytest.raises(Refused):system.dispatch('fill','job-one')
    q=questions.list_q(paths(system))[0]
    system.dispatch('box','job-one',name=label,decision='edit',value='No')
    system.dispatch('apply-edits','job-one')
    system.dispatch('box','job-one',name='Why this role?',decision='approve')
    assert system.gate('job-one')
    questions.answer(paths(system),q['id'],'US',by='web')
    review=system.dispatch('fill','job-one')
    assert next(b for b in review['boxes'] if b['name']==label)['value']=='No'
    assert len(questions.list_q(paths(system)))==1

