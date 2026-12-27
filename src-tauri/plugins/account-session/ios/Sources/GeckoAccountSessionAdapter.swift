import Foundation
import UIKit

/// The account-session engine boundary. WKWebView remains the default backend
/// until the GeckoView framework and helper extension are linked by the iOS
/// Xcode project. This keeps the account business logic independent of the
/// browser engine while making the Gecko integration explicit and testable.
@MainActor
public struct AccountSessionScriptMessage {
  public let name: String
  public let body: Any
  public let sourceView: UIView?

  public init(name: String, body: Any, sourceView: UIView? = nil) {
    self.name = name
    self.body = body
    self.sourceView = sourceView
  }
}

@MainActor
public protocol AccountSessionJavaScriptEngine: AnyObject {
  var view: UIView { get }
  func load(_ url: String)
  func reload()
  func stop()
  func evaluateJavaScript(_ script: String, completion: ((Result<Any?, Error>) -> Void)?)
  func setMessageHandler(_ handler: ((AccountSessionScriptMessage) -> Void)?)
  func close()
}

#if MAAM_GECKO
import GeckoView

public enum GeckoAccountSessionAdapterError: Error {
  case invalidUrl
  case sessionClosed
}

/// Thin adapter over Reynard's GeckoSession wrapper.
///
/// The wrapper's public `evaluateJavaScript` API is intentionally used here;
/// no private Gecko dispatcher types leak into the account-session plugin.
@MainActor
public final class GeckoAccountSessionAdapter: NSObject, AccountSessionJavaScriptEngine, ProgressDelegate, NavigationDelegate {
  public let session: GeckoSession
  public let view: UIView
  public var pageDidStart: ((String) -> Void)?
  public var pageDidStop: ((Bool) -> Void)?
  public var locationDidChange: ((String?) -> Void)?
  public var progressDidChange: ((Int) -> Void)?
  public var navigationAvailabilityDidChange: ((Bool, Bool) -> Void)?
  public var loadErrorDidOccur: ((String) -> Void)?
  public var navigationPolicy: ((URL, LoadRequest, Bool) -> Bool)?
  public var createPopupSession: (@MainActor (String, String, LoadRequestTarget) async -> GeckoSession?)?
  private let debugSurface: String

  // These run when Gecko reports page start, not at the engine's true
  // document_start checkpoint. Use a Gecko WebExtension content script for
  // security-sensitive hooks that must run before page JavaScript.
  private var navigationStartScripts: [String] = []
  private var documentEndScripts: [String] = []
  private var messageTimer: Timer?
  private var messageHandler: ((AccountSessionScriptMessage) -> Void)?
  private var isClosed = false
  private var messagePollInFlight = false
  private var canGoBack = false
  private var canGoForward = false

  public init(
    // Account sessions must always be assigned a distinct stable profile ID;
    // omitting this would silently use Gecko's shared default context.
    profileContextId: String,
    isPrivateMode: Bool = false,
    windowId: String? = nil,
    autoOpen: Bool = true,
    debugSurface: String = "main",
    navigationStartScripts: [String] = [],
    documentEndScripts: [String] = []
  ) {
    session = GeckoSession(isPrivateMode: isPrivateMode, sessionContextId: profileContextId)
    let geckoView = GeckoView(frame: .zero)
    view = geckoView
    self.debugSurface = debugSurface
    self.navigationStartScripts = navigationStartScripts
    self.documentEndScripts = documentEndScripts
    super.init()
    session.progressDelegate = self
    session.navigationDelegate = self
    session.onDidOpen = { [weak geckoView, weak session = self.session] in
      guard let session else { return }
      geckoView?.session = session
    }
    if autoOpen {
      session.open(windowId: windowId)
    }
  }

