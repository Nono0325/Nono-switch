# ==============================================================================
#  Rack Master v3.0 - Jetson Xavier 算力互斥佇列 (XavierComputeQueue)
#  核心職責：
#    1. 序列化派發至 Jetson AGX Xavier 的重度 AI 任務 (Dev Studio / Quant 訓練 /
#       Quant 覆盤日報 / 國際新聞晨報)，徹底避免 CPU/RAM 互搶導致逾時
#    2. 即時回報目前佔用 Xavier 的任務名稱、階段、完成百分比與排隊清單
#    3. 直接供 ClusterWorkloadTracker 顯示於「機架總覽」頁面
# ==============================================================================

import time
import uuid
import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Dict, Any, List, Optional

logger = logging.getLogger("RackMaster.ComputeQueue")


class ComputeJobHandle:
    """執行中算力任務的即時進度回報控制柄"""

    def __init__(self, queue: "XavierComputeQueue", job: Dict[str, Any]):
        self._queue = queue
        self.job = job

    def update(
        self,
        progress_pct: Optional[int] = None,
        stage: Optional[str] = None,
        node_id: Optional[str] = None,
        node_label: Optional[str] = None,
    ):
        if progress_pct is not None:
            self.job["progress_pct"] = max(0, min(100, int(progress_pct)))
        if stage is not None:
            self.job["stage"] = str(stage)
        if node_id:
            self.job["node_id"] = str(node_id)
        if node_label:
            self.job["node_label"] = str(node_label)
        self.job["updated_at"] = time.time()


class XavierComputeQueue:
    """FIFO 互斥算力佇列：確保同一時間只有一個重度 AI 推論/訓練任務佔用 Jetson Xavier"""

    def __init__(self, node_id: str = "jetson_agx", max_recent: int = 12):
        self.node_id = node_id
        self.max_recent = max_recent
        self._lock = asyncio.Lock()
        self._active_job: Optional[Dict[str, Any]] = None
        self._queued_jobs: List[Dict[str, Any]] = []
        self._recent_jobs: List[Dict[str, Any]] = []

    @asynccontextmanager
    async def acquire(
        self,
        kind: str,
        title: str,
        stage: str = "準備排程中",
        target_tab: str = "overview",
        progress_pct: int = 5,
        node_id: Optional[str] = None,
    ):
        """非同步取得 Xavier 獨佔算力鎖；若忙碌則自動進入 FIFO 佇列等待"""
        now = time.time()
        job = {
            "job_id": f"cq_{int(now)}_{uuid.uuid4().hex[:6]}",
            "kind": kind,
            "title": title,
            "node_id": node_id or self.node_id,
            "stage": "排隊等待算力釋放..." if self._lock.locked() else stage,
            "progress_pct": max(0, min(100, int(progress_pct))),
            "target_tab": target_tab,
            "status": "queued",
            "queued_at": now,
            "started_at": 0.0,
            "updated_at": now,
        }
        self._queued_jobs.append(job)

        acquired = False
        try:
            await self._lock.acquire()
            acquired = True
            # 從佇列移至執行中
            self._queued_jobs = [q for q in self._queued_jobs if q["job_id"] != job["job_id"]]
            job["status"] = "running"
            job["stage"] = stage
            job["started_at"] = time.time()
            job["updated_at"] = job["started_at"]
            self._active_job = job

            handle = ComputeJobHandle(self, job)
            try:
                yield handle
                job["status"] = "completed"
                job["progress_pct"] = 100
                if not job["stage"] or job["stage"] == stage:
                    job["stage"] = "已完成"
            except Exception as exc:
                job["status"] = "failed"
                err_detail = str(exc).strip() or type(exc).__name__
                job["stage"] = f"執行異常：{err_detail[:120]}"
                raise
            finally:
                fin = time.time()
                job["finished_at"] = fin
                job["updated_at"] = fin
                job["elapsed_secs"] = round(max(0.0, fin - (job["started_at"] or fin)), 1)
                self._active_job = None
                self._recent_jobs.insert(0, dict(job))
                if len(self._recent_jobs) > self.max_recent:
                    self._recent_jobs = self._recent_jobs[: self.max_recent]
        finally:
            if not acquired:
                self._queued_jobs = [q for q in self._queued_jobs if q["job_id"] != job["job_id"]]
            else:
                self._lock.release()

    def get_status(self) -> Dict[str, Any]:
        """回傳前端與 WorkloadTracker 使用的即時佇列快照"""
        now = time.time()
        active = None
        if self._active_job:
            active = dict(self._active_job)
            active["elapsed_secs"] = round(max(0.0, now - (active.get("started_at") or now)), 1)

        return {
            "node_id": self.node_id,
            "busy": active is not None,
            "active_job": active,
            "queued_count": len(self._queued_jobs),
            "queued_jobs": [dict(q) for q in self._queued_jobs],
            "recent_jobs": [dict(r) for r in self._recent_jobs[:6]],
        }
