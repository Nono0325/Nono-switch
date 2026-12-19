#!/usr/bin/env python3
"""Synchronize the canonical VERSION file across frontend/package.json, App.vue, and docs."""

from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def sync_version(check_only: bool = False) -> int:
    ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not re.match(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$", ver):
        print(f"[ERROR] Invalid VERSION format: {ver!r}", file=sys.stderr)
        return 1

    mismatches = []

    pkg_path = ROOT / "frontend" / "package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    if pkg.get("version") != ver:
        mismatches.append(f"frontend/package.json: {pkg.get('version')} != {ver}")
        if not check_only:
            pkg["version"] = ver
            pkg_path.write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    app_vue = ROOT / "frontend" / "src" / "App.vue"
    app_txt = app_vue.read_text(encoding="utf-8")
    new_app_txt = re.sub(
        r"const appVersion = ref\('[^']+'\)",
        f"const appVersion = ref('{ver}')",
        app_txt,
        count=1,
    )
    if new_app_txt != app_txt:
        mismatches.append(f"frontend/src/App.vue: appVersion default != {ver}")
        if not check_only:
            app_vue.write_text(new_app_txt, encoding="utf-8")

    if check_only:
        if mismatches:
            print("VERSION MISMATCHES:")
            for m in mismatches:
                print(f"  - {m}")
            return 1
        print(f"OK: All manifests match VERSION={ver}")
        return 0

    print(f"Synchronized version {ver} ({len(mismatches)} file(s) updated).")
    return 0


if __name__ == "__main__":
    raise SystemExit(sync_version(check_only="--check" in sys.argv))
