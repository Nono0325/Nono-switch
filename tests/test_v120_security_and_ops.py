import importlib.util
import os
import pathlib
import sys
import tempfile
import time
import unittest
from fastapi.testclient import TestClient

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT_DIR, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.v12_ops_service import V12OpsService
from listener import RackListener
from server import create_app


class TestV120SecurityAndOps(unittest.TestCase):
    def test_01_zero_leaked_secrets_in_frontend_and_static_bundle(self):
        root = pathlib.Path(ROOT_DIR)
        for folder in (root / "frontend" / "src", root / "master" / "static"):
            if not folder.exists():
                continue
            for fp in folder.rglob("*"):
                if fp.suffix not in (".vue", ".js", ".ts", ".html") or "node_modules" in fp.parts:
                    continue
                txt = fp.read_text(encoding="utf-8", errors="ignore")
                self.assertNotIn("50915133", txt, f"Leaked credential in {fp}")

    def test_02_agent_fail_closed_auth_and_allowlist(self):
        spec = importlib.util.spec_from_file_location(
            "jetson_agent_v12", os.path.join(ROOT_DIR, "agents", "jetson", "agent.py")
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        orig_tok = mod._PAIRED_AGENT_TOKEN
        orig_fc = mod.AGENT_FAIL_CLOSED
        orig_ips = set(mod.MASTER_ALLOW_IPS)
        orig_pin = mod.BOOTSTRAP_PIN
        try:
            # 未配對且 Fail-Closed 啟用時，必須拒絕任何特權請求
            mod._PAIRED_AGENT_TOKEN = ""
            mod.AGENT_FAIL_CLOSED = True
            self.assertFalse(mod.verify_agent_token(""))
            self.assertFalse(mod.verify_agent_token("anything"))

            # MASTER_ALLOW_IPS 與 BOOTSTRAP_PIN 防護配對劫持
            mod.MASTER_ALLOW_IPS = {"192.0.2.5"}
            mod.BOOTSTRAP_PIN = "pin-9988"
            self.assertFalse(mod.bind_agent_token("new-token-123456", "pin-9988", client_ip="192.0.2.99"))
            self.assertFalse(mod.bind_agent_token("new-token-123456", "wrong-pin", client_ip="192.0.2.5"))
            self.assertTrue(mod.bind_agent_token("new-token-123456", "pin-9988", client_ip="192.0.2.5"))
            self.assertTrue(mod.verify_agent_token("new-token-123456"))
            self.assertFalse(mod.verify_agent_token("wrong-token"))
        finally:
            mod._PAIRED_AGENT_TOKEN = orig_tok
            mod.AGENT_FAIL_CLOSED = orig_fc
            mod.MASTER_ALLOW_IPS = orig_ips
            mod.BOOTSTRAP_PIN = orig_pin

    def test_03_rbac_strict_operator_allowlist_blocks_escalation(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            listener = RackListener(config_path=os.path.join(td, "empty.yaml"), data_dir=td)
            listener.db.upsert_user("admin1", "StrongAdmin!2026", role="admin")
            listener.db.upsert_user("op1", "StrongOp!2026", role="operator")
            listener.db.set_meta("setup_completed", "true")
            app = create_app(listener)
            try:
                with TestClient(app) as client:
                    op_tok = client.post("/api/auth/login", json={"username": "op1", "password": "StrongOp!2026"}).json()["access_token"]
                    adm_tok = client.post("/api/auth/login", json={"username": "admin1", "password": "StrongAdmin!2026"}).json()["access_token"]
                    op_hdr = {"Authorization": f"Bearer {op_tok}"}
                    adm_hdr = {"Authorization": f"Bearer {adm_tok}"}

                    # operator 唯讀查詢允許
                    self.assertEqual(client.get("/api/v12/overview", headers=op_hdr).status_code, 200)

                    # operator 對高危基礎設施/帳號/備份/v12 寫入端點一律 403 攔截
                    for path in (
                        "/api/v12/backup-drill/run",
                        "/api/v12/telemetry/downsample",
                        "/api/nas-admin/users",
                        "/api/docker/fleet/action",
                        "/api/v80/adguard/toggle",
                        "/api/system/users",
                    ):
                        r = client.post(path, json={}, headers=op_hdr)
                        self.assertEqual(r.status_code, 403, f"operator MUST be denied on POST {path}, got {r.status_code}")

                    # admin 可正常執行 v12 演練與降採樣
                    r_adm = client.post("/api/v12/backup-drill/run", json={}, headers=adm_hdr)
                    self.assertEqual(r_adm.status_code, 200)
                    self.assertTrue(r_adm.json()["passed"])
            finally:
                listener.db.close()

    def test_04_telemetry_downsampling_backup_drill_and_log_explorer(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db = DatabaseManager(td)
            try:
                old_ts = time.time() - 48 * 3600.0
                recent_ts = time.time() - 600.0
                with db._lock, db._connect() as conn:
                    for i in range(6):
                        conn.execute(
                            "INSERT INTO node_metrics_ts (ts, device_id, cpu_pct, gpu_pct, mem_pct, temp_c, power_w, gpu_vram_gb) VALUES (?, 'jetson_agx', ?, 10.0, 40.0, 45.0, 12.0, 2.0)",
                            (old_ts + i * 60, 20.0 + i),
                        )
                    conn.execute(
                        "INSERT INTO node_metrics_ts (ts, device_id, cpu_pct, gpu_pct, mem_pct, temp_c, power_w, gpu_vram_gb) VALUES (?, 'jetson_agx', 15.0, 5.0, 35.0, 42.0, 10.0, 1.5)",
                        (recent_ts,),
                    )
                    for i in range(4):
                        conn.execute(
                            "INSERT INTO service_uptime_checks (ts, service_id, up, latency_ms) VALUES (?, 'home_assistant', 1, 12.5)",
                            (old_ts + i * 60,),
                        )

                svc = V12OpsService(db, repo_root=ROOT_DIR)
                res = svc.run_telemetry_downsampling(raw_keep_hours=24, hourly_keep_days=90)
                self.assertEqual(res["rollup"]["metrics_raw_pruned"], 6)
                self.assertEqual(res["rollup"]["uptime_raw_pruned"], 4)
                self.assertGreaterEqual(res["after"]["row_counts"]["node_metrics_hourly"], 1)
                self.assertEqual(res["after"]["row_counts"]["node_metrics_ts"], 1)

                drill = svc.run_backup_drill()
                self.assertTrue(drill["passed"])
                self.assertEqual(drill["sqlite_integrity"], "ok")

                # 日誌檢視器阻斷命令注入字元
                with self.assertRaises(ValueError):
                    svc.query_cluster_logs(node_id="master_pi", unit="rack-master;id")
            finally:
                db.close()

    def test_05_dockerfile_non_root_and_rust_agent_crate(self):
        df = pathlib.Path(ROOT_DIR, "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("USER rackmaster", df)
        cargo = pathlib.Path(ROOT_DIR, "agents", "rust_agent", "Cargo.toml")
        main_rs = pathlib.Path(ROOT_DIR, "agents", "rust_agent", "src", "main.rs")
        self.assertTrue(cargo.is_file())
        self.assertTrue(main_rs.is_file())
        rs_txt = main_rs.read_text(encoding="utf-8")
        self.assertIn("fail_closed", rs_txt)
        self.assertIn("X-Rack-Agent-Token", rs_txt)


if __name__ == "__main__":
    unittest.main()
