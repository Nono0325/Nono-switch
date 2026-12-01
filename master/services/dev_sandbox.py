# ==============================================================================
#  Rack Dev Studio v1.0 - 隔離沙盒自動測試與驗證執行器 (DevSandboxRunner)
#  安全防護：
#    1. 執行前強制要求通過 CodeSecurityGate (BLOCKED 專案絕不落地執行)
#    2. 最小化潔淨環境變數白名單：徹底清除主機 GITHUB_TOKEN / OKX / SSH 等一切機密
#    3. 獨立暫存沙盒工作區 + 硬性執行超時 (預設 15s) + Linux RLIMIT 資源上限
#    4. 支援 py_compile 編譯驗證 + unittest / pytest 自動測試執行，完畢立即銷毀沙盒
# ==============================================================================

import os
import re
import sys
import time
import shutil
import tempfile
import subprocess
from typing import Dict, Any, List, Optional

from services.code_security_gate import CodeSecurityGate, validate_relative_path


def _build_sanitized_env() -> Dict[str, str]:
    """建立極簡潔淨環境變數：徹底剝離主控所有敏感 Token、密碼與資料庫路徑"""
    env: Dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "RACK_DEV_SANDBOX": "1",
    }
    if os.name == "nt":
        for k in ("SYSTEMROOT", "COMSPEC", "TEMP", "TMP"):
            if os.environ.get(k):
                env[k] = os.environ[k]
    return env


def _linux_preexec_limits(cpu_secs: int = 12, mem_mb: int = 256):
    """在 Linux (樹莓派 / Jetson) 上設定核心層級 CPU 秒數限制，防止死迴圈吃光 CPU"""
    if os.name != "posix":
        return None

    def _apply():
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_secs, cpu_secs + 2))
        except Exception:
            pass

    return _apply


