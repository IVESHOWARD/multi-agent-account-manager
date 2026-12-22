import Foundation
import UIKit
import WebKit

/// Default account-session backend. WebKit-specific navigation, cookie,
/// download, and popup delegates remain owned by AccountWebViewController;
/// this adapter centralizes the operations that can be shared with Gecko.
@MainActor
final class WKAccountSessionAdapter: NSObject, AccountSessionJavaScriptEngine, WKScriptMessageHandler {
  let webView: WKWebView
  var view: UIView { webView }
  private var messageHandler: ((AccountSessionScriptMessage) -> Void)?
  private lazy var messageProxy = WeakScriptMessageProxy(self)

  init(webView: WKWebView) {
    self.webView = webView
    super.init()
  }

  func load(_ url: String) {
    guard let url = URL(string: url), url.scheme != nil else { return }
    webView.load(URLRequest(url: url))
  }

  func reload() {
    webView.reload()
  }

  func stop() {
    webView.stopLoading()
  }

  func evaluateJavaScript(
    _ script: String,
    completion: ((Result<Any?, Error>) -> Void)? = nil
  ) {
    webView.evaluateJavaScript(script) { value, error in
      if let error {
        completion?(.failure(error))
      } else {
        completion?(.success(value))
      }
    }
  }

  func setMessageHandler(_ handler: ((AccountSessionScriptMessage) -> Void)?) {
    messageHandler = handler
    let controller = webView.configuration.userContentController
    for name in ["diehaoDesktop", "maamDownload"] {
      controller.removeScriptMessageHandler(forName: name)
      if handler != nil {
        controller.add(messageProxy, name: name)
      }
    }
  }

  func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
    messageHandler?(AccountSessionScriptMessage(
      name: message.name,
      body: message.body,
      sourceView: message.webView
    ))
  }

  func close() {
    setMessageHandler(nil)
    stop()
  }
}
