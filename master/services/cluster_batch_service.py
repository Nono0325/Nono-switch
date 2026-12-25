# ==============================================================================
#  Rack Master - 跨節點彈性算力批次佇列 (Cluster Batch Compute Queue)
#  自動將耗時 AI 任務（論文摘要、技術翻譯、程式碼審查、自訂推論）派發至當下最優節點
#  （優先本機 RTX 4070 → 外網反向通道學校電腦 → Jetson AGX Xavier），
#  支援背景非同步執行、SQLite 持久紀錄與完成結果查詢。
# ==============================================================================

import json
import time
import uuid
import asyncio
import logging
import httpx
from typing import Any, Dict, List, Optional

logger = logging.getLogger("RackMaster.ClusterBatch")

META_KEY = "rack_cluster_batch_jobs_v1"
MAX_HISTORY = 60

TASK_TEMPLATES = {
    "llm_summarize": (
        "請用台灣繁體中文將以下內容整理成重點摘要，包含「核心結論」、「關鍵數據／步驟」與「行動建議」：\n\n"
    ),
    "llm_translate": (
        "請將以下技術文件或英文內容精準翻譯為流暢的台灣繁體中文，保留專有名詞與程式碼區塊：\n\n"
    ),
    "llm_code_review": (
        "請審查以下程式碼，列出潛在資安風險、效能瓶頸與具體可執行的改進建議（台灣繁體中文）：\n\n"
    ),
    "custom_prompt": "",
}


