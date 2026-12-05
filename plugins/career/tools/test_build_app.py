"""Real build orchestration with fake Xcode commands and a scratch export."""
if __package__:
    from . import environment
else:
    import environment
from pathlib import Path
import plistlib
import subprocess
import shutil

import pytest

from build_app import build
import build_app
import ota
from runtime import read_json, write_json
from setup import prepare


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
