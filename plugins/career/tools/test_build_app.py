"""Real build orchestration with fake Xcode commands and a scratch export."""
if __package__:
    from . import environment
else:
    import environment
from pathlib import Path
import plistlib
import subprocess
import shutil
import json

import pytest

from build_app import build
import build_app
import ota
from runtime import read_json, write_json
from setup import prepare
from runtime import Refused


def test_archive_export_publish_uses_workspace_signing_and_reserves_builds(tmp_path, monkeypatch):
    prepare(tmp_path, platform='darwin')
    write_json(tmp_path / 'settings.json', {'apple_team_id':'SYNTHETIC', 'bundle_id_prefix':'org.example',
                                           'ota_base':'https://deploy.example.org'})
    calls = []
    source = tmp_path / 'plugin-shell'
    shutil.copytree(build_app.SHELL, source)
    monkeypatch.setattr(build_app, 'SHELL', source)
    monkeypatch.setattr(build_app, 'shell_hash', lambda: __import__('screens').shell_hash(source))
    def xcode(argv, **kwargs):
        calls.append((argv, kwargs))
        assert kwargs['env']['APPLE_TEAM_ID'] == 'SYNTHETIC'
        assert kwargs['env']['BUNDLE_ID_PREFIX'] == 'org.example'
        assert kwargs['cwd'].name == 'app' and kwargs['cwd'] != tmp_path / 'app'
        assert (kwargs['cwd'] / 'Sources/CareerApp.swift').is_file()
        if 'archive' in argv:
            assert 'CURRENT_PROJECT_VERSION=1' in argv
            archive = Path(argv[argv.index('-archivePath') + 1])
            app = archive / 'Products/Applications/Career.app'
            app.mkdir(parents=True)
            (app / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier':'org.example.careerapp',
                                                            'CFBundleShortVersionString':'1.0'}))
        elif '-exportArchive' in argv:
            options = plistlib.loads(Path(argv[argv.index('-exportOptionsPlist') + 1]).read_bytes())
            assert options['teamID'] == 'SYNTHETIC' and options['method'] == 'debugging'
            export = Path(argv[argv.index('-exportPath') + 1])
            export.mkdir()
            (export / 'Career.ipa').write_bytes(b'PK synthetic export')
        return subprocess.CompletedProcess(argv, 0)
    result = build(tmp_path, run=xcode)
    assert result['build']['build'] == '1'
    assert result['url'].startswith('https://deploy.example.org/app/install/')
    assert (tmp_path / 'data/ota/Career.ipa').read_bytes() == b'PK synthetic export'
    assert len(calls) == 3
    assert result['changed'] and result['build']['shell_hash'] == build_app.shell_hash()
    write_json(tmp_path / 'mods/web/notes.json', dict(api_version=1, id='notes'))
    assert build(tmp_path, run=lambda *a, **k:pytest.fail('Unchanged shell must not run Xcode'))['changed'] is False
    assert not (tmp_path / 'app/Career.xcodeproj').exists()
    token = (tmp_path / '.private/ota_token').read_text()
    (source / 'Sources/Pairing.swift').write_text((source / 'Sources/Pairing.swift').read_text() + '\n// synthetic shell change\n')
    def fail(argv, **kwargs):
        raise subprocess.CalledProcessError(1, argv)
    with pytest.raises(subprocess.CalledProcessError):
        build(tmp_path, run=fail)
    assert (tmp_path / '.private/phone/build-number').read_text().strip() == '2'
    assert ota.info(tmp_path / 'data/ota')['build'] == '1'
    assert (tmp_path / '.private/ota_token').read_text() == token


