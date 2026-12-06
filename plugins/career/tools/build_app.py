"""Plan and archive the stable native shell when source or selected signing inputs change."""
import os
import hashlib
import json
import plistlib
import re
import shutil
import subprocess
import tempfile
import yaml
from pathlib import Path
from xml.parsers.expat import ExpatError

import ota
from runtime import HOME, Refused, locked, read_json, write_json, write_text
from screens import SHELL, shell_hash


def _host_configuration(settings):
    team, prefix = settings.get('apple_team_id'), settings.get('bundle_id_prefix')
    if not isinstance(team, str) or not team or not isinstance(prefix, str) or not prefix:
        raise Refused('APPLE_SIGNING', 'Save apple_team_id and bundle_id_prefix in workspace settings.json.')
    config = dict(version=1, shell_hash=shell_hash(), apple_team_id=team,
                  bundle_id=prefix + '.careerapp', phone_push={'enabled': False})
    policy = settings.get('phone_push')
    if policy is None:
        return config
    if not isinstance(policy, dict) or type(policy.get('enabled')) is not bool:
        raise Refused('PHONE_PUSH_BUILD', 'Choose phone_push.enabled explicitly before planning a shell build.')
    if not policy['enabled']:
        return config
    if (policy.get('environment') not in ('development', 'production') or
            policy.get('topic') != config['bundle_id'] or not re.fullmatch('[A-Z0-9]{10}', team) or
            not re.fullmatch(r'(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+', config['bundle_id'])):
        raise Refused('PHONE_PUSH_BUILD', 'Choose an explicit APNs environment and the existing Apple team and app identity.')
    try:
        contract_path = SHELL / 'push-contract.json'
        raw = contract_path.read_bytes()
        contract = json.loads(raw)
        keys = {'version', 'protocol', 'routes', 'environment_setting', 'environment_values',
                'entitlements_setting', 'entitlements_path', 'apple_capability', 'uses_existing_settings',
                'bundle_identifier_template', 'background_modes', 'requires_reviewed_rebuild'}
        if (contract_path.is_symlink() or len(raw) > 65536 or not isinstance(contract, dict) or set(contract) != keys or
                type(contract['version']) is not int or contract['version'] != 1 or
                type(contract['protocol']) is not int or contract['protocol'] != 1 or
                contract['routes'] != ['today', 'questions', 'applied'] or
                contract['environment_setting'] != 'CAREER_APNS_ENVIRONMENT' or
                contract['environment_values'] != ['development', 'production'] or
                contract['entitlements_setting'] != 'CODE_SIGN_ENTITLEMENTS' or
                contract['entitlements_path'] != 'Resources/Push.entitlements' or
                contract['apple_capability'] != 'Push Notifications' or
                contract['uses_existing_settings'] != ['apple_team_id', 'bundle_id_prefix'] or
                contract['bundle_identifier_template'] != '${BUNDLE_ID_PREFIX}.careerapp' or
                contract['background_modes'] != [] or contract['requires_reviewed_rebuild'] is not True):
            raise ValueError('contract')
        entitlement_path = SHELL / contract['entitlements_path']
        info_path = SHELL / 'Resources/Info.plist'
        entitlement = entitlement_path.read_bytes()
        info = info_path.read_bytes()
        placeholder = '$(' + contract['environment_setting'] + ')'
        if (entitlement_path.is_symlink() or info_path.is_symlink() or max(len(entitlement), len(info)) > 65536 or
                plistlib.loads(entitlement) != {'aps-environment': placeholder} or
                plistlib.loads(info).get('CareerAPNSEnvironment') != placeholder):
            raise ValueError('template')
    except (OSError, ValueError, TypeError, AttributeError, plistlib.InvalidFileException, ExpatError) as error:
        raise Refused('PHONE_PUSH_BUILD', 'The declared native push contract or environment templates are unsupported.') from error
    config['phone_push'] = dict(enabled=True, environment=policy['environment'],
        environment_setting=contract['environment_setting'], entitlements_setting=contract['entitlements_setting'],
        entitlements_path=contract['entitlements_path'], contract_sha256=hashlib.sha256(raw).hexdigest(),
        entitlements_sha256=hashlib.sha256(entitlement).hexdigest())
    return config


