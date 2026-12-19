# ==============================================================================
#  Rack Dev Studio v1.0 - 自然語言自動開發、測試、安檢與 GitHub 保存總編排器
#  完整流水線：
#    自然語言輸入 -> AI 生成多檔專案與單元測試 -> CodeSecurityGate 靜態資安審計
#    -> DevSandboxRunner 隔離沙盒自動測試 -> 失敗自動修復迴圈 (最多 3 輪)
#    -> 產出 VERIFICATION_REPORT.md -> 人工一鍵審核 / 安全推送至 GitHub
# ==============================================================================

import os
import re
import json
import time
import uuid
import asyncio
import logging
import datetime
from typing import Dict, Any, List, Optional, Callable, Awaitable

import httpx

from core.database import DatabaseManager
from services.code_security_gate import CodeSecurityGate, validate_relative_path
from services.dev_sandbox import DevSandboxRunner
from services.github_publisher import GitHubPublisher, GitHubSecurityBlockError, slugify_project_name

logger = logging.getLogger("RackDevStudio.Orchestrator")

PROJECT_TEMPLATES = {
    "python_cli": {
        "name": "Python 自動化工具 / 演算法模組",
        "desc": "產出模組化主程式 (app.py)、完整標準庫 unittest 測試 (tests/test_app.py) 與 README.md",
    },
    "fastapi_service": {
        "name": "FastAPI 輕量後端 API 微服務",
        "desc": "產出 FastAPI 路由與資料模型 + 單元測試 (含輸入驗證與錯誤處理)",
    },
    "data_processor": {
        "name": "資料處理 / 報表統計分析腳本",
        "desc": "產出純標準庫 CSV/JSON 清洗、統計分析模組與邊界條件測試",
    },
    "web_widget": {
        "name": "純前端單頁互動工具 (HTML/JS)",
        "desc": "產出零外部相依之響應式單頁 HTML 工具與結構驗證腳本",
    },
    "automation_script": {
        "name": "系統維運 / 爬蟲 / 自動化腳本 (Python/Shell)",
        "desc": "產出可排程執行之自動化腳本、CLI 參數介面、日誌紀錄與安全單元測試",
    },
}


def parse_llm_project_files(raw_text: str) -> Dict[str, str]:
    """強健解析 LLM 輸出：支援標準 JSON、```json 區塊，以及 === FILE: path === 多檔分隔格式"""
    text = (raw_text or "").strip()
    if not text:
        return {}

    # 1. 嘗試直接解析 JSON 或從 ```json ... ``` 提取
    candidates = [text]
    for m in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL):
        candidates.insert(0, m.group(1))
    # 嘗試最外層 { ... }
    first_b = text.find("{")
    last_b = text.rfind("}")
    if first_b != -1 and last_b > first_b:
        candidates.append(text[first_b : last_b + 1])

    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                raw_files = obj.get("files") if isinstance(obj.get("files"), dict) else obj
                if isinstance(raw_files, dict) and any("." in str(k) for k in raw_files.keys()):
                    out = {}
                    for k, v in raw_files.items():
                        if isinstance(v, str) and "." in str(k):
                            ok, norm = validate_relative_path(str(k))
                            if ok:
                                out[norm] = v
                    if out:
                        return out
        except Exception:
            pass

    # 2. 嘗試 === FILE: path === 分隔格式 (對中小型本地模型極友善！)
    file_blocks = re.split(r"(?m)^\s*===\s*FILE:\s*([^\n=]+?)\s*===\s*$", text)
    if len(file_blocks) >= 3:
        out = {}
        for i in range(1, len(file_blocks) - 1, 2):
            raw_path = file_blocks[i].strip().strip("`\"'")
            body = file_blocks[i + 1].strip()
            # 去掉外層 markdown code fence
            m_fence = re.match(r"^```[a-zA-Z0-9_-]*\n(.*?)\n```$", body, re.DOTALL)
            if m_fence:
                body = m_fence.group(1)
            ok, norm = validate_relative_path(raw_path)
            if ok and body:
                out[norm] = body.rstrip() + "\n"
        if out:
            return out

    # 3. 最後保底：解析多個 ```python 區塊 (若含 test_ 視為測試檔，否則 app.py)
    py_blocks = re.findall(r"```(?:python|py)\s*\n(.*?)```", text, re.DOTALL)
    if py_blocks:
        out = {}
        for idx, blk in enumerate(py_blocks):
            clean = blk.strip() + "\n"
            if "unittest" in clean or "def test_" in clean:
                out["tests/test_app.py"] = clean
            elif "app.py" not in out:
                out["app.py"] = clean
            else:
                out[f"module_{idx}.py"] = clean
        return out

    return {}