@pytest.fixture
def push_build(tmp_path, monkeypatch):
    """Only the Xcode process boundary is synthetic; selected templates/plan/publication are real."""
    source = tmp_path / 'shell'
    shutil.copytree(build_app.SHELL, source)
    monkeypatch.setattr(build_app, 'SHELL', source)
    monkeypatch.setattr(build_app, 'shell_hash', lambda: __import__('screens').shell_hash(source))
    settings = dict(apple_team_id='TEAMTEST01', bundle_id_prefix='org.fixture', ota_base='https://deploy.invalid',
        phone_push=dict(enabled=True, environment='development', topic='org.fixture.careerapp',
                        kinds=['question'], sound=False))
    write_json(tmp_path / 'settings.json', settings)
    class Boundary:
        def __init__(self): self.calls=[]; self.archives=[]; self.wrong_environment=None
        def __call__(self, argv, **kwargs):
            self.calls.append((argv, kwargs))
            assert kwargs['check'] is True and kwargs['cwd'] != source
            if 'archive' in argv:
                app_source = kwargs['cwd']
                info = plistlib.loads((app_source / 'Resources/Info.plist').read_bytes())
                entitlement = plistlib.loads((app_source / 'Resources/Push.entitlements').read_bytes())
                self.archives.append(dict(argv=argv, info=info, entitlement=entitlement, env=kwargs['env'],
                    spec=__import__('yaml').safe_load((app_source/'project.yml').read_text()),
                    host_entitlement=plistlib.loads((app_source/'Resources/Host.entitlements').read_bytes()) if (app_source/'Resources/Host.entitlements').exists() else {}))
                archive = Path(argv[argv.index('-archivePath') + 1]) / 'Products/Applications/Career.app'
                archive.mkdir(parents=True)
                info.update(CFBundleIdentifier=kwargs['env']['BUNDLE_ID_PREFIX']+'.careerapp', CFBundleShortVersionString='1.0')
                if self.wrong_environment is not None: info['CareerAPNSEnvironment']=self.wrong_environment
                (archive/'Info.plist').write_bytes(plistlib.dumps(info))
                if info.get('CareerShareAppGroup'):
                    extension = archive/'PlugIns/CareerShare.appex'
                    extension.mkdir(parents=True)
                    (extension/'Info.plist').write_bytes(plistlib.dumps(dict(
                        CFBundleIdentifier=kwargs['env']['BUNDLE_ID_PREFIX']+'.careerapp.share',
                        CareerShareAppGroup=info['CareerShareAppGroup'])))
                    self.archives[-1]['share_spec'] = __import__('yaml').safe_load(
                        (app_source/'Sources/ShareExtension/project.yml').read_text())
                    self.archives[-1]['share_entitlement'] = plistlib.loads(
                        (app_source/'Resources/ShareExtension/Share.entitlements').read_bytes())
            elif '-exportArchive' in argv:
                options=plistlib.loads(Path(argv[argv.index('-exportOptionsPlist')+1]).read_bytes())
                assert options['teamID'] == kwargs['env']['APPLE_TEAM_ID']
                export=Path(argv[argv.index('-exportPath')+1]);export.mkdir()
                (export/'Career.ipa').write_bytes(b'PK synthetic Xcode export')
            return subprocess.CompletedProcess(argv,0)
    return tmp_path,source,settings,Boundary()


@pytest.mark.parametrize('environment', ['development', 'production'])
def test_explicit_push_build_selects_actual_contract_and_scratch_templates(push_build, environment, monkeypatch):
    root,source,settings,boundary=push_build
    settings['phone_push']['environment']=environment;write_json(root/'settings.json',settings)
    monkeypatch.setenv('CAREER_APNS_ENVIRONMENT','ambient-wrong')
    monkeypatch.setenv('CODE_SIGN_ENTITLEMENTS','other.entitlements')
    original={path.relative_to(source):path.read_bytes() for path in source.rglob('*') if path.is_file()}
    preview=build_app.plan(root)
    assert preview['requires_build'] and not (root/'.private').exists()
    assert not (root/'data').exists() and not boundary.calls
    result=build(root,run=boundary)
    capture=boundary.archives[0]
    assert 'CAREER_APNS_ENVIRONMENT='+environment in capture['argv']
    assert not any(arg.startswith('CODE_SIGN_ENTITLEMENTS=') for arg in capture['argv'])
    spec = capture['spec']
    assert spec['targets']['Career']['settings']['base']['CODE_SIGN_ENTITLEMENTS'] == 'Resources/Host.entitlements'
    assert capture['host_entitlement'] == {'aps-environment': environment}
    assert capture['env']['APPLE_TEAM_ID']=='TEAMTEST01' and capture['env']['BUNDLE_ID_PREFIX']=='org.fixture'
    assert capture['env']['CAREER_APNS_ENVIRONMENT']==environment and 'CODE_SIGN_ENTITLEMENTS' not in capture['env']
    assert capture['info']['CareerAPNSEnvironment']==capture['entitlement']['aps-environment']==environment
    assert result['build']['bundle_id']=='org.fixture.careerapp'
    assert result['build']['shell_hash']==preview['configuration']['shell_hash']
    assert result['build']['build_configuration_hash']==preview['build_configuration_hash']
    assert {path.relative_to(source):path.read_bytes() for path in source.rglob('*') if path.is_file()}==original
    assert build_app.plan(root)['requires_build'] is False
    assert build(root,run=lambda *a,**k:pytest.fail('same selected build must reuse publication'))['changed'] is False
    assert not (root/'.private/apns.json').exists()  # No provider credentials are required to compile.


@pytest.mark.parametrize('policy', [None, {'enabled':False}])
def test_nonpush_build_has_no_ambient_push_settings_and_equivalent_off_hash(push_build, policy, monkeypatch):
    root,source,settings,boundary=push_build
    settings.pop('phone_push')
    if policy is not None: settings['phone_push']=policy
    write_json(root/'settings.json',settings)
    monkeypatch.setenv('CAREER_APNS_ENVIRONMENT','production')
    monkeypatch.setenv('CODE_SIGN_ENTITLEMENTS','ambient.entitlements')
    result=build(root,run=boundary);capture=boundary.archives[0]
    assert capture['info']['CareerAPNSEnvironment']==''
    assert not any(arg.startswith(('CAREER_APNS_ENVIRONMENT=','CODE_SIGN_ENTITLEMENTS=')) for arg in capture['argv'])
    assert all(name not in capture['env'] for name in ('CAREER_APNS_ENVIRONMENT','CODE_SIGN_ENTITLEMENTS'))
    settings['phone_push']={'enabled':False};write_json(root/'settings.json',settings)
    assert not build_app.plan(root)['requires_build']
    assert build(root,run=lambda *a,**k:pytest.fail('off policies are equivalent'))['build']==result['build']