def _configuration(settings):
    config = _host_configuration(settings)
    config['phone_share'] = dict(enabled=False)
    config['selected_targets'] = ['Career']
    push = config['phone_push']
    config['target_entitlements'] = {'Career': ({'aps-environment': push['environment']} if push['enabled'] else {})}
    policy = settings.get('phone_share')
    if policy is not None:
        if not isinstance(policy, dict) or type(policy.get('enabled')) is not bool:
            raise Refused('PHONE_SHARE_BUILD', 'Choose phone_share.enabled explicitly.')
        if policy['enabled']:
            prefix = settings['bundle_id_prefix']
            group = 'group.' + prefix + '.careerapp'
            if (policy.get('app_group_id') != group or not re.fullmatch('[A-Z0-9]{10}', config['apple_team_id']) or
                    not re.fullmatch(r'(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+', config['bundle_id'])):
                raise Refused('PHONE_SHARE_BUILD', 'Select the App Group for the existing Apple team and bundle prefix.')
            paths = ['Resources/ShareExtension/contract.json', 'Sources/ShareExtension/project.yml',
                     'Resources/ShareExtension/Info.plist', 'Resources/ShareExtension/Share.entitlements']
            try:
                raw = {path: (SHELL / path).read_bytes() for path in paths}
                if any((SHELL / path).is_symlink() or len(data) > 65536 for path, data in raw.items()):
                    raise ValueError('share artifact')
                contract = json.loads(raw[paths[0]])
                if contract != dict(version=1, setting='phone_share', app_group_template='group.${BUNDLE_ID_PREFIX}.careerapp',
                        extension_bundle_template='${BUNDLE_ID_PREFIX}.careerapp.share', project_path=paths[1],
                        info_path=paths[2], entitlements_path=paths[3], route='/api/intake', channel='forwarded',
                        shared_data=['version', 'id', 'url', 'createdAt'], requires_reviewed_rebuild=True):
                    raise ValueError('share contract')
                info = plistlib.loads(raw[paths[2]])
                if (plistlib.loads(raw[paths[3]]) != {'com.apple.security.application-groups': ['$(CAREER_SHARE_APP_GROUP)']} or
                        info.get('CareerShareAppGroup') != '$(CAREER_SHARE_APP_GROUP)' or
                        info.get('NSExtension') != dict(NSExtensionPointIdentifier='com.apple.share-services',
                            NSExtensionPrincipalClass='$(PRODUCT_MODULE_NAME).ShareViewController',
                            NSExtensionAttributes=dict(NSExtensionActivationRule=dict(NSExtensionActivationSupportsWebURLWithMaxCount=1)))):
                    raise ValueError('share plist')
                spec = yaml.safe_load(raw[paths[1]])
                extension = spec['targets']['CareerShare']
                if (set(spec) != {'targets'} or set(spec['targets']) != {'Career', 'CareerShare'} or
                        spec['targets']['Career'] != {'dependencies': [dict(target='CareerShare', embed=True, link=False)]} or
                        extension['type'] != 'app-extension' or extension['platform'] != 'iOS' or
                        extension['sources'] != [dict(path='Sources/ShareExtension', excludes=['project.yml']), dict(path='Sources/Shared')] or
                        extension['settings']['base'] != dict(PRODUCT_BUNDLE_IDENTIFIER='${BUNDLE_ID_PREFIX}.careerapp.share',
                            PRODUCT_NAME='CareerShare', INFOPLIST_FILE=paths[2], CODE_SIGN_ENTITLEMENTS=paths[3],
                            APPLICATION_EXTENSION_API_ONLY=True, SKIP_INSTALL=True, TARGETED_DEVICE_FAMILY='1',
                            SWIFT_STRICT_CONCURRENCY='complete')):
                    raise ValueError('share target')
            except (OSError, ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError,
                    plistlib.InvalidFileException, ExpatError) as error:
                raise Refused('PHONE_SHARE_BUILD', 'The declared share target or App Group templates are unsupported.') from error
            config['phone_share'] = dict(enabled=True, app_group_id=group, bundle_id=config['bundle_id'] + '.share',
                template_sha256={path: hashlib.sha256(data).hexdigest() for path, data in raw.items()})
            config['selected_targets'].append('CareerShare')
            groups = {'com.apple.security.application-groups': [group]}
            config['target_entitlements']['Career'].update(groups)
            config['target_entitlements']['CareerShare'] = groups
    return config


