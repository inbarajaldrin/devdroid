"""Native source/type checks; no app build, signing, simulator install or device access."""
import environment
import json
from pathlib import Path
import plistlib
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'base/app'


@pytest.fixture(scope='module')
def registration_helper(tmp_path_factory):
    if not shutil.which('swiftc'):
        pytest.skip('Swift compiler unavailable')
    binary = tmp_path_factory.mktemp('phone-registration') / 'registration'
    subprocess.run(['swiftc', '-parse-as-library', '-swift-version', '5', '-strict-concurrency=complete',
        '-warnings-as-errors', str(APP/'Sources/PushModels.swift'), str(APP/'Sources/PushRegistration.swift'),
        str(ROOT/'fixtures/phone-push/registration.swift'), '-o', str(binary)],
        check=True, capture_output=True, text=True)
    return binary


@pytest.mark.parametrize('mode', ['authorization-order', 'reply-order', 'lost-reply', 'malformed-reply', 'wrong-generation'])
def test_actual_registration_helper_interleaving_and_unconfirmed_tap_hold(registration_helper, mode):
    result = subprocess.run([str(registration_helper), mode], check=True, capture_output=True, text=True, timeout=20)
    assert 'actual registration helper passed: ' + mode in result.stdout


def test_actual_swift_models_navigation_and_preference_order(tmp_path):
    if not shutil.which('swiftc'):
        pytest.skip('Swift compiler unavailable')
    binary = tmp_path / 'models'
    subprocess.run(['swiftc', '-parse-as-library', '-swift-version', '5', '-strict-concurrency=complete',
        '-warnings-as-errors', str(APP/'Sources/PushModels.swift'), str(ROOT/'fixtures/phone-push/models.swift'),
        '-o', str(binary)], check=True, capture_output=True, text=True)
    result = subprocess.run([str(binary)], check=True, capture_output=True, text=True)
    assert 'payload contracts passed' in result.stdout


def test_all_ios_sources_strict_typecheck_only(tmp_path):
    if not shutil.which('xcrun'):
        pytest.skip('Xcode unavailable')
    sdk = subprocess.run(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], check=True,
        capture_output=True, text=True).stdout.strip()
    subprocess.run(['xcrun', 'swiftc', '-typecheck', '-parse-as-library', '-swift-version', '5',
        '-strict-concurrency=complete', '-warnings-as-errors', '-sdk', sdk,
        '-target', 'arm64-apple-ios17.0-simulator', '-module-cache-path', str(tmp_path/'modules'),
        *map(str, sorted(p for p in (APP/'Sources').rglob('*.swift') if 'ShareExtension' not in p.parts))], check=True, capture_output=True, text=True)


def test_declared_entitlements_require_explicit_environment_and_keep_existing_identity():
    value = json.loads((APP/'push-contract.json').read_text())
    assert value['uses_existing_settings'] == ['apple_team_id', 'bundle_id_prefix']
    assert value['environment_values'] == ['development', 'production']
    assert value['background_modes'] == [] and value['requires_reviewed_rebuild'] is True
    info = plistlib.loads((APP/'Resources/Info.plist').read_bytes())
    entitlement = plistlib.loads((APP/value['entitlements_path']).read_bytes())
    assert info['CareerAPNSEnvironment'] == entitlement['aps-environment'] == '$(CAREER_APNS_ENVIRONMENT)'
    assert 'UIBackgroundModes' not in info
    fixture = json.loads((ROOT/'fixtures/phone-push/generic.apns').read_text())
    assert set(fixture) == {'aps', 'career'}
    assert fixture['career']['route'] == 'questions'