class ClusterBatchService:
    """跨節點批次算力任務排程器（自動路由至 RTX 4070 / 學校遠端電腦 / Jetson AGX）"""

    def __init__(self, db, compute_pool, listener=None):
        self.db = db
        self.compute_pool = compute_pool
        self.listener = listener
        self._queue: Optional[asyncio.Queue] = None
        self._worker_task: Optional[asyncio.Task] = None
        self._running = False

    def _load_jobs(self) -> List[Dict[str, Any]]:
        raw = self.db.get_meta(META_KEY)
        if not raw:
            return []
        try:
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_jobs(self, jobs: List[Dict[str, Any]]) -> None:
        self.db.set_meta(META_KEY, json.dumps(jobs[:MAX_HISTORY], ensure_ascii=False))

    def list_jobs(self, limit: int = 30) -> List[Dict[str, Any]]:
        return self._load_jobs()[: max(1, min(MAX_HISTORY, int(limit or 30)))]

    def _update_job(self, job_id: str, patch: Dict[str, Any]) -> None:
        jobs = self._load_jobs()
        for j in jobs:
            if j.get("id") == job_id:
                j.update(patch)
                break
        self._save_jobs(jobs)

    def submit_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        task_type = str(payload.get("task_type") or "llm_summarize").strip()
        if task_type not in TASK_TEMPLATES:
            raise ValueError(f"不支援的任務類型：{task_type}")
        title = str(payload.get("title") or "").strip()[:80]
        content = str(payload.get("content") or "").strip()
        if not content:
            raise ValueError("請輸入任務內容或提示詞")
        if len(content) > 24000:
            raise ValueError("單次任務內容上限為 24,000 字元")

        model = str(payload.get("model") or "").strip()[:80]
        target_node = str(payload.get("target_node") or "auto").strip()[:48]
        announce = bool(payload.get("announce_on_complete", False))

        job = {
            "id": f"job_{uuid.uuid4().hex[:10]}",
            "title": title or content.splitlines()[0][:40],
            "task_type": task_type,
            "content": content,
            "model": model,
            "target_node": target_node,
            "executed_on": "",
            "executed_model": "",
            "status": "queued",
            "result": "",
            "error": "",
            "announce_on_complete": announce,
            "created_at": int(time.time()),
            "started_at": 0,
            "finished_at": 0,
            "elapsed_sec": 0.0,
        }
        jobs = self._load_jobs()
        jobs.insert(0, job)
        self._save_jobs(jobs)

        if self._queue is not None:
            try:
                self._queue.put_nowait(job["id"])
            except Exception:
                pass
        return job

    def delete_job(self, job_id: str) -> bool:
        jobs = self._load_jobs()
        new_jobs = [j for j in jobs if j.get("id") != job_id]
        if len(new_jobs) == len(jobs):
            return False
        self._save_jobs(new_jobs)
        return True

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._queue = asyncio.Queue()
        for j in reversed(self._load_jobs()):
            if j.get("status") == "queued":
                self._queue.put_nowait(j["id"])
        self._worker_task = asyncio.create_task(self._worker_loop())

    async def stop(self) -> None:
        self._running = False
        if self._worker_task is not None:
            self._worker_task.cancel()
            self._worker_task = None

    async def _worker_loop(self) -> None:
        while self._running:
            try:
                job_id = await self._queue.get()
                await self._execute_job(job_id)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("ClusterBatch worker error: %s", e)
                await asyncio.sleep(1.0)

    def _pick_backend(self, target_node: str, requested_model: str) -> Dict[str, Any]:
        snap = self.listener._latest_snapshot if (self.listener and hasattr(self.listener, "_latest_snapshot")) else None
        ov = self.compute_pool.get_pool_overview(snapshot=snap)
        nodes = ov.get("pc_nodes") or []
        if target_node and target_node != "auto":
            for n in nodes:
                if n.get("id") == target_node and n.get("online") and n.get("ollama_url"):
                    models = [m.get("name") or m.get("model") for m in (n.get("models") or []) if isinstance(m, dict)]
                    return {
                        "name": n.get("name") or target_node,
                        "url": n["ollama_url"],
                        "model": requested_model or (models[0] if models else "qwen2.5:7b"),
                    }
        sel = self.compute_pool.select_backend(snapshot=snap, requested_model=requested_model or None)
        if sel and sel.get("url"):
            models = sel.get("models") or []
            first_m = ""
            if models:
                first_m = models[0].get("name") if isinstance(models[0], dict) else str(models[0])
            return {
                "name": sel.get("name") or sel.get("id") or "Elastic Compute Pool",
                "url": sel["url"],
                "model": requested_model or first_m or "qwen2.5:7b",
            }
        return {
            "name": "Local Ollama Fallback",
            "url": self.compute_pool.get_active_ollama_url(snapshot=snap),
            "model": requested_model or "qwen2.5:1.5b",
        }

    async def _execute_job(self, job_id: str) -> None:
        jobs = self._load_jobs()
        job = next((j for j in jobs if j.get("id") == job_id), None)
        if not job:
            return
        t0 = time.time()
        backend = self._pick_backend(job.get("target_node", "auto"), job.get("model", ""))
        self._update_job(job_id, {
            "status": "running",
            "started_at": int(t0),
            "executed_on": backend["name"],
            "executed_model": backend["model"],
            "error": "",
        })
        prompt = TASK_TEMPLATES.get(job.get("task_type", "custom_prompt"), "") + str(job.get("content") or "")
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=180.0) as client:
                r = await client.post(
                    f"{backend['url'].rstrip('/')}/api/generate",
                    json={"model": backend["model"], "prompt": prompt, "stream": False},
                )
                if r.status_code >= 400:
                    raise RuntimeError(f"Ollama HTTP {r.status_code}: {r.text[:200]}")
                data = r.json()
                answer = str(data.get("response") or "").strip()
            elapsed = round(time.time() - t0, 2)
            self._update_job(job_id, {
                "status": "done",
                "result": answer[:24000],
                "finished_at": int(time.time()),
                "elapsed_sec": elapsed,
            })
            if job.get("announce_on_complete") and self.listener and getattr(self.listener, "ha", None):
                try:
                    players = await self.listener.ha.list_media_players()
                    if players:
                        msg = f"算力批次任務「{job.get('title', '')[:20]}」已由 {backend['name']} 運算完成，耗時 {int(elapsed)} 秒。"
                        await self.listener.ha.call_service(
                            "tts", "google_translate_say",
                            {"entity_id": players[0]["entity_id"], "message": msg, "language": "zh-TW"},
                        )
                except Exception:
                    pass
        except Exception as e:
            self._update_job(job_id, {
                "status": "failed",
                "error": str(e)[:300],
                "finished_at": int(time.time()),
                "elapsed_sec": round(time.time() - t0, 2),
            })
