"""Build the shipped shell against an installed SDK without signing or installing."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', choices=('iphoneos', 'iphonesimulator'), default='iphoneos')
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[2] / 'base/app'
    platform = 'iOS' if args.sdk == 'iphoneos' else 'iOS Simulator'
    env = dict(os.environ, APPLE_TEAM_ID='SYNTHETIC', BUNDLE_ID_PREFIX='org.example')
    with tempfile.TemporaryDirectory(prefix='career-shell-unsigned-') as directory:
        root = Path(directory)
        app = root / 'app'
        shutil.copytree(source, app)
        commands = [
            ['xcodegen', 'generate', '--spec', str(app / 'project.yml')],
            ['xcodebuild', '-project', str(app / 'Career.xcodeproj'), '-scheme', 'Career',
             '-configuration', 'Debug', '-destination', 'generic/platform=' + platform,
             '-sdk', args.sdk, '-derivedDataPath', str(root / 'derived'),
             'CODE_SIGNING_ALLOWED=NO', 'CODE_SIGNING_REQUIRED=NO',
             'SWIFT_TREAT_WARNINGS_AS_ERRORS=YES', 'build', '-quiet']]
        for command in commands:
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            if result.returncode:
                print(result.stdout + result.stderr)
                return result.returncode
        print('Unsigned shell build passed (' + args.sdk + '); no signing or installation performed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
