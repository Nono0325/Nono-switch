# ==============================================================================
#  Rack Master v11.0 - Open-Core 非對稱 Ed25519 離線授權與 OTA 程式碼簽章引擎
#  安全架構：
#    - 商業授權 (RMPRO2-) 採用 Ed25519 非對稱公私鑰簽章，開源碼中僅嵌入公鑰
#    - 私鑰僅存在於官方發證伺服器 (環境變數 RACKMASTER_LICENSE_PRIVKEY)，徹底杜絕偽造
#    - 同時提供 OTASigningAuthority，以 Ed25519 為所有派送至節點的 Agent 程式碼簽章
# ==============================================================================

import os
import stat
import json
import time
import hmac
import base64
import hashlib
from typing import Dict, Any, Optional, Tuple

try:
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from cryptography.hazmat.primitives import serialization
    HAS_ED25519 = True
except ImportError:
    HAS_ED25519 = False

# 僅嵌入 32-byte Ed25519 公鑰 (私鑰絕不進入程式碼庫，支援 100% 離線驗簽)
PRODUCT_LICENSE_ED25519_PUBKEY_B64 = os.environ.get(
    "RACKMASTER_LICENSE_PUBKEY",
    "ZwBdASXb0zVIdGxMLWD53LL8LyXQZPW0lYUXNxdFYlQ",
)

# 舊版 v1 本機試用相容鹽值 (僅於 RACKMASTER_STRICT_ED25519 != "1" 時供本機試用與舊測試相容)
_LEGACY_TRIAL_SECRET = b"RackMaster-OpenCore-v2-Offline-License-Authority-2026"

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


class OTASigningAuthority:
    """主控端 Ed25519 OTA 程式碼簽章中心：確保派送至受控節點的 Agent 程式碼未經竄改"""

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.key_path = os.path.join(self.data_dir, "ota_ed25519.key")
        self._priv = None
        self._pub_b64 = ""
        if HAS_ED25519:
            self._load_or_create()

    def _load_or_create(self):
        env_priv = os.environ.get("RACKMASTER_OTA_PRIVKEY", "").strip()
        if env_priv:
            raw = _b64u_decode(env_priv)
            self._priv = ed25519.Ed25519PrivateKey.from_private_bytes(raw[:32])
        elif os.path.exists(self.key_path):
            with open(self.key_path, "rb") as f:
                raw = f.read().strip()
            self._priv = ed25519.Ed25519PrivateKey.from_private_bytes(raw[:32])
        else:
            self._priv = ed25519.Ed25519PrivateKey.generate()
            raw = self._priv.private_bytes(
                serialization.Encoding.Raw,
                serialization.PrivateFormat.Raw,
                serialization.NoEncryption(),
            )
            with open(self.key_path, "wb") as f:
                f.write(raw)
            try:
                os.chmod(self.key_path, stat.S_IRUSR | stat.S_IWUSR)
            except Exception:
                pass
        pub_raw = self._priv.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        )
        self._pub_b64 = _b64u_encode(pub_raw)

    @property
    def public_key_b64(self) -> str:
        return self._pub_b64

    def sign_bytes(self, content: bytes) -> str:
        if not self._priv:
            return ""
        sig = self._priv.sign(content)
        return _b64u_encode(sig)

    @staticmethod
    def verify_bytes(content: bytes, sig_b64: str, pubkey_b64: str) -> bool:
        if not HAS_ED25519 or not sig_b64 or not pubkey_b64:
            return False
        try:
            pub = ed25519.Ed25519PublicKey.from_public_bytes(_b64u_decode(pubkey_b64))
            pub.verify(_b64u_decode(sig_b64), content)
            return True
        except Exception:
            return False


