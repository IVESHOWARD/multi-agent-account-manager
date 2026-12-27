# Gecko account-session backend

The account-session plugin keeps WebKit as its backend in ordinary iOS builds.
The controller routes main-session `load`, `reload`, `stop`, and JavaScript
evaluation through `AccountSessionJavaScriptEngine`. In a build compiled with
`MAAM_GECKO`, either setting `MAAM_USE_GECKO=1` in the launch environment or
setting the app's Boolean `MAAMUseGecko` Info.plist key to `true` selects Gecko.
Only the dedicated Gecko build sets this key. If Gecko was explicitly selected
but the account has a proxy, the session now stops with an explanation instead
of silently using WK: Gecko proxy routing is not implemented, and ignoring the
proxy would be unsafe. Gecko selection also means the WK Cookie vault is not
imported; existing accounts may need to sign in again in that backend.

The selected backend is appended to the account-session header (`Gecko` or
`WebKit`). iOS builds also write a bounded JSONL diagnostic log to
`Documents/account-session-debug.jsonl`, which can be collected in the iOS
Files app under the app's folder. It records build/opt-in/proxy-presence and
engine-selection reasons, Gecko navigation decisions, popup outcomes, and
load lifecycle events. URL logging is limited to scheme and host; it does not
record URL paths or queries, proxy values, cookies, page contents, or login
identifiers. The file rotates after 512 KiB.

The adapter expects the GeckoView wrapper from the Reynard project, with the
following public API additions applied to `GeckoSession.swift`:

```swift
@MainActor
public func evaluateJavaScript(_ script: String) async throws -> Any?

@MainActor
public func injectJavaScript(_ script: String) async throws
```

Those methods dispatch `GeckoView:EvaluateJS` through the wrapper's event
dispatcher. The matching GeckoView module and `GeckoViewContentChild` actor
changes are now represented as patches under Reynard's `patches/mobile/` tree.
The patch application/build still needs verification against the complete
Firefox submodule, which is not checked out in this workspace.

The account adapter's navigation-start scripts run after Gecko reports page
start; they are not equivalent to WebKit's true `atDocumentStart` hook. The
timezone and other early initialization scripts must move to a Gecko
WebExtension content script registered with `run_at: document_start` before
the account page can be considered behavior-compatible.

## Required Xcode integration

The dedicated `ios-gecko-*` tag workflow runs in the account-manager fork.
It pins the wrapper and its reusable engine workflow to the same SHA, checks
the Firefox gitlink, builds standard Gecko only, and transfers the resulting
dist within the same Actions run. Never substitute a browser IPA for this SDK.
Use GitHub-hosted `xcode-27` runners with Xcode 27.2 for the engine, framework,
helper and app; do not use self-hosted Macs. The separate `v*` installer
workflow remains WebKit-only.

On macOS, with PyYAML 6.0.3 and the iOS build dependencies installed, run
`tools/release/build-maam-sdk.sh /absolute/path/to/sdk` from the pinned wrapper
with the patched Gecko dist present. In the app checkout use
`MAAM_GECKO=1 MAAM_GECKO_SDK=/absolute/path/to/sdk bash scripts/build-ios-ipa.sh`.
SwiftPM reads the settings during Cargo compilation. The separate Gecko spec
links GeckoView and the native libraries. `gecko-entry.py` adapts Tauri's
generated main.mm so XRE can initialize its run-loop source and then hand off
to Tauri for the only UIApplicationMain call. The original WK path remains
behind the alternate compiler branch. Test this launch order on a device.

The engine protocol now carries named script messages into one account
controller handler. WK installs its handlers through a weak message proxy;
Gecko's queue shim delivers JSON-safe `diehaoDesktop` messages. Gecko can save
local `data:` downloads through the existing file writer when the serialized
bridge payload is at most 1 MiB; larger messages are rejected with a visible
fallback instead of being copied through eval. Authenticated network downloads
and Blob chunk transfers are explicitly refused: the current native network
path depends on WK cookies, and large chunk responses have not been validated
against Gecko's eval limits.
The adapter exposes page-start/stop, progress, location, history availability,
navigation-policy, load-error, and popup callbacks. The controller now has an
opt-in callback path for progress, location/commit, page completion, load
failure, Google OAuth blocking, navigation policy, and popup lifecycle. Its
Gecko delegate witnesses explicitly hop back to the main actor because the
current Reynard delegate protocols are not themselves annotated `@MainActor`.
Gecko top-level policy is deliberately stricter than WK's source-frame GET
exception because Gecko's `LoadRequest` does not expose the HTTP method or
source frame. Popup sessions use the same account context, open with Gecko's
requested window ID, mount in the existing popup container, and close with the
controller. Popup navigation is HTTPS/allowlist constrained. The queue shim
only transports JSON-serializable message bodies; values that cannot be
serialized are dropped. Gecko profile deletion dispatches a
context-scoped clear after the account is inactive. WK Cookie import/export,
native download parity, process recovery, and document-start script registration
remain unimplemented, so
Gecko opt-in is experimental and must not be used as a production replacement
until those paths are verified.

`GeckoSession` also accepts a `sessionContextId`; the account adapter requires
it as `profileContextId` so callers cannot accidentally fall back to Gecko's
shared default context. Use the account UUID in a normalized stable form.
Reynard's wrapper now exposes context-scoped persistent-data deletion, and the
adapter exposes it as an async `clearProfileContext`. Close every session using
that context before clearing it. The Firefox storage controller acknowledges
both the ClearDataService callback and the explicit QuotaManager request before
the profile-delete invoke resolves, so the invoke resolve is not merely an
enqueue acknowledgement. This gives account removal a path to delete only that
Gecko container. Cookie import/export is still not implemented: Gecko's
public storage API does not expose HttpOnly cookies through JavaScript, so the
existing WK cookie sync behavior cannot yet be claimed equivalent. Proxy
configuration and persistence behavior also need implementation and tests.

This is deliberately an opt-in build mode and an experimental backend path.
The SDK smoke test imports the Swift module. Packaging checks the host entry,
arm64 linkage, runtime files, opt-in and helper ID, then ad hoc signs the nested
code and app without a developer identity. No browser JIT controller, private
entitlements or custom decoder hooks are installed. Device testing must verify
the helper can start, render a page and persist an isolated account. Also test
navigation denial, early page scripts, popup
creation/closure, downloads, proxy routing, process recovery, and account
deletion on an iOS device. The cold-start profile check still sees only WK and
legacy data. Back up profiles first: the experimental build shares the original
bundle identifier. Never assume a successful CI run proves device compatibility.

A normal Tauri-generated project
does not contain Firefox's static libraries, generated headers, runtime
resources, or helper extension, so enabling the condition without those
artifacts would produce a link failure rather than a usable browser.

## Licensing

Reynard's application wrapper is GPLv3 and its GeckoView/Firefox integration
contains MPL-2.0 and Mozilla notices. A distributable Gecko build must ship
the applicable license texts, source-offer information, and notices alongside
the IPA. The Apache-2.0 license of this repository does not change those
obligations.
