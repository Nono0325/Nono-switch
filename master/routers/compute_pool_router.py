# ==============================================================================
#  Rack Master v5.1 - 彈性算力池控制 API 與統一 Ollama 智慧路由代理
#    - /api/compute-pool/* : JWT 保護之彈性電腦節點控制、模型管理、WoL 喚醒
#    - /api/ollama-pool/*  : 區網限定 (127.0.0.1 / 192.168.* / 10.* / 172.16-31.*)
#                            標準 Ollama 相容智慧代理（RTX 4070 優先、Xavier 無縫備援）
# ==============================================================================

import io
import csv
import json
import time
import ipaddress
import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse, Response


def _is_lan_client(request: Request) -> bool:
    # 嚴格防範 Cloudflare Tunnel / 反向代理流量（TCP 來源為內網代理節點等私有 IP）繞過 JWT
    for hdr in ("CF-Connecting-IP", "CF-Ray", "X-Forwarded-For", "X-Real-IP"):
        if (request.headers.get(hdr) or "").strip():
            return False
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

    @router.post("/api/compute-pool/routing-mode")
    async def set_pool_routing_mode(request: Request):
        require_role(request, "operator")
        body = await request.json()
        try:
            mode = listener.compute_pool.set_routing_mode(body.get("mode", ""))
            listener.audit_2fa.record(
                action="compute_pool_routing_mode",
                actor=getattr(request.state, "user", {}).get("username", "admin"),
                ip=request.client.host if request.client else "",
                target="ollama_pool",
                detail=f"切換 A/B 調度模式為 {mode}",
            )
            return {"ok": True, "routing_mode": mode}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/compute-pool/telemetry")
    async def get_pool_ab_telemetry(limit: int = 120):
        return {
            "routing_mode": listener.compute_pool.get_routing_mode(),
            "summary": listener.db.get_scheduler_ab_summary(),
            "recent": listener.db.list_scheduler_telemetry(limit=limit),
        }

    @router.get("/api/compute-pool/telemetry/export.csv")
    async def export_pool_telemetry_csv(limit: int = 1000):
        rows = listener.db.list_scheduler_telemetry(limit=limit)
        buf = io.StringIO()
        cols = [
            "id", "ts", "source", "routing_mode", "requested_model", "effective_model",
            "selected_node_id", "shadow_node_id", "agreed", "predicted_t_secs",
            "actual_elapsed_secs", "ttft_ms", "tpot_ms", "load_secs", "deadline_secs",
            "sla_hit", "status_code",
        ]
        writer = csv.DictWriter(buf, fieldnames=cols)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in cols})
        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="rack_master_ab_telemetry.csv"'},
        )

    @router.get("/api/compute-pool/jobs")
    def list_cluster_batch_jobs(limit: int = 30):
        return {"jobs": listener.cluster_batch.list_jobs(limit=limit)}

    @router.post("/api/compute-pool/jobs")
    async def submit_cluster_batch_job(payload: dict):
        try:
            job = listener.cluster_batch.submit_job(payload or {})
            return {"status": "queued", "job": job}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/compute-pool/jobs/{job_id}")
    def delete_cluster_batch_job(job_id: str):
        ok = listener.cluster_batch.delete_job(job_id)
        if not ok:
            raise HTTPException(status_code=404, detail="找不到指定的批次任務")
        return {"status": "deleted", "job_id": job_id}

    # ------------------------------------------------------------------
    # 2. 統一彈性 Ollama 代理 (/api/ollama-pool/*) — 區網限定免 Token
    #    Open WebUI / OpenClaw / Rack Master 指向此處即可自動享用 RTX 4070 加速，
    #    電腦離線時毫秒級自動回退 Jetson AGX Xavier！
    # ------------------------------------------------------------------
    @router.api_route(
        "/api/ollama-pool/{subpath:path}",
        methods=["GET", "POST", "DELETE", "HEAD"],
        include_in_schema=False,
    )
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
        est_in_tok = 160
        deadline_secs = 15.0
        if raw_body:
            try:
                parsed = json.loads(raw_body.decode("utf-8"))
                requested_model = parsed.get("model")
                if isinstance(parsed.get("prompt"), str):
                    est_in_tok = max(32, len(parsed["prompt"]) // 2)
                elif isinstance(parsed.get("messages"), list):
                    est_in_tok = max(32, sum(len(str(m.get("content", ""))) for m in parsed["messages"][-6:]) // 2)
                if parsed.get("deadline_secs"):
                    deadline_secs = float(parsed["deadline_secs"])
            except Exception:
                pass

        is_infer = request.method == "POST" and any(k in clean for k in ("generate", "chat", "completions"))
        if is_infer:
            plan = listener.compute_pool.select_backend_smart(
                requested_model=requested_model,
                snapshot=snap,
                est_input_tokens=est_in_tok,
                deadline_secs=deadline_secs,
            )
            candidates = plan["candidates"]
        else:
            ov = listener.compute_pool.get_pool_overview(snapshot=snap)
            primary = listener.compute_pool.select_backend(requested_model=requested_model, snapshot=snap)
            candidates = []
            if primary:
                candidates.append(primary)
            for b in ov["active_backends"]:
                if not any(c["ollama_url"] == b["ollama_url"] for c in candidates):
                    candidates.append(b)
            plan = {"routing_mode": listener.compute_pool.get_routing_mode(), "shadow": None, "agreed": True, "decision_id": None, "predicted_t_secs": 0.0, "effective_model": requested_model or ""}

        if not candidates:
            raise HTTPException(status_code=503, detail="目前沒有在線的 Ollama 算力節點")

        target_path = f"/{clean}" if clean.startswith(("api/", "v1/")) else f"/api/{clean}"
        last_err = None
        for idx, backend in enumerate(candidates):
            target_url = f"{backend['ollama_url'].rstrip('/')}{target_path}"
            if request.url.query:
                target_url = f"{target_url}?{request.url.query}"
            try:
                t_req = time.time()
                client = httpx.AsyncClient(timeout=httpx.Timeout(connect=3.5, read=300.0, write=30.0, pool=10.0))
                req_obj = client.build_request(
                    request.method,
                    target_url,
                    content=raw_body if raw_body else None,
                    headers={"Content-Type": request.headers.get("content-type", "application/json")},
                )
                upstream = await client.send(req_obj, stream=True)
                if upstream.status_code in (404, 500, 502, 503) and idx + 1 < len(candidates):
                    await upstream.aclose()
                    await client.aclose()
                    continue

                async def _stream_gen(u=upstream, c=client, b=backend, p=plan, t0=t_req, record_ab=is_infer, req_m=requested_model, dl=deadline_secs):
                    first_byte_ts = None
                    tail_buf = b""
                    try:
                        async for chunk in u.aiter_bytes():
                            if first_byte_ts is None and chunk:
                                first_byte_ts = time.time()
                            if record_ab and chunk:
                                tail_buf = (tail_buf + chunk)[-2048:]
                            yield chunk
                    finally:
                        elapsed = round(time.time() - t0, 3)
                        ttft_ms = round(((first_byte_ts or time.time()) - t0) * 1000.0, 1)
                        tpot_ms = 0.0
                        load_secs = 0.0
                        in_tok = est_in_tok
                        out_tok = 64
                        if record_ab and tail_buf:
                            try:
                                for line in reversed(tail_buf.decode("utf-8", "ignore").splitlines()):
                                    line = line.strip()
                                    if not line.startswith("{"):
                                        continue
                                    obj = json.loads(line)
                                    if obj.get("eval_duration") and obj.get("eval_count"):
                                        ev_s = float(obj["eval_duration"]) / 1e9
                                        out_tok = max(1, int(obj["eval_count"]))
                                        tpot_ms = round((ev_s / out_tok) * 1000.0, 1)
                                    if obj.get("load_duration"):
                                        load_secs = round(float(obj["load_duration"]) / 1e9, 3)
                                    if obj.get("prompt_eval_duration"):
                                        ttft_ms = round(float(obj["prompt_eval_duration"]) / 1e6, 1)
                                    if obj.get("prompt_eval_count"):
                                        in_tok = max(1, int(obj["prompt_eval_count"]))
                                    break
                            except Exception:
                                pass
                        if record_ab:
                            try:
                                listener.db.record_scheduler_telemetry({
                                    "ts": time.time(),
                                    "source": "ollama_pool",
                                    "routing_mode": p.get("routing_mode", "dueling_ddqn"),
                                    "requested_model": req_m or "",
                                    "effective_model": p.get("effective_model") or req_m or "",
                                    "selected_node_id": b["id"],
                                    "shadow_node_id": (p.get("shadow") or {}).get("id", b["id"]),
                                    "agreed": bool(p.get("agreed", True)),
                                    "predicted_t_secs": float(p.get("predicted_t_secs") or 0.0),
                                    "actual_elapsed_secs": elapsed,
                                    "ttft_ms": ttft_ms,
                                    "tpot_ms": tpot_ms,
                                    "load_secs": load_secs,
                                    "deadline_secs": dl,
                                    "sla_hit": elapsed <= dl,
                                    "status_code": u.status_code,
                                })
                                if p.get("decision_id") and getattr(listener, "drl_scheduler", None):
                                    consent_ok = bool(getattr(listener, "consent", None) and listener.consent.authorize_training_sample())
                                    listener.drl_scheduler.record_feedback(
                                        decision_id=p["decision_id"],
                                        actual_elapsed_secs=elapsed,
                                        deadline_secs=dl,
                                        actual_tpot_ms=tpot_ms or None,
                                        actual_load_secs=load_secs or None,
                                        actual_input_tokens=in_tok,
                                        actual_output_tokens=out_tok,
                                        consent_allowed=consent_ok,
                                    )
                            except Exception:
                                pass
                        await u.aclose()
                        await c.aclose()

                resp_headers = {
                    "X-Rack-Compute-Node": backend["id"],
                    "X-Rack-Routing-Mode": plan.get("routing_mode", "dueling_ddqn"),
                    "X-Rack-Shadow-Node": (plan.get("shadow") or {}).get("id", backend["id"]),
                    "X-Rack-DDQN-Predicted-S": str(round(float(plan.get("predicted_t_secs") or 0.0), 3)),
                }
                ct = upstream.headers.get("content-type", "application/json")
                return StreamingResponse(_stream_gen(), status_code=upstream.status_code, media_type=ct, headers=resp_headers)
            except Exception as e:
                last_err = e
                continue

        raise HTTPException(status_code=502, detail=f"算力池轉發失敗: {last_err}")

    # ------------------------------------------------------------------
    # 3. v7.9 即時 AI 模型雷達與跨節點一鍵拉取中心 (/api/ai/hub/*)
    # ------------------------------------------------------------------
    @router.get("/api/ai/hub/discover")
    async def ai_hub_discover(
        sort: str = "newest",
        q: str = "",
        capability: str = "",
        refresh: bool = False,
    ):
        snap = await listener.get_latest_snapshot()
        return await listener.model_hub.discover_ollama_models(
            sort=sort, query=q, capability=capability, force_refresh=refresh, snapshot=snap
        )

    @router.get("/api/ai/hub/tags/{model_name}")
    async def ai_hub_tags(model_name: str, refresh: bool = False):
        try:
            return await listener.model_hub.get_ollama_model_tags(model_name, force_refresh=refresh)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/ai/hub/hf-image-trending")
    async def ai_hub_hf_image(q: str = "", refresh: bool = False):
        return await listener.model_hub.discover_hf_image_models(query=q, force_refresh=refresh)

    @router.get("/api/ai/hub/pull-status")
    async def ai_hub_pull_status():
        snap = await listener.get_latest_snapshot()
        return listener.model_hub.get_pull_status(snapshot=snap)

    @router.post("/api/ai/hub/pull")
    async def ai_hub_pull(request: Request):
        require_role(request, "operator")
        body = await request.json()
        snap = await listener.get_latest_snapshot()
        actor = (getattr(request.state, "user", None) or {}).get("sub", "admin")
        ip = request.client.host if request.client else ""
        try:
            return await listener.model_hub.start_pull(
                model_name=(body or {}).get("model", ""),
                target=(body or {}).get("target", "jetson_agx"),
                actor=actor,
                ip=ip,
                snapshot=snap,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.post("/api/ai/hub/pull-cancel")
    async def ai_hub_pull_cancel(request: Request):
        require_role(request, "operator")
        body = await request.json()
        return listener.model_hub.cancel_pull((body or {}).get("node_id", "jetson_agx"))

    @router.post("/api/ai/hub/delete")
    async def ai_hub_delete(request: Request):
        require_role(request, "operator")
        body = await request.json()
        actor = (getattr(request.state, "user", None) or {}).get("sub", "admin")
        ip = request.client.host if request.client else ""
        try:
            return await listener.model_hub.delete_model(
                model_name=(body or {}).get("model", ""),
                target=(body or {}).get("target", "jetson_agx"),
                actor=actor,
                ip=ip,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.post("/api/ai/hub/scan-now")
    async def ai_hub_scan_now(request: Request):
        require_role(request, "operator")
        scan = await listener.model_hub.run_daily_scan_once()
        return {"ok": True, "daily_scan": scan}

    @router.post("/api/ai/hub/ack-new")
    async def ai_hub_ack_new(request: Request):
        require_role(request, "operator")
        return listener.model_hub.acknowledge_new_releases()

    return router
