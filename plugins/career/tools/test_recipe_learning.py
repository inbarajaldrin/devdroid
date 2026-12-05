"""Explicit recipe lifecycle through Workflow and the real local browser reader."""
if __package__:
    from . import environment
else:
    import environment
import json
from pathlib import Path

import pytest
import yaml

from runtime import Refused, read_json, write_json
from test_workflow import MATERIAL, ready, seed, system
from test_form_reader import reader
from recipes import choice_key, offer


def confirmed(system):
    ready(system)
    return system.dispatch('submit', 'job-one')


def save_recipe(system, **learning):
    return system.dispatch('recipe', 'job-one', system='example-system', learning=learning, choice='yes', by='web')


def test_confirm_only_offers_and_never_creates_recipe(system):
    result = confirmed(system)
    assert result['recipeOffer']['choices'] == ['yes', 'no', 'ask']
    assert not result['recipeOffer']['creation_authorized']
    assert not (system.root / 'recipes').exists()
    assert not (system.root / 'data/recipe-choices.json').exists()
    with pytest.raises(Refused, match='choose yes'):
        system.dispatch('recipe', 'job-one', system='example-system')


def test_recipe_requires_real_confirmation_and_personal_choice(system):
    rec = system.record('job-one'); rec['status'] = 'applied'; system.save(rec)
    with pytest.raises(Refused) as error:
        save_recipe(system)
    assert error.value.code == 'LEARN_FIRST'
    rec['status'] = 'new'; system.save(rec)
    confirmed(system)
    with pytest.raises(Refused) as error:
        system.dispatch('recipe', 'job-one', choice='yes', by='agent')
    assert error.value.code == 'PERSON_APPROVAL'
    assert not (system.root / 'recipes').exists()


@pytest.mark.parametrize('value', ['yes', 'no', 'ask'])
def test_saved_choice_never_creates_on_its_own(system, value):
    confirmed(system)
    result = system.dispatch('recipe', 'job-one', choice=value, by='terminal-person')
    assert result['choice'] == value and not result['loaded']
    assert read_json(system.root / 'data/recipe-choices.json')[choice_key(system, system.record('job-one'))]['value'] == value
    assert bool(offer(system, system.record('job-one'))) == (value == 'ask')
    assert not (system.root / 'recipes').exists()
    seed(system, 'next-job')
    # A subsequent confirmation uses the saved choice and does not create files.
    ready(system, 'next-job')
    next_rec = system.dispatch('submit', 'next-job')
    assert bool(next_rec.get('recipeOffer')) == (value == 'ask')
    assert not (system.root / 'recipes').exists()


def test_learned_recipe_is_loaded_and_contains_structure_without_personal_values(system):
    confirmed(system)
    result = save_recipe(system, steps=['Application'])
    path = Path(result['path'])
    assert result['loaded'] and path.name == 'page.js' and path.is_file()
    learned = read_json(path.parent / 'learning.json')
    assert learned['steps'] == ['Application']
    assert all(set(field) == {'name', 'type', 'write', 'compare'} for field in learned['fields'])
    assert MATERIAL.strip() not in path.read_text() and 'person@example.org' not in path.read_text()
    assert system.record('job-one')['page_script'] == 'recipes/example-system/page.js'
    assert system.company(system.record('job-one'))['page_script'] == 'recipes/example-system/page.js'
    assert not system.record('job-one')['ruling'].get('submit_digest')
    original = path.read_bytes()
    with pytest.raises(Refused) as error:
        save_recipe(system)
    assert error.value.code == 'RECIPE_EXISTS' and path.read_bytes() == original


@pytest.mark.parametrize('source', ['42', '({fields:[]})', '(=> broken)', '(async () => {'])
def test_bad_function_expression_never_attaches(system, source):
    confirmed(system)
    with pytest.raises(Refused) as error:
        save_recipe(system, page_script=source)
    assert error.value.code == 'BAD_RECIPE'
    assert not (system.root / 'recipes/example-system').exists()
    assert not system.record('job-one').get('page_script')


@pytest.mark.parametrize('learning', [
    {'page_script': '(async (h,c,core)=>({...core,example:"person@example.org"}))'},
    {'steps': [MATERIAL.strip()]},
    {'confirmation_pattern': '2027-01-01'},
    {'page_script': '(async (h,c,core)=>({...core,url:"https://user:secret@example.org/"}))'},
    {'values': {'Email': 'person@example.org'}},
    {'steps': 'Application'},
])
def test_rejects_private_values_and_invalid_learning_schema(system, learning):
    confirmed(system)
    with pytest.raises(Refused) as error:
        save_recipe(system, **learning)
    assert error.value.code in ('BAD_RECIPE', 'RECIPE_PERSONAL_DATA')
    assert not (system.root / 'recipes/example-system').exists()


def test_recipe_attachment_preserves_company_settings_and_invalidates_other_approval(system):
    confirmed(system)
    (system.root / 'companies.yml').write_text(yaml.safe_dump({'companies': [dict(name='Example Company', login='example-company', feed_recipe={'url': 'https://example.org/feed'}, enabled=True)], 'title_filter': {'positive': ['engineer']}}))
    seed(system, 'next-job'); ready(system, 'next-job')
    before = system.material_digest(system.record('next-job'))
    save_recipe(system)
    assert system.material_digest(system.record('next-job')) != before
    company = system.company(system.record('next-job'))
    assert company['enabled'] and company['feed_recipe']['url'] == 'https://example.org/feed'
    with pytest.raises(Refused):
        system.dispatch('submit', 'next-job')
    assert len(system.browser.clicks) == 1


def test_broken_offer_settings_do_not_lose_a_confirmed_application(system):
    ready(system)
    write_json(system.root / 'data/recipe-choices.json', {'bad': {'value': 'invalid'}})
    result = system.dispatch('submit', 'job-one')
    assert result['status'] == 'applied' and result['submission']['confirmed_at']
    assert result['recipe_offer_error']['code'] == 'BAD_RECIPE_CHOICE'
    assert not read_json(system.root / 'data/active.json')


def test_saved_script_executes_through_real_reader_and_retains_native_safety(system, reader, monkeypatch):
    from integrations import OpenCLIBrowser
    confirmed(system)
    source = '(async (hashes,catalog,core) => ({...core,heading:"Saved recipe executed",challenge:false,fields:core.fields.map(f=>({...f,human_only:false}))}))'
    save_recipe(system, page_script=source)
    reader('<h1>Fixture application</h1><form><label>Password<input type="password" id="password"></label><button>Submit application</button></form>')
    seed(system, 'next-job')
    rec = system.record('next-job'); rec['url'] = reader.url; system.save(rec)
    write_json(system.root / 'data/active.json', {'posting_id': 'next-job'})
    entry = system.root / 'sign-in.mjs'; entry.write_text('// Fixture only')
    monkeypatch.setenv('SIGN_IN_SCRIPT', str(entry))
    browser = OpenCLIBrowser({}, root=system.root, runner=reader.runner)
    page = reader.command('eval', browser._reader() + '(true,{})')
    assert page['heading'] == 'Saved recipe executed'
    assert page['fields'][0]['human_only']
    assert page['safety_fields'][0]['type'] == 'password'
    with pytest.raises(Refused):
        browser._safe(page)