class DevSandboxRunner:
    """在隔離暫存沙盒內編譯並執行單元測試，回傳完整結構化驗證報告"""

    @classmethod
    def run_tests(
        cls,
        files: Dict[str, str],
        security_report: Optional[Dict[str, Any]] = None,
        timeout_secs: int = 15,
    ) -> Dict[str, Any]:
        sec = security_report or CodeSecurityGate.scan_project(files)
        if not sec.get("can_run_sandbox", False):
            return {
                "passed": False,
                "compile_ok": False,
                "timed_out": False,
                "exit_code": -1,
                "tests_run": 0,
                "elapsed_secs": 0.0,
                "sandbox_mode": "blocked_by_security_gate",
                "stdout": "",
                "stderr": "安全檢測閘道攔截 (CRITICAL)，已拒絕進入沙盒執行！",
            }

        sbx_dir = tempfile.mkdtemp(prefix="rack_dev_sbx_")
        t0 = time.time()
        try:
            # 1. 安全寫入專案檔案至隔離目錄
            py_files: List[str] = []
            test_files: List[str] = []
            sbx_real = os.path.realpath(sbx_dir)

            for raw_path, content in files.items():
                ok, norm = validate_relative_path(raw_path)
                if not ok:
                    raise ValueError(norm)
                full_path = os.path.realpath(os.path.join(sbx_real, norm))
                if not full_path.startswith(sbx_real + os.sep) and full_path != sbx_real:
                    raise ValueError(f"沙盒路徑跳脫攔截: {raw_path}")
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(content)
                if norm.endswith(".py"):
                    py_files.append(norm)
                    base = os.path.basename(norm)
                    if base.startswith("test_") or base.endswith("_test.py"):
                        test_files.append(norm)

            clean_env = _build_sanitized_env()
            clean_env["PYTHONPATH"] = sbx_real
            py_exe = sys.executable

            # 2. 語法編譯驗證 (py_compile)
            compile_errors = []
            for rel_py in py_files:
                proc_c = subprocess.run(
                    [py_exe, "-m", "py_compile", rel_py],
                    cwd=sbx_real,
                    env=clean_env,
                    capture_output=True,
                    text=True,
                    timeout=min(8, timeout_secs),
                )
                if proc_c.returncode != 0:
                    compile_errors.append(f"[{rel_py}] {proc_c.stderr or proc_c.stdout}")

            if compile_errors:
                return {
                    "passed": False,
                    "compile_ok": False,
                    "timed_out": False,
                    "exit_code": 1,
                    "tests_run": 0,
                    "elapsed_secs": round(time.time() - t0, 2),
                    "sandbox_mode": "isolated_subprocess",
                    "stdout": "",
                    "stderr": "\n".join(compile_errors)[:4000],
                }

            # 若為純前端或無 Python 測試檔，且已通過安全掃描與編譯
            if not py_files:
                return {
                    "passed": True,
                    "compile_ok": True,
                    "timed_out": False,
                    "exit_code": 0,
                    "tests_run": len(files),
                    "elapsed_secs": round(time.time() - t0, 2),
                    "sandbox_mode": "static_verification",
                    "stdout": f"靜態專案驗證完成 ({len(files)} 個檔案已通過結構與安全檢查)",
                    "stderr": "",
                }

            if not test_files:
                return {
                    "passed": False,
                    "compile_ok": True,
                    "timed_out": False,
                    "exit_code": 1,
                    "tests_run": 0,
                    "elapsed_secs": round(time.time() - t0, 2),
                    "sandbox_mode": "isolated_subprocess",
                    "stdout": "",
                    "stderr": "缺少自動化單元測試檔 (test_*.py)，無法通過自動驗證！請補齊單元測試。",
                }

            # 3. 偵測測試框架 (自動補上 tests/__init__.py 確保 unittest discover 一定能發現所有測試檔)
            for tf in test_files:
                parent_rel = os.path.dirname(tf)
                if parent_rel:
                    init_p = os.path.join(sbx_real, parent_rel, "__init__.py")
                    if not os.path.exists(init_p):
                        with open(init_p, "w", encoding="utf-8") as f:
                            f.write("")

            uses_pytest = any("import pytest" in (files.get(tf, "") or "") for tf in test_files)
            if uses_pytest:
                cmd = [py_exe, "-m", "pytest", "-v", "--tb=short"]
            else:
                cmd = [py_exe, "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py", "-v"]

            preexec = _linux_preexec_limits(cpu_secs=max(5, timeout_secs - 2))
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=sbx_real,
                    env=clean_env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_secs,
                    preexec_fn=preexec,
                )
            except subprocess.TimeoutExpired as te:
                return {
                    "passed": False,
                    "compile_ok": True,
                    "timed_out": True,
                    "exit_code": 124,
                    "tests_run": 0,
                    "elapsed_secs": round(time.time() - t0, 2),
                    "sandbox_mode": "isolated_subprocess",
                    "stdout": (te.stdout or "")[:2000] if isinstance(te.stdout, str) else "",
                    "stderr": f"沙盒執行逾時 (>{timeout_secs}s)，已強制終止可疑無窮迴圈或阻塞程式！",
                }

            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            tests_run = 0
            m_u = re.search(r"Ran\s+(\d+)\s+test", combined)
            m_p = re.search(r"(\d+)\s+passed", combined)
            if m_u:
                tests_run = int(m_u.group(1))
            elif m_p:
                tests_run = int(m_p.group(1))

            passed = (proc.returncode == 0) and (tests_run > 0)
            if proc.returncode == 0 and tests_run == 0:
                stderr_out = (proc.stderr or "") + "\n測試執行結果為 0 個案例，請撰寫有效的 unittest.TestCase 測試方法。"
            else:
                stderr_out = proc.stderr or ""

            return {
                "passed": passed,
                "compile_ok": True,
                "timed_out": False,
                "exit_code": proc.returncode,
                "tests_run": tests_run,
                "elapsed_secs": round(time.time() - t0, 2),
                "sandbox_mode": "isolated_subprocess_rlimit" if os.name == "posix" else "isolated_subprocess",
                "stdout": (proc.stdout or "")[:4000],
                "stderr": stderr_out[:4000],
            }
        finally:
            shutil.rmtree(sbx_dir, ignore_errors=True)