def _configure_scratch(app_source, config):
    """Select XcodeGen includes and per-target entitlements in the detached source only."""
    share = config['phone_share']
    path = app_source / 'project.yml'
    project = yaml.safe_load(path.read_text())
    host = project['targets']['Career']['settings']['base']
    entitlement = config['target_entitlements']['Career']
    if entitlement:
        host['CODE_SIGN_ENTITLEMENTS'] = 'Resources/Host.entitlements'
        (app_source / 'Resources/Host.entitlements').write_bytes(plistlib.dumps(entitlement))
    else:
        host.pop('CODE_SIGN_ENTITLEMENTS', None)
    if share['enabled']:
        for rel, digest in share['template_sha256'].items():
            if hashlib.sha256((app_source / rel).read_bytes()).hexdigest() != digest:
                raise Refused('SHELL_CHANGED', 'Native share build inputs changed during capture.')
        project['include'] = [dict(path='Sources/ShareExtension/project.yml', relativePaths=False)]
        host['CAREER_SHARE_APP_GROUP'] = share['app_group_id']
        extension_path = app_source / 'Sources/ShareExtension/project.yml'
        extension = yaml.safe_load(extension_path.read_text())
        extension['targets']['CareerShare']['settings']['base']['CAREER_SHARE_APP_GROUP'] = share['app_group_id']
        extension_path.write_text(yaml.safe_dump(extension, sort_keys=False))
        (app_source / 'Resources/ShareExtension/Share.entitlements').write_bytes(
            plistlib.dumps(config['target_entitlements']['CareerShare']))
    path.write_text(yaml.safe_dump(project, sort_keys=False))


