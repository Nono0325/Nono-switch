# ==============================================================================
#  Rack Master v4.0 - 工作台同源內嵌反向代理 (HTTP + WebSocket + Keep-Alive Pool)
#  功能：
#    - 將 Jetson Nano 上的 OpenClaw (:18789) 與 Open WebUI (:3000) 安全代理至
#      /embed/openclaw/* 與 /embed/openwebui/* 同源路徑
#    - 完整剝離 Cloudflare / 上游反向代理標頭，根治 OpenClaw proxy_attribution_required (403)
#    - 在 SvelteKit 啟動前正規化 iframe pathname，根治 Open WebUI 404: Not Found
#    - 共用持久化 httpx 連線池 + 雜湊靜態資產快取，大幅加速內嵌工作台載入速度
#    - 強制受 Rack Master JWT / rm_session Cookie 保護，未登入外部訪客一律 401 攔截
# ==============================================================================

import re
import asyncio
import logging
from typing import Dict, Any, Tuple

import httpx
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import StreamingResponse

logger = logging.getLogger("RackMaster.EmbedProxy")

HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-encoding",
    "content-length",
    "x-frame-options",
}

# 轉發至 LAN 上游時必須剝離之請求標頭（防止 Cloudflare / Reverse Proxy 標頭觸發
# OpenClaw 的 proxy_attribution_required，並避免外洩 Rack Master JWT Cookie）
STRIP_REQUEST_HEADERS = {
    "host",
    "content-length",
    "accept-encoding",
    "cookie",
    "authorization",
    "origin",
    "referer",
    "connection",
    "keep-alive",
    "upgrade",
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-forwarded-port",
    "x-forwarded-server",
    "x-real-ip",
    "forwarded",
    "cf-connecting-ip",
    "cf-ray",
    "cf-visitor",
    "cf-ipcountry",
    "cdn-loop",
    "true-client-ip",
    "via",
}


