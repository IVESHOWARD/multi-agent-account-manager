// swift-tools-version:5.9
import Foundation
import PackageDescription

// Tauri builds this static library with `swift build` during cargo build,
// before the generated app's Xcode settings are available. The app links
// and embeds GeckoView; this target needs the Swift module and Clang headers.
var sessionSettings: [SwiftSetting] = []
if ProcessInfo.processInfo.environment["MAAM_GECKO"] == "1" {
  guard let sdk = ProcessInfo.processInfo.environment["MAAM_GECKO_SDK"], sdk.hasPrefix("/") else {
    fatalError("MAAM_GECKO=1 requires an absolute MAAM_GECKO_SDK path")
  }
  sessionSettings = [
    .define("MAAM_GECKO"),
    .unsafeFlags(["-F", "\(sdk)/Frameworks", "-I", "\(sdk)/include"])
  ]
}

let package = Package(
  name: "tauri-plugin-account-session",
  platforms: [
    .iOS(.v14)
  ],
  products: [
    .library(
      name: "tauri-plugin-account-session",
      type: .static,
      targets: ["tauri-plugin-account-session"]
    )
  ],
  dependencies: [
    .package(name: "Tauri", path: "../.tauri/tauri-api")
  ],
  targets: [
    .target(
      name: "tauri-plugin-account-session",
      dependencies: [
        .product(name: "Tauri", package: "Tauri")
      ],
      path: "Sources",
      swiftSettings: sessionSettings
    )
  ]
)