def build_verification_report_md(job: Dict[str, Any]) -> str:
    """產出隨程式碼一同保存至 GitHub 的完整驗證與資安審計報告"""
    sec = job.get("security_report") or {}
    tst = job.get("test_report") or {}
    counts = sec.get("counts") or {}
    hashes = sec.get("file_hashes") or {}
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    hash_lines = "\n".join(f"- `{p}`: `sha256:{h}`" for p, h in sorted(hashes.items())) or "- (無)"
    finding_lines = "\n".join(
        f"- **[{f.get('severity')}]** `{f.get('file')}:{f.get('line')}` — {f.get('message')}"
        for f in (sec.get("findings") or [])
    ) or "- ✅ 零安全違規與機密外洩風險"

    return (
        f"# 🛡️ Rack Dev Studio 自動開發與安全驗證報告\n\n"
        f"- **專案代號**：`{job.get('project_slug')}`\n"
        f"- **任務編號**：`{job.get('job_id')}`\n"
        f"- **生成時間**：{now_str}\n"
        f"- **使用模型**：`{job.get('llm_provider')}` / `{job.get('llm_model')}`\n"
        f"- **修復疊代次數**：第 {job.get('iteration', 1)} / {job.get('max_iterations', 3)} 輪\n\n"
        f"## 1. 原始自然語言需求\n\n"
        f"> {job.get('prompt', '').strip()}\n\n"
        f"## 2. 靜態安全檢測結果 (CodeSecurityGate)\n\n"
        f"- **安全評級**：`{sec.get('grade', 'N/A')}`（狀態：`{sec.get('status', 'UNKNOWN')}`）\n"
        f"- **違規統計**：CRITICAL={counts.get('critical', 0)} · MEDIUM={counts.get('medium', 0)} · LOW={counts.get('low', 0)}\n\n"
        f"{finding_lines}\n\n"
        f"## 3. 隔離沙盒自動測試結果 (DevSandboxRunner)\n\n"
        f"- **驗證狀態**：{'✅ 100% 通過' if tst.get('passed') else '❌ 未通過'}\n"
        f"- **執行測試案例數**：`{tst.get('tests_run', 0)}` 個\n"
        f"- **執行耗時**：`{tst.get('elapsed_secs', 0)}s`（沙盒模式：`{tst.get('sandbox_mode', '')}`）\n\n"
        f"```text\n{(tst.get('stdout') or tst.get('stderr') or '').strip()[:1500]}\n```\n\n"
        f"## 4. 產出檔案完整性指紋 (SHA256)\n\n"
        f"{hash_lines}\n"
    )


