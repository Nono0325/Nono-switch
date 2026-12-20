# ==============================================================================
#  Rack Quant v1.0 - OKX v5 API 安全非同步客戶端
#  安全鐵律：
#    1. 預設強制模擬盤模式 (paper / okx_demo)，所有 OKX Demo 私有請求一律寫死
#       Header: x-simulated-trading: 1
#    2. 實盤模式 (live) 預設物理鎖定，必須同時通過環境變數旗標與多重安全驗證
#    3. 連線權限檢查時，一旦偵測 API Key 含「提幣 (withdraw)」權限立即拒絕載入
# ==============================================================================

import os
import json
import hmac
import time
import base64
import hashlib
import logging
import datetime
from typing import Dict, Any, List, Optional

from urllib.parse import urlparse
import httpx

logger = logging.getLogger("RackQuant.OKXClient")

OKX_BASE_URL = "https://www.okx.com"
LIVE_TRADING_ENV_KEY = "RACK_QUANT_ALLOW_LIVE"
LIVE_TRADING_ENV_MAGIC = "YES_I_ACCEPT_REAL_LOSS"
OKX_PROXY_ENV_KEY = "RACK_OKX_PROXY_URL"
ALLOWED_PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")


def validate_proxy_url(proxy_url: str) -> str:
    """驗證 OKX 專用固定出口代理網址格式（支援 http/https/socks5/socks5h，空字串代表直連）"""
    url = (proxy_url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_PROXY_SCHEMES or not parsed.hostname:
        raise ValueError("代理網址格式不正確，僅支援 http://、https://、socks5:// 或 socks5h://（含主機位址）")
    return url


def mask_proxy_url(proxy_url: str) -> str:
    """遮罩代理網址中的帳密，僅保留協定與主機埠供前端確認"""
    url = (proxy_url or "").strip()
    if not url:
        return ""
    try:
        p = urlparse(url)
        host = p.hostname or ""
        port = f":{p.port}" if p.port else ""
        auth = "***@" if (p.username or p.password) else ""
        return f"{p.scheme}://{auth}{host}{port}"
    except Exception:
        return "********"

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux aarch64) RackQuant/1.0",
    "Accept": "application/json",
    "Content-Type": "application/json",
}


class LiveTradingLockedError(PermissionError):
    """物理鎖定錯誤：防止未授權狀態下送出任何實盤訂單"""


class DangerousApiKeyError(PermissionError):
    """高風險 API Key 錯誤：禁止載入含有提幣 (withdraw) 權限的金鑰"""