def _build_embed_shim_js(app_id: str, prefix: str) -> str:
    extra = ""
    if app_id == "openclaw":
        extra = (
            "try {"
            " var cur = localStorage.getItem('openclaw.i18n.locale');"
            " if (!cur || cur === 'zh-CN' || cur === 'zh') { localStorage.setItem('openclaw.i18n.locale', 'zh-TW'); }"
            "} catch (e) {}"
        )
    elif app_id == "openwebui":
        # Open WebUI 為 SvelteKit SPA (base="")：啟動前先將 iframe 路徑從 /embed/openwebui/...
        # 正規化為 /...（同時移除防快取參數 _rm_v），避免 SvelteKit 找不到 /embed/openwebui 路由而顯示 404: Not Found；
        # 同時避免 Open WebUI 註冊根目錄 Service Worker 覆蓋 Rack Master 的 /sw.js。
        extra = (
            "try {"
            " var p = window.location.pathname || '/';"
            " var qs = window.location.search || '';"
            " if (qs) {"
            "   var usp = new URLSearchParams(qs);"
            "   usp.delete('_rm_v');"
            "   var rest = usp.toString();"
            "   qs = rest ? ('?' + rest) : '';"
            " }"
            " if (p === PREFIX || p.indexOf(PREFIX + '/') === 0) {"
            "   var stripped = p.slice(PREFIX.length) || '/';"
            "   window.history.replaceState(window.history.state, '', stripped + qs + window.location.hash);"
            " } else if (qs !== (window.location.search || '')) {"
            "   window.history.replaceState(window.history.state, '', p + qs + window.location.hash);"
            " }"
            "} catch (e) {}"
            "try {"
            " if (navigator.serviceWorker && navigator.serviceWorker.register) {"
            "   navigator.serviceWorker.register = function(){ return Promise.resolve({ scope: PREFIX + '/' }); };"
            " }"
            "} catch (e) {}"
        )
    return (
        "(function(){\n"
        f"  var PREFIX = '{prefix}';\n"
        f"  {extra}\n"
        "  function rewriteUrl(u) {\n"
        "    if (typeof u !== 'string') return u;\n"
        "    if (u.startsWith('data:') || u.startsWith('blob:') || u.startsWith('javascript:') || u.startsWith('mailto:')) return u;\n"
        "    if (u.startsWith('/') && !u.startsWith('//') && !u.startsWith(PREFIX + '/') && u !== PREFIX) {\n"
        "      return PREFIX + u;\n"
        "    }\n"
        "    try {\n"
        "      var parsed = new URL(u, window.location.origin);\n"
        "      if (parsed.origin === window.location.origin && !parsed.pathname.startsWith(PREFIX + '/') && parsed.pathname !== PREFIX) {\n"
        "        return parsed.origin + PREFIX + parsed.pathname + parsed.search + parsed.hash;\n"
        "      }\n"
        "    } catch (e) {}\n"
        "    return u;\n"
        "  }\n"
        "  var origFetch = window.fetch;\n"
        "  if (origFetch) {\n"
        "    window.fetch = function(input, init) {\n"
        "      var nextInit = init ? Object.assign({}, init) : {};\n"
        "      if (typeof input === 'string') {\n"
        "        var nu = rewriteUrl(input);\n"
        "        if (nu.startsWith('/') || nu.startsWith(window.location.origin)) nextInit.credentials = 'include';\n"
        "        return origFetch.call(this, nu, nextInit);\n"
        "      }\n"
        "      if (input && typeof input === 'object' && typeof input.url === 'string') {\n"
        "        var nu2 = rewriteUrl(input.url);\n"
        "        if (nu2.startsWith('/') || nu2.startsWith(window.location.origin)) nextInit.credentials = 'include';\n"
        "        if (nu2 !== input.url) {\n"
        "          try { return origFetch.call(this, new Request(nu2, input), nextInit); } catch (e) {}\n"
        "        }\n"
        "      }\n"
        "      return origFetch.call(this, input, nextInit);\n"
        "    };\n"
        "  }\n"
        "  var origOpen = XMLHttpRequest.prototype.open;\n"
        "  XMLHttpRequest.prototype.open = function(method, url) {\n"
        "    var args = Array.prototype.slice.call(arguments);\n"
        "    if (typeof url === 'string') args[1] = rewriteUrl(url);\n"
        "    var r = origOpen.apply(this, args);\n"
        "    try { this.withCredentials = true; } catch (e) {}\n"
        "    return r;\n"
        "  };\n"
        "  var OrigES = window.EventSource;\n"
        "  if (OrigES) {\n"
        "    window.EventSource = function(url, cfg) {\n"
        "      var nu = typeof url === 'string' ? rewriteUrl(url) : url;\n"
        "      var nextCfg = Object.assign({ withCredentials: true }, cfg || {});\n"
        "      return new OrigES(nu, nextCfg);\n"
        "    };\n"
        "    window.EventSource.prototype = OrigES.prototype;\n"
        "  }\n"
        "  var OrigWS = window.WebSocket;\n"
        "  if (OrigWS) {\n"
        "    window.WebSocket = function(url, protocols) {\n"
        "      var target = url;\n"
        "      try {\n"
        "        var parsed = new URL(url, window.location.href);\n"
        "        if (parsed.host === window.location.host && !parsed.pathname.startsWith(PREFIX + '/') && parsed.pathname !== PREFIX) {\n"
        "          parsed.pathname = PREFIX + (parsed.pathname === '/' ? '' : parsed.pathname);\n"
        "          target = parsed.toString();\n"
        "        }\n"
        "      } catch (e) {}\n"
        "      return protocols !== undefined ? new OrigWS(target, protocols) : new OrigWS(target);\n"
        "    };\n"
        "    window.WebSocket.prototype = OrigWS.prototype;\n"
        "    window.WebSocket.CONNECTING = OrigWS.CONNECTING;\n"
        "    window.WebSocket.OPEN = OrigWS.OPEN;\n"
        "    window.WebSocket.CLOSING = OrigWS.CLOSING;\n"
        "    window.WebSocket.CLOSED = OrigWS.CLOSED;\n"
        "  }\n"
        "  var origSetAttr = Element.prototype.setAttribute;\n"
        "  Element.prototype.setAttribute = function(name, value) {\n"
        "    if ((name === 'href' || name === 'src') && typeof value === 'string' && value.startsWith('/') && !value.startsWith('//') && !value.startsWith(PREFIX + '/')) {\n"
        "      value = PREFIX + value;\n"
        "    }\n"
        "    return origSetAttr.call(this, name, value);\n"
        "  };\n"
        "  ['href', 'src'].forEach(function(prop) {\n"
        "    var protos = prop === 'href' ? [HTMLLinkElement.prototype, HTMLAnchorElement.prototype] : [HTMLScriptElement.prototype, HTMLImageElement.prototype];\n"
        "    protos.forEach(function(proto) {\n"
        "      var desc = Object.getOwnPropertyDescriptor(proto, prop);\n"
        "      if (desc && desc.set) {\n"
        "        Object.defineProperty(proto, prop, {\n"
        "          configurable: true,\n"
        "          get: desc.get,\n"
        "          set: function(v) { return desc.set.call(this, rewriteUrl(v)); }\n"
        "        });\n"
        "      }\n"
        "    });\n"
        "  });\n"
        "})();\n"
    )