  public func setMessageHandler(_ handler: ((AccountSessionScriptMessage) -> Void)?) {
    messageHandler = handler
    if handler == nil {
      messageTimer?.invalidate()
      messageTimer = nil
    } else if messageTimer == nil {
      messageTimer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
        Task { @MainActor [weak self] in self?.pollMessages() }
      }
    }
  }

  public func load(_ url: String) {
    guard !isClosed, let parsed = URL(string: url), parsed.scheme != nil else { return }
    session.load(url)
  }

  public func reload() {
    guard !isClosed else { return }
    session.reload()
  }

  public func stop() {
    guard !isClosed else { return }
    session.stop()
  }

  public func evaluateJavaScript(
    _ script: String,
    completion: ((Result<Any?, Error>) -> Void)? = nil
  ) {
    guard !isClosed else {
      completion?(.failure(GeckoAccountSessionAdapterError.sessionClosed))
      return
    }
    Task { @MainActor in
      do {
        let result = try await session.evaluateJavaScript(script)
        completion?(.success(result))
      } catch {
        completion?(.failure(error))
      }
    }
  }

  public func close() {
    guard !isClosed else { return }
    isClosed = true
    messageTimer?.invalidate()
    messageTimer = nil
    messageHandler = nil
    session.close()
  }

  /// Delete persistent Gecko data for an account after all of its sessions
  /// have been closed. This operation is intentionally context-scoped and
  /// returns only after the Firefox storage controller acknowledges completion.
  public static func clearProfileContext(_ contextId: String) async throws {
    guard !contextId.isEmpty else { return }
    try await GeckoStorageController.clearData(forSessionContextId: contextId)
  }

  // Reynard's delegate protocols are currently not annotated @MainActor. Keep
  // the protocol witnesses nonisolated and explicitly hop to the adapter's
  // main-actor state so the same source remains valid under Swift 6 checking.
  nonisolated public func onPageStart(session: GeckoSession, url: String) {
    Task { @MainActor [weak self] in
      guard let self else { return }
      var fields = AccountSessionDebugLog.urlFields(URL(string: url))
      fields["surface"] = self.debugSurface
      AccountSessionDebugLog.record("gecko.page_start", fields: fields)
      let scripts = [GeckoAccountSessionBridge.messageShim] + self.navigationStartScripts
      self.evaluateJavaScript(scripts.joined(separator: "\n"), completion: nil)
      self.pageDidStart?(url)
    }
  }

  nonisolated public func onPageStop(session: GeckoSession, success: Bool) {
    Task { @MainActor [weak self] in
      guard let self else { return }
      AccountSessionDebugLog.record("gecko.page_stop", fields: [
        "surface": self.debugSurface,
        "success": String(success),
      ])
      guard success else {
        self.pageDidStop?(false)
        return
      }
      if !self.documentEndScripts.isEmpty {
        self.evaluateJavaScript(self.documentEndScripts.joined(separator: "\n"), completion: nil)
      }
      self.pageDidStop?(true)
    }
  }

  nonisolated public func onLocationChange(session: GeckoSession, url: String?, permissions: [ContentPermission]) {
    Task { @MainActor [weak self] in
      guard let self else { return }
      var fields = AccountSessionDebugLog.urlFields(url.flatMap { URL(string: $0) })
      fields["surface"] = self.debugSurface
      AccountSessionDebugLog.record("gecko.location_changed", fields: fields)
      self.locationDidChange?(url)
    }
  }

  nonisolated public func onCanGoBack(session: GeckoSession, canGoBack: Bool) {
    Task { @MainActor [weak self] in
      guard let self else { return }
      self.canGoBack = canGoBack
      self.navigationAvailabilityDidChange?(self.canGoBack, self.canGoForward)
    }
  }

  nonisolated public func onCanGoForward(session: GeckoSession, canGoForward: Bool) {
    Task { @MainActor [weak self] in
      guard let self else { return }
      self.canGoForward = canGoForward
      self.navigationAvailabilityDidChange?(self.canGoBack, self.canGoForward)
    }
  }

  nonisolated public func onProgressChange(session: GeckoSession, progress: Int) {
    Task { @MainActor [weak self] in
      self?.progressDidChange?(progress)
    }
  }

  nonisolated public func onLoadError(session: GeckoSession, error: WebRequestError) -> String? {
    let description = error.localizedDescription
    var fields = AccountSessionDebugLog.urlFields(error.uri.flatMap { URL(string: $0) })
    fields["kind"] = error.kind.rawValue
    AccountSessionDebugLog.record("gecko.load_error", fields: fields)
    Task { @MainActor [weak self] in
      self?.loadErrorDidOccur?(description)
    }
    return nil
  }

  nonisolated public func onLoadRequest(session: GeckoSession, request: LoadRequest) async -> AllowOrDeny {
    await navigationResult(for: request, isMainFrame: true)
  }

  nonisolated public func onPreNavigation(session: GeckoSession, request: LoadRequest) async -> AllowOrDeny {
    await navigationResult(for: request, isMainFrame: true)
  }

  nonisolated public func onSubframeLoadRequest(session: GeckoSession, request: LoadRequest) async -> AllowOrDeny {
    await navigationResult(for: request, isMainFrame: false)
  }

  nonisolated public func onNewSession(
    session: GeckoSession,
    uri: String,
    windowId: String,
    target: LoadRequestTarget
  ) async -> GeckoSession? {
    await handleNewSession(uri: uri, windowId: windowId, target: target)
  }

  @MainActor
  private func handleNewSession(uri: String, windowId: String, target: LoadRequestTarget) async -> GeckoSession? {
    var fields = AccountSessionDebugLog.urlFields(URL(string: uri))
    fields["surface"] = debugSurface
    fields["window_id_present"] = String(!windowId.isEmpty)
    fields["target"] = String(describing: target)
    AccountSessionDebugLog.record("gecko.popup_requested", fields: fields)
    let popup = await createPopupSession?(uri, windowId, target)
    fields["accepted"] = String(popup != nil)
    AccountSessionDebugLog.record("gecko.popup_result", fields: fields)
    return popup
  }

  private func navigationResult(for request: LoadRequest, isMainFrame: Bool) -> AllowOrDeny {
    guard let url = URL(string: request.uri) else {
      AccountSessionDebugLog.record("gecko.navigation_decision", fields: [
        "surface": debugSurface,
        "allowed": "false",
        "reason": "invalid_uri",
        "main_frame": String(isMainFrame),
      ])
      return .deny
    }
    let allowed = navigationPolicy?(url, request, isMainFrame) == true
    var fields = AccountSessionDebugLog.urlFields(url)
    fields["surface"] = debugSurface
    fields["allowed"] = String(allowed)
    fields["main_frame"] = String(isMainFrame)
    fields["reason"] = navigationPolicy == nil ? "missing_policy" : (allowed ? "policy_allowed" : "policy_denied")
    AccountSessionDebugLog.record("gecko.navigation_decision", fields: fields)
    return allowed ? .allow : .deny
  }

  private func pollMessages() {
    guard messageHandler != nil, !messagePollInFlight, !isClosed else { return }
    messagePollInFlight = true
    let script = """
    (() => {
      const q = window.__maamGeckoMessages || [];
      window.__maamGeckoMessages = [];
      return q;
    })()
    """
    evaluateJavaScript(script) { [weak self] result in
      guard let self else { return }
      self.messagePollInFlight = false
      guard case let .success(value) = result,
            let messages = value as? [[String: Any]] else { return }
      for message in messages {
        guard let name = message["name"] as? String else { continue }
        self.messageHandler?(AccountSessionScriptMessage(
          name: name,
          body: message["body"] ?? NSNull(),
          sourceView: self.view
        ))
      }
    }
  }
}

