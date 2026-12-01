# ==============================================================================
#  Rack Master v3.2 - 全站安全稽核日誌 (Audit Trail) 與 TOTP 2FA (RFC 6238)
#  對標 Tailscale / OPNsense：
#    1. 純 Python 標準庫實作 Google Authenticator 相容 TOTP (Base32 + HMAC-SHA1)
#    2. 2FA 密鑰透過 SQLite AES-GCM 加密儲存，零明文落地，且需驗證 6 碼才啟用防自鎖
#    3. 集中記錄所有高敏感操作（登入、GPIO 電源、防火牆、Docker、OKX 急停、備份）
# ==============================================================================

import hmac
import time
import struct
import base64
import hashlib
import secrets
import urllib.parse
from typing import Dict, Any, List, Optional

from core.database import DatabaseManager


def generate_totp_secret(num_bytes: int = 20) -> str:
    """產生 160-bit 標準 Base32 TOTP 密鑰 (相容 Google Authenticator / 1Password / Authy)"""
    return base64.b32encode(secrets.token_bytes(num_bytes)).decode("ascii").rstrip("=")


def compute_totp(secret_b32: str, for_time: Optional[float] = None, interval: int = 30, digits: int = 6) -> str:
    """依 RFC 6238 計算指定時間點的 6 位數動態驗證碼"""
    clean = (secret_b32 or "").strip().upper().replace(" ", "")
    pad = "=" * ((8 - len(clean) % 8) % 8)
    key = base64.b32decode(clean + pad, casefold=True)
    counter = int((for_time if for_time is not None else time.time()) // interval)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def verify_totp(secret_b32: str, code: str, window: int = 1, for_time: Optional[float] = None) -> bool:
    """驗證 6 位數 TOTP 驗證碼（容許前後 ±1 個 30 秒時窗時鐘誤差）"""
    clean_code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(clean_code) != 6 or not secret_b32:
        return False
    base_ts = for_time if for_time is not None else time.time()
    for step in range(-window, window + 1):
        expected = compute_totp(secret_b32, for_time=base_ts + step * 30)
        if hmac.compare_digest(clean_code, expected):
            return True
    return False


def build_otpauth_uri(username: str, secret_b32: str, issuer: str = "RackMaster") -> str:
    label = urllib.parse.quote(f"{issuer}:{username}")
    iss = urllib.parse.quote(issuer)
    return f"otpauth://totp/{label}?secret={secret_b32}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


class AuditAnd2FAService:
    """全站稽核軌跡與 TOTP 兩步驟驗證管理服務"""

    def __init__(self, db: DatabaseManager):
        self.db = db
        self._pending_secrets: Dict[str, str] = {}

    # ------------------------------------------------------------------
    # 1. Audit Trail (安全稽核日誌)
    # ------------------------------------------------------------------
    def record(
        self,
        actor: str,
        action: str,
        target: str = "",
        status: str = "success",
        detail: str = "",
        ip: str = "",
    ):
        try:
            with self.db._lock, self.db._connect() as conn:
                conn.execute(
                    """INSERT INTO audit_trail (ts, actor, ip, action, target, status, detail)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        time.time(),
                        str(actor or "system")[:64],
                        str(ip or "")[:64],
                        str(action)[:80],
                        str(target or "")[:120],
                        str(status or "success")[:32],
                        str(detail or "")[:300],
                    ),
                )
        except Exception:
            pass

    def list_logs(self, limit: int = 60, action_filter: str = "") -> List[Dict[str, Any]]:
        lim = max(1, min(300, int(limit)))
        with self.db._lock, self.db._connect() as conn:
            if action_filter:
                rows = conn.execute(
                    "SELECT * FROM audit_trail WHERE action LIKE ? OR detail LIKE ? ORDER BY ts DESC LIMIT ?",
                    (f"%{action_filter}%", f"%{action_filter}%", lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_trail ORDER BY ts DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # 2. TOTP 2FA (Google Authenticator 相容)
    # ------------------------------------------------------------------
    def _load_vault(self) -> tuple:
        stored = self.db.get_service_config("totp_2fa", include_secrets=True) or {}
        enabled_users = stored.get("enabled_users") if isinstance(stored.get("enabled_users"), dict) else {}
        secrets_map = stored.get("secrets_map") if isinstance(stored.get("secrets_map"), dict) else {}
        return dict(enabled_users), dict(secrets_map)

    def _save_vault(self, enabled_users: Dict[str, Any], secrets_map: Dict[str, str]):
        self.db.set_service_config(
            "totp_2fa",
            True,
            {"enabled_users": enabled_users},
            {"secrets_map": secrets_map},
        )

    def is_2fa_enabled(self, username: str) -> bool:
        enabled_users, secrets_map = self._load_vault()
        return bool(enabled_users.get(username) and secrets_map.get(username))

    def get_2fa_status(self, username: str) -> Dict[str, Any]:
        enabled_users, secrets_map = self._load_vault()
        meta = enabled_users.get(username)
        return {
            "username": username,
            "enabled": bool(meta and secrets_map.get(username)),
            "enabled_at": meta.get("enabled_at", "") if isinstance(meta, dict) else "",
        }

    def begin_2fa_setup(self, username: str) -> Dict[str, Any]:
        secret = generate_totp_secret()
        self._pending_secrets[username] = secret
        uri = build_otpauth_uri(username, secret, issuer="RackMaster")
        grouped = " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))
        return {
            "username": username,
            "secret": secret,
            "secret_formatted": grouped,
            "otpauth_uri": uri,
            "note": "請在 Google Authenticator / 1Password 選擇『輸入設定金鑰』並輸入上方密鑰，接著回填 6 位數驗證碼以完成啟用。",
        }

    def confirm_2fa_enable(self, username: str, code: str, ip: str = "") -> Dict[str, Any]:
        secret = self._pending_secrets.get(username)
        if not secret:
            raise ValueError("請先點擊『產生 2FA 設定金鑰』再輸入驗證碼")
        if not verify_totp(secret, code):
            raise ValueError("6 位數動態驗證碼不正確或已過期，請核對手機時間後重試")

        import datetime
        enabled_users, secrets_map = self._load_vault()
        enabled_users[username] = {"enabled_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        secrets_map[username] = secret
        self._save_vault(enabled_users, secrets_map)
        self._pending_secrets.pop(username, None)
        self.record(username, "2fa_enabled", username, "success", "已啟用 TOTP 兩步驟驗證", ip=ip)
        return self.get_2fa_status(username)

    def verify_user_login_code(self, username: str, code: str) -> bool:
        enabled_users, secrets_map = self._load_vault()
        if not enabled_users.get(username):
            return True
        secret = secrets_map.get(username, "")
        return verify_totp(secret, code)

    def disable_2fa(self, username: str, code: str = "", ip: str = "") -> Dict[str, Any]:
        enabled_users, secrets_map = self._load_vault()
        if not enabled_users.get(username):
            return self.get_2fa_status(username)
        secret = secrets_map.get(username, "")
        if secret and code and not verify_totp(secret, code):
            raise ValueError("停用前驗證碼不正確")
        enabled_users.pop(username, None)
        secrets_map.pop(username, None)
        self._save_vault(enabled_users, secrets_map)
        self.record(username, "2fa_disabled", username, "success", "已停用 TOTP 兩步驟驗證", ip=ip)
        return self.get_2fa_status(username)