def _plan(root, settings):
    config = _configuration(settings)
    digest = hashlib.sha256(json.dumps(config, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    previous = ota.info(root / 'data/ota') or {}
    reusable = (previous.get('shell_hash') == config['shell_hash'] and previous.get('bundle_id') == config['bundle_id']
                and previous.get('build_configuration_hash') == digest)
    return dict(version=1, configuration=config, build_configuration_hash=digest, requires_build=not reusable)


def plan(root=HOME):
    """Read-only selected build data for preview/health; no signing, installation or OS proof."""
    root = Path(root).expanduser().resolve()
    return _plan(root, read_json(root / 'settings.json', {}))


def build(root=HOME, *, run=subprocess.run):
    root = Path(root).expanduser().resolve()
    from runtime import assert_writable
    assert_writable(root)
    settings = read_json(root / "settings.json", {})
    base = settings.get("ota_base") or ota.FUNNEL_BASE
    ota.base_url("validate", base)
    with locked(root / ".phone-build", blocking=False), tempfile.TemporaryDirectory(prefix="career-build-") as scratch:
        work = Path(scratch)
        directory = root / "data/ota"
        selected = _plan(root, settings)
        config = selected['configuration']
        source_hash, team, bundle = config['shell_hash'], config['apple_team_id'], config['bundle_id']
        prefix = settings['bundle_id_prefix']
        push = config['phone_push']
        env = dict(os.environ, APPLE_TEAM_ID=team, BUNDLE_ID_PREFIX=prefix)
        for name in ('CAREER_APNS_ENVIRONMENT', 'CODE_SIGN_ENTITLEMENTS', 'CAREER_SHARE_APP_GROUP'):
            env.pop(name, None)
        build_settings = []
        if push['enabled']:
            env[push['environment_setting']] = push['environment']
            build_settings = [push['environment_setting'] + '=' + push['environment']]
        previous = ota.info(directory)
        if not selected['requires_build']:
            token = ota.load_or_create_token(root / '.private/ota_token')
            return {'build': previous, 'url': ota.base_url(token, base), 'changed': False}
        # Generated projects and build products never touch the installed plugin or user workspace.
        app_source = work / 'app'
        shutil.copytree(SHELL, app_source)
        import screens
        if screens.shell_hash(app_source) != source_hash:
            raise Refused('SHELL_CHANGED', 'Native source changed while capturing the selected build. Preview it again.')
        info_path = app_source / 'Resources/Info.plist'
        info = plistlib.loads(info_path.read_bytes())
        if push['enabled']:
            entitlement_path = app_source / push['entitlements_path']
            if (hashlib.sha256((app_source / 'push-contract.json').read_bytes()).hexdigest() != push['contract_sha256'] or
                    hashlib.sha256(entitlement_path.read_bytes()).hexdigest() != push['entitlements_sha256']):
                raise Refused('SHELL_CHANGED', 'Native push build inputs changed during capture. Preview them again.')
            entitlement_path.write_bytes(plistlib.dumps({'aps-environment': push['environment']}))
        if 'CareerAPNSEnvironment' in info:
            info['CareerAPNSEnvironment'] = push['environment'] if push['enabled'] else ''
        if config['phone_share']['enabled']:
            info['CareerShareAppGroup'] = config['phone_share']['app_group_id']
        else:
            info.pop('CareerShareAppGroup', None)
        info_path.write_bytes(plistlib.dumps(info))
        _configure_scratch(app_source, config)
        directory.mkdir(parents=True, exist_ok=True)
        number = root / '.private/phone/build-number'
        legacy_number = directory / 'build_number'
        build_number = max(int(number.read_text()) if number.exists() else (
                              int(legacy_number.read_text()) if legacy_number.exists() else 0),
                           int((ota.info(directory) or {}).get("build", 0))) + 1
        # Reserve before building; failed builds never reuse a number.
        write_text(number, str(build_number) + "\n")
        def command(argv):
            run(argv, cwd=app_source, env=env, check=True)
        command(["xcodegen", "generate", "--spec", "project.yml"])
        archive = work / "Career.xcarchive"
        command(["xcodebuild", "-project", "Career.xcodeproj", "-scheme", "Career",
                 "-configuration", "Release", "-destination", "generic/platform=iOS",
                 "-derivedDataPath", str(work / "dd"), "-archivePath", str(archive),
                 "-allowProvisioningUpdates", f"CURRENT_PROJECT_VERSION={build_number}", *build_settings, "archive", "-quiet"])
        metadata = plistlib.loads((archive / 'Products/Applications/Career.app/Info.plist').read_bytes())
        if metadata['CFBundleIdentifier'] != bundle:
            raise Refused('BUNDLE_ID', 'Archive bundle differs from workspace settings.')
        expected_environment = push['environment'] if push['enabled'] else ''
        if metadata.get('CareerAPNSEnvironment', '') != expected_environment:
            raise Refused('PHONE_PUSH_BUILD', 'Archive APNs environment differs from the selected build configuration.')
        share = config['phone_share']
        if metadata.get('CareerShareAppGroup', '') != share.get('app_group_id', ''):
            raise Refused('PHONE_SHARE_BUILD', 'Archive App Group differs from the selected build configuration.')
        extension = archive / 'Products/Applications/Career.app/PlugIns/CareerShare.appex'
        if share['enabled']:
            extension_info = plistlib.loads((extension / 'Info.plist').read_bytes())
            if (extension_info.get('CFBundleIdentifier') != share['bundle_id'] or
                    extension_info.get('CareerShareAppGroup') != share['app_group_id']):
                raise Refused('PHONE_SHARE_BUILD', 'Archive share extension differs from the selected build configuration.')
        elif extension.exists():
            raise Refused('PHONE_SHARE_BUILD', 'A host-only build unexpectedly contains a share extension.')
        options = work / "ExportOptions.plist"
        options.write_bytes(plistlib.dumps({"method": "debugging", "teamID": team,
                                           "signingStyle": "automatic", "thinning": "<none>"}))
        export = work / "export"
        command(["xcodebuild", "-exportArchive", "-archivePath", str(archive),
                 "-exportPath", str(export), "-exportOptionsPlist", str(options),
                 "-allowProvisioningUpdates", "-quiet"])
        ipas = list(export.glob("*.ipa"))
        if len(ipas) != 1:
            raise Refused("IPA_EXPORT", "Expected exactly one exported .ipa.")
        with locked(root / ".phone-deploy", blocking=False):
            info = ota.publish(ipas[0], metadata["CFBundleShortVersionString"], str(build_number),
                               metadata["CFBundleIdentifier"], directory, shell_hash=source_hash)
            info['build_configuration_hash'] = selected['build_configuration_hash']
            write_json(directory / 'info.json', info)
        token = ota.load_or_create_token(root / ".private/ota_token")
        return {"build": info, "url": ota.base_url(token, base), 'changed': True}


if __name__ == "__main__":
    import json
    print(json.dumps(build(), indent=2))
