import Foundation

/// Small, privacy-conscious diagnostic log for iOS account-session routing.
/// It is kept in Documents so it can be collected from the iOS Files app.
enum AccountSessionDebugLog {
  static let fileName = "account-session-debug.jsonl"
  private static let maxFileBytes = 512 * 1024
  private static let lock = NSLock()

  static func record(_ event: String, fields: [String: String] = [:]) {
    let payload: [String: Any] = [
      "timestamp": ISO8601DateFormatter().string(from: Date()),
      "event": event,
      "fields": fields,
    ]
    guard let encoded = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys]) else {
      return
    }
    var line = encoded
    line.append(0x0a)

    lock.lock()
    defer { lock.unlock() }
    guard let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else {
      return
    }
    let url = documents.appendingPathComponent(fileName, isDirectory: false)
    do {
      if FileManager.default.fileExists(atPath: url.path),
         let attributes = try? FileManager.default.attributesOfItem(atPath: url.path),
         let size = attributes[.size] as? NSNumber,
         size.uint64Value + UInt64(line.count) > UInt64(maxFileBytes) {
        let markerPayload: [String: Any] = [
          "timestamp": ISO8601DateFormatter().string(from: Date()),
          "event": "log_rotated",
          "fields": [:],
        ]
        var marker = try JSONSerialization.data(withJSONObject: markerPayload, options: [.sortedKeys])
        marker.append(0x0a)
        try marker.write(to: url, options: .atomic)
      } else if !FileManager.default.fileExists(atPath: url.path) {
        try Data().write(to: url, options: .atomic)
      }
      let handle = try FileHandle(forWritingTo: url)
      try handle.seekToEnd()
      try handle.write(contentsOf: line)
      try handle.close()
    } catch {
      NSLog("AccountSessionDebugLog write failed: %@", error.localizedDescription)
    }
  }

  static func urlFields(_ url: URL?) -> [String: String] {
    guard let url else { return ["scheme": "none", "host": "none"] }
    return [
      "scheme": url.scheme?.lowercased() ?? "none",
      "host": url.host?.lowercased() ?? "none",
    ]
  }
}
