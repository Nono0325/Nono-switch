# ==============================================================================
#  Rack Master v5.1 - 彈性算力池控制 API 與統一 Ollama 智慧路由代理
#    - /api/compute-pool/* : JWT 保護之彈性電腦節點控制、模型管理、WoL 喚醒
#    - /api/ollama-pool/*  : 區網限定 (127.0.0.1 / 192.168.* / 10.* / 172.16-31.*)
#                            標準 Ollama 相容智慧代理（RTX 4070 優先、Xavier 無縫備援）
# ==============================================================================

import json
import ipaddress
import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse, Response


def _is_lan_client(request: Request) -> bool:
    host = (request.client.host if request.client else "") or ""
    if host in ("127.0.0.1", "::1", "testclient", "localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except Exception:
        return False


def create_compute_pool_router(listener) -> APIRouter:
    router = APIRouter()

    def require_role(request: Request, min_role: str):
        role = (getattr(request.state, "user", None) or {}).get("role", "admin")
        rank = {"viewer": 1, "operator": 2, "admin": 3}
        if rank.get(role, 0) < rank.get(min_role, 2):
            raise HTTPException(status_code=403, detail=f"權限不足（需要 {min_role} 以上角色）")

    # ------------------------------------------------------------------
    # 1. 彈性算力池狀態與電腦節點模型管理 (JWT 保護)
    # ------------------------------------------------------------------
    @router.get("/api/compute-pool/overview")
    async def get_compute_pool_overview():
        snap = await listener.get_latest_snapshot()
        return listener.compute_pool.get_pool_overview(snapshot=snap)

    @router.post("/api/compute-pool/{device_id}/toggle")
    async def toggle_compute_pool_node(device_id: str, request: Request):
        require_role(request, "operator")
        body = await request.json()
        try:
            res = await listener.compute_pool.proxy_agent_action(device_id, "/api/compute/toggle", {
                "enabled": bool(body.get("enabled", False)),
                "auto_join_on_boot": body.get("auto_join_on_boot"),
                "auto_yield_for_games": body.get("auto_yield_for_games"),
            })
            listener.audit_2fa.record(
                action="compute_pool_toggle",
                actor=getattr(request.state, "user", {}).get("username", "admin"),
                ip=request.client.host if request.client else "",
                target=device_id,
                detail=f"併入運算節點={'開啟' if body.get('enabled') else '關閉'}",
            )
            return {"ok": True, "compute": res}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.post("/api/compute-pool/{device_id}/models/pull")
    async def pull_compute_node_model(device_id: str, request: Request):
        require_role(request, "operator")
        body = await request.json()
        model = (body.get("model") or "").strip()
        if not model:
            raise HTTPException(status_code=400, detail="請指定模型名稱")
        try:
            res = await listener.compute_pool.proxy_agent_action(device_id, "/api/compute/models/pull", {"model": model})
            return {"ok": True, "pull_job": res}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.post("/api/compute-pool/{device_id}/models/delete")
    async def delete_compute_node_model(device_id: str, request: Request):
        require_role(request, "operator")
        body = await request.json()
        model = (body.get("model") or "").strip()
        if not model:
            raise HTTPException(status_code=400, detail="請指定欲移除的模型名稱")
        try:
            res = await listener.compute_pool.proxy_agent_action(device_id, "/api/compute/models/delete", {"model": model})
            return {"ok": True, "result": res}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.post("/api/compute-pool/{device_id}/ollama/install")
    async def install_compute_node_ollama(device_id: str, request: Request):
        require_role(request, "admin")
        try:
            res = await listener.compute_pool.proxy_agent_action(device_id, "/api/compute/ollama/install", {})
            return {"ok": True, "install_job": res}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.post("/api/compute-pool/{device_id}/wol")
    async def wake_compute_node(device_id: str, request: Request):
        require_role(request, "operator")
        try:
            return listener.compute_pool.send_wol(device_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ------------------------------------------------------------------
    # 2. 統一彈性 Ollama 代理 (/api/ollama-pool/*) — 區網限定免 Token
    #    Open WebUI / OpenClaw / Rack Master 指向此處即可自動享用 RTX 4070 加速，
    #    電腦離線時毫秒級自動回退 Jetson AGX Xavier！
    # ------------------------------------------------------------------
    @router.api_route("/api/ollama-pool/{subpath:path}", methods=["GET", "POST", "DELETE", "HEAD"])
    async def ollama_pool_proxy(subpath: str, request: Request):
        if not _is_lan_client(request):
            raise HTTPException(status_code=403, detail="Ollama Pool Proxy 僅限區網內部存取")

        clean = subpath.lstrip("/")
        snap = await listener.get_latest_snapshot()

        # 特殊聚合端點：合併所有在線算力節點的模型列表與執行中模型
        if request.method == "GET" and clean in ("api/tags", "tags"):
            return JSONResponse(listener.compute_pool.get_merged_ollama_tags(snapshot=snap))
        if request.method == "GET" and clean in ("api/ps", "ps"):
            return JSONResponse(await listener.compute_pool.get_merged_ollama_ps(snapshot=snap))
        if request.method == "GET" and clean in ("api/version", "version", ""):
            b = listener.compute_pool.select_backend(snapshot=snap)
            return JSONResponse({"version": "0.6.0-rack-pool", "active_backend": b})

        raw_body = await request.body()
        requested_model = None
        if raw_body:
            try:
                parsed = json.loads(raw_body.decode("utf-8"))
                requested_model = parsed.get("model")
            except Exception:
                pass

        ov = listener.compute_pool.get_pool_overview(snapshot=snap)
        primary = listener.compute_pool.select_backend(requested_model=requested_model, snapshot=snap)
        candidates = []
        if primary:
            candidates.append(primary)
        for b in ov["active_backends"]:
            if not any(c["ollama_url"] == b["ollama_url"] for c in candidates):
                candidates.append(b)
        if not candidates:
            raise HTTPException(status_code=503, detail="目前沒有在線的 Ollama 算力節點")

        target_path = f"/{clean}" if clean.startswith(("api/", "v1/")) else f"/api/{clean}"
        last_err = None
        for idx, backend in enumerate(candidates):
            target_url = f"{backend['ollama_url'].rstrip('/')}{target_path}"
            if request.url.query:
                target_url = f"{target_url}?{request.url.query}"
            try:
                client = httpx.AsyncClient(timeout=httpx.Timeout(connect=3.5, read=300.0, write=30.0, pool=10.0))
                req_obj = client.build_request(
                    request.method,
                    target_url,
                    content=raw_body if raw_body else None,
                    headers={"Content-Type": request.headers.get("content-type", "application/json")},
                )
                upstream = await client.send(req_obj, stream=True)
                if upstream.status_code >= 500 and idx + 1 < len(candidates):
                    await upstream.aclose()
                    await client.aclose()
                    continue

                async def _stream_gen(u=upstream, c=client):
                    try:
                        async for chunk in u.aiter_bytes():
                            yield chunk
                    finally:
                        await u.aclose()
                        await c.aclose()

                resp_headers = {"X-Rack-Compute-Node": backend["id"]}
                ct = upstream.headers.get("content-type", "application/json")
                return StreamingResponse(_stream_gen(), status_code=upstream.status_code, media_type=ct, headers=resp_headers)
            except Exception as e:
                last_err = e
                continue

        raise HTTPException(status_code=502, detail=f"算力池轉發失敗: {last_err}")

    return router
