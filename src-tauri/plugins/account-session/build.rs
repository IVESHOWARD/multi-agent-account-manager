const COMMANDS: &[&str] = &[];

fn main() {
  if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("ios") {
    println!("cargo:rerun-if-env-changed=MAAM_GECKO");
    println!("cargo:rerun-if-env-changed=MAAM_GECKO_SDK");
    if std::env::var("MAAM_GECKO").as_deref() == Ok("1") {
      let sdk = std::path::PathBuf::from(
        std::env::var("MAAM_GECKO_SDK").expect("MAAM_GECKO=1 requires MAAM_GECKO_SDK"),
      );
      assert!(sdk.is_absolute(), "MAAM_GECKO_SDK must be an absolute path");
      for path in ["Frameworks/GeckoView.framework/Modules/GeckoView.swiftmodule", "include"] {
        let dir = sdk.join(path);
        assert!(dir.is_dir(), "Missing Gecko SDK directory: {}", dir.display());
        println!("cargo:rerun-if-changed={}", dir.display());
      }
    }
  }
  tauri_plugin::Builder::new(COMMANDS)
    .android_path("android")
    .ios_path("ios")
    .build();
}
