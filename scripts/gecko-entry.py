#!/usr/bin/env python3
"""Give Tauri sole ownership of UIApplicationMain after Gecko has initialized."""

import argparse
from pathlib import Path


# Tauri CLI 2.12.5 templates/mobile/ios/Sources/{{app.name}}/main.mm.
# Refuse to overwrite customized entry points or unreviewed newer templates.
TAURI_MAIN = '''#include "bindings/bindings.h"

int main(int argc, char * argv[]) {
\tffi::start_app();
\treturn 0;
}
'''

HOSTED_MAIN = '''#include "bindings/bindings.h"

#if MAAM_GECKO
extern "C" int GeckoViewRunHost(int argc, char **argv, void (*startApplication)());
#endif

int main(int argc, char * argv[]) {
#if MAAM_GECKO
    return GeckoViewRunHost(argc, argv, ffi::start_app);
#else
    ffi::start_app();
    return 0;
#endif
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apple_dir", type=Path, help="Absolute path to src-tauri/gen/apple")
    root = parser.parse_args().apple_dir
    if not root.is_absolute():
        parser.error("Expected an absolute Apple project directory")
    entries = list(root.glob("Sources/*/main.mm"))
    if len(entries) != 1 or not entries[0].resolve().is_relative_to(root.resolve()):
        parser.error("Expected exactly one Tauri main.mm inside the project")
    entry = entries[0]
    text = entry.read_text(encoding="utf-8")
    if text == HOSTED_MAIN:
        return
    if text.split() != TAURI_MAIN.split():
        parser.error(f"Unrecognized Tauri entry point: {entry}; refusing to replace it")
    entry.write_text(HOSTED_MAIN, encoding="utf-8")


if __name__ == "__main__":
    main()
