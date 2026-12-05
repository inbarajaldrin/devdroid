"""Health checks use actual layered adapters and a fixture process boundary."""
import environment

import hashlib
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

import pytest
import yaml

import doctor
import ota
from runtime import read_json, write_json
from site_adapters import OPENCLI_VERSION


class HealthFixture:
    def __init__(self, root):
        self.root = root
        self.calls = []
        self.proof_changes = {}

    def adapter(self, name, *, commands=None, capabilities=None, companies=None, reader=None):
        directory = Path.home() / '.opencli/clis' / name
        directory.mkdir(parents=True)
        (directory / 'NOTES.md').write_text('Fixture limitations remain available for manual discovery.')
        platform = dict(version=1, commands=commands or {}, capabilities=capabilities or {})
        if reader:
            (directory / 'reader.js').write_text(reader)
            platform['reader'] = dict(path='reader.js', sha256=hashlib.sha256(reader.encode()).hexdigest())
        write_json(directory / 'career.json', dict(version=1, opencli=OPENCLI_VERSION, site=name,
                   platform=platform, companies=companies or {}))
        return directory

    def targets(self, companies):
        (self.root / 'companies.yml').write_text(yaml.safe_dump(dict(companies=companies)))

    def run(self, argv, **kwargs):
        self.calls.append(argv)
        if argv == ['node', '--version']:
            output = 'v22.0.0'
        elif argv[1].endswith('browser-runtime.mjs'):
            assert argv[-1] == '--local-only'
            output = json.dumps(dict(ok=True))
        elif 'context' in argv:
            site = argv[argv.index('--site') + 1]
            url = urlsplit(argv[argv.index('--url') + 1])
            proof = dict(account=argv[3], site=site, status='browser-context', contextId='fixture-context',
                         origin=url.scheme + '://' + url.netloc, action='read')
            proof.update(self.proof_changes)
            output = json.dumps(dict(ok=True, data=proof))
        elif argv[0] == 'xcodebuild':
            output = 'Xcode 26'
        elif argv[0] == 'security':
            output = 'Fixture signing identity (FIXTURE)'
        else:
            assert argv[1].endswith('scan.mjs') and argv[-1] == '--dry-run', argv
            output = 'Fixture scanner dry run'
        return subprocess.CompletedProcess(argv, 0, stdout=output, stderr='')

    def inspect(self, *, offline=False):
        return doctor.inspect(self.root, offline=offline, run=self.run)

    def contexts(self):
        return [call for call in self.calls if 'context' in call]


@pytest.fixture
def health(tmp_path, monkeypatch):
    root = tmp_path / 'workspace'
    root.mkdir()
    resume = root / 'resume.txt'
    resume.write_text('Fixture resume')
    pdf = root / 'resume.pdf'
    pdf.write_bytes(b'Fixture PDF')
    write_json(root / 'settings.json', dict(account='jobs', notifications='Disabled', resume=str(resume), resume_pdf=str(pdf),
        roles={name: dict(enabled=False) for name in ('coordinator', 'run-agent', 'worker', 'drafter', 'reviewer', 'curator')},
        apple_team_id='FIXTURE', bundle_id_prefix='org.example', phone_device='fixture-phone', ota_base='https://fixture.invalid'))
    (root / 'profile.yml').write_text('name: Fixture Person\n')
    executable_directory = tmp_path / 'bin'
    executable_directory.mkdir()
    for name in ('xcodegen', 'xcrun'):
        executable = executable_directory / name
        executable.write_text('#!/bin/sh\nexit 99\n')
        executable.chmod(0o700)
    monkeypatch.setenv('PATH', str(executable_directory))
    for variable, name in (('SIGN_IN_SCRIPT', 'sign-in.mjs'), ('ASK_SCRIPT', 'ask.py')):
        entry = tmp_path / name
        entry.write_text('Fixture dependency; only its injected process boundary may run.')
        monkeypatch.setenv(variable, str(entry))
    ipa = root / 'fixture.ipa'
    ipa.write_bytes(b'Fixture IPA')
    ota.publish(ipa, '1', '1', 'org.example.careerapp', root / 'data/ota')
    return HealthFixture(root)


def command(name, **fields):
    return dict(name=name, help='Fixture ' + name, **fields)


def adapter_row(result, name):
    return next(row for row in result['checks'] if row['check'] == 'adapter:' + name)


def assert_healthy(result):
    assert result['ok'], [row for row in result['checks'] if not row['ok']]


def test_public_search_needs_no_employer_account_login_or_url(health):
    health.adapter('public', commands={'search': command('search', browser=False, transport='public')},
                   capabilities={'search': dict(status='implemented'), 'form': dict(status='core-at-observed-application-origin')})
    health.targets([dict(name='Public employer', adapter='public')])
    settings = read_json(health.root / 'settings.json')
    settings.pop('account')
    write_json(health.root / 'settings.json', settings)
    result = health.inspect()
    assert_healthy(result)
    row = adapter_row(result, 'Public employer')
    assert row['ok'] and not row['browser_required'] and not row['live_verified']
    assert row['capabilities']['search']['status'] == 'implemented'
    assert row['limitations']['form']['status'] == 'core-at-observed-application-origin'
    assert not result['live_verified'] and not health.contexts()


def test_manual_unsupported_capability_is_visible_without_employer_context(health):
    health.adapter('manual', capabilities={'search': dict(status='unsupported', code='ADAPTER_SEARCH_UNSUPPORTED', channel='email')})
    health.targets([dict(name='Manual employer', adapter='manual')])
    result = health.inspect()
    assert_healthy(result)
    row = adapter_row(result, 'Manual employer')
    assert row['limitations']['search']['channel'] == 'email'
    assert not row['live_verified'] and not result['live_verified'] and not health.contexts()


