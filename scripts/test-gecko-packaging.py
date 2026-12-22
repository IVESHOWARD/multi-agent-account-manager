#!/usr/bin/env python3
"""Exercise the Tauri project transform without an Apple SDK or device."""
from pathlib import Path
import re
import runpy
import tempfile
import subprocess
import sys

import yaml

scripts = Path(__file__).resolve().parent
project = runpy.run_path(str(scripts / 'gecko-project.py'))
entry = runpy.run_path(str(scripts / 'gecko-entry.py'))
workflow = yaml.safe_load((scripts.parent / '.github/workflows/ios-gecko.yml').read_text())
pin = workflow['env']['WRAPPER']
assert re.fullmatch('[a-f0-9]{40}', pin)
assert workflow['jobs']['gecko']['uses'] == 'IVESHOWARD/reynard-browser/.github/workflows/maam-engine.yml@' + pin
assert workflow['jobs']['release']['needs'] == 'ios'
assert workflow['jobs']['ios']['needs'] == 'gecko'

with tempfile.TemporaryDirectory() as name:
    root = Path(name)
    sdk = root / 'SDK directory'
    try:
        project['check'](sdk)
    except SystemExit as exc:
        assert 'missing SDK component' in str(exc)
    else:
        raise AssertionError('missing runtime accepted')
    source = root / 'Sources/example/main.mm'
    source.parent.mkdir(parents=True)
    source.write_text(entry['TAURI_MAIN'])
    for _ in range(2):
        subprocess.run([sys.executable, scripts / 'gecko-entry.py', root], check=True)
        assert source.read_text() == entry['HOSTED_MAIN']
    spec = root / 'project.yml'
    original = '''targets:
  multi-agent-account-manager_iOS:
    type: application
    platform: iOS
    settings:
      base:
        LIBRARY_SEARCH_PATHS[arch=arm64]: $(inherited) $(PROJECT_DIR)/Externals/arm64/$(CONFIGURATION)
    dependencies:
      - sdk: WebKit.framework
    info:
      properties:
        CFBundleDisplayName: 叠号
    preBuildScripts:
      - name: Build Rust Code
      - name: Keep me
'''
    spec.write_text(original)
    project['configure'](sdk, spec)
    assert spec.read_text() == original
    target = yaml.safe_load((root / 'project-gecko.yml').read_text())['targets'][project['TARGET']]
    assert target['info']['properties']['MAAMUseGecko'] is True
    assert target['preBuildScripts'] == [{'name': 'Keep me'}]
    base = target['settings']['base']
    assert 'MAAM_GECKO=1' in base['GCC_PREPROCESSOR_DEFINITIONS']
    assert 'Externals/arm64' in base['LIBRARY_SEARCH_PATHS[arch=arm64]']
    assert '$(MAAM_SDK)/Frameworks' in base['LIBRARY_SEARCH_PATHS[arch=arm64]']
    assert target['dependencies'][0]['sdk'] == 'WebKit.framework'
    assert target['dependencies'][1]['framework'] == str(sdk / project['FRAMEWORK'])
print('PASS: pinned workflow, SDK rejection, repeatable host entry and isolated XcodeGen spec')