def rewrite_embedded_html(html_text: str, app_id: str, prefix: str) -> str:
    """改寫 HTML 中的根路徑資源與 base-path，使應用安全內嵌於同源子路徑"""
    out = html_text
    if app_id == "openclaw":
        out = out.replace('data-openclaw-control-ui-base-path=""', f'data-openclaw-control-ui-base-path="{prefix}"')

        def _rewrite_importmap(m):
            import json as _json
            raw_json = m.group(2)
            try:
                data = _json.loads(raw_json)
                imps = data.get("imports")
                if isinstance(imps, dict):
                    new_imps = {}
                    for k, v in imps.items():
                        nv = (prefix + v) if isinstance(v, str) and v.startswith("/") and not v.startswith(prefix + "/") else v
                        new_imps[k] = nv
                        if isinstance(k, str) and k.startswith("/") and not k.startswith(prefix + "/"):
                            new_imps[prefix + k] = nv
                    data["imports"] = new_imps
                    return m.group(1) + _json.dumps(data, separators=(",", ":")) + m.group(3)
            except Exception:
                pass
            return m.group(0)

        out = re.sub(
            r'(<script\b[^>]*type=["\']importmap["\'][^>]*>)([\s\S]*?)(</script>)',
            _rewrite_importmap,
            out,
            flags=re.IGNORECASE,
        )
    else:
        out = out.replace('"/_app/', f'"{prefix}/_app/')
        out = out.replace("'/_app/", f"'{prefix}/_app/")
        out = out.replace('"/static/', f'"{prefix}/static/')
        out = out.replace("'/static/", f"'{prefix}/static/")
        out = out.replace('"/assets/', f'"{prefix}/assets/')
        out = out.replace("'/assets/", f"'{prefix}/assets/")

    # 改寫根相對 src="/..." / href="/..."（避免重複前綴或 protocol-relative //）
    out = re.sub(
        r'(\b(?:src|href)=["\'])/(?!/' + r"|" + re.escape(prefix.lstrip("/")) + r"/)",
        rf"\1{prefix}/",
        out,
    )

    if app_id == "openwebui":
        # Open WebUI 採 <head> 內聯同步腳本注入：100% 杜絕瀏覽器或 Cloudflare 快取舊版外部 shim 造成 404
        inline_shim = _build_embed_shim_js(app_id, prefix).replace("</script>", "<\\/script>")
        shim_tag = f'<script data-cfasync="false">{inline_shim}</script>'
    else:
        shim_tag = f'<script data-cfasync="false" src="{prefix}/__rm_embed_shim.js"></script>'
    if "<head>" in out:
        out = out.replace("<head>", f"<head>{shim_tag}", 1)
    elif "<head " in out:
        out = re.sub(r"(<head\b[^>]*>)", rf"\1{shim_tag}", out, count=1)
    else:
        out = shim_tag + out
    return out


def _relax_csp_for_iframe(csp: str) -> str:
    if not csp:
        return ""
    out = re.sub(r"frame-ancestors\s+'none'", "frame-ancestors 'self'", csp, flags=re.IGNORECASE)
    out = re.sub(
        r"script-src\s+[^;]+",
        "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
        out,
        flags=re.IGNORECASE,
    )
    return out