@pytest.mark.parametrize('change', ['environment','missing-environment','topic','team','enabled'])
def test_push_configuration_invalid_before_any_build_process_or_counter(push_build, change):
    root,source,settings,boundary=push_build
    if change=='missing-environment':settings['phone_push'].pop('environment')
    elif change=='team':settings['apple_team_id']='new-identity-default'
    elif change=='enabled':settings['phone_push']['enabled']='yes'
    else:settings['phone_push'][change]='invented'
    write_json(root/'settings.json',settings)
    with pytest.raises(Refused):build(root,run=boundary)
    assert not boundary.calls and not (root/'.private/phone/build-number').exists()


@pytest.mark.parametrize('change', ['contract','entitlement','info','malformed-plist'])
def test_unsupported_declared_push_artifact_holds_before_build(push_build,change):
    root,source,settings,boundary=push_build
    if change=='contract':
        path=source/'push-contract.json';value=json.loads(path.read_text());value['entitlements_path']='../foreign.entitlements'
        path.write_text(json.dumps(value))
    elif change=='malformed-plist':
        (source/'Resources/Push.entitlements').write_bytes(b'<?xml broken')
    else:
        path=source/('Resources/Push.entitlements' if change=='entitlement' else 'Resources/Info.plist')
        value=plistlib.loads(path.read_bytes())
        value['aps-environment' if change=='entitlement' else 'CareerAPNSEnvironment']='production'
        path.write_bytes(plistlib.dumps(value))
    with pytest.raises(Refused) as error:build(root,run=boundary)
    assert error.value.code=='PHONE_PUSH_BUILD' and not boundary.calls


@pytest.mark.parametrize('change', ['environment','team','contract-bytes','entitlement-bytes','off','legacy'])
def test_selected_configuration_invalidates_build_receipt_without_changing_shell_hash_meaning(push_build,change):
    root,source,settings,boundary=push_build
    first=build(root,run=boundary);original_shell=first['build']['shell_hash']
    if change=='environment':settings['phone_push']['environment']='production'
    elif change=='team':settings['apple_team_id']='TEAMTEST02'
    elif change=='off':settings['phone_push']={'enabled':False}
    elif change=='legacy':
        old=read_json(root/'data/ota/info.json');old.pop('build_configuration_hash');write_json(root/'data/ota/info.json',old)
    else:
        path=source/('push-contract.json' if change=='contract-bytes' else 'Resources/Push.entitlements')
        path.write_bytes(path.read_bytes()+b'\n')
    write_json(root/'settings.json',settings)
    preview=build_app.plan(root)
    assert preview['requires_build']
    if change!='entitlement-bytes':assert preview['configuration']['shell_hash']==original_shell
    second=build(root,run=boundary)
    assert second['changed'] and second['build']['build']=='2'
    assert second['build']['build_configuration_hash']==preview['build_configuration_hash']
    assert not build_app.plan(root)['requires_build']


def test_delivery_preferences_do_not_rebuild_shell_and_archive_environment_mismatch_is_not_published(push_build):
    root,source,settings,boundary=push_build
    first=build(root,run=boundary)
    settings['phone_push'].update(sound=True,kinds=['daily-summary']);write_json(root/'settings.json',settings)
    assert not build_app.plan(root)['requires_build']
    settings['phone_push']['environment']='production';write_json(root/'settings.json',settings)
    boundary.wrong_environment='development'
    with pytest.raises(Refused) as error:build(root,run=boundary)
    assert error.value.code=='PHONE_PUSH_BUILD'
    assert ota.info(root/'data/ota')==first['build']
    assert len([argv for argv,_ in boundary.calls if '-exportArchive' in argv])==1
    assert (root/'.private/phone/build-number').read_text().strip()=='2'


def test_build_configuration_receipt_preserves_existing_shell_and_install_receipt_meaning(push_build):
    import screens
    root,source,settings,boundary=push_build
    first=build(root,run=boundary)
    shell=first['build']['shell_hash']
    write_json(root/'.private/phone/deploy-state.json', dict(installed_build=1,installed_shell_hash=shell))
    # Published/installed source+build receipts still feed the existing readiness predicate.
    assert screens.readiness(root)['phone_ready']
    settings['phone_push']['environment']='production';write_json(root/'settings.json',settings)
    assert build_app.plan(root)['requires_build']
    second=build(root,run=boundary)
    assert second['build']['shell_hash']==shell
    assert second['build']['build_configuration_hash']!=first['build']['build_configuration_hash']
    assert not screens.readiness(root)['phone_ready']  # New build still needs its own installer receipt.
    write_json(root/'.private/phone/deploy-state.json', dict(installed_build=2,installed_shell_hash=shell))
    assert screens.readiness(root)['phone_ready'] and not build_app.plan(root)['requires_build']
