"""Six neutral role editors use actual catalogs and confirmed configuration HTTP."""
if __package__:
    from . import environment
else:
    import environment

import json

from roles import ROLE_NAMES, RoleCatalog
from test_form_reader import reader
from test_onboarding_web import SetupUI, setup_server


class RoleUI(SetupUI):
    def __init__(self, browser, origin):
        self.browser = browser
        browser.command('open', origin + '/web/#/you/agents')
        self.eval("localStorage.setItem('careerapp.token','synthetic-setup-token');location.reload();true")
        self.wait("document.querySelectorAll('.role-editor').length===6")

    def element(self, role, attribute):
        return f'document.querySelector({json.dumps("[data-role-" + attribute + "=" + role + "]")})'

    def settings(self, role): return json.loads(self.eval(self.element(role, 'settings') + '.value'))

    def edit(self, role, settings):
        self.eval('(()=>{const input=' + self.element(role, 'settings') + ';input.value=' +
            json.dumps(json.dumps(settings)) + ";input.dispatchEvent(new Event('input',{bubbles:true}));return true})()")

    def confirm(self, role): self.click(f'[data-role-confirm={role}]')

    def save(self, role): self.click(f'.role-editor[data-role={role}] .role-save')

    def applied(self, role):
        self.wait(f"!!document.querySelector('.role-editor[data-role={role}] .role-receipt pre')")
        return json.loads(self.eval(f"document.querySelector('.role-editor[data-role={role}] .role-receipt pre').textContent"))

    def error(self, role, text):
        self.wait(f"document.querySelector('.role-editor[data-role={role}] .role-error').textContent.includes(" + json.dumps(text) + ')')


def test_all_six_roles_require_explicit_complete_confirmed_choices_and_preserve_optional_prompt(reader, setup_server):
    root, origin, deliveries = setup_server
    ui = RoleUI(reader, origin)
    try:
        assert set(ui.eval("[...document.querySelectorAll('.role-editor')].map(form=>form.dataset.role)")) == set(ROLE_NAMES)
        assert ui.eval("[...document.querySelectorAll('[data-role-confirm]')].every(input=>!input.checked)")
        assert ui.settings('coordinator')['app'] is None and ui.settings('coordinator')['model'] is None
        assert ui.settings('coordinator')['reasoning_effort'] is None
        ui.save('coordinator'); ui.error('coordinator', 'app, model and reasoning_effort')
        assert not (root / 'roles').exists()
        for index, role in enumerate(ROLE_NAMES):
            original_prompt = RoleCatalog(root).get(role)['prompt']
            chosen = {**ui.settings(role), 'app':'codex', 'model':'explicit-fixture-model',
                'reasoning_effort':'high', 'enabled':True, 'count':index + 1, 'merged_into':None}
            ui.edit(role, chosen)
            ui.save(role); ui.error(role, 'Confirm this role')
            assert not (root / 'roles' / (role + '.md')).exists()
            ui.confirm(role)
            ui.edit(role, {**chosen, 'reasoning_effort':''})
            assert not ui.eval(ui.element(role, 'confirm') + '.checked')
            ui.confirm(role); ui.save(role); ui.error(role, 'reasoning_effort')
            assert not (root / 'roles' / (role + '.md')).exists()
            ui.edit(role, chosen); ui.confirm(role); ui.save(role)
            resolved = ui.applied(role)
            assert resolved['requested_role'] == role and resolved['name'] == role
            assert resolved['model'] == 'explicit-fixture-model' and resolved['reasoning_effort'] == 'high'
            assert RoleCatalog(root).get(role)['count'] == index + 1
            assert RoleCatalog(root).get(role)['prompt'] == original_prompt
            assert not ui.eval(ui.element(role, 'confirm') + '.checked')
        assert ui.settings('worker')['per_site'] == 1
        ui.click('[data-role-override=worker]')
        assert not ui.eval(ui.element('worker', 'prompt') + '.disabled')
        ui.confirm('worker'); ui.save('worker'); ui.error('worker', 'full replacement prompt')
        ui.eval("(()=>{const input=" + ui.element('worker', 'prompt') +
            ";input.value='My explicit worker instructions.';input.dispatchEvent(new Event('input',{bubbles:true}));return true})()")
        assert not ui.eval(ui.element('worker', 'confirm') + '.checked')
        ui.confirm('worker'); ui.save('worker')
        assert ui.applied('worker')['source_prompt'] == 'My explicit worker instructions.'
        ui.click('[data-role-override=worker]')
        ui.edit('worker', {**ui.settings('worker'), 'count':8})
        ui.confirm('worker'); ui.save('worker')
        assert ui.applied('worker')['source_prompt'] == 'My explicit worker instructions.'
        assert RoleCatalog(root).get('worker')['prompt'] == 'My explicit worker instructions.'
        paths = ui.eval("performance.getEntriesByType('resource').map(entry=>new URL(entry.name).pathname)")
        assert '/web/api/settings' not in paths and '/web/api/models' not in paths
        assert not deliveries and not (root / '.private/current-requests').exists()
    finally: reader.command('open', 'about:blank')


def test_merged_source_settings_and_prompt_stay_distinct_from_target_and_disabled_roles_need_no_default(reader, setup_server):
    root, origin, deliveries = setup_server
    catalog = RoleCatalog(root)
    catalog.save('worker', dict(app='codex', model='target-model', reasoning_effort='high', count=6, enabled=True), 'Worker target prompt')
    catalog.save('drafter', dict(merged_into='worker', count=2, enabled=True), 'Drafter source prompt')
    target_before = (root / 'roles/worker.md').read_bytes()
    ui = RoleUI(reader, origin)
    try:
        source = ui.settings('drafter')
        assert source['merged_into'] == 'worker' and source['count'] == 2 and source['model'] is None
        assert ui.eval("document.querySelector('.role-editor[data-role=drafter] .role-source-prompt').textContent") == 'Drafter source prompt'
        ui.edit('drafter', {**source, 'count':4}); ui.confirm('drafter'); ui.save('drafter')
        result = ui.applied('drafter')
        assert result['requested_role'] == 'drafter' and result['name'] == 'worker'
        assert result['count'] == 6 and result['editable_settings']['count'] == 4
        assert result['source_prompt'] == 'Drafter source prompt' and result['prompt'] == 'Worker target prompt'
        assert (root / 'roles/worker.md').read_bytes() == target_before
        source_before = (root / 'roles/drafter.md').read_bytes()
        ui.edit('drafter', {**source, 'merged_into':'drafter'}); ui.confirm('drafter'); ui.save('drafter')
        ui.error('drafter', 'cycle')
        assert (root / 'roles/drafter.md').read_bytes() == source_before
        ui.edit('reviewer', {**ui.settings('reviewer'), 'enabled':False})
        ui.confirm('reviewer'); ui.save('reviewer')
        assert not ui.applied('reviewer')['enabled']
        assert not RoleCatalog(root).get('reviewer')['enabled']
        assert ui.settings('reviewer')['model'] is None
        assert (root / 'roles/worker.md').read_bytes() == target_before
        assert not deliveries and not (root / '.private/current-requests').exists()
    finally: reader.command('open', 'about:blank')