class DevStudioService:
    """Rack Master v2.0 AI 開發工廠核心編排服務"""

    def __init__(self, db: DatabaseManager, alert_service=None, compute_queue=None, local_models=None):
        self.db = db
        self.alerts = alert_service
        self.compute_queue = compute_queue
        self.local_models = local_models
        self._tasks: Dict[str, asyncio.Task] = {}
        self._load_or_init_config()

    # ------------------------------------------------------------------
    # Encrypted Config Vault (GitHub PAT & Cloud LLM API Key)
    # ------------------------------------------------------------------
    def _default_public_config(self) -> Dict[str, Any]:
        return {
            "llm_provider": "xavier_ollama",         # xavier_ollama | openai_compatible
            "ollama_model": "qwen2.5-coder:7b",      # GPU 加速上線，優先使用程式碼專精模型 (若尚未下載會自動降級至已安裝模型)
            "cloud_llm_base_url": "https://api.openai.com/v1",
            "cloud_llm_model": "gpt-4o-mini",
            "github_owner": "Nono0325",
            "github_mode": "branch_in_existing_repo",  # branch_in_existing_repo | new_private_repo
            "github_repo": "Nono-switch",
            "github_open_pr": True,
            "auto_push_on_pass": False,              # 預設人工檢視一鍵推送，最安全
            "max_fix_rounds": 3,
            "sandbox_timeout_secs": 15,
        }

    def _load_or_init_config(self):
        stored = self.db.get_service_config("dev_studio", include_secrets=True)
        defaults = self._default_public_config()
        if not stored:
            self.public_cfg = defaults
            self.secrets_cfg = {"github_token": "", "cloud_llm_api_key": ""}
            self._save_config()
        else:
            self.secrets_cfg = {
                "github_token": stored.pop("github_token", ""),
                "cloud_llm_api_key": stored.pop("cloud_llm_api_key", ""),
            }
            merged = dict(defaults)
            merged.update(stored)
            self.public_cfg = merged

    def _save_config(self):
        self.db.set_service_config("dev_studio", True, self.public_cfg, self.secrets_cfg)

    def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        for key in (
            "llm_provider",
            "ollama_model",
            "cloud_llm_base_url",
            "cloud_llm_model",
            "github_owner",
            "github_mode",
            "github_repo",
        ):
            if key in payload and payload[key] is not None:
                self.public_cfg[key] = str(payload[key]).strip()

        for bkey in ("github_open_pr", "auto_push_on_pass"):
            if bkey in payload:
                self.public_cfg[bkey] = bool(payload[bkey])

        if "max_fix_rounds" in payload:
            self.public_cfg["max_fix_rounds"] = max(1, min(5, int(payload["max_fix_rounds"])))
        if "sandbox_timeout_secs" in payload:
            self.public_cfg["sandbox_timeout_secs"] = max(5, min(45, int(payload["sandbox_timeout_secs"])))

        for skey in ("github_token", "cloud_llm_api_key"):
            if skey in payload and payload[skey] is not None and payload[skey] != "********":
                self.secrets_cfg[skey] = str(payload[skey]).strip()

        self._save_config()
        return self.get_overview()

    # ------------------------------------------------------------------
    # SQLite Job Persistence
    # ------------------------------------------------------------------
    def _save_job(self, job: Dict[str, Any]):
        now = time.time()
        job["updated_at"] = now
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO dev_studio_jobs
                   (job_id, project_slug, prompt, template, llm_provider, llm_model, status, iteration, max_iterations,
                    files_json, security_report_json, test_report_json, logs_text,
                    github_repo_url, github_branch, github_pr_url, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(job_id) DO UPDATE SET
                    llm_model = excluded.llm_model,
                    status = excluded.status,
                    iteration = excluded.iteration,
                    files_json = excluded.files_json,
                    security_report_json = excluded.security_report_json,
                    test_report_json = excluded.test_report_json,
                    logs_text = excluded.logs_text,
                    github_repo_url = excluded.github_repo_url,
                    github_branch = excluded.github_branch,
                    github_pr_url = excluded.github_pr_url,
                    updated_at = excluded.updated_at""",
                (
                    job["job_id"],
                    job["project_slug"],
                    job["prompt"],
                    job.get("template", "python_cli"),
                    job.get("llm_provider", "xavier_ollama"),
                    job.get("llm_model", ""),
                    job.get("status", "queued"),
                    int(job.get("iteration", 0)),
                    int(job.get("max_iterations", 3)),
                    json.dumps(job.get("files") or {}, ensure_ascii=False),
                    json.dumps(job.get("security_report") or {}, ensure_ascii=False),
                    json.dumps(job.get("test_report") or {}, ensure_ascii=False),
                    str(job.get("logs", ""))[-12000:],
                    job.get("github_repo_url", ""),
                    job.get("github_branch", ""),
                    job.get("github_pr_url", ""),
                    float(job.get("created_at", now)),
                    now,
                ),
            )

    @staticmethod
    def _row_to_job(row) -> Dict[str, Any]:
        d = dict(row)
        d["files"] = json.loads(d.pop("files_json", "{}") or "{}")
        d["security_report"] = json.loads(d.pop("security_report_json", "{}") or "{}")
        d["test_report"] = json.loads(d.pop("test_report_json", "{}") or "{}")
        d["logs"] = d.pop("logs_text", "")
        return d

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM dev_studio_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def list_jobs(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM dev_studio_jobs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(50, int(limit))),),
            ).fetchall()
            return [self._row_to_job(r) for r in rows]

    # ------------------------------------------------------------------
    # LLM Code Generation (Xavier Local Ollama + Optional Cloud OpenAI-Compat)
    # ------------------------------------------------------------------
    def _build_initial_prompt(self, user_prompt: str, template: str, slug: str) -> str:
        return (
            "請輸出極簡、可直接執行的完整 Python 專案程式碼與單元測試(勿寫廢話或冗長註解)。\n"
            "規則：1.嚴禁使用 eval/exec/os.system/subprocess(shell=True)/硬編碼密碼。"
            "2.tests/test_app.py 只用標準庫 unittest 並 import app，寫 3 個測試。\n"
            f"專案:{slug} | 需求:{user_prompt}\n"
            "嚴格依下方格式輸出 3 個檔案：\n"
            "=== FILE: app.py ===\n<Python主程式>\n"
            "=== FILE: tests/test_app.py ===\n<unittest測試>\n"
            "=== FILE: README.md ===\n<簡短繁中說明>\n"
        )

    def _build_fix_prompt(self, user_prompt: str, files: Dict[str, str], sec_report: Dict[str, Any], test_report: Dict[str, Any]) -> str:
        sec_issues = "\n".join(
            f"- [{f['severity']}] {f['file']}:{f['line']} {f['message']}"
            for f in (sec_report.get("findings") or [])
            if f.get("severity") == "CRITICAL"
        ) or "(無高危安全問題)"
        test_err = (test_report.get("stderr") or test_report.get("stdout") or "")[:1800]
        files_dump = "\n\n".join(f"=== FILE: {k} ===\n{v}" for k, v in files.items())
        return (
            "你剛產出的程式碼未通過安全檢測或沙盒單元測試，請根據下方錯誤精準修復並重新輸出所有檔案。\n"
            f"【原始需求】{user_prompt}\n"
            f"【安全檢測攔截問題】\n{sec_issues}\n"
            f"【沙盒測試錯誤輸出】\n{test_err}\n\n"
            f"【目前程式碼】\n{files_dump}\n\n"
            "請以嚴格的 `=== FILE: 檔名 ===` 格式輸出修復後的完整檔案（包含 app.py、tests/test_app.py、README.md）："
        )

    async def _call_llm(self, prompt: str, provider: str, model: str) -> tuple:
        """呼叫本地 Jetson AGX Xavier Ollama 或選配雲端 OpenAI 相容 API，回傳 (response_text, actual_model_name)"""
        if provider == "openai_compatible":
            api_key = self.secrets_cfg.get("cloud_llm_api_key", "")
            base_url = (self.public_cfg.get("cloud_llm_base_url") or "https://api.openai.com/v1").rstrip("/")
            if not api_key:
                raise ValueError("已選擇雲端 LLM，但尚未填寫加密 API Key")
            async with httpx.AsyncClient(timeout=120.0) as client:
                r = await client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model or self.public_cfg.get("cloud_llm_model", "gpt-4o-mini"),
                        "temperature": 0.2,
                        "messages": [
                            {"role": "system", "content": "You are an expert secure Python software engineer."},
                            {"role": "user", "content": prompt},
                        ],
                    },
                )
                r.raise_for_status()
                content = r.json()["choices"][0]["message"]["content"]
                return content, (model or self.public_cfg.get("cloud_llm_model", "gpt-4o-mini"))

        # 預設：透過全機櫃本地模型自動路由（支援 RTX 4070 PC / Jetson AGX Xavier 任意本地模型）
        chosen_sel = model or self.public_cfg.get("ollama_model") or ""
        if self.local_models is not None:
            res = await self.local_models.generate_text(
                prompt,
                selection=chosen_sel,
                prefer_coding=True,
                num_predict=1000,
                num_ctx=4096,
                temperature=0.15,
                timeout=260.0,
                convert_tw=False,
            )
            return res["text"], f"{res['model']} ({res['node_name']})"

        xavier_dev = self.db.get_device("jetson_agx", include_secrets=False) or {}
        xavier_ip = xavier_dev.get("ip") or os.environ.get("RACKMASTER_OLLAMA_HOST", "127.0.0.1")
        chosen_model = chosen_sel or "qwen2.5:7b"

        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
            tags_r = await client.get(f"http://{xavier_ip}:11435/api/tags", timeout=5.0)
            tags_r.raise_for_status()
            avail = [m.get("name") for m in (tags_r.json().get("models") or []) if m.get("name")]
            if avail and chosen_model not in avail:
                # 優先找 coder 模型，否則找 qwen2.5:1.5b 或第一個可用模型
                coder = next((m for m in avail if "coder" in m.lower()), None)
                chosen_model = coder or avail[0]

            gen_r = await client.post(
                f"http://{xavier_ip}:11435/api/generate",
                json={
                    "model": chosen_model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.15, "num_predict": 850, "num_ctx": 2048},
                },
            )
            gen_r.raise_for_status()
            return (gen_r.json().get("response") or "").strip(), chosen_model

    # ------------------------------------------------------------------
    # Full Automated Dev Pipeline (Generate -> SecGate -> Sandbox -> Auto-Fix)
    # ------------------------------------------------------------------
    async def create_and_start_job(
        self,
        prompt: str,
        project_name: str = "",
        template: str = "python_cli",
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        auto_push: Optional[bool] = None,
        run_sync: bool = False,
        llm_caller: Optional[Callable[[str, str, str], Awaitable[tuple]]] = None,
    ) -> Dict[str, Any]:
        clean_prompt = (prompt or "").strip()
        if len(clean_prompt) < 4:
            raise ValueError("請輸入更具體的自然語言開發需求（至少 4 個字）")

        job_id = f"dev_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        slug = slugify_project_name(project_name or f"proj-{uuid.uuid4().hex[:6]}")
        provider = llm_provider or self.public_cfg.get("llm_provider", "xavier_ollama")
        model = llm_model or (
            self.public_cfg.get("cloud_llm_model", "gpt-4o-mini")
            if provider == "openai_compatible"
            else self.public_cfg.get("ollama_model", "qwen2.5:1.5b")
        )
        max_rounds = int(self.public_cfg.get("max_fix_rounds", 3))
        eff_auto_push = bool(self.public_cfg.get("auto_push_on_pass", False)) if auto_push is None else bool(auto_push)

        job = {
            "job_id": job_id,
            "project_slug": slug,
            "prompt": clean_prompt,
            "template": template if template in PROJECT_TEMPLATES else "python_cli",
            "llm_provider": provider,
            "llm_model": model,
            "status": "generating",
            "iteration": 0,
            "max_iterations": max_rounds,
            "files": {},
            "security_report": {},
            "test_report": {},
            "logs": f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🚀 啟動 AI 自動開發任務 {job_id} ({slug})\n",
            "github_repo_url": "",
            "github_branch": "",
            "github_pr_url": "",
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        self._save_job(job)

        if run_sync:
            return await self._run_pipeline(job, auto_push=eff_auto_push, llm_caller=llm_caller)

        task = asyncio.create_task(self._run_pipeline(job, auto_push=eff_auto_push, llm_caller=llm_caller))
        self._tasks[job_id] = task
        return job

    async def _run_pipeline(
        self,
        job: Dict[str, Any],
        auto_push: bool = False,
        llm_caller: Optional[Callable[[str, str, str], Awaitable[tuple]]] = None,
    ) -> Dict[str, Any]:
        caller = llm_caller or self._call_llm
        timeout_secs = int(self.public_cfg.get("sandbox_timeout_secs", 15))
        loop = asyncio.get_running_loop()

        def log(msg: str):
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            job["logs"] = (job.get("logs") or "") + f"[{ts}] {msg}\n"

        try:
            max_rounds = int(job.get("max_iterations", 3))
            cur_prompt = self._build_initial_prompt(job["prompt"], job["template"], job["project_slug"])

            for rnd in range(1, max_rounds + 1):
                job["iteration"] = rnd
                job["status"] = "generating" if rnd == 1 else "fixing"
                log(f"🧠 第 {rnd}/{max_rounds} 輪：呼叫 {job['llm_provider']} ({job['llm_model']}) 生成/修復程式碼...")
                self._save_job(job)

                if self.compute_queue and job["llm_provider"] == "xavier_ollama" and llm_caller is None:
                    base_pct = max(15, int(((rnd - 0.6) / max(1, max_rounds)) * 100))
                    async with self.compute_queue.acquire(
                        kind="dev_studio",
                        title=f"AI 開發工廠 · {job['project_slug']}",
                        stage=f"第 {rnd}/{max_rounds} 輪：呼叫 Xavier 生成程式碼",
                        target_tab="devstudio",
                        progress_pct=base_pct,
                    ) as cq_handle:
                        raw_out, actual_model = await caller(cur_prompt, job["llm_provider"], job["llm_model"])
                        cq_handle.update(progress_pct=min(90, base_pct + 25), stage="程式碼生成完畢，送交資安與沙盒驗證")
                else:
                    raw_out, actual_model = await caller(cur_prompt, job["llm_provider"], job["llm_model"])
                job["llm_model"] = actual_model
                parsed_files = parse_llm_project_files(raw_out)
                if not parsed_files:
                    log(f"⚠️ 第 {rnd} 輪無法從模型輸出解析出檔案結構，準備重試修正格式...")
                    job["security_report"] = CodeSecurityGate.scan_project({})
                    job["test_report"] = {"passed": False, "stderr": "未解析出合法專案檔案，請嚴格使用 === FILE: 檔名 === 格式"}
                    cur_prompt = self._build_fix_prompt(job["prompt"], job["files"], job["security_report"], job["test_report"])
                    continue

                if job.get("files"):
                    job["prev_files"] = dict(job["files"])
                job["files"] = parsed_files
                log(f"📦 已生成 {len(parsed_files)} 個檔案：{', '.join(sorted(parsed_files.keys()))}")

                # Stage 2: 靜態安全與防洩密掃描
                sec_report = CodeSecurityGate.scan_project(parsed_files)
                job["security_report"] = sec_report
                log(
                    f"🛡️ 靜態安全檢測：評級 {sec_report['grade']} ({sec_report['status']}) · "
                    f"CRITICAL={sec_report['counts']['critical']}, LOW={sec_report['counts']['low']}"
                )

                # Stage 3: 隔離沙盒自動測試 (僅安全通過才允許進入沙盒)
                if sec_report["can_run_sandbox"]:
                    test_report = await loop.run_in_executor(
                        None, DevSandboxRunner.run_tests, parsed_files, sec_report, timeout_secs
                    )
                else:
                    test_report = {
                        "passed": False,
                        "compile_ok": False,
                        "tests_run": 0,
                        "sandbox_mode": "blocked_by_security_gate",
                        "stderr": "安全檢測含高危項目 (CRITICAL)，拒絕執行沙盒測試，退回 AI 修正。",
                    }
                job["test_report"] = test_report
                log(
                    f"🧪 沙盒自動測試：{'✅ 全部通過' if test_report.get('passed') else '❌ 失敗'} "
                    f"(案例數={test_report.get('tests_run', 0)}, 耗時={test_report.get('elapsed_secs', 0)}s)"
                )

                if sec_report["passed"] and test_report.get("passed"):
                    job["status"] = "verified"
                    log("🎉 全數通過靜態安全檢測與隔離沙盒驗證！已產生 VERIFICATION_REPORT.md，可安全保存至 GitHub。")
                    self._save_job(job)

                    if auto_push and self.secrets_cfg.get("github_token"):
                        try:
                            pub = await self.publish_job_to_github(job["job_id"])
                            job = pub["job"]
                        except Exception as pe:
                            log(f"⚠️ 自動推送 GitHub 失敗（仍可手動重試）：{pe}")
                            self._save_job(job)

                    self._notify_alert(
                        f"🛠️ AI 開發工廠任務驗證通過 ({job['project_slug']})",
                        f"安全評級: {sec_report['grade']} | 沙盒測試: {test_report.get('tests_run', 0)} 項全過 (第 {rnd} 輪)\n"
                        + (f"GitHub: {job['github_pr_url'] or job['github_repo_url']}" if job.get("github_repo_url") else "已就緒，可於網頁檢視並一鍵保存至 GitHub。"),
                    )
                    return job

                # 未通過則進入下一輪自癒修復
                if rnd < max_rounds:
                    log(f"🔧 偵測到問題，自動將錯誤明細與安全報告回饋 AI 進行第 {rnd + 1} 輪修復...")
                    cur_prompt = self._build_fix_prompt(job["prompt"], parsed_files, sec_report, test_report)
                    self._save_job(job)

            # 達最大修復輪數仍未全過
            job["status"] = "blocked" if not (job.get("security_report") or {}).get("passed") else "failed"
            log(f"🛑 已達最大修復上限 ({max_rounds} 輪)，任務狀態為 {job['status']}，已鎖定禁止推送至 GitHub。")
            self._save_job(job)
            return job

        except Exception as e:
            err_msg = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
            logger.error(f"[DevStudio] 任務 {job['job_id']} 執行異常: {err_msg}")
            job["status"] = "failed"
            log(f"❌ 任務執行異常: {err_msg}")
            self._save_job(job)
            return job

    async def update_files_and_reverify(self, job_id: str, files: Dict[str, str]) -> Dict[str, Any]:
        """允許使用者於網頁手動微調程式碼後，立即重新執行安全檢測與隔離沙盒驗證"""
        job = self.get_job(job_id)
        if not job:
            raise KeyError(f"找不到開發任務: {job_id}")
        job["files"] = files
        sec = CodeSecurityGate.scan_project(files)
        job["security_report"] = sec
        loop = asyncio.get_running_loop()
        if sec["can_run_sandbox"]:
            tst = await loop.run_in_executor(
                None, DevSandboxRunner.run_tests, files, sec, int(self.public_cfg.get("sandbox_timeout_secs", 15))
            )
        else:
            tst = {"passed": False, "tests_run": 0, "stderr": "安全檢測未通過 (BLOCKED)"}
        job["test_report"] = tst
        job["status"] = "verified" if (sec["passed"] and tst.get("passed")) else ("blocked" if not sec["passed"] else "failed")
        job["logs"] = (job.get("logs") or "") + f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🔄 手動修改後重新驗證：{job['status']} (安檢 {sec['grade']}, 測試 {tst.get('tests_run', 0)} 項)\n"
        self._save_job(job)
        return job

    async def publish_job_to_github(
        self,
        job_id: str,
        repo_override: Optional[str] = None,
        mode_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """將已通過安檢與沙盒測試的任務安全保存至 GitHub (未達標強制拒絕！)"""
        job = self.get_job(job_id)
        if not job:
            raise KeyError(f"找不到開發任務: {job_id}")

        sec = CodeSecurityGate.scan_project(job.get("files") or {})
        tst = job.get("test_report") or {}
        if not sec.get("can_publish_github"):
            raise GitHubSecurityBlockError(f"靜態安全檢測為 {sec['grade']} ({sec['status']})，系統物理禁止推送至 GitHub！")
        if not tst.get("passed"):
            raise GitHubSecurityBlockError("沙盒自動測試尚未 100% 通過，禁止推送未驗證程式碼至 GitHub！")

        token = self.secrets_cfg.get("github_token", "")
        pub = GitHubPublisher(token)
        report_md = build_verification_report_md(job)
        mode = mode_override or self.public_cfg.get("github_mode", "branch_in_existing_repo")
        repo_name = repo_override or self.public_cfg.get("github_repo", "Nono-switch")

        res = await pub.publish_project(
            owner=self.public_cfg.get("github_owner", ""),
            mode=mode,
            repo_name=repo_name,
            project_slug=job["project_slug"],
            files=job["files"],
            verification_report_md=report_md,
            open_pr=bool(self.public_cfg.get("github_open_pr", True)),
        )
        job["status"] = "published"
        job["github_repo_url"] = res.get("branch_url") or res.get("repo_url", "")
        job["github_branch"] = res.get("branch", "")
        job["github_pr_url"] = res.get("pr_url", "")
        job["logs"] = (job.get("logs") or "") + f"[{datetime.datetime.now().strftime('%H:%M:%S')}] 🚀 已安全保存至 GitHub：{job['github_pr_url'] or job['github_repo_url']}\n"
        self._save_job(job)
        return {"status": "published", "github": res, "job": job}

    async def test_github_connection(self) -> Dict[str, Any]:
        pub = GitHubPublisher(self.secrets_cfg.get("github_token", ""))
        return await pub.verify_token()

    def _notify_alert(self, title: str, message: str):
        if not self.alerts:
            return
        try:
            for ch in self.alerts.list_channels(include_secrets=True):
                if ch.get("enabled"):
                    self.alerts.send_via_channel(ch, title, message)
        except Exception:
            pass

    def get_overview(self) -> Dict[str, Any]:
        return {
            "settings": dict(self.public_cfg),
            "secrets_masked": {
                "github_token": "********" if self.secrets_cfg.get("github_token") else "",
                "cloud_llm_api_key": "********" if self.secrets_cfg.get("cloud_llm_api_key") else "",
            },
            "has_github_token": bool(self.secrets_cfg.get("github_token")),
            "has_cloud_llm_key": bool(self.secrets_cfg.get("cloud_llm_api_key")),
            "templates": PROJECT_TEMPLATES,
            "jobs": self.list_jobs(20),
        }