def create_embed_proxy_router(listener) -> APIRouter:
    router = APIRouter()

    # 共用持久化 HTTP Keep-Alive 連線池，大幅降低內嵌頁數十個 JS/CSS/API 子請求握手延遲
    _shared_client_box: Dict[str, Any] = {"client": None}

    def _get_client() -> httpx.AsyncClient:
        cli = _shared_client_box.get("client")
        if cli is None or cli.is_closed:
            cli = httpx.AsyncClient(
                timeout=httpx.Timeout(120.0, connect=6.0),
                limits=httpx.Limits(max_connections=64, max_keepalive_connections=24, keepalive_expiry=60.0),
                follow_redirects=False,
            )
            _shared_client_box["client"] = cli
        return cli

    def _resolve_workspace_ips() -> Tuple[str, str]:
        from core.net_env import detect_local_ip, find_node_ip
        all_devs = listener.db.list_devices(include_secrets=False) or []
        nano = listener.db.get_device("jetson_nano", include_secrets=False) or {}
        nano_ip = nano.get("ip") or find_node_ip(all_devs, ("nano", "openclaw"), fallback=detect_local_ip())
        kali = listener.db.get_device("kali_pi4_8g", include_secrets=False) or {}
        kali_ip = kali.get("ip") or find_node_ip(all_devs, ("kali", "webui"), fallback=detect_local_ip())
        return nano_ip, kali_ip

    def _resolve_target(app_id: str) -> Tuple[str, int]:
        nano_ip, kali_ip = _resolve_workspace_ips()
        if app_id == "openclaw":
            return nano_ip, 18789
        if app_id == "openwebui":
            return kali_ip, 3000
        raise HTTPException(status_code=404, detail=f"不支援的工作台內嵌應用: {app_id}")

    @router.get("/api/workspace/embed-config")
    def get_embed_config():
        nano_ip, kali_ip = _resolve_workspace_ips()
        return {
            "nano_ip": nano_ip,
            "kali_ip": kali_ip,
            "openwebui": {
                "name": "Open WebUI (Kali 8GB)",
                "host": f"{kali_ip}:3000",
                "direct_url": f"http://{kali_ip}:3000/",
                "proxy_url": "/embed/openwebui/",
                "prefer_proxy": False,
            },
            "openclaw": {
                "name": "OpenClaw Agent",
                "host": f"{nano_ip}:18789",
                "direct_url": f"http://{nano_ip}:18789/",
                "proxy_url": (
                    f"/embed/openclaw/#token={oc_tok}"
                    if (oc_tok := __import__("core.runtime_config", fromlist=["get_openclaw_token"]).get_openclaw_token(listener.db))
                    else "/embed/openclaw/"
                ),
                "prefer_proxy": True,
            },
        }

    async def _proxy_http(app_id: str, subpath: str, request: Request):
        prefix = f"/embed/{app_id}"
        clean_sub = (subpath or "").lstrip("/")
        if clean_sub == "__rm_embed_shim.js":
            return Response(
                content=_build_embed_shim_js(app_id, prefix),
                media_type="application/javascript; charset=utf-8",
                headers={
                    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                    "CDN-Cache-Control": "no-store",
                    "Pragma": "no-cache",
                },
            )

        target_ip, target_port = _resolve_target(app_id)
        base_http = f"http://{target_ip}:{target_port}"
        upstream_url = f"{base_http}/{clean_sub}"
        if request.url.query:
            upstream_url += f"?{request.url.query}"

        fwd_headers: Dict[str, str] = {}
        for k, v in request.headers.items():
            lk = k.lower()
            if lk == "authorization":
                # 僅透傳上游應用自帶的授權標頭（如 Open WebUI 內部 JWT），絕不外洩 Rack Master 本身 JWT
                if app_id == "openwebui":
                    bearer_val = v[7:].strip() if v.lower().startswith("bearer ") else ""
                    if bearer_val and not listener.db.security.verify_jwt(bearer_val):
                        fwd_headers[k] = v
                continue
            if lk == "cookie":
                # 過濾掉 Rack Master 專用 rm_session，保留上游應用自有 Cookie (如 Open WebUI token)
                kept = [
                    part.strip()
                    for part in v.split(";")
                    if part.strip() and not part.strip().startswith("rm_session=")
                ]
                if kept:
                    fwd_headers[k] = "; ".join(kept)
                continue
            if lk in STRIP_REQUEST_HEADERS or lk.startswith("x-forwarded-") or lk.startswith("cf-"):
                continue
            fwd_headers[k] = v
        fwd_headers["Origin"] = base_http
        fwd_headers["Referer"] = f"{base_http}/"

        body = await request.body()

        client = _get_client()
        try:
            req = client.build_request(request.method, upstream_url, headers=fwd_headers, content=body if body else None)
            upstream_resp = await client.send(req, stream=True)
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"無法連線至 {app_id} ({target_ip}:{target_port}): {e}")

        ctype = upstream_resp.headers.get("content-type", "")
        resp_headers: Dict[str, str] = {}
        for k, v in upstream_resp.headers.items():
            lk = k.lower()
            if lk in HOP_BY_HOP_HEADERS:
                continue
            if lk == "content-security-policy":
                resp_headers[k] = _relax_csp_for_iframe(v)
            elif lk == "location":
                if v.startswith(base_http):
                    resp_headers[k] = prefix + v[len(base_http):]
                elif v.startswith("/") and not v.startswith(prefix):
                    resp_headers[k] = prefix + v
                else:
                    resp_headers[k] = v
            else:
                resp_headers[k] = v

        # 針對雜湊不變的靜態資源啟用瀏覽器長快取，二次開啟工作台秒開
        if clean_sub.startswith("_app/immutable/") or (clean_sub.startswith("assets/") and "-" in clean_sub):
            resp_headers["Cache-Control"] = "public, max-age=31536000, immutable"

        # HTML 內容：完整讀取、同源路徑改寫，並強制禁用瀏覽器與 Cloudflare Edge 快取
        if "text/html" in ctype.lower():
            try:
                raw_bytes = await upstream_resp.aread()
                html_text = raw_bytes.decode("utf-8", errors="replace")
                rewritten = rewrite_embedded_html(html_text, app_id, prefix)
                for ck in [k for k in resp_headers if k.lower() in ("cache-control", "cdn-cache-control", "pragma", "expires", "etag")]:
                    resp_headers.pop(ck, None)
                resp_headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                resp_headers["CDN-Cache-Control"] = "no-store"
                resp_headers["Pragma"] = "no-cache"
                resp_headers["Expires"] = "0"
                return Response(
                    content=rewritten.encode("utf-8"),
                    status_code=upstream_resp.status_code,
                    headers=resp_headers,
                    media_type="text/html; charset=utf-8",
                )
            finally:
                await upstream_resp.aclose()

        # 非 HTML（含 JS / CSS / JSON / SSE 串流）：即時串流轉發
        async def _stream_iter():
            try:
                async for chunk in upstream_resp.aiter_bytes():
                    yield chunk
            finally:
                await upstream_resp.aclose()

        return StreamingResponse(
            _stream_iter(),
            status_code=upstream_resp.status_code,
            headers=resp_headers,
            media_type=ctype or None,
        )

    @router.api_route(
        "/embed/{app_id}",
        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    async def proxy_root(app_id: str, request: Request):
        return await _proxy_http(app_id, "", request)

    @router.api_route(
        "/embed/{app_id}/{subpath:path}",
        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    async def proxy_subpath(app_id: str, subpath: str, request: Request):
        return await _proxy_http(app_id, subpath, request)

    async def _proxy_ws(app_id: str, subpath: str, websocket: WebSocket):
        # WebSocket 階段驗證 JWT（僅接受 HttpOnly rm_session Cookie，並校驗 token_version）
        tok = websocket.cookies.get("rm_session") or ""
        claims = listener.db.security.verify_jwt(tok)
        if claims and "tv" in claims:
            cur_tv = listener.db.get_user_token_version(claims.get("sub", ""))
            if cur_tv is not None and int(claims["tv"]) != int(cur_tv):
                claims = None
        if not claims:
            await websocket.close(code=4401)
            return

        try:
            target_ip, target_port = _resolve_target(app_id)
        except HTTPException:
            await websocket.close(code=4404)
            return

        import websockets

        clean_sub = (subpath or "").lstrip("/")
        qs = websocket.url.query
        ws_url = f"ws://{target_ip}:{target_port}/{clean_sub}" + (f"?{qs}" if qs else "")
        req_subprotos = [
            p.strip()
            for p in (websocket.headers.get("sec-websocket-protocol") or "").split(",")
            if p.strip()
        ]

        try:
            upstream_cm = websockets.connect(
                ws_url,
                origin=f"http://{target_ip}:{target_port}",
                subprotocols=req_subprotos or None,
                max_size=16 * 1024 * 1024,
                open_timeout=10,
            )
            async with upstream_cm as upstream_ws:
                chosen_proto = getattr(upstream_ws, "subprotocol", None)
                await websocket.accept(subprotocol=chosen_proto)

                async def client_to_upstream():
                    try:
                        while True:
                            msg = await websocket.receive()
                            if msg["type"] == "websocket.disconnect":
                                break
                            if msg.get("text") is not None:
                                await upstream_ws.send(msg["text"])
                            elif msg.get("bytes") is not None:
                                await upstream_ws.send(msg["bytes"])
                    except WebSocketDisconnect:
                        pass
                    except Exception:
                        pass

                async def upstream_to_client():
                    try:
                        async for data in upstream_ws:
                            if isinstance(data, bytes):
                                await websocket.send_bytes(data)
                            else:
                                await websocket.send_text(data)
                    except Exception:
                        pass

                t1 = asyncio.create_task(client_to_upstream())
                t2 = asyncio.create_task(upstream_to_client())
                done, pending = await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
        except Exception as e:
            logger.debug(f"[EmbedWS] {app_id} proxy ended: {e}")
            try:
                await websocket.close(code=1011)
            except Exception:
                pass

    @router.websocket("/embed/{app_id}")
    async def ws_proxy_root(app_id: str, websocket: WebSocket):
        await _proxy_ws(app_id, "", websocket)

    @router.websocket("/embed/{app_id}/{subpath:path}")
    async def ws_proxy_subpath(app_id: str, subpath: str, websocket: WebSocket):
        await _proxy_ws(app_id, subpath, websocket)

    return router
