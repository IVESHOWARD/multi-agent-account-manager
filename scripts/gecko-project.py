#!/usr/bin/env python3
"""Configure the experimental Gecko build and verify the assembled device app."""
import argparse
from pathlib import Path
import plistlib
import shutil
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]
TARGET = 'multi-agent-account-manager_iOS'
FRAMEWORK = Path('Frameworks/GeckoView.framework')
HELPER = Path('PlugIns/Reynard Helper.appex')
LIBS = 'mozglue nss3 freebl3 softokn3 lgpllibs mozavcodec mozavutil gkcodecs mozinference'.split()


def require(condition, message):
    if not condition:
        raise SystemExit('MAAM Gecko: ' + message)


def check(sdk):
    require(sdk.is_absolute(), 'expected an absolute SDK path')
    required = [FRAMEWORK / 'GeckoView', FRAMEWORK / 'Frameworks/chrome.manifest',
                FRAMEWORK / 'Frameworks/default-theme/manifest.json', HELPER / 'Info.plist',
                'Frameworks/XUL', 'include/module.modulemap', 'Licenses/LICENSE',
                'Licenses/LICENSE.firefox', 'Licenses/SOURCES.txt',
                *(f'Frameworks/lib{lib}.dylib' for lib in LIBS)]
    for path in required:
        require((sdk / path).is_file(), f'missing SDK component: {path}')
    require(any((sdk / FRAMEWORK / 'Modules/GeckoView.swiftmodule').glob('arm64*.swiftmodule')),
            'no arm64 Swift module')


def configure(sdk, spec):
    # Keep the WK spec intact, including Tauri's arch-specific Rust library paths.
    data = yaml.safe_load(spec.read_text())
    target = data['targets'][TARGET]
    require(target['type'] == 'application' and target['platform'] == 'iOS', 'unexpected target')
    target['info']['properties']['MAAMUseGecko'] = True
    base = target['settings']['base']
    base['MAAM_SDK'] = str(sdk)
    for key, value in {
        'SWIFT_ACTIVE_COMPILATION_CONDITIONS': 'MAAM_GECKO',
        'GCC_PREPROCESSOR_DEFINITIONS': 'MAAM_GECKO=1',
        'FRAMEWORK_SEARCH_PATHS': '"$(MAAM_SDK)/Frameworks"',
        'LIBRARY_SEARCH_PATHS[arch=arm64]': '"$(MAAM_SDK)/Frameworks"',
        'HEADER_SEARCH_PATHS': '"$(MAAM_SDK)/include"',
        'SWIFT_INCLUDE_PATHS': '"$(MAAM_SDK)/include"',
        'LD_RUNPATH_SEARCH_PATHS': '@executable_path/Frameworks @executable_path/Frameworks/GeckoView.framework',
        'OTHER_LDFLAGS': '"$(MAAM_SDK)/Frameworks/XUL" ' + ' '.join('-l' + name for name in LIBS),
    }.items():
        original = base.get(key, '$(inherited)')
        require(isinstance(original, str), f'unexpected build setting {key}')
        base[key] = original + ' ' + value
    # The complete SDK is staged after xcodebuild, not by Xcode's framework
    # copier (which can strip the nested Gecko runtime data).
    target['dependencies'].append({'framework': str(sdk / FRAMEWORK), 'embed': False, 'link': True})
    target['preBuildScripts'] = [s for s in target.get('preBuildScripts', [])
                                 if s.get('name') != 'Build Rust Code']
    spec.with_name('project-gecko.yml').write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def embed(sdk, app):
    info = plistlib.loads((app / 'Info.plist').read_bytes())
    require(info.get('MAAMUseGecko') is True, 'missing runtime opt-in Info.plist key')
    require(info['CFBundleIdentifier'] == 'com.ldjx.accountmanager', 'wrong host bundle')
    host = app / info['CFBundleExecutable']
    for folder in ('Frameworks', 'PlugIns', 'Licenses'):
        shutil.copytree(sdk / folder, app / folder, dirs_exist_ok=True)
    helper = app / HELPER
    helper_plist = helper / 'Info.plist'
    extension = plistlib.loads(helper_plist.read_bytes())
    require(extension['CFBundleIdentifier'] == info['CFBundleIdentifier'] + '.Helper', 'wrong helper ID')
    for key in ('CFBundleShortVersionString', 'CFBundleVersion'):
        extension[key] = info[key]
    helper_plist.write_bytes(plistlib.dumps(extension, fmt=plistlib.FMT_BINARY))
    framework = app / FRAMEWORK
    for subdir in ('Headers', 'PrivateHeaders', 'Modules'):
        directory = framework / subdir
        if directory.is_dir():
            require(directory.resolve().parent == framework.resolve(), 'unexpected framework symlink')
            shutil.rmtree(directory)
    for binary in (host, helper / extension['CFBundleExecutable']):
        subprocess.run(['xcrun', 'lipo', '-verify_arch', 'arm64', binary], check=True)
        links = subprocess.check_output(['xcrun', 'otool', '-L', binary], text=True)
        require('@rpath/GeckoView.framework/GeckoView' in links, f'GeckoView not linked: {binary}')
        require(str(sdk) not in links, 'absolute SDK path in load commands')
    symbols = subprocess.check_output(['xcrun', 'nm', '-u', host], text=True)
    require('_GeckoViewRunHost' in symbols, 'host did not link the Gecko entry point')
    notices = app / 'Licenses'
    shutil.copy2(ROOT / 'LICENSE', notices / 'LICENSE.account-manager')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    with (notices / 'SOURCES.txt').open('a') as source:
        source.write(f'Account Manager: https://github.com/IVESHOWARD/multi-agent-account-manager/tree/{revision}\n')
        source.write('Build instructions: .github/workflows/ios-gecko.yml; combined build under GPLv3.\n')
    # Ad hoc signatures only. Do not copy browser entitlements or a provisioning profile.
    frameworks = app / 'Frameworks'
    for item in [frameworks / 'XUL', *frameworks.glob('*.dylib'), framework, helper, app]:
        subprocess.run(['codesign', '--force', '--sign', '-', '--timestamp=none', item], check=True)
        subprocess.run(['codesign', '--verify', item], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'configure', 'embed'])
    parser.add_argument('sdk', type=Path)
    parser.add_argument('path', type=Path, nargs='?')
    args = parser.parse_args()
    check(args.sdk)
    if args.action != 'check':
        require(args.path is not None, 'expected project spec or app path')
        (configure if args.action == 'configure' else embed)(args.sdk, args.path)
