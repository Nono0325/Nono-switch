# ==============================================================================
#  Rack Master v4.0 - 系統管理、多角色 RBAC、維護靜音、日誌與備份還原路由
# ==============================================================================

import os
import base64
import asyncio
import platform
import subprocess
from typing import Callable
from fastapi import APIRouter, HTTPException, Query, Request


def create_system_admin_router(listener, extract_ip_fn: Callable[[Request], str]) -> APIRouter:
    router = APIRouter()

    def _actor(request: Request) -> str:
        claims = getattr(request.state, "user", None) or {}
        return claims.get("sub", "admin")

    def _require_admin(request: Request):
        claims = getattr(request.state, "user", None) or {}
        if claims.get("role", "admin") != "admin":
            raise HTTPException(status_code=403, detail="此操作僅限系統管理員 (admin) 執行")

    # ------------------------------------------------------------------
    # 1. 多角色 RBAC 使用者權限管理 (admin / operator / viewer)
    # ------------------------------------------------------------------
    @router.get("/api/system/users")
    def list_system_users(request: Request):
        _require_admin(request)
        return {"users": listener.db.list_users()}

    @router.post("/api/system/users")
    def create_or_update_system_user(payload: dict, request: Request):
        _require_admin(request)
        username = str((payload or {}).get("username") or "").strip()
        password = str((payload or {}).get("password") or "")
        role = str((payload or {}).get("role") or "viewer").strip().lower()
        if len(username) < 2:
            raise HTTPException(status_code=400, detail="帳號長度至少需 2 字元")
        if len(password) < 6:
            raise HTTPException(status_code=400, detail="密碼長度至少需 6 字元")
        if role not in ("admin", "operator", "viewer"):
            raise HTTPException(status_code=400, detail="角色僅支援 admin / operator / viewer")
        listener.db.upsert_user(username, password, role=role)
        listener.audit_2fa.record(
            _actor(request), "rbac_upsert_user", username, "success", f"role={role}", ip=extract_ip_fn(request)
        )
        return {"status": "saved", "username": username, "role": role, "users": listener.db.list_users()}

    @router.patch("/api/system/users/{username}/role")
    def update_system_user_role(username: str, payload: dict, request: Request):
        _require_admin(request)
        role = str((payload or {}).get("role") or "").strip().lower()
        try:
            listener.db.update_user_role(username, role)
            listener.audit_2fa.record(
                _actor(request), "rbac_change_role", username, "success", f"role={role}", ip=extract_ip_fn(request)
            )
            return {"status": "updated", "username": username, "role": role, "users": listener.db.list_users()}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/system/users/{username}")
    def delete_system_user(username: str, request: Request):
        _require_admin(request)
        actor = _actor(request)
        if username.strip() == actor:
            raise HTTPException(status_code=400, detail="禁止刪除目前正在登入中的管理員帳號")
        try:
            listener.db.delete_user(username)
            listener.audit_2fa.record(
                actor, "rbac_delete_user", username, "success", "deleted", ip=extract_ip_fn(request)
            )
            return {"status": "deleted", "username": username, "users": listener.db.list_users()}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ------------------------------------------------------------------
    # 2. 系統服務即時日誌檢視 (journalctl -u rack-master)
    # ------------------------------------------------------------------
    @router.get("/api/system/logs")
    async def get_system_service_logs(lines: int = Query(100, ge=10, le=500)):
        def _read_logs() -> dict:
            if platform.system().lower() == "linux":
                try:
                    res = subprocess.run(
                        ["journalctl", "-u", "rack-master", "-n", str(lines), "--no-pager", "-o", "short-iso"],
                        capture_output=True,
                        text=True,
                        timeout=4,
                    )
                    if res.returncode == 0 and res.stdout.strip():
                        out_lines = res.stdout.strip().splitlines()
                        return {"source": "journalctl", "unit": "rack-master", "lines": out_lines, "count": len(out_lines)}
                except Exception:
                    pass

            # 非 systemd 環境 (如 Windows 開發機 / 容器) 回傳最近稽核日誌作為診斷保底
            audit_rows = listener.audit_2fa.list_logs(limit=min(lines, 50))
            fallback_lines = [
                f"[RackMaster] platform={platform.system()} version={listener.ota.get_local_version()} db={os.path.basename(listener.db.db_path)}"
            ]
            for row in audit_rows:
                fallback_lines.append(
                    f"[AUDIT] actor={row.get('actor')} action={row.get('action')} target={row.get('target')} status={row.get('status')} detail={row.get('detail')}"
                )
            return {"source": "fallback", "unit": "rack-master", "lines": fallback_lines, "count": len(fallback_lines)}

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _read_logs)

    # ------------------------------------------------------------------
    # 3. 告警維護靜音視窗 (Maintenance Silence Window)
    # ------------------------------------------------------------------
    @router.get("/api/alerts/silence")
    def get_alerts_silence():
        return listener.alerts.get_silence_status()

    @router.post("/api/alerts/silence")
    def set_alerts_silence(payload: dict, request: Request):
        minutes = int((payload or {}).get("minutes", 60))
        res = listener.alerts.set_silence(minutes)
        listener.audit_2fa.record(
            _actor(request), "alerts_silence", "alerts", "success", f"minutes={minutes}", ip=extract_ip_fn(request)
        )
        return res

    # ------------------------------------------------------------------
    # 4. 加密災難備份一鍵還原精靈 (本機快照還原 + 上傳 .tar.gz 還原)
    # ------------------------------------------------------------------
    @router.post("/api/backups/restore/{filename}")
    async def restore_backup_from_local(filename: str, request: Request, payload: dict = None):
        _require_admin(request)
        passphrase = (payload or {}).get("passphrase") or request.headers.get("x-backup-passphrase")
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, listener.backup.restore_from_local, filename, passphrase)
            listener.reload_config()
            listener.audit_2fa.record(
                _actor(request), "disaster_restore", filename, "success",
                f"pre_snapshot={res.get('pre_restore_snapshot')}", ip=extract_ip_fn(request),
            )
            return {**res, "overview": listener.backup.get_overview()}
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"備份還原失敗: {e}")

    @router.post("/api/backups/restore")
    async def restore_backup_from_upload(request: Request):
        _require_admin(request)
        ctype = (request.headers.get("content-type") or "").lower()
        source_label = (request.headers.get("x-backup-filename") or "uploaded_backup.tar.gz").strip()
        passphrase = request.headers.get("x-backup-passphrase")
        if "application/json" in ctype:
            body = await request.json()
            b64 = (body or {}).get("archive_b64") or ""
            source_label = str((body or {}).get("filename") or source_label)
            passphrase = (body or {}).get("passphrase") or passphrase
            try:
                raw_bytes = base64.b64decode(b64)
            except Exception:
                raise HTTPException(status_code=400, detail="無效的 Base64 備份封包")
        else:
            raw_bytes = await request.body()

        if not raw_bytes:
            raise HTTPException(status_code=400, detail="未收到備份檔案內容")

        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, listener.backup.restore_from_bytes, raw_bytes, source_label, passphrase)
            listener.reload_config()
            listener.audit_2fa.record(
                _actor(request), "disaster_restore", source_label, "success",
                f"pre_snapshot={res.get('pre_restore_snapshot')}", ip=extract_ip_fn(request),
            )
            return {**res, "overview": listener.backup.get_overview()}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"備份還原失敗: {e}")

    # ------------------------------------------------------------------
    # 5. v4.1 SQLite 資料庫保留期瘦身與 SD 卡寫入保護
    # ------------------------------------------------------------------
    @router.post("/api/system/maintenance/prune")
    async def run_db_retention_prune(request: Request, payload: dict = None):
        _require_admin(request)
        payload = payload or {}
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(
            None,
            listener.db.run_retention_maintenance,
            int(payload.get("telemetry_days", 30)),
            int(payload.get("energy_days", 90)),
            int(payload.get("news_days", 30)),
            int(payload.get("audit_days", 90)),
        )
        listener.audit_2fa.record(
            _actor(request), "db_retention_prune", "rackmaster.db", "success",
            f"removed={res.get('total_removed')}", ip=extract_ip_fn(request),
        )
        return res

    # ------------------------------------------------------------------
    # 6. v4.2 統一晨間綜合簡報 (機櫃健康 + 量化淨值 + 國際繁中頭條 + 一鍵推播)
    # ------------------------------------------------------------------
    @router.post("/api/system/morning-briefing")
    @router.get("/api/system/morning-briefing")
    async def build_unified_morning_briefing(request: Request, push_alert: bool = Query(False)):
        snap = await listener.get_latest_snapshot()
        nodes = snap.get("nodes") or {}
        online_cnt = sum(1 for n in nodes.values() if n.get("online"))
        temps = []
        for n in nodes.values():
            t_val = n.get("cpu_temp") or n.get("temp_c") or (n.get("gpu") or {}).get("temp_c")
            if isinstance(t_val, (int, float)) and t_val > 0:
                temps.append(float(t_val))
        max_temp = round(max(temps), 1) if temps else 0.0
        watts = (snap.get("energy_live") or {}).get("total_watts", 0)
        qs = snap.get("quant_summary") or {}
        briefs = listener.news.list_briefings(limit=1)
        top_news = listener.news.list_articles(limit=3)
        headlines = [f"• [{a.get('source_name', '')}] {a.get('title_zh') or a.get('title', '')}" for a in top_news]
        news_snippet = (briefs[0].get("briefing_md", "")[:260] if briefs else "\n".join(headlines)) or "尚無今日新聞資料"

        summary_text = (
            f"☀️ 【Rack Master 每日綜合晨報】\n"
            f"🖥️ 機櫃健康：{online_cnt}/{len(nodes)} 節點在線 · 即時功耗 {watts}W · 最高溫 {max_temp}°C\n"
            f"📈 量化模擬：淨值 {qs.get('equity_usdt', 10000):,.2f} USDT（累計 {qs.get('total_return_pct', 0):+.2f}% · 持倉 {qs.get('positions_count', 0)} 筆）\n"
            f"🌍 今日重點新聞：\n{news_snippet}"
        )
        pushed = 0
        if push_alert and request.method == "POST":
            for ch in listener.alerts.list_channels(include_secrets=True):
                if ch.get("enabled"):
                    try:
                        listener.alerts.send_via_channel(ch, "每日綜合晨報", summary_text)
                        pushed += 1
                    except Exception:
                        pass
        return {
            "status": "ok",
            "online_nodes": online_cnt,
            "total_nodes": len(nodes),
            "total_watts": watts,
            "max_temp_c": max_temp,
            "quant": qs,
            "pushed_channels": pushed,
            "summary_text": summary_text,
        }

    return router
