# ==============================================================================
#  Rack Master - 外網節點反向加密通道路由模組 (/api/tunnel/*)
# ==============================================================================

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket


def create_remote_tunnel_router(listener, is_trusted_proxy_fn) -> APIRouter:
    router = APIRouter(tags=["RemoteTunnel"])

    @router.get("/api/tunnel/nodes")
    def list_remote_tunnel_nodes():
        return {"nodes": listener.remote_tunnel.list_nodes()}

    @router.post("/api/tunnel/nodes")
    async def create_remote_tunnel_node(request: Request, payload: dict = None):
        try:
            origin = (request.headers.get("origin") or "").strip()
            if not origin:
                scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
                host = request.headers.get("host") or ""
                if host:
                    origin = f"{scheme}://{host}"
            node = listener.remote_tunnel.create_node(payload or {}, default_public_url=origin)
            return {"status": "ok", "node": node}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/api/tunnel/nodes/{node_id}/rotate")
    def rotate_remote_tunnel_token(node_id: str):
        try:
            node = listener.remote_tunnel.rotate_token(node_id)
            return {"status": "ok", "node": node}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.delete("/api/tunnel/nodes/{node_id}")
    async def delete_remote_tunnel_node(node_id: str):
        ok = await listener.remote_tunnel.delete_node(node_id)
        if not ok:
            raise HTTPException(status_code=404, detail="找不到指定的遠端通道節點")
        return {"status": "ok", "deleted": node_id}

    @router.get("/api/tunnel/nodes/{node_id}/package.zip")
    def download_remote_tunnel_package(node_id: str, request: Request):
        try:
            scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
            host = request.headers.get("host") or ""
            fallback_url = f"{scheme}://{host}" if host else ""
            raw_zip, filename = listener.remote_tunnel.build_client_package_zip(node_id, fallback_public_url=fallback_url)
            return Response(
                content=raw_zip,
                media_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                    "Cache-Control": "no-store",
                },
            )
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    def _require_online_node(node_id: str):
        nodes = listener.remote_tunnel._load_nodes()
        cfg = nodes.get(node_id)
        if not cfg:
            raise HTTPException(status_code=404, detail="找不到指定的遠端節點")
        sess = listener.remote_tunnel._sessions.get(node_id)
        if not sess or sess.closed:
            raise HTTPException(status_code=503, detail="遠端節點目前離線")
        token = listener.db.security.decrypt_secret(cfg.get("token_enc") or "")
        return cfg, int(cfg["agent_proxy_port"]), token

    @router.get("/api/tunnel/nodes/{node_id}/screen.jpg")
    async def proxy_remote_tunnel_screen(node_id: str):
        _, port, token = _require_online_node(node_id)
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
                r = await client.get(
                    f"http://127.0.0.1:{port}/api/remote/screen.jpg",
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                return Response(content=r.content, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"遠端畫面擷取失敗：{e}")

    @router.post("/api/tunnel/nodes/{node_id}/exec")
    async def proxy_remote_tunnel_exec(node_id: str, payload: dict = None):
        _, port, token = _require_online_node(node_id)
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=40.0) as client:
                r = await client.post(
                    f"http://127.0.0.1:{port}/api/remote/exec",
                    json=payload or {},
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                return r.json()
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"遠端指令執行失敗：{e}")

    @router.post("/api/tunnel/nodes/{node_id}/lock-screen")
    async def proxy_remote_tunnel_lock_screen(node_id: str):
        cfg, port, token = _require_online_node(node_id)
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
                r = await client.post(
                    f"http://127.0.0.1:{port}/api/remote/lock-screen",
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code == 404:
                    r = await client.post(
                        f"http://127.0.0.1:{port}/api/remote/exec",
                        json={"command": "Start-Process rundll32.exe -ArgumentList 'user32.dll,LockWorkStation'", "timeout": 10},
                        headers={"X-Rack-Agent-Token": token},
                    )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                return {"status": "locked", "node_id": node_id, "name": cfg.get("name") or node_id}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"遠端鎖屏失敗：{e}")

    @router.get("/api/tunnel/nodes/{node_id}/discord-bot/status")
    async def get_remote_discord_bot_status(node_id: str):
        _, port, token = _require_online_node(node_id)
        ps_cmd = (
            "$pr=Get-CimInstance Win32_Process -EA 0|?{$_.Name -like 'python*' -and $_.CommandLine -like '*Discord-Boot*'}|select -First 1;"
            "$d=$null;try{$raw=Invoke-RestMethod -Uri 'http://127.0.0.1:5000/api/status' -TimeoutSec 2;"
            "$d=[ordered]@{bot_name=$raw.bot_name;guilds=$raw.guilds;latency_ms=$raw.latency_ms}}catch{};"
            "$lg=@(Get-Content 'C:\\NonoCode\\Discord-Boot\\logs\\bot.log' -Tail 12 -Encoding UTF8 -EA 0|%{$s=[string]$_;if($s.Length -gt 180){$s.Substring(0,180)+'...'}else{$s}});"
            "$o=[ordered]@{running=[bool]$pr;pid=$(if($pr){[int]$pr.ProcessId}else{0});"
            "mem_mb=$(if($pr){[Math]::Round($pr.WorkingSetSize/1MB,1)}else{0});"
            "started_at=$(if($pr -and $pr.CreationDate){$pr.CreationDate.ToString('yyyy-MM-dd HH:mm:ss')}else{''});"
            "dashboard=$d;recent_logs=$lg};"
            "$o|ConvertTo-Json -Depth 4 -Compress"
        )
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=20.0) as client:
                r = await client.post(
                    f"http://127.0.0.1:{port}/api/remote/exec",
                    json={"command": ps_cmd, "timeout": 15},
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                raw = (r.json().get("stdout") or "").strip()
                import json as _json
                data = _json.loads(raw) if raw else {}
                return {"status": "ok", "node_id": node_id, **data}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"讀取 Discord 機器人狀態失敗：{e}")

    @router.post("/api/tunnel/nodes/{node_id}/discord-bot/action")
    async def control_remote_discord_bot(node_id: str, payload: dict = None):
        _, port, token = _require_online_node(node_id)
        act = str((payload or {}).get("action") or "").strip().lower()
        if act not in ("start", "restart", "stop"):
            raise HTTPException(status_code=400, detail="僅支援 start / restart / stop")
        stop_part = "Get-CimInstance Win32_Process -EA 0|?{$_.Name -like 'python*' -and $_.CommandLine -like '*Discord-Boot*'}|%{Stop-Process -Id $_.ProcessId -Force -EA 0};"
        start_part = (
            "$d='C:\\NonoCode\\Discord-Boot';$p='C:\\NonoCode\\Discord-Boot\\.venv\\Scripts\\pythonw.exe';$m='C:\\NonoCode\\Discord-Boot\\main.py';"
            "Start-Process $p -ArgumentList ('\"'+$m+'\"') -WorkingDirectory $d -WindowStyle Hidden;"
        )
        if act == "stop":
            ps_cmd = stop_part + "Write-Output 'STOPPED'"
        elif act == "start":
            ps_cmd = start_part + "Write-Output 'STARTED'"
        else:
            ps_cmd = stop_part + "Start-Sleep 1;" + start_part + "Write-Output 'RESTARTED'"
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=20.0) as client:
                r = await client.post(
                    f"http://127.0.0.1:{port}/api/remote/exec",
                    json={"command": ps_cmd, "timeout": 15},
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                return {"status": "ok", "action": act, "node_id": node_id}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"控制 Discord 機器人失敗：{e}")

    @router.websocket("/api/tunnel/ws")
    async def remote_tunnel_websocket(websocket: WebSocket):
        direct_host = (websocket.client.host if websocket.client else "") or ""
        client_ip = direct_host
        if is_trusted_proxy_fn(direct_host):
            cf_ip = (websocket.headers.get("cf-connecting-ip") or "").strip()
            xff = (websocket.headers.get("x-forwarded-for") or "").split(",")[0].strip()
            client_ip = cf_ip or xff or direct_host
        if listener.firewall.is_ip_blocked(client_ip):
            await websocket.close(code=1008)
            return
        await listener.remote_tunnel.handle_tunnel_ws(
            websocket,
            client_ip=client_ip,
            on_auth_fail=lambda ip, nid: listener.firewall.record_login_failure(ip, username=f"tunnel:{nid or 'unknown'}"),
            on_auth_ok=lambda ip: listener.firewall.record_login_success(ip),
        )

    return router