def test_only_eighteen_observed_browser_targets_need_contexts_among_seventy_three(health):
    layers, targets = {}, []
    for index in range(73):
        key = 'employer-' + str(index)
        layer = dict(version=1, login=key)
        if index < 18:
            layer['commands'] = {'form': command('form', browser=True, domain=key + '.invalid')}
        elif index < 71:
            layer['commands'] = {'search': command('search', browser=False, transport='public')}
            layer['capabilities'] = {'search': dict(status='implemented')}
        else:
            layer['capabilities'] = {'search': dict(status='unsupported', channel='manual-browser')}
        layers[key] = layer
        targets.append(dict(name=key, adapter='shared', adapter_company=key))
    health.adapter('shared', companies=layers)
    health.targets(targets)
    result = health.inspect()
    assert_healthy(result)
    assert len(health.contexts()) == 18
    assert len([row for row in result['checks'] if row['check'].startswith('adapter:')]) == 73
    assert not result['live_verified']


@pytest.mark.parametrize('evidence', ['posting', 'declared-origin', 'known-url'])
def test_browser_adapter_uses_known_application_or_declared_origin(health, evidence):
    fields = dict(browser=True)
    if evidence != 'known-url':
        fields['domain'] = 'apply.invalid'
    health.adapter('browser', commands={'form': command('form', **fields)})
    target = dict(name='Browser employer', adapter='browser')
    if evidence == 'posting':
        target['careers_url'] = 'https://careers.invalid/openings'
        write_json(health.root / 'data/postings/fixture.json', dict(company='Browser employer',
                   posting=dict(apply_url='https://apply.invalid/application/fixture')))
    elif evidence == 'known-url':
        target['url'] = 'https://apply.invalid/application/fixture'
    health.targets([target])
    result = health.inspect()
    assert_healthy(result)
    argv = health.contexts()[0]
    expected = 'https://apply.invalid/' if evidence == 'declared-origin' else 'https://apply.invalid/application/fixture'
    assert argv[argv.index('--url') + 1] == expected
    assert argv[argv.index('--site') + 1] == 'browser'
    assert adapter_row(result, target['name'])['browser_required']


def test_unbound_browser_adapter_fails_without_fabricating_an_employer_origin(health):
    health.adapter('unbound', commands={'form': command('form', browser=True)})
    health.targets([dict(name='Unbound', adapter='unbound')])
    result = health.inspect()
    failures = [row for row in result['checks'] if row['check'] == 'sign-in context' and not row['ok']]
    assert not result['ok'] and not result['live_verified'] and not health.contexts()
    assert failures[0]['code'] == 'ADAPTER_DOMAIN_UNBOUND'


@pytest.mark.parametrize('problem,code', [('missing-layer', 'ADAPTER_LAYER_MISSING'), ('reader', 'ADAPTER_READER_CHANGED'),
    ('pending', 'ADAPTER_FEED_MAPPING_REQUIRED'), ('missing-command', 'ADAPTER_COMMAND_MISSING'), ('missing-adapter', 'ADAPTER_MISSING')])
def test_missing_or_invalid_adapter_capabilities_fail_before_any_context(health, problem, code):
    capabilities = {'search': dict(status='implemented')}
    if problem == 'pending':
        capabilities['search'] = dict(status='pending', code='ADAPTER_FEED_MAPPING_REQUIRED')
    directory = health.adapter('broken', capabilities=capabilities, reader='() => ({fixture:true})')
    target = dict(name='Broken', adapter='broken')
    if problem == 'missing-layer':
        target['adapter_company'] = 'absent'
    elif problem == 'reader':
        (directory / 'reader.js').write_text('() => ({changed:true})')
    elif problem == 'missing-adapter':
        target['adapter'] = 'absent'
    health.targets([target])
    result = health.inspect()
    row = adapter_row(result, 'Broken')
    assert not result['ok'] and not result['live_verified'] and not health.contexts()
    assert not row['ok'] and row['code'] == code


@pytest.mark.parametrize('changes', [dict(origin='https://wrong.invalid'), dict(account='wrong'), dict(status='signed-in'),
                                   dict(action='fill'), dict(contextId='')])
def test_browser_context_receipt_still_requires_exact_read_proof(health, changes):
    health.adapter('browser', commands={'form': command('form', browser=True, domain='apply.invalid')})
    health.targets([dict(name='Browser', adapter='browser')])
    health.proof_changes = changes
    result = health.inspect()
    assert not result['ok'] and not result['live_verified']
    assert len(health.contexts()) == 1


@pytest.mark.parametrize('missing', ['login', 'url'])
def test_unadapted_legacy_company_still_requires_registered_context(health, missing):
    target = dict(name='Legacy', login='legacy', url='https://legacy.invalid/apply')
    target.pop(missing)
    health.targets([target])
    result = health.inspect()
    assert not result['ok'] and not result['live_verified'] and not health.contexts()
    assert any(row['check'] == 'sign-in context' and not row['ok'] for row in result['checks'])


def test_offline_public_adapter_metadata_is_checked_without_context_or_scan(health):
    health.adapter('public', commands={'search': command('search', browser=False, transport='public')})
    health.targets([dict(name='Public', adapter='public')])
    result = health.inspect(offline=True)
    assert adapter_row(result, 'Public')['ok']
    assert not result['live_verified'] and not health.contexts()
    assert not any(call[-1] == '--dry-run' for call in health.calls)
    assert not any(row['check'] == 'sign-in context' for row in result['checks'])
