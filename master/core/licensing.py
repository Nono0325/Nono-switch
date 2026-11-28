# ==============================================================================
#  Rack Master v2.0 - Open-Core 商業授權分層引擎 (Community vs. Pro Edition)
# ==============================================================================

import json
import time
import hmac
import base64
import hashlib
from typing import Dict, Any, Optional

# 產品內建發行簽章鹽值 (支援完全離線驗證授權碼，符合 Homelab 無雲端綁定原則)
PRODUCT_LICENSE_SIGN_SECRET = b"RackMaster-OpenCore-v2-Offline-License-Authority-2026"

COMMUNITY_NODE_LIMIT = 8

FEATURE_MATRIX = {
    "core_monitoring": {"tier": "community", "name": "單機架即時監控與 WebSocket 串流"},
    "security_vault_pairing": {"tier": "community", "name": "SQLite 加密憑證庫、首次開機精靈與節點核准配對"},
    "gpio_night_mode": {"tier": "community", "name": "GPIO 繼電器電源控制與夜間一鍵休眠/喚醒"},
    "basic_network_plugins": {"tier": "community", "name": "基礎網通插件 (CM754 / ASUS / SNMP / OpenWrt)"},
    "basic_ai_store": {"tier": "community", "name": "邊緣 AI 應用市集基礎安裝"},
    # --- Pro Commercial Tier Features ---
    "unlimited_nodes": {"tier": "pro", "name": "無限節點擴充與多機櫃分組管理 (Multi-Rack)"},
    "energy_cost_analytics": {"tier": "pro", "name": "省電度數 (kWh) 與電費精算歷史報表"},
    "active_push_alerts": {"tier": "pro", "name": "SMART/過熱/離線主動推播告警 (Telegram/LINE/Discord)"},
    "batch_ota_rollback": {"tier": "pro", "name": "全機櫃一鍵批量 OTA 升級與失敗自動回滾"},
    "enterprise_net_plugins": {"tier": "pro", "name": "進階網通驅動 (UniFi / MikroTik) 與拓撲分析"},
    "ai_cluster_orchestration": {"tier": "pro", "name": "跨節點 AI 叢集自動掛載與免密配對編排"},
}


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


class LicenseManager:
    """管理 Open-Core (Community) 與 Pro 商業授權狀態及功能閘道"""

    @staticmethod
    def generate_pro_license(
        holder: str = "Nono Homelab Flagship",
        plan: str = "lifetime_pro",
        max_racks: int = 99,
        expires_at: Optional[int] = None,
    ) -> str:
        payload = {
            "edition": "pro",
            "holder": holder,
            "plan": plan,
            "max_racks": max_racks,
            "issued_at": int(time.time()),
            "expires_at": expires_at,  # None = 永久買斷授權
        }
        body = _b64u_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        sig = _b64u_encode(hmac.new(PRODUCT_LICENSE_SIGN_SECRET, body.encode("ascii"), hashlib.sha256).digest()[:20])
        return f"RMPRO-{body}.{sig}"

    @staticmethod
    def verify_license_key(license_key: Optional[str]) -> Dict[str, Any]:
        if not license_key or not isinstance(license_key, str):
            return {"valid": False, "edition": "community", "reason": "未啟用商業授權"}

        key = license_key.strip()
        if not key.startswith("RMPRO-"):
            return {"valid": False, "edition": "community", "reason": "授權碼格式錯誤 (需以 RMPRO- 開頭)"}

        parts = key[len("RMPRO-"):].split(".")
        if len(parts) == 2:
            body, sig = parts
        else:
            # 向後相容舊格式 RMPRO-<body>-<sig>(sig 固定 27 字元 base64url)
            rest = key[len("RMPRO-"):]
            if len(rest) < 29 or rest[-28] != "-":
                return {"valid": False, "edition": "community", "reason": "授權碼結構無效"}
            body, sig = rest[:-28], rest[-27:]
        expected_sig = _b64u_encode(
            hmac.new(PRODUCT_LICENSE_SIGN_SECRET, body.encode("ascii"), hashlib.sha256).digest()[:20]
        )
        if not hmac.compare_digest(sig, expected_sig):
            return {"valid": False, "edition": "community", "reason": "授權簽章驗證失敗"}

        try:
            payload = json.loads(_b64u_decode(body).decode("utf-8"))
            exp = payload.get("expires_at")
            if exp is not None and int(exp) < int(time.time()):
                return {"valid": False, "edition": "community", "reason": "Pro 訂閱授權已到期"}
            return {
                "valid": True,
                "edition": "pro",
                "holder": payload.get("holder", "Pro User"),
                "plan": payload.get("plan", "pro"),
                "max_racks": payload.get("max_racks", 99),
                "issued_at": payload.get("issued_at"),
                "expires_at": exp,
            }
        except Exception as e:
            return {"valid": False, "edition": "community", "reason": f"解析授權失敗: {e}"}

    @classmethod
    def get_status(cls, license_key: Optional[str]) -> Dict[str, Any]:
        info = cls.verify_license_key(license_key)
        is_pro = info.get("valid", False) and info.get("edition") == "pro"
        edition = "pro" if is_pro else "community"
        features = {
            fid: (meta["tier"] == "community" or is_pro)
            for fid, meta in FEATURE_MATRIX.items()
        }
        return {
            "edition": edition,
            "edition_label": "Pro 專業旗艦版" if is_pro else "Community 社群開源版",
            "is_pro": is_pro,
            "holder": info.get("holder") if is_pro else "Open-Source Community",
            "plan": info.get("plan") if is_pro else "free",
            "expires_at": info.get("expires_at"),
            "node_limit": 9999 if is_pro else COMMUNITY_NODE_LIMIT,
            "features": features,
            "feature_catalog": FEATURE_MATRIX,
        }