class LicenseManager:
    """管理 Open-Core (Community) 與 Pro 商業授權狀態（支援 Ed25519 非對稱離線驗簽）"""

    @staticmethod
    def generate_ed25519_keypair() -> Tuple[str, str]:
        """產生全新 Ed25519 授權簽發公私鑰對 (private_b64, public_b64)"""
        if not HAS_ED25519:
            raise RuntimeError("需要安裝 cryptography 套件才能產生 Ed25519 金鑰對")
        sk = ed25519.Ed25519PrivateKey.generate()
        priv_raw = sk.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
        pub_raw = sk.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        )
        return _b64u_encode(priv_raw), _b64u_encode(pub_raw)

    @staticmethod
    def generate_pro_license(
        holder: str = "Rack Master Flagship",
        plan: str = "lifetime_pro",
        max_racks: int = 99,
        expires_at: Optional[int] = None,
        private_key_b64: Optional[str] = None,
    ) -> str:
        """
        簽發 Pro 授權金鑰：
          - 若傳入 private_key_b64 或設定 RACKMASTER_LICENSE_PRIVKEY，使用 Ed25519 簽發不可偽造的 RMPRO2- 金鑰
          - 否則於非嚴格模式下簽發本機評估試用金鑰 (RMPRO-)
        """
        payload = {
            "edition": "pro",
            "holder": holder,
            "plan": plan,
            "max_racks": max_racks,
            "issued_at": int(time.time()),
            "expires_at": expires_at,
        }
        body = _b64u_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        priv_b64 = (private_key_b64 or os.environ.get("RACKMASTER_LICENSE_PRIVKEY", "")).strip()
        if priv_b64:
            if not HAS_ED25519:
                raise RuntimeError("需要 cryptography 套件以簽發 Ed25519 授權碼")
            sk = ed25519.Ed25519PrivateKey.from_private_bytes(_b64u_decode(priv_b64)[:32])
            sig = _b64u_encode(sk.sign(body.encode("ascii")))
            return f"RMPRO2-{body}.{sig}"

        if os.environ.get("RACKMASTER_STRICT_ED25519", "").strip() == "1":
            raise PermissionError("嚴格商業模式下必須透過離線 Ed25519 私鑰簽發 RMPRO2- 授權碼")
        sig = _b64u_encode(hmac.new(_LEGACY_TRIAL_SECRET, body.encode("ascii"), hashlib.sha256).digest()[:20])
        return f"RMPRO-{body}.{sig}"

    @staticmethod
    def verify_license_key(
        license_key: Optional[str],
        public_key_b64: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not license_key or not isinstance(license_key, str):
            return {"valid": False, "edition": "community", "reason": "未啟用商業授權"}

        key = license_key.strip()

        # 1. 新版非對稱 Ed25519 商業授權 (RMPRO2-<body>.<ed25519_sig>)
        if key.startswith("RMPRO2-"):
            if not HAS_ED25519:
                return {"valid": False, "edition": "community", "reason": "缺少 cryptography 無法驗證 Ed25519 授權"}
            parts = key[len("RMPRO2-"):].split(".")
            if len(parts) != 2:
                return {"valid": False, "edition": "community", "reason": "RMPRO2 授權碼結構無效"}
            body, sig = parts
            pub_b64 = (public_key_b64 or os.environ.get("RACKMASTER_LICENSE_PUBKEY", "") or PRODUCT_LICENSE_ED25519_PUBKEY_B64).strip()
            try:
                pub = ed25519.Ed25519PublicKey.from_public_bytes(_b64u_decode(pub_b64))
                pub.verify(_b64u_decode(sig), body.encode("ascii"))
            except Exception:
                return {"valid": False, "edition": "community", "reason": "Ed25519 非對稱簽章驗證失敗"}
            return LicenseManager._decode_verified_payload(body, scheme="ed25519_asymmetric")

        # 2. 舊版 v1 本機試用授權 (RMPRO-<body>.<hmac>)，嚴格商用模式自動停用
        if not key.startswith("RMPRO-"):
            return {"valid": False, "edition": "community", "reason": "授權碼格式錯誤 (需以 RMPRO2- 或 RMPRO- 開頭)"}
        if os.environ.get("RACKMASTER_STRICT_ED25519", "").strip() == "1":
            return {"valid": False, "edition": "community", "reason": "嚴格模式已停用舊版對稱授權碼，請升級 RMPRO2- Ed25519 金鑰"}

        parts = key[len("RMPRO-"):].split(".")
        if len(parts) == 2:
            body, sig = parts
        else:
            rest = key[len("RMPRO-"):]
            if len(rest) < 29 or rest[-28] != "-":
                return {"valid": False, "edition": "community", "reason": "授權碼結構無效"}
            body, sig = rest[:-28], rest[-27:]
        expected_sig = _b64u_encode(
            hmac.new(_LEGACY_TRIAL_SECRET, body.encode("ascii"), hashlib.sha256).digest()[:20]
        )
        if not hmac.compare_digest(sig, expected_sig):
            return {"valid": False, "edition": "community", "reason": "授權簽章驗證失敗"}
        return LicenseManager._decode_verified_payload(body, scheme="legacy_hmac_trial")

    @staticmethod
    def _decode_verified_payload(body: str, scheme: str) -> Dict[str, Any]:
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
                "signature_scheme": scheme,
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
            "signature_scheme": info.get("signature_scheme", "none"),
            "strict_ed25519": os.environ.get("RACKMASTER_STRICT_ED25519", "").strip() == "1",
            "ed25519_supported": HAS_ED25519,
            "node_limit": None if is_pro else COMMUNITY_NODE_LIMIT,
            "features": features,
            "feature_catalog": FEATURE_MATRIX,
        }