class OKXClient:
    """OKX v5 REST 客戶端（支援免密公開行情 + 強制模擬盤隔離 + 權限安檢）"""

    def __init__(
        self,
        api_key: str = "",
        secret_key: str = "",
        passphrase: str = "",
        execution_mode: str = "paper",  # paper | okx_demo | live
        base_url: str = OKX_BASE_URL,
        timeout: float = 8.0,
        proxy_url: str = "",
    ):
        self.api_key = (api_key or "").strip()
        self.secret_key = (secret_key or "").strip()
        self.passphrase = (passphrase or "").strip()
        self.execution_mode = execution_mode if execution_mode in ("paper", "okx_demo", "live") else "paper"
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        raw_proxy = (proxy_url or os.environ.get(OKX_PROXY_ENV_KEY, "")).strip()
        self.proxy_url = validate_proxy_url(raw_proxy) if raw_proxy else ""

    def _build_http_client(self, headers: Optional[Dict[str, str]] = None) -> httpx.AsyncClient:
        kwargs: Dict[str, Any] = {"timeout": self.timeout}
        if headers is not None:
            kwargs["headers"] = headers
        if self.proxy_url:
            try:
                return httpx.AsyncClient(proxy=self.proxy_url, **kwargs)
            except TypeError:
                return httpx.AsyncClient(proxies=self.proxy_url, **kwargs)
        return httpx.AsyncClient(**kwargs)

    async def detect_egress_ip(self) -> Dict[str, Any]:
        """透過目前 OKX 連線通道（直連或指定固定出口 Proxy）偵測實際對外出口 IP"""
        t0 = time.time()
        last_err = ""
        endpoints = (
            ("https://api.ipify.org?format=json", "ip"),
            ("https://ipinfo.io/json", "ip"),
        )
        async with self._build_http_client(headers={"User-Agent": DEFAULT_HEADERS["User-Agent"]}) as client:
            for url, key in endpoints:
                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    data = resp.json()
                    ip = str(data.get(key) or "").strip()
                    if ip:
                        return {
                            "ok": True,
                            "ip": ip,
                            "via_proxy": bool(self.proxy_url),
                            "proxy_masked": mask_proxy_url(self.proxy_url),
                            "latency_ms": round((time.time() - t0) * 1000.0, 1),
                            "city": str(data.get("city") or ""),
                            "org": str(data.get("org") or ""),
                        }
                except Exception as e:
                    last_err = str(e) or type(e).__name__
        raise RuntimeError(f"無法偵測對外出口 IP（{last_err or '連線失敗'}）")

    @staticmethod
    def is_live_physically_unlocked() -> bool:
        """只有在本機系統環境變數明確設定授權魔術字串時，才允許解鎖實盤通道"""
        return os.environ.get(LIVE_TRADING_ENV_KEY, "") == LIVE_TRADING_ENV_MAGIC

    def has_credentials(self) -> bool:
        return bool(self.api_key and self.secret_key and self.passphrase)

    def _iso_timestamp(self) -> str:
        now = datetime.datetime.now(datetime.timezone.utc)
        return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(now.microsecond / 1000):03d}Z"

    def _sign_headers(self, method: str, request_path: str, body_str: str = "", force_demo: Optional[bool] = None) -> Dict[str, str]:
        if not self.has_credentials():
            raise ValueError("尚未設定 OKX API Key / Secret / Passphrase")

        is_demo = bool(force_demo) if force_demo is not None else (self.execution_mode != "live")
        if not is_demo and not self.is_live_physically_unlocked():
            raise LiveTradingLockedError(
                f"實盤交易通道已物理鎖定！需於系統環境變數設定 {LIVE_TRADING_ENV_KEY} 並完成模擬盤達標考核方可解鎖。"
            )

        ts = self._iso_timestamp()
        prehash = f"{ts}{method.upper()}{request_path}{body_str}"
        mac = hmac.new(self.secret_key.encode("utf-8"), prehash.encode("utf-8"), hashlib.sha256)
        sign = base64.b64encode(mac.digest()).decode("utf-8")

        headers = dict(DEFAULT_HEADERS)
        headers.update({
            "OK-ACCESS-KEY": self.api_key,
            "OK-ACCESS-SIGN": sign,
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": self.passphrase,
        })
        if is_demo:
            headers["x-simulated-trading"] = "1"
        return headers

    async def _public_get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        async with self._build_http_client(headers=DEFAULT_HEADERS) as client:
            resp = await client.get(f"{self.base_url}{path}", params=params)
            resp.raise_for_status()
            data = resp.json()
            if str(data.get("code", "0")) != "0":
                raise RuntimeError(f"OKX 公開 API 錯誤 ({data.get('code')}): {data.get('msg')}")
            return data

    async def _private_request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
        force_demo: Optional[bool] = None,
    ) -> Dict[str, Any]:
        method_u = method.upper()
        req_path = path
        if params:
            qs = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
            if qs:
                req_path = f"{path}?{qs}"
        body_str = json.dumps(body, separators=(",", ":")) if body is not None else ""
        headers = self._sign_headers(method_u, req_path, body_str, force_demo=force_demo)

        async with self._build_http_client() as client:
            if method_u == "GET":
                resp = await client.get(f"{self.base_url}{req_path}", headers=headers)
            else:
                resp = await client.post(f"{self.base_url}{req_path}", headers=headers, content=body_str.encode("utf-8"))
            data = None
            try:
                data = resp.json()
            except Exception:
                data = None
            if resp.status_code >= 400:
                if isinstance(data, dict) and (data.get("code") or data.get("msg")):
                    raise RuntimeError(f"OKX 私有 API 錯誤 (HTTP {resp.status_code} / code={data.get('code')}): {data.get('msg')}")
                resp.raise_for_status()
            if isinstance(data, dict) and str(data.get("code", "0")) != "0":
                rows = data.get("data")
                detail = ""
                if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                    sc = rows[0].get("sCode") or ""
                    sm = rows[0].get("sMsg") or ""
                    if sc or sm:
                        detail = f" / sCode={sc}: {sm}" if sc else f": {sm}"
                raise RuntimeError(f"OKX 私有 API 錯誤 ({data.get('code')}){detail or (': ' + str(data.get('msg') or ''))}")
            return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------
    # Public Market Data (免 API Key 即時行情)
    # ------------------------------------------------------------------
    async def get_ticker(self, inst_id: str) -> Dict[str, Any]:
        data = await self._public_get("/api/v5/market/ticker", {"instId": inst_id})
        rows = data.get("data") or []
        if not rows:
            raise RuntimeError(f"查無 {inst_id} 行情資料")
        row = rows[0]
        last_px = float(row.get("last") or 0)
        bid_px = float(row.get("bidPx") or last_px)
        ask_px = float(row.get("askPx") or last_px)
        open24 = float(row.get("open24h") or last_px or 1.0)
        mid = (bid_px + ask_px) / 2.0 if (bid_px > 0 and ask_px > 0) else last_px
        spread_bps = round(((ask_px - bid_px) / mid) * 10000.0, 2) if mid > 0 else 0.0
        change_24h_pct = round(((last_px - open24) / open24) * 100.0, 2) if open24 > 0 else 0.0
        return {
            "inst_id": inst_id,
            "last": last_px,
            "bid": bid_px,
            "ask": ask_px,
            "spread_bps": max(0.0, spread_bps),
            "open24h": open24,
            "high24h": float(row.get("high24h") or last_px),
            "low24h": float(row.get("low24h") or last_px),
            "vol_ccy_24h": float(row.get("volCcy24h") or 0),
            "change_24h_pct": change_24h_pct,
            "ts": float(row.get("ts") or time.time() * 1000) / 1000.0,
        }

    async def get_candles(self, inst_id: str, bar: str = "15m", limit: int = 120) -> List[Dict[str, float]]:
        """回傳按時間由舊到新排序的標準 OHLCV K 線清單"""
        data = await self._public_get(
            "/api/v5/market/candles",
            {"instId": inst_id, "bar": bar, "limit": str(min(max(int(limit), 10), 300))},
        )
        rows = data.get("data") or []
        candles = []
        for r in reversed(rows):
            if len(r) < 6:
                continue
            candles.append({
                "ts": int(r[0]) / 1000.0,
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "vol": float(r[5]),
            })
        return candles

    async def get_funding_rate(self, inst_id: str) -> Optional[float]:
        """讀取對應永續合約資金費率作為市場情緒/擁擠度輔助特徵 (絕不開合約倉位)"""
        swap_id = inst_id if inst_id.endswith("-SWAP") else f"{inst_id}-SWAP"
        try:
            data = await self._public_get("/api/v5/public/funding-rate", {"instId": swap_id})
            rows = data.get("data") or []
            if rows:
                return float(rows[0].get("fundingRate") or 0.0)
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # Security Permission Audit & Account Balances
    # ------------------------------------------------------------------
    @staticmethod
    def audit_permissions_payload(config_row: Dict[str, Any]) -> Dict[str, Any]:
        """檢查 OKX /api/v5/account/config 回傳權限，嚴格禁止提幣 (withdraw) 權限"""
        perm_raw = str(config_row.get("perm") or "").lower()
        perms = [p.strip() for p in perm_raw.split(",") if p.strip()]
        has_withdraw = any("withdraw" in p for p in perms)
        has_trade = any("trade" in p for p in perms)
        if has_withdraw:
            return {
                "safe": False,
                "perms": perms,
                "has_withdraw": True,
                "has_trade": has_trade,
                "reason": "危險！偵測到此 API Key 具有「提幣 (withdraw)」權限，系統基於資產安全已強制拒絕載入。請回 OKX 關閉提幣權限後再試。",
            }
        return {
            "safe": True,
            "perms": perms,
            "has_withdraw": False,
            "has_trade": has_trade,
            "acct_lv": config_row.get("acctLv"),
            "pos_mode": config_row.get("posMode"),
            "ip_whitelist": config_row.get("ip", ""),
            "reason": "權限安檢通過（無提幣權限）",
        }

    async def verify_connection(self, force_demo: bool = True, allow_live_fallback: bool = True) -> Dict[str, Any]:
        """驗證 OKX API 連線、唯讀權限安檢與帳戶餘額（若已設定實體實盤旗標且為實盤 Key，自動改以唯讀實盤通道安檢）"""
        if not self.has_credentials():
            return {"ok": False, "safe": False, "reason": "尚未填寫 OKX API Key / Secret / Passphrase"}

        used_demo = bool(force_demo)
        try:
            cfg_res = await self._private_request("GET", "/api/v5/account/config", force_demo=used_demo)
        except Exception as e:
            err_s = str(e)
            is_env_mismatch = any(k in err_s for k in ("HTTP 401", "50111", "50114", "Invalid OK-ACCESS-KEY"))
            if used_demo and allow_live_fallback and is_env_mismatch and self.is_live_physically_unlocked():
                used_demo = False
                cfg_res = await self._private_request("GET", "/api/v5/account/config", force_demo=False)
            else:
                raise

        cfg_rows = cfg_res.get("data") or [{}]
        audit = self.audit_permissions_payload(cfg_rows[0])
        audit["key_env"] = "demo" if used_demo else "live"
        if not audit["safe"]:
            raise DangerousApiKeyError(audit["reason"])

        bal_res = await self._private_request("GET", "/api/v5/account/balance", force_demo=used_demo)
        bal_rows = bal_res.get("data") or [{}]
        total_eq = float(bal_rows[0].get("totalEq") or 0.0)
        details = []
        for d in bal_rows[0].get("details") or []:
            eq = float(d.get("eq") or 0)
            if eq > 0:
                details.append({
                    "ccy": d.get("ccy"),
                    "eq": eq,
                    "avail_bal": float(d.get("availBal") or 0),
                    "eq_usd": float(d.get("eqUsd") or 0),
                })

        return {
            "ok": True,
            "safe": True,
            "simulated_header": used_demo,
            "key_env": "demo" if used_demo else "live",
            "audit": audit,
            "total_eq_usd": round(total_eq, 2),
            "balances": details,
        }

    async def fetch_account_activity(self, force_demo: Optional[bool] = None, hours: int = 24) -> Dict[str, Any]:
        """唯讀查詢 OKX 帳戶完整現況：總資產、各幣種餘額、近 N 小時成交紀錄、帳單異動與當前掛單（絕不下單）"""
        if not self.has_credentials():
            raise ValueError("尚未填寫 OKX API Key / Secret / Passphrase")

        used_demo = True if force_demo is None else bool(force_demo)
        try:
            bal_res = await self._private_request("GET", "/api/v5/account/balance", force_demo=used_demo)
        except Exception as e:
            err_s = str(e)
            is_env_mismatch = any(k in err_s for k in ("HTTP 401", "50111", "50114", "Invalid OK-ACCESS-KEY"))
            if used_demo and force_demo is None and is_env_mismatch and self.is_live_physically_unlocked():
                used_demo = False
                bal_res = await self._private_request("GET", "/api/v5/account/balance", force_demo=False)
            else:
                raise

        bal_rows = bal_res.get("data") or [{}]
        total_eq = float(bal_rows[0].get("totalEq") or 0.0)
        balances: List[Dict[str, Any]] = []
        for d in bal_rows[0].get("details") or []:
            eq = float(d.get("eq") or 0)
            eq_usd = float(d.get("eqUsd") or 0)
            if eq > 0 or eq_usd > 0.0001:
                balances.append({
                    "ccy": d.get("ccy"),
                    "eq": eq,
                    "avail_bal": float(d.get("availBal") or 0),
                    "frozen_bal": float(d.get("frozenBal") or 0),
                    "eq_usd": round(eq_usd, 4),
                    "share_pct": round((eq_usd / total_eq) * 100.0, 1) if total_eq > 0 else 0.0,
                })
        balances.sort(key=lambda x: -x["eq_usd"])

        cutoff_ms = int((time.time() - max(1, int(hours)) * 3600) * 1000)

        # 1. 近 24 小時實際成交明細 (/api/v5/trade/fills)
        fills: List[Dict[str, Any]] = []
        realized_pnl_24h = 0.0
        fees_24h_usd = 0.0
        buy_count = 0
        sell_count = 0
        try:
            fills_res = await self._private_request("GET", "/api/v5/trade/fills", params={"limit": "50"}, force_demo=used_demo)
            for row in fills_res.get("data") or []:
                ts_ms = int(row.get("ts") or 0)
                if ts_ms < cutoff_ms:
                    continue
                px = float(row.get("fillPx") or 0)
                sz = float(row.get("fillSz") or 0)
                pnl = float(row.get("fillPnl") or 0)
                fee = float(row.get("fee") or 0)
                fee_ccy = str(row.get("feeCcy") or "")
                side = str(row.get("side") or "").lower()
                if side == "buy":
                    buy_count += 1
                elif side == "sell":
                    sell_count += 1
                realized_pnl_24h += pnl
                if fee_ccy.upper() in ("USDT", "USDC", "USD", "USDG"):
                    fees_24h_usd += abs(fee)
                fills.append({
                    "inst_id": row.get("instId", ""),
                    "side": side,
                    "fill_px": px,
                    "fill_sz": sz,
                    "notional": round(px * sz, 4),
                    "fill_pnl": round(pnl, 4),
                    "fee": fee,
                    "fee_ccy": fee_ccy,
                    "ts": ts_ms / 1000.0,
                })
        except Exception as e:
            logger.debug(f"OKX fills fetch skipped: {e}")

        # 2. 近 24 小時帳單異動（劃轉、理財收益、利息、資金費等）(/api/v5/account/bills)
        bill_type_map = {
            "1": "劃轉", "2": "交易", "3": "交割", "4": "強平", "5": "強減",
            "6": "資金費", "7": "利息", "8": "資金費", "13": "理財/賺幣", "14": "返傭",
            "22": "閃兌", "24": "手續費返還",
        }
        bills: List[Dict[str, Any]] = []
        try:
            bills_res = await self._private_request("GET", "/api/v5/account/bills", params={"limit": "50"}, force_demo=used_demo)
            for row in bills_res.get("data") or []:
                ts_ms = int(row.get("ts") or 0)
                if ts_ms < cutoff_ms:
                    continue
                btype = str(row.get("type") or "")
                bills.append({
                    "type": btype,
                    "type_label": bill_type_map.get(btype, f"帳務#{btype}"),
                    "ccy": row.get("ccy", ""),
                    "inst_id": row.get("instId", ""),
                    "bal_chg": float(row.get("balChg") or 0),
                    "pnl": float(row.get("pnl") or 0),
                    "fee": float(row.get("fee") or 0),
                    "ts": ts_ms / 1000.0,
                })
        except Exception as e:
            logger.debug(f"OKX bills fetch skipped: {e}")

        # 3. 進行中未成交掛單 (/api/v5/trade/orders-pending)
        open_orders: List[Dict[str, Any]] = []
        try:
            ord_res = await self._private_request("GET", "/api/v5/trade/orders-pending", params={"limit": "30"}, force_demo=used_demo)
            for row in ord_res.get("data") or []:
                open_orders.append({
                    "inst_id": row.get("instId", ""),
                    "side": str(row.get("side") or "").lower(),
                    "ord_type": row.get("ordType", ""),
                    "px": float(row.get("px") or 0),
                    "sz": float(row.get("sz") or 0),
                    "acc_fill_sz": float(row.get("accFillSz") or 0),
                    "state": row.get("state", ""),
                    "ts": int(row.get("cTime") or 0) / 1000.0,
                })
        except Exception as e:
            logger.debug(f"OKX open orders fetch skipped: {e}")

        return {
            "ok": True,
            "key_env": "demo" if used_demo else "live",
            "total_eq_usd": round(total_eq, 2),
            "balances": balances,
            "fills_24h": fills[:20],
            "fills_24h_count": len(fills),
            "buy_count_24h": buy_count,
            "sell_count_24h": sell_count,
            "realized_pnl_24h": round(realized_pnl_24h, 4),
            "fees_24h_usd": round(fees_24h_usd, 4),
            "bills_24h": bills[:20],
            "bills_24h_count": len(bills),
            "open_orders": open_orders[:15],
            "open_orders_count": len(open_orders),
            "updated_ts": time.time(),
        }

    # ------------------------------------------------------------------
    # Spot Order Execution & Exchange-side Stop-Loss (OKX Demo / Locked Live)
    # ------------------------------------------------------------------
    async def place_spot_market_order(
        self,
        inst_id: str,
        side: str,
        size: float,
        cl_ord_id: str,
        tgt_ccy: str = "quote_ccy",
    ) -> Dict[str, Any]:
        """送出現貨市價單 (預設強制於模擬盤執行)"""
        if self.execution_mode == "paper":
            raise RuntimeError("目前處於本地紙上模擬模式 (paper)，不應直接呼叫 OKX 下單端點")

        body = {
            "instId": inst_id,
            "tdMode": "cash",  # 強制現貨全額 cash 模式，絕對不借幣、無槓桿
            "side": side.lower(),
            "ordType": "market",
            "sz": f"{size:.6f}".rstrip("0").rstrip("."),
            "clOrdId": cl_ord_id[:32],
        }
        if side.lower() == "buy" and tgt_ccy:
            body["tgtCcy"] = tgt_ccy  # buy 時用 quote_ccy (USDT 金額) 精準控制風險敞口

        force_demo = self.execution_mode != "live"
        res = await self._private_request("POST", "/api/v5/trade/order", body=body, force_demo=force_demo)
        rows = res.get("data") or [{}]
        row = rows[0]
        if str(row.get("sCode", "0")) != "0":
            raise RuntimeError(f"OKX 委託遭拒 ({row.get('sCode')}): {row.get('sMsg')}")
        return {"okx_ord_id": row.get("ordId", ""), "cl_ord_id": row.get("clOrdId", cl_ord_id), "raw": row}

    async def place_exchange_stop_loss(
        self,
        inst_id: str,
        qty: float,
        sl_trigger_px: float,
        tp_trigger_px: Optional[float] = None,
        cl_ord_id: str = "",
    ) -> Dict[str, Any]:
        """在交易所端掛載保護性止損 (或 OCO 止盈止損) 條件單，即使機櫃斷電斷網仍會自動保命止損"""
        if self.execution_mode == "paper":
            return {"algo_id": f"paper_sl_{int(time.time())}", "simulated": True}

        body: Dict[str, Any] = {
            "instId": inst_id,
            "tdMode": "cash",
            "side": "sell",
            "ordType": "oco" if (tp_trigger_px and tp_trigger_px > sl_trigger_px) else "conditional",
            "sz": f"{qty:.6f}".rstrip("0").rstrip("."),
            "slTriggerPx": f"{sl_trigger_px:.2f}",
            "slOrdPx": "-1",  # 觸發後市價保命平倉
        }
        if tp_trigger_px and tp_trigger_px > sl_trigger_px:
            body["tpTriggerPx"] = f"{tp_trigger_px:.2f}"
            body["tpOrdPx"] = "-1"
        if cl_ord_id:
            body["algoClOrdId"] = cl_ord_id[:32]

        force_demo = self.execution_mode != "live"
        res = await self._private_request("POST", "/api/v5/trade/order-algo", body=body, force_demo=force_demo)
        rows = res.get("data") or [{}]
        return {"algo_id": rows[0].get("algoId", ""), "raw": rows[0]}

    async def cancel_all_algo_orders(self, inst_id: str) -> int:
        """撤銷指定現貨交易對所有條件止損單 (緊急急停或正常平倉前使用)"""
        if self.execution_mode == "paper" or not self.has_credentials():
            return 0
        force_demo = self.execution_mode != "live"
        cancelled = 0
        for ord_type in ("conditional", "oco"):
            try:
                res = await self._private_request(
                    "GET",
                    "/api/v5/trade/orders-algo-pending",
                    params={"ordType": ord_type, "instId": inst_id},
                    force_demo=force_demo,
                )
                pending = res.get("data") or []
                if pending:
                    cancel_body = [{"algoId": p["algoId"], "instId": inst_id} for p in pending if p.get("algoId")]
                    if cancel_body:
                        await self._private_request(
                            "POST",
                            "/api/v5/trade/cancel-algos",
                            body=cancel_body,  # type: ignore
                            force_demo=force_demo,
                        )
                        cancelled += len(cancel_body)
            except Exception as e:
                logger.warning(f"撤銷 {inst_id} 條件單異常: {e}")
        return cancelled
