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
triggers = workflow.get('on', workflow.get(True))
assert set(triggers) == {'workflow_call'}
pin = workflow['env']['WRAPPER']
assert re.fullmatch('[a-f0-9]{40}', pin)
assert workflow['jobs']['gecko']['uses'] == 'IVESHOWARD/reynard-browser/.github/workflows/maam-engine.yml@' + pin
assert workflow['jobs']['release']['needs'] == ['preflight', 'gecko', 'ios']
assert workflow['jobs']['ios']['needs'] == ['preflight', 'gecko']
assert workflow['permissions']['actions'] == 'read'
assert workflow['jobs']['release']['permissions']['actions'] == 'read'
assert workflow['jobs']['ios']['runs-on'] == 'xcode-27'
rust_toolchain = next(
    step for step in workflow['jobs']['ios']['steps']
    if step.get('uses') == 'dtolnay/rust-toolchain@stable'
)
assert 'llvm-tools' in rust_toolchain.get('with', {}).get('components', '').split(',')
preflight = workflow['jobs']['preflight']
assert preflight['outputs']['source_revision'] == '${{ steps.pin.outputs.source_revision }}'
assert preflight['outputs']['artifact_scope'] == '${{ steps.pin.outputs.artifact_scope }}'
assert 'git -C app rev-parse HEAD' in preflight['steps'][2]['run']
assert 'test_find_maam_resume.py' in preflight['steps'][2]['run']
assert 'test_build_gecko.py' in preflight['steps'][2]['run']
assert 'source_revision=$(git -C app rev-parse HEAD)' in preflight['steps'][2]['run']
assert 'scope_name=${TARGET_TAG:-$GITHUB_REF_NAME}' in preflight['steps'][2]['run']
assert workflow['jobs']['gecko']['with']['artifact_scope'] == '${{ needs.preflight.outputs.artifact_scope }}'
ios_build = next(step for step in workflow['jobs']['ios']['steps'] if step.get('id') == 'build_ipa')
# The Swift package's -F flag does not configure Cargo's earlier cdylib link.
# Keep this as one encoded rustc argument, not whitespace-split RUSTFLAGS.
sdk_env = ios_build['env']['MAAM_GECKO_SDK']
assert ios_build['env']['CARGO_ENCODED_RUSTFLAGS'] == '-Lframework=' + sdk_env + '/Frameworks'
assert 'RUSTFLAGS' not in ios_build['env']
assert 'CARGO_ENCODED_RUSTFLAGS' not in workflow['env']
assert 'bash scripts/build-ios-ipa.sh' in ios_build['run']
assert "'source_ref': os.environ['SOURCE_REF']" in ios_build['run']
assert "'wrapper': os.environ['WRAPPER']" in ios_build['run']
assert "'tag': os.environ['TARGET_TAG']" in ios_build['run']
release_script = workflow['jobs']['release']['steps'][-1]['run']
assert '--clobber' in release_script and '--draft' in release_script
assert 'Refusing to overwrite an already published release' in release_script
assert "'tag': os.environ['TARGET_TAG']" in release_script
assert 'gh release create "$TARGET_TAG"' in release_script

with tempfile.TemporaryDirectory() as name:
    root = Path(name)
    sdk = root / 'SDK directory'
    rustflags = ios_build['env']['CARGO_ENCODED_RUSTFLAGS'].replace(
        sdk_env, str(sdk), 1,
    )
    assert rustflags.split('\x1f') == ['-Lframework=' + str(sdk / 'Frameworks')]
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
