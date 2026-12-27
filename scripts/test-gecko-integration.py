#!/usr/bin/env python3
"""Static contract checks for the opt-in iOS Gecko account-session path."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = (ROOT / "src-tauri/plugins/account-session/ios/Sources/AccountWebViewController.swift").read_text()
ADAPTER = (ROOT / "src-tauri/plugins/account-session/ios/Sources/GeckoAccountSessionAdapter.swift").read_text()
PLUGIN = (ROOT / "src-tauri/plugins/account-session/ios/Sources/AccountSessionPlugin.swift").read_text()
DOC = (ROOT / "src-tauri/plugins/account-session/ios/GECKO_INTEGRATION.md").read_text()
REYNARD_STORAGE = (ROOT.parent / "reynard-browser-reference/browser/GeckoView/Controllers/GeckoStorageController.swift").read_text()
REYNARD_STORAGE_PATCH = (ROOT.parent / "reynard-browser-reference/patches/mobile/shared/modules/geckoview/GeckoViewStorageController.sys.mjs.patch").read_text()

checks = {
    "runtime opt-in and build state are recorded": all(
        token in CONTROLLER
        for token in ("environment[\"MAAM_USE_GECKO\"] == \"1\"", "gecko_compiled", "gecko_info_opt_in", "proxy_configured")
    ),
    "Gecko is selected when opted in and proxy-free": "if geckoRequested {" in CONTROLLER and '"backend": "gecko"' in CONTROLLER,
    "unsupported proxy does not silently fall back to WebKit": all(
        token in CONTROLLER
        for token in ("account_proxy_unsupported", "未切回 WebKit", "gecko_not_compiled")
    ),
    "selected backend is visible and logged": all(token in CONTROLLER for token in ("engine.selected", "· Gecko", "· WebKit")),
    "Gecko routing and popup lifecycle are logged": all(
        token in ADAPTER
        for token in ("gecko.navigation_decision", "gecko.popup_requested", "gecko.popup_result", "gecko.load_error")
    ),
    "diagnostic log is bounded and Files-accessible": (
        "account-session-debug.jsonl" in (ROOT / "src-tauri/plugins/account-session/ios/Sources/AccountSessionDebugLog.swift").read_text()
        and "512 * 1024" in (ROOT / "src-tauri/plugins/account-session/ios/Sources/AccountSessionDebugLog.swift").read_text()
        and "UIFileSharingEnabled" in (ROOT / "scripts/build-ios-ipa.sh").read_text()
    ),
    "Gecko uses stable per-account context": "profileContextId: uuid.uuidString.lowercased()" in CONTROLLER,
    "Gecko engine is mounted and loaded": "contentContainer.addSubview(engineView)" in CONTROLLER and "gecko.load(spec.entryUrl)" in CONTROLLER,
    "Gecko callbacks are attached": "attachGeckoCallbacks(gecko)" in CONTROLLER,
    "Gecko popup sessions preserve requested window and account context": all(token in CONTROLLER for token in ("windowId: windowId", "autoOpen: false", "profileContextId: uuid.uuidString.lowercased()", "popup.session.onDidOpen")),
    "Gecko allows constrained about blank popup bootstrap": "private func allowsGeckoPopup" in CONTROLLER and "absolute == \"about:blank\"" in CONTROLLER and "URL(string: currentSpec.entryUrl)" in CONTROLLER,
    "popup bridge responses use the originating engine": "engineForScriptMessage" in CONTROLLER and "responseEngine" in CONTROLLER and "sourceView === popup.view" in CONTROLLER,
    "dismissal closes main and popup Gecko sessions": "guard isBeingDismissed || isMovingFromParent else { return }" in CONTROLLER and "mainEngine?.close()" in CONTROLLER and "popupGeckoAdapter?.close()" in CONTROLLER,
    "final dismissal clears coordinator activity": "AccountSessionCoordinator.shared.detachController(self)" in CONTROLLER and "activeSpec = nil" in CONTROLLER,
    "Gecko supports local data downloads and rejects unsafe fallbacks": all(token in CONTROLLER for token in ("rawUrl.lowercased().hasPrefix(\"data:\")", "Authenticated links and Blob downloads are unavailable")),
    "Gecko rejects oversized download bridge payloads": "serialized.length > 1048576" in ADAPTER and 'case "unsupported"' in CONTROLLER,
    "manager close immediately closes the engine": "mainEngine?.close()" in CONTROLLER and "profile deletion must not race" in CONTROLLER and "popupGeckoAdapter?.close()" in CONTROLLER,
    "navigation defaults to deny without policy": "navigationPolicy?(url, request, isMainFrame) == true" in ADAPTER,
    "Gecko blob navigation is origin constrained": "allowsGeckoBlobNavigation" in CONTROLLER and "request.triggerUri.flatMap { URL(string: $0) }" in CONTROLLER and "absolute.hasPrefix(\"blob:https://\")" not in CONTROLLER,
    "message bridge rejects unserializable payloads": "JSON.parse(JSON.stringify(body))" in ADAPTER,
    "Gecko delegate witnesses hop back to the main actor": all(
        f"nonisolated public func {name}" in ADAPTER
        for name in ("onPageStart", "onPageStop", "onLocationChange", "onProgressChange", "onLoadRequest", "onNewSession")
    ) and "Task { @MainActor [weak self] in" in ADAPTER,
    "account deletion waits for Gecko context acknowledgement": "try await GeckoAccountSessionAdapter.clearProfileContext(normUuid)" in PLUGIN and "finishDeletion()" in PLUGIN,
    "Gecko context clear uses dispatcher query acknowledgement": "clearData(forSessionContextId contextId: String) async throws" in REYNARD_STORAGE and "runtimeInstance.query" in REYNARD_STORAGE and all(
        term in REYNARD_STORAGE_PATCH
        for term in ("this.clearSessionContextData(aData.contextId, aCallback)", "async clearSessionContextData(aContextId, aCallback)", "aCallback?.onSuccess()", "request.callback")
    ),
    "known behavior gaps and diagnostics are documented": all(
        term in DOC
        for term in ("Cookie import/export", "native download parity", "document-start", "proxy routing", "enqueue acknowledgement", "account-session-debug.jsonl", "URL paths or queries")
    ),
    "installed app has an explicit opt-in key": "MAAMUseGecko" in CONTROLLER and "MAAMUseGecko" in DOC and "info.get('MAAMUseGecko') is True" in (ROOT / "scripts/gecko-project.py").read_text(),
}

failed = [name for name, passed in checks.items() if not passed]
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'} {name}")
if failed:
    raise SystemExit(f"{len(failed)} Gecko integration contract check(s) failed")
print(f"{len(checks)} Gecko integration contract checks passed")
