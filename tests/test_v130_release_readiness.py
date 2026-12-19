"""Release-readiness regression tests for Rack Master v13.0.0 Public Distribution."""

import os
import pathlib
import re
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
MASTER_DIR = REPO_ROOT / "master"
if str(MASTER_DIR) not in sys.path:
    sys.path.insert(0, str(MASTER_DIR))

from core.database import DatabaseManager
from core.demo_sandbox import build_demo_snapshot, is_demo_mode, seed_demo_database
from core.net_env import detect_default_gateway, detect_default_user, detect_local_cidr, detect_local_ip, find_node_ip


class TestV130ReleaseReadiness(unittest.TestCase):
    def test_zero_personal_hardcodes_in_production_code(self):
        import subprocess
        pat = re.compile(r"192\.168\.50\.\d+|nono-pi4-4g-02|nono-jetson|nono\.me\.uk", re.I)
        skip_dirs = {"static", "__pycache__", "venv", ".venv", ".sd_venv", "node_modules", "target", "data"}
        candidates = []
        try:
            out = subprocess.check_output(
                ["git", "ls-files", "master", "bots", "agents", "scripts"],
                cwd=str(REPO_ROOT),
                text=True,
                stderr=subprocess.DEVNULL,
            )
            candidates = [REPO_ROOT / ln.strip() for ln in out.splitlines() if ln.strip()]
        except Exception:
            for d in ("master", "bots", "agents", "scripts"):
                base = REPO_ROOT / d
                if not base.exists():
                    continue
                for root, dirs, files in os.walk(base):
                    dirs[:] = [dn for dn in dirs if dn not in skip_dirs]
                    for fn in files:
                        candidates.append(pathlib.Path(root) / fn)

        bad = []
        for p in candidates:
            if not p.is_file() or any(part in skip_dirs for part in p.parts):
                continue
            if p.suffix not in (".py", ".sh", ".service", ".ps1", ".yml", ".yaml", ".json", ".example"):
                continue
            if p.name == "config.yaml":
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if pat.search(txt):
                bad.append(str(p.relative_to(REPO_ROOT)))
        self.assertEqual(bad, [], f"Personal LAN/host strings still present: {bad}")

    def test_version_sync_script_passes(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import sync_version
        self.assertEqual(sync_version.sync_version(check_only=True), 0)

    def test_net_env_helpers(self):
        ip = detect_local_ip("127.0.0.1")
        self.assertTrue(ip and "." in ip)
        cidr = detect_local_cidr()
        self.assertTrue(cidr.endswith("/24"))
        gw = detect_default_gateway()
        self.assertTrue(gw.endswith(".1"))
        self.assertTrue(bool(detect_default_user()))
        devs = [{"id": "jetson_agx", "name": "AGX Xavier", "ip": "10.0.0.50"}]
        self.assertEqual(find_node_ip(devs, ("xavier",)), "10.0.0.50")
        self.assertEqual(find_node_ip(devs, ("nonexistent",), fallback="127.0.0.1"), "127.0.0.1")

    def test_demo_sandbox_seeding_and_snapshot(self):
        prev = os.environ.get("RACKMASTER_DEMO_MODE")
        os.environ["RACKMASTER_DEMO_MODE"] = "1"
        try:
            self.assertTrue(is_demo_mode())
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
                db = DatabaseManager(data_dir=td)
                seed_demo_database(db, legal_version="1.0")
                self.assertTrue(db.is_setup_completed())
                self.assertGreaterEqual(db.count_users(), 1)
                devs = db.list_devices(include_secrets=False)
                self.assertEqual(len(devs), 6)
                for d in devs:
                    self.assertTrue(d["ip"].startswith("192.0.2."), f"Demo IP must be RFC 5737: {d['ip']}")
                snap = build_demo_snapshot({})
                self.assertTrue(snap["demo_mode"])
                self.assertEqual(len(snap["nodes"]), 6)
                self.assertGreater(snap["energy_live"]["total_watts"], 0)
        finally:
            if prev is None:
                os.environ.pop("RACKMASTER_DEMO_MODE", None)
            else:
                os.environ["RACKMASTER_DEMO_MODE"] = prev

    def test_release_packaging_files_exist(self):
        required = [
            "VERSION",
            "Dockerfile",
            ".dockerignore",
            "docker-compose.yml",
            "docker-compose.https.yml",
            "deploy/Caddyfile.example",
            "README.md",
            "README.zh-TW.md",
            "CHANGELOG.md",
            "CONTRIBUTING.md",
            "SECURITY.md",
            ".github/workflows/ci.yml",
            ".github/workflows/release.yml",
            ".github/dependabot.yml",
            "bots/pandemonium_bot/Dockerfile",
            "bots/pandemonium_bot/docker-compose.yml",
            "bots/pandemonium_bot/assets/moods/README.md",
            "scripts/export_femme_bot_repo.sh",
        ]
        missing = [r for r in required if not (REPO_ROOT / r).is_file()]
        self.assertEqual(missing, [], f"Missing release artifacts: {missing}")


if __name__ == "__main__":
    unittest.main()