public enum GeckoAccountSessionBridge {
  /// A small compatibility shim for scripts written against WebKit's message
  /// handler API. Gecko pages append JSON-safe messages to a queue which the
  /// adapter drains on the main thread.
  public static let messageShim = #"""
  (() => {
    if (window.__maamGeckoMessageShimInstalled) return;
    window.__maamGeckoMessageShimInstalled = true;
    window.__maamGeckoMessages = window.__maamGeckoMessages || [];
    window.webkit = window.webkit || {};
    window.webkit.messageHandlers = window.webkit.messageHandlers || {};
    const makeHandler = (name) => ({ postMessage: (body) => {
      try {
        const safeBody = body === undefined ? null : JSON.parse(JSON.stringify(body));
        const serialized = JSON.stringify(safeBody);
        if (name === 'maamDownload' && serialized.length > 1048576) {
          window.__maamGeckoMessages.push({ name, body: { action: 'unsupported', reason: 'bridge_payload_too_large' } });
          return;
        }
        window.__maamGeckoMessages.push({ name, body: safeBody });
      } catch (_) {
        // WebKit's native bridge accepts values Gecko's eval bridge cannot clone.
      }
    }});
    window.webkit.messageHandlers.diehaoDesktop = makeHandler('diehaoDesktop');
    window.webkit.messageHandlers.maamDownload = makeHandler('maamDownload');
  })();
  """#
}
#endif
