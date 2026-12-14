#!/usr/bin/env python3
"""
Package & Configure LectureScribe Browser Extension for Chrome & Firefox
------------------------------------------------------------------------
Builds browser-specific ZIP packages and allows switching local manifest:
  - Firefox MV3 uses: background.scripts: ["background/background.js"]
  - Chrome MV3 uses:  background.service_worker: "background/background.js"

Usage:
  python3 scripts/package_extension.py              # Build both distribution zips
  python3 scripts/package_extension.py --set chrome # Configure extension/manifest.json for Chrome
  python3 scripts/package_extension.py --set firefox# Configure extension/manifest.json for Firefox
"""

import copy
import json
import sys
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
EXT_DIR = ROOT_DIR / "extension"
DIST_DIR = ROOT_DIR / "extension" / "dist"
MANIFEST_PATH = EXT_DIR / "manifest.json"


def get_base_manifest():
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def configure_manifest_for_target(base_data: dict, target: str) -> dict:
    """Build browser-specific MV3 popup manifest for Chrome or Firefox."""
    data = copy.deepcopy(base_data)
    if not isinstance(data.get("action"), dict):
        data["action"] = {}
    data["action"]["default_popup"] = "popup/popup.html"
    perms = list(dict.fromkeys(data.get("permissions") or []))
    data["permissions"] = [p for p in perms if p != "sidePanel"]
    data.pop("side_panel", None)
    data.pop("sidebar_action", None)
    if target == "chrome":
        data["background"] = {"service_worker": "background/background.js"}
    elif target == "firefox":
        data["background"] = {"scripts": ["background/background.js"]}
    else:
        raise ValueError(f"Unknown target: {target}. Choose 'chrome' or 'firefox'.")
    return data


def set_active_manifest(target: str):
    base_data = get_base_manifest()
    try:
        data = configure_manifest_for_target(base_data, target)
    except ValueError as exc:
        print(str(exc))
        sys.exit(1)
    if target == "firefox":
        print("🦊 Configured extension/manifest.json for Firefox (background.scripts + popup)")
    else:
        print("🌐 Configured extension/manifest.json for Chrome/Chromium (service_worker + popup)")

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def create_bundles():
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    base_data = get_base_manifest()
    version = base_data.get("version", "1.0.0")
    print(f"📦 Packaging LectureScribe Extension v{version}...")

    # Files to include (skip dist/, git, cache, and OS hidden files)
    files_to_pack = []
    for path in EXT_DIR.rglob("*"):
        if path.is_file():
            rel_path = path.relative_to(EXT_DIR)
            if "dist" in rel_path.parts or rel_path.name.startswith(".") or rel_path.name == "manifest.json":
                continue
            files_to_pack.append((path, rel_path))

    # 1. Chrome Bundle (service_worker + side_panel)
    chrome_manifest = configure_manifest_for_target(base_data, "chrome")
    chrome_zip = DIST_DIR / f"lecturescribe-v{version}-chrome.zip"
    with zipfile.ZipFile(chrome_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(chrome_manifest, indent=2) + "\n")
        for abs_p, rel_p in files_to_pack:
            zf.write(abs_p, rel_p)
    print(f"✅ Chrome archive:  {chrome_zip} ({chrome_zip.stat().st_size} bytes)")

    # 2. Firefox Bundle (background.scripts + sidebar_action)
    firefox_manifest = configure_manifest_for_target(base_data, "firefox")
    firefox_zip = DIST_DIR / f"lecturescribe-v{version}-firefox.zip"
    with zipfile.ZipFile(firefox_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(firefox_manifest, indent=2) + "\n")
        for abs_p, rel_p in files_to_pack:
            zf.write(abs_p, rel_p)
    print(f"✅ Firefox archive: {firefox_zip} ({firefox_zip.stat().st_size} bytes)")

    print("\n🎉 Packaging complete! Both archives are ready in extension/dist/.")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--set":
        set_active_manifest(sys.argv[2].lower())
    else:
        create_bundles()
