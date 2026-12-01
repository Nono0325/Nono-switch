#!/usr/bin/env python3
# ==============================================================================
#  Rack Dev Studio v1.0 - 靜態安檢、隔離沙盒、自動修復迴圈與 GitHub 安全閘道測試
# ==============================================================================

import os
import sys
import shutil
import asyncio
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from fastapi.testclient import TestClient
from core.database import DatabaseManager
from listener import RackListener
from server import create_app
from services.code_security_gate import CodeSecurityGate
from services.dev_sandbox import DevSandboxRunner
from services.github_publisher import build_safe_branch_name, GitHubSecurityBlockError
from services.dev_studio import DevStudioService, build_verification_report_md

RESULTS = []


def check(name: str, ok: bool, detail: str = ""):
    status = "✅ PASS" if ok else "❌ FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))
    RESULTS.append((name, ok, detail))
    if not ok:
        raise AssertionError(f"Test failed: {name} ({detail})")


def run_all_tests():
    print("=" * 76)
    print(" 🛠️ Rack Dev Studio v1.0 (AST 安檢 + 隔離沙盒 + 自癒迴圈 + GitHub 安全閘道) 測試")
    print("=" * 76)

    # 1. 靜態安全檢測攔截危險語法 (eval / os.system / subprocess shell=True / pickle / 路徑穿越)
    evil_files = {
        "app.py": "import os, subprocess, pickle\ndef bad(x):\n    os.system('ls')\n    subprocess.run('id', shell=True)\n    return eval(x) + pickle.loads(b'x')\n",
        "../escape.py": "print('bad')\n",
    }
    sec_evil = CodeSecurityGate.scan_project(evil_files)
    check(
        "AST 靜態安全閘道攔截 eval / os.system / shell=True / pickle / 路徑穿越",
        (not sec_evil["passed"]) and sec_evil["grade"] == "F" and sec_evil["counts"]["critical"] >= 5 and (not sec_evil["can_run_sandbox"]),
        f"grade={sec_evil['grade']}, critical={sec_evil['counts']['critical']}",
    )

    # 2. 機密外洩掃描器攔截 GitHub Token 與 API Key
    leak_files = {
        "app.py": "TOKEN = 'ghp_1234567890abcdefghijklmnopqrstuvwx'\nKEY = 'sk-proj-1234567890abcdefghijklmnop'\n",
    }
    sec_leak = CodeSecurityGate.scan_project(leak_files)
    check(
        "Secret Leak Scanner 攔截硬編碼 GitHub PAT 與 OpenAI Key",
        (not sec_leak["can_publish_github"]) and any(f["category"] == "secret_leak" for f in sec_leak["findings"]),
        f"status={sec_leak['status']}, findings={len(sec_leak['findings'])}",
    )

    # 3. 隔離沙盒拒絕執行被安檢封鎖的程式碼
    sbx_blocked = DevSandboxRunner.run_tests(evil_files, security_report=sec_evil)
    check(
        "沙盒執行器強制拒絕未通過安檢之高危專案",
        (not sbx_blocked["passed"]) and sbx_blocked["sandbox_mode"] == "blocked_by_security_gate",
        f"mode={sbx_blocked['sandbox_mode']}",
    )

    # 4. 隔離沙盒環境變數剝離驗證 (無法讀取主機機密環境變數)
    os.environ["RACK_HOST_SECRET_CANARY"] = "ULTRA_SECRET_CANARY_9988"
    try:
        iso_files = {
            "app.py": "import os\ndef read_secret():\n    return os.environ.get('RACK_HOST_SECRET_CANARY')\n",
            "tests/test_app.py": "import unittest, app\nclass TestIso(unittest.TestCase):\n    def test_no_host_secret(self):\n        self.assertIsNone(app.read_secret())\n",
        }
        sbx_iso = DevSandboxRunner.run_tests(iso_files)
        check(
            "隔離沙盒徹底剝離主機機密環境變數 (零機密洩漏)",
            sbx_iso["passed"] and sbx_iso["tests_run"] == 1,
            f"tests_run={sbx_iso['tests_run']}, mode={sbx_iso['sandbox_mode']}",
        )
    finally:
        os.environ.pop("RACK_HOST_SECRET_CANARY", None)

    # 5. 隔離沙盒超時強殺無窮迴圈
    loop_files = {
        "app.py": "def hang():\n    while True:\n        pass\n",
        "tests/test_app.py": "import unittest, app\nclass TestHang(unittest.TestCase):\n    def test_hang(self):\n        app.hang()\n",
    }
    sbx_to = DevSandboxRunner.run_tests(loop_files, timeout_secs=2)
    check(
        "隔離沙盒於超時上限 (2s) 強制終止無窮迴圈",
        (not sbx_to["passed"]) and sbx_to["timed_out"] is True,
        f"timed_out={sbx_to['timed_out']}, elapsed={sbx_to['elapsed_secs']}s",
    )

    # 6. 保護分支命名驗證 (絕不允許覆寫 main / master)
    br = build_safe_branch_name("main")
    check("GitHub 分支命名強制 ai-dev/* 前綴，絕不覆寫 main", br.startswith("ai-dev/main-"), f"branch={br}")

    # 7. 端對端自動修復迴圈測試 (第 1 輪故意寫 eval + 測試失敗 -> 第 2 輪自動修復通過！)
    tmp_dir = tempfile.mkdtemp(prefix="rack_dev_test_")
    try:
        db = DatabaseManager(tmp_dir)
        studio = DevStudioService(db)

        round_counter = {"n": 0}

        async def mock_llm(prompt: str, provider: str, model: str):
            round_counter["n"] += 1
            if round_counter["n"] == 1:
                # 第 1 輪故意包含 eval() 高危違規
                return (
                    "=== FILE: app.py ===\n"
                    "def add(a, b):\n    return eval(f'{a}+{b}')\n"
                    "=== FILE: tests/test_app.py ===\n"
                    "import unittest, app\nclass T(unittest.TestCase):\n    def test_add(self): self.assertEqual(app.add(2, 3), 5)\n"
                    "=== FILE: README.md ===\n# Demo\n",
                    "mock-coder-v1",
                )
            # 第 2 輪收到安檢回饋後，自動改寫為安全實作並補充邊界測試
            return (
                "=== FILE: app.py ===\n"
                "def add(a: float, b: float) -> float:\n    return a + b\n"
                "=== FILE: tests/test_app.py ===\n"
                "import unittest, app\n"
                "class TestAdd(unittest.TestCase):\n"
                "    def test_pos(self): self.assertEqual(app.add(2, 3), 5)\n"
                "    def test_neg(self): self.assertEqual(app.add(-4, 1), -3)\n"
                "    def test_zero(self): self.assertEqual(app.add(0, 0), 0)\n"
                "=== FILE: README.md ===\n# Safe Add\n",
                "mock-coder-v1",
            )

        job = asyncio.run(
            studio.create_and_start_job(
                prompt="做一個安全加法函式模組並附邊界測試",
                project_name="safe-adder",
                run_sync=True,
                llm_caller=mock_llm,
            )
        )
        rep_md = build_verification_report_md(job)
        check(
            "自動修復迴圈 (第1輪高危 eval 被攔 -> 第2輪自動修復通過安檢與 3 項沙盒測試)",
            job["status"] == "verified"
            and job["iteration"] == 2
            and job["security_report"]["grade"] == "A"
            and job["test_report"]["passed"] is True
            and job["test_report"]["tests_run"] == 3
            and "sha256:" in rep_md,
            f"status={job['status']}, round={job['iteration']}, tests={job['test_report']['tests_run']}",
        )

        # 8. GitHub PAT 加密金庫零明文驗證 + 未通過安檢專案禁止推送 (403)
        gh_pat_sentinel = "ghp_SUPERSECRETGITHUBTOKEN9876543210"
        studio.update_settings({"github_token": gh_pat_sentinel, "github_owner": "Nono0325"})
        raw_db = open(db.db_path, "rb").read()
        check(
            "GitHub PAT SQLite AES-GCM 加密零明文驗證",
            gh_pat_sentinel.encode() not in raw_db,
            f"DB={len(raw_db)} bytes, 零明文洩漏",
        )

        # 將檔案改壞注入安全問題 -> 驗證 publish 被強制阻斷
        asyncio.run(studio.update_files_and_reverify(job["job_id"], evil_files))
        pub_blocked = False
        try:
            asyncio.run(studio.publish_job_to_github(job["job_id"]))
        except GitHubSecurityBlockError:
            pub_blocked = True
        check("安全檢測 BLOCKED 之專案物理禁止推送至 GitHub", pub_blocked)

        # 9. FastAPI 路由 JWT 資安保護與端點整合驗證
        tmp_api = tempfile.mkdtemp(prefix="rack_dev_api_")
        try:
            listener = RackListener(config_path=os.path.join(tmp_api, "none.yaml"), data_dir=tmp_api)
            app = create_app(listener)
            client = TestClient(app)
            r_unauth = client.get("/api/dev-studio/overview")
            check("未登入存取 /api/dev-studio/overview 遭 JWT 攔截 (401)", r_unauth.status_code == 401)

            tok = client.post("/api/setup/complete", json={"username": "admin", "password": "password123", "rack_name": "DevTest"}).json()["access_token"]
            hdr = {"Authorization": f"Bearer {tok}"}
            r_ov = client.get("/api/dev-studio/overview", headers=hdr)
            check("登入後正常讀取 AI 開發工廠概覽與模板清單", r_ov.status_code == 200 and "python_cli" in r_ov.json()["templates"])
        finally:
            shutil.rmtree(tmp_api, ignore_errors=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n" + "=" * 76)
    print(f" 📊 Rack Dev Studio 自動化安全與驗證結果: {passed} / {len(RESULTS)} 通過 (100.0%)")
    print("=" * 76)


if __name__ == "__main__":
    run_all_tests()
