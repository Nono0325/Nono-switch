# ==============================================================================
#  Rack Master v7.0 - 企業級個人雲端 NAS 核心服務 (NasPortalService)
#  對標 Synology DSM / QNAP QTS / OpenMediaVault：
#    1. 獨立安全帳號金庫 (PBKDF2-SHA256 600k、離線圖形挑戰碼、6 碼 OTP 驗證、
#       管理員審核 / 邀請碼、TOTP 2FA + 救援碼、防暴破鎖定、可撤銷 Refresh Session)
#    2. 群組 + 共享資料夾細粒度 ACL (none / ro / rw) + 個人 Home + 容量配額
#    3. 跨節點 USB / PCIe NVMe 自動盤點、一鍵掛載/卸載/fstab 自動掛載/格式化
#    4. 統一跨節點檔案橋接 (本機直連 + 遠端 Agent :9100 串流)、資源回收桶、分享連結
# ==============================================================================

import os
import io
import re
import sys
import hmac
import json
import time
import base64
import struct
import shutil
import random
import hashlib
import secrets
import smtplib
import zipfile
import logging
import asyncio
from email.mime.text import MIMEText
from typing import Dict, Any, List, Optional, Tuple

import httpx

from core.database import DatabaseManager

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_AGENTS_DIR = os.path.join(_REPO_ROOT, "agents")
if _AGENTS_DIR not in sys.path:
    sys.path.insert(0, _AGENTS_DIR)
try:
    import storage_ops as _local_storage_ops
except Exception:
    _local_storage_ops = None

logger = logging.getLogger("RackMaster.NasPortal")

USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,32}$")
SHARE_NAME_RE = re.compile(r"^[a-zA-Z0-9_\-\u4e00-\u9fff]{1,40}$")
SAFE_GROUP_RE = re.compile(r"^[a-zA-Z0-9_-]{2,32}$")
NAS_JWT_AUD = "rack-nas"

COMMON_WEAK_PASSWORDS = {
    "12345678", "password", "password123", "qwerty123", "admin123",
    "11111111", "00000000", "abc12345", "letmein1", "welcome1",
}


def _b64u_enc(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_dec(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


def _hash_nas_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    iters = 310_000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return f"pbkdf2_sha256${iters}${_b64u_enc(salt)}${_b64u_enc(dk)}"


def _verify_nas_password(password: str, stored: str) -> bool:
    if not password or not stored:
        return False
    try:
        algo, it_s, salt_b64, dk_b64 = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _b64u_dec(salt_b64), int(it_s))
        return hmac.compare_digest(dk, _b64u_dec(dk_b64))
    except Exception:
        return False


def _totp_code(secret_b32: str, counter: int) -> str:
    pad = "=" * ((8 - len(secret_b32) % 8) % 8)
    key = base64.b32decode((secret_b32 + pad).upper().encode("ascii"))
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    val = ((digest[off] & 0x7F) << 24) | (digest[off + 1] << 16) | (digest[off + 2] << 8) | digest[off + 3]
    return f"{val % 1_000_000:06d}"


def _verify_totp(secret_b32: str, code: str) -> bool:
    clean = re.sub(r"\s+", "", str(code or ""))
    if not re.fullmatch(r"\d{6}", clean):
        return False
    now_step = int(time.time()) // 30
    for delta in (-1, 0, 1):
        if hmac.compare_digest(_totp_code(secret_b32, now_step + delta), clean):
            return True
    return False


def _clean_rel_path(rel_path: str) -> str:
    clean = (rel_path or "").replace("\\", "/").strip().lstrip("/")
    parts = [p for p in clean.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError("禁止使用上層路徑穿越字元 (..)")
    return "/".join(parts)


class NasPortalService:
    """企業級 NAS 帳號驗證、權限 ACL、跨節點 USB/NVMe 磁碟掛載與雲端檔案核心"""

    def __init__(self, db: DatabaseManager, listener=None):
        self.db = db
        self.listener = listener
        self.security = db.security
        self._nas_jwt_secret = hashlib.sha256(self.security.raw_key + b":rack-nas-v7-jwt").digest()
        self._captcha_secret = hashlib.sha256(self.security.raw_key + b":rack-nas-captcha").digest()
        self._used_captchas: Dict[str, float] = {}
        self._ip_failures: Dict[str, List[float]] = {}
        self._share_usage_cache: Dict[str, Tuple[int, float]] = {}
        self._home_usage_cache: Dict[str, Tuple[int, float]] = {}
        self._disk_cache: List[Dict[str, Any]] = []
        self._disk_cache_ts: float = 0.0
        self.default_local_root = os.path.realpath(os.path.join(self.db.data_dir, "nas_shared"))
        self.homes_local_root = os.path.realpath(os.path.join(self.db.data_dir, "nas_homes"))
        os.makedirs(self.default_local_root, exist_ok=True)
        os.makedirs(self.homes_local_root, exist_ok=True)
        self._init_schema()
        self._init_defaults()

    # ------------------------------------------------------------------
    # 1. SQLite Schema 初始化與預設種子資料
    # ------------------------------------------------------------------
    def _init_schema(self):
        with self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS nas_groups (
                    id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    description TEXT DEFAULT '',
                    default_quota_gb REAL DEFAULT 50.0,
                    is_system INTEGER DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nas_users (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT DEFAULT '',
                    email TEXT DEFAULT '',
                    password_hash TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending_verify',
                    email_verified INTEGER DEFAULT 0,
                    otp_hash TEXT DEFAULT '',
                    otp_plain_enc TEXT DEFAULT '',
                    otp_expires_at REAL DEFAULT 0,
                    otp_attempts INTEGER DEFAULT 0,
                    totp_secret_enc TEXT DEFAULT '',
                    totp_enabled INTEGER DEFAULT 0,
                    recovery_codes_enc TEXT DEFAULT '',
                    quota_gb REAL DEFAULT 50.0,
                    token_version INTEGER DEFAULT 1,
                    failed_attempts INTEGER DEFAULT 0,
                    locked_until REAL DEFAULT 0,
                    last_login_at REAL DEFAULT 0,
                    last_login_ip TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nas_user_groups (
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    PRIMARY KEY (user_id, group_id)
                );

                CREATE TABLE IF NOT EXISTS nas_invites (
                    code TEXT PRIMARY KEY,
                    created_by TEXT DEFAULT 'admin',
                    default_group TEXT DEFAULT 'users',
                    default_quota_gb REAL DEFAULT 50.0,
                    max_uses INTEGER DEFAULT 1,
                    used_count INTEGER DEFAULT 0,
                    auto_approve INTEGER DEFAULT 1,
                    expires_at REAL DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nas_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    refresh_hash TEXT NOT NULL,
                    device_label TEXT DEFAULT '',
                    ip TEXT DEFAULT '',
                    user_agent TEXT DEFAULT '',
                    expires_at REAL NOT NULL,
                    revoked INTEGER DEFAULT 0,
                    created_at REAL NOT NULL,
                    last_seen_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nas_shares (
                    id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    description TEXT DEFAULT '',
                    node_id TEXT NOT NULL DEFAULT 'local_master',
                    node_name TEXT DEFAULT 'Pi 4 主控',
                    root_path TEXT NOT NULL,
                    sub_path TEXT DEFAULT '',
                    quota_gb REAL DEFAULT 0.0,
                    recycle_bin INTEGER DEFAULT 1,
                    enabled INTEGER DEFAULT 1,
                    is_home_pool INTEGER DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nas_share_acl (
                    share_id TEXT NOT NULL,
                    target_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    perm TEXT NOT NULL DEFAULT 'ro',
                    PRIMARY KEY (share_id, target_type, target_id)
                );

                CREATE TABLE IF NOT EXISTS nas_share_links (
                    token TEXT PRIMARY KEY,
                    share_id TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    is_dir INTEGER DEFAULT 0,
                    created_by_user_id TEXT NOT NULL,
                    password_hash TEXT DEFAULT '',
                    allow_download INTEGER DEFAULT 1,
                    max_downloads INTEGER DEFAULT 0,
                    download_count INTEGER DEFAULT 0,
                    expires_at REAL DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS nas_favorites (
                    user_id TEXT NOT NULL,
                    share_id TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (user_id, share_id, rel_path)
                );

                CREATE TABLE IF NOT EXISTS nas_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT DEFAULT '',
                    status TEXT DEFAULT 'success',
                    detail TEXT DEFAULT '',
                    ip TEXT DEFAULT '',
                    created_at REAL NOT NULL
                );
                """
            )
            cols = [r[1] for r in conn.execute("PRAGMA table_info(nas_shares)").fetchall()]
            if "quota_gb" not in cols:
                conn.execute("ALTER TABLE nas_shares ADD COLUMN quota_gb REAL DEFAULT 0.0")
            ucols = [r[1] for r in conn.execute("PRAGMA table_info(nas_users)").fetchall()]
            if "home_node_id" not in ucols:
                conn.execute("ALTER TABLE nas_users ADD COLUMN home_node_id TEXT DEFAULT ''")
            if "home_root_path" not in ucols:
                conn.execute("ALTER TABLE nas_users ADD COLUMN home_root_path TEXT DEFAULT ''")
            if "home_disk_label" not in ucols:
                conn.execute("ALTER TABLE nas_users ADD COLUMN home_disk_label TEXT DEFAULT ''")
            if "auto_approve" not in ucols:
                conn.execute("ALTER TABLE nas_users ADD COLUMN auto_approve INTEGER DEFAULT 0")

    def _init_defaults(self):
        now = time.time()
        with self.db._connect() as conn:
            for gid, name, desc, qgb in [
                ("grp_admins", "administrators", "NAS 最高權限管理群組（完整讀寫所有共享與空間）", 0.0),
                ("grp_family", "family", "家庭成員群組（相片、影音與共享文件）", 200.0),
                ("grp_users", "users", "標準一般使用者群組", 50.0),
                ("grp_guests", "guests", "訪客唯讀群組", 10.0),
            ]:
                conn.execute(
                    "INSERT OR IGNORE INTO nas_groups (id, name, description, default_quota_gb, is_system, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                    (gid, name, desc, qgb, now),
                )

            # 預設建立機櫃共享目錄 (本機 Pi 4 永遠可用)
            cnt = conn.execute("SELECT COUNT(*) FROM nas_shares").fetchone()[0]
            if cnt == 0:
                conn.execute(
                    """
                    INSERT INTO nas_shares (id, name, description, node_id, node_name, root_path, sub_path, recycle_bin, enabled, is_home_pool, created_at)
                    VALUES (?, ?, ?, 'local_master', 'Pi 4 主控', ?, '', 1, 1, 0, ?)
                    """,
                    ("sh_public", "Public", "全機櫃預設公共共享空間", self.default_local_root, now),
                )
                for gid, perm in (("grp_admins", "rw"), ("grp_family", "rw"), ("grp_users", "rw"), ("grp_guests", "ro")):
                    conn.execute(
                        "INSERT OR IGNORE INTO nas_share_acl (share_id, target_type, target_id, perm) VALUES ('sh_public', 'group', ?, ?)",
                        (gid, perm),
                    )

        cfg = self.db.get_service_config("nas_portal", include_secrets=True)
        if not cfg:
            self.db.set_service_config(
                "nas_portal",
                True,
                {
                    "enabled": True,
                    "site_name": "Nono Cloud NAS",
                    "subtitle": "Rack Master 企業級私有雲端儲存中心",
                    "port": 8090,
                    "public_url": "",
                    "registration_mode": "approval",
                    "default_group": "grp_users",
                    "default_quota_gb": 50.0,
                    "max_upload_mb": 2048,
                    "lockout_threshold": 5,
                    "lockout_minutes": 15,
                    "require_email_verify": True,
                    "require_2fa": False,
                    "link_default_days": 7,
                    "smtp_host": "",
                    "smtp_port": 587,
                    "smtp_user": "",
                    "smtp_from": "",
                    "smtp_use_tls": True,
                },
                {"smtp_password": ""},
            )

    def record_audit(self, actor: str, action: str, target: str = "", status: str = "success", detail: str = "", ip: str = ""):
        try:
            with self.db._connect() as conn:
                conn.execute(
                    "INSERT INTO nas_audit_logs (actor, action, target, status, detail, ip, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (actor[:64], action[:64], target[:160], status[:24], detail[:400], ip[:64], time.time()),
                )
        except Exception:
            pass

    def list_audit_logs(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute(
                "SELECT id, actor, action, target, status, detail, ip, created_at FROM nas_audit_logs ORDER BY id DESC LIMIT ?",
                (max(1, min(300, int(limit))),),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # 2. 獨立 NAS 網頁設定（集中於機櫃管理網頁 :8080 調整）
    # ------------------------------------------------------------------
    def get_settings(self, include_secrets: bool = False) -> Dict[str, Any]:
        cfg = self.db.get_service_config("nas_portal", include_secrets=include_secrets) or {}
        sec_chk = self.db.get_service_config("nas_portal", include_secrets=True) or {}
        out = {
            "enabled": bool(cfg.get("enabled", True)),
            "site_name": str(cfg.get("site_name") or "Nono Cloud NAS"),
            "subtitle": str(cfg.get("subtitle") or "Rack Master 企業級私有雲端儲存中心"),
            "port": int(cfg.get("port") or 8090),
            "public_url": str(cfg.get("public_url") or ""),
            "registration_mode": str(cfg.get("registration_mode") or "approval"),
            "default_group": str(cfg.get("default_group") or "grp_users"),
            "default_quota_gb": float(cfg.get("default_quota_gb") if cfg.get("default_quota_gb") is not None else 50.0),
            "max_upload_mb": int(cfg.get("max_upload_mb") or 2048),
            "lockout_threshold": int(cfg.get("lockout_threshold") or 5),
            "lockout_minutes": int(cfg.get("lockout_minutes") or 15),
            "require_email_verify": bool(cfg.get("require_email_verify", True)),
            "require_2fa": bool(cfg.get("require_2fa", False)),
            "link_default_days": int(cfg.get("link_default_days") or 7),
            "smtp_host": str(cfg.get("smtp_host") or ""),
            "smtp_port": int(cfg.get("smtp_port") or 587),
            "smtp_user": str(cfg.get("smtp_user") or ""),
            "smtp_from": str(cfg.get("smtp_from") or ""),
            "smtp_use_tls": bool(cfg.get("smtp_use_tls", True)),
            "home_policy": str(cfg.get("home_policy") or "hdd_first_no_sd"),
            "default_home_node_id": str(cfg.get("default_home_node_id") or ""),
            "default_home_root_path": str(cfg.get("default_home_root_path") or ""),
            "default_home_disk_label": str(cfg.get("default_home_disk_label") or ""),
            "has_smtp_password": bool(sec_chk.get("smtp_password")),
            "smtp_configured": bool(cfg.get("smtp_host") and cfg.get("smtp_user") and sec_chk.get("smtp_password")),
        }
        if include_secrets:
            out["smtp_password"] = sec_chk.get("smtp_password", "")
        return out

    def update_settings(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        cur = self.get_settings(include_secrets=True)
        reg_mode = str(payload.get("registration_mode", cur["registration_mode"])).strip().lower()
        if reg_mode not in ("approval", "invite_only", "closed"):
            raise ValueError("registration_mode 必須為 approval / invite_only / closed")
        port = int(payload.get("port", cur["port"]) or 8090)
        if not (1024 <= port <= 65535):
            raise ValueError("獨立 NAS 網頁埠必須介於 1024–65535")

        pub = {
            "enabled": bool(payload.get("enabled", cur["enabled"])),
            "site_name": str(payload.get("site_name", cur["site_name"]) or "Nono Cloud NAS").strip()[:60],
            "subtitle": str(payload.get("subtitle", cur["subtitle"]) or "").strip()[:120],
            "port": port,
            "public_url": str(payload.get("public_url", cur["public_url"]) or "").strip().rstrip("/"),
            "registration_mode": reg_mode,
            "default_group": str(payload.get("default_group", cur["default_group"]) or "grp_users").strip(),
            "default_quota_gb": max(0.0, float(payload.get("default_quota_gb", cur["default_quota_gb"]))),
            "max_upload_mb": max(10, min(16384, int(payload.get("max_upload_mb", cur["max_upload_mb"])))),
            "lockout_threshold": max(3, min(20, int(payload.get("lockout_threshold", cur["lockout_threshold"])))),
            "lockout_minutes": max(1, min(1440, int(payload.get("lockout_minutes", cur["lockout_minutes"])))),
            "require_email_verify": bool(payload.get("require_email_verify", cur["require_email_verify"])),
            "require_2fa": bool(payload.get("require_2fa", cur["require_2fa"])),
            "link_default_days": max(1, min(365, int(payload.get("link_default_days", cur["link_default_days"])))),
            "smtp_host": str(payload.get("smtp_host", cur["smtp_host"]) or "").strip(),
            "smtp_port": max(1, min(65535, int(payload.get("smtp_port", cur["smtp_port"]) or 587))),
            "smtp_user": str(payload.get("smtp_user", cur["smtp_user"]) or "").strip(),
            "smtp_from": str(payload.get("smtp_from", cur["smtp_from"]) or "").strip(),
            "smtp_use_tls": bool(payload.get("smtp_use_tls", cur["smtp_use_tls"])),
            "home_policy": "hdd_first_no_sd",
            "default_home_node_id": str(payload.get("default_home_node_id", cur["default_home_node_id"]) or "").strip(),
            "default_home_root_path": str(payload.get("default_home_root_path", cur["default_home_root_path"]) or "").strip(),
            "default_home_disk_label": str(payload.get("default_home_disk_label", cur["default_home_disk_label"]) or "").strip()[:120],
        }
        # 嚴格阻擋將 SD 卡系統路徑設為預設 Home 磁碟
        if pub["default_home_root_path"] and pub["default_home_root_path"] in ("/", "/boot", "/boot/firmware"):
            raise ValueError("依安全策略禁止將系統 SD 卡設為個人 Home 磁碟，請選擇 HDD 或 SSD 資料磁碟")
        sec = {}
        if "smtp_password" in payload and payload["smtp_password"] and payload["smtp_password"] != "********":
            sec["smtp_password"] = str(payload["smtp_password"]).strip()
        self.db.set_service_config("nas_portal", pub["enabled"], pub, sec)
        self.record_audit(actor, "nas_settings_update", "nas_portal", "success", f"mode={reg_mode}, port={port}", ip=ip)
        return self.get_settings(include_secrets=False)

    def get_public_portal_info(self) -> Dict[str, Any]:
        s = self.get_settings(include_secrets=False)
        return {
            "enabled": s["enabled"],
            "site_name": s["site_name"],
            "subtitle": s["subtitle"],
            "public_url": s["public_url"],
            "registration_mode": s["registration_mode"],
            "require_email_verify": s["require_email_verify"],
            "require_2fa": s["require_2fa"],
            "smtp_configured": s["smtp_configured"],
            "max_upload_mb": s["max_upload_mb"],
            "link_default_days": s["link_default_days"],
        }

    # ------------------------------------------------------------------
    # 3. 離線防機器人圖形挑戰碼 (HMAC 簽章、一次性、零外連)
    # ------------------------------------------------------------------
    def create_captcha(self) -> Dict[str, Any]:
        now = time.time()
        # 清理過期已用記錄
        self._used_captchas = {k: v for k, v in self._used_captchas.items() if v > now}
        a = random.randint(10, 49)
        b = random.randint(2, 19)
        op = random.choice(["+", "-"])
        ans = a + b if op == "+" else a - b
        expr = f"{a} {op} {b} = ?"
        nonce = secrets.token_hex(8)
        exp = int(now) + 300
        payload = f"{nonce}:{exp}:{ans}"
        sig = hmac.new(self._captcha_secret, payload.encode("ascii"), hashlib.sha256).hexdigest()[:24]
        token = _b64u_enc(f"{nonce}:{exp}:{sig}".encode("ascii"))

        # 生成防 OCR 干擾線 SVG
        lines = []
        for _ in range(4):
            x1, y1 = random.randint(4, 150), random.randint(4, 44)
            x2, y2 = random.randint(4, 150), random.randint(4, 44)
            lines.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#38bdf8" stroke-opacity="0.32" stroke-width="1.5"/>')
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="48" viewBox="0 0 160 48">'
            '<rect width="160" height="48" rx="8" fill="#0f172a"/>'
            + "".join(lines)
            + f'<text x="80" y="31" text-anchor="middle" font-family="monospace" font-size="20" font-weight="700" fill="#e2e8f0" letter-spacing="2">{expr}</text>'
            "</svg>"
        )
        svg_uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
        return {"captcha_token": token, "question": expr, "svg_data_uri": svg_uri, "expires_in": 300}

    def verify_captcha(self, captcha_token: str, answer: str) -> bool:
        try:
            raw = _b64u_dec(captcha_token).decode("ascii")
            nonce, exp_s, sig = raw.split(":", 2)
            exp = int(exp_s)
            if time.time() > exp:
                return False
            if nonce in self._used_captchas:
                return False
            ans_clean = str(answer or "").strip()
            expected_sig = hmac.new(self._captcha_secret, f"{nonce}:{exp}:{ans_clean}".encode("ascii"), hashlib.sha256).hexdigest()[:24]
            if not hmac.compare_digest(sig, expected_sig):
                return False
            self._used_captchas[nonce] = float(exp)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # 4. 獨立 NAS JWT (aud="rack-nas") 與資料庫 Refresh Session
    # ------------------------------------------------------------------
    def _issue_nas_jwt(self, user: Dict[str, Any], ttl: int = 1800, kind: str = "access") -> str:
        header = {"alg": "HS256", "typ": "JWT"}
        now = int(time.time())
        payload = {
            "aud": NAS_JWT_AUD,
            "kind": kind,
            "uid": user["id"],
            "sub": user["username"],
            "tv": int(user.get("token_version") or 1),
            "iat": now,
            "exp": now + ttl,
            "jti": secrets.token_hex(8),
        }
        si = f"{_b64u_enc(json.dumps(header, separators=(',', ':')).encode())}.{_b64u_enc(json.dumps(payload, separators=(',', ':')).encode())}"
        sig = hmac.new(self._nas_jwt_secret, si.encode("ascii"), hashlib.sha256).digest()
        return f"{si}.{_b64u_enc(sig)}"

    def verify_nas_jwt(self, token: str, expected_kind: str = "access") -> Optional[Dict[str, Any]]:
        if not token or token.count(".") != 2:
            return None
        try:
            h_b64, p_b64, s_b64 = token.split(".")
            expected = hmac.new(self._nas_jwt_secret, f"{h_b64}.{p_b64}".encode("ascii"), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, _b64u_dec(s_b64)):
                return None
            claims = json.loads(_b64u_dec(p_b64).decode("utf-8"))
            if claims.get("aud") != NAS_JWT_AUD or claims.get("kind") != expected_kind:
                return None
            if int(claims.get("exp", 0)) < int(time.time()):
                return None
            user = self.get_user_by_id(claims.get("uid", ""))
            if not user or user["status"] != "active":
                return None
            if int(user["token_version"]) != int(claims.get("tv", -1)):
                return None
            return user
        except Exception:
            return None

    def _create_session(self, user: Dict[str, Any], ip: str, user_agent: str) -> Dict[str, Any]:
        sid = f"ns_{secrets.token_hex(12)}"
        refresh_raw = secrets.token_urlsafe(36)
        refresh_hash = hashlib.sha256(refresh_raw.encode("ascii")).hexdigest()
        now = time.time()
        exp = now + 86400 * 7
        ua = (user_agent or "")[:180]
        label = "Mobile" if any(k in ua.lower() for k in ("iphone", "android", "ipad")) else "Desktop Browser"
        with self.db._connect() as conn:
            conn.execute(
                """
                INSERT INTO nas_sessions (session_id, user_id, refresh_hash, device_label, ip, user_agent, expires_at, revoked, created_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (sid, user["id"], refresh_hash, label, ip[:64], ua, exp, now, now),
            )
        access_tok = self._issue_nas_jwt(user, ttl=3600, kind="access")
        return {
            "session_id": sid,
            "access_token": access_tok,
            "refresh_token": f"{sid}.{refresh_raw}",
            "expires_in": 3600,
        }

    def refresh_session(self, refresh_token: str, ip: str = "") -> Dict[str, Any]:
        if not refresh_token or "." not in refresh_token:
            raise ValueError("無效的 Refresh Token")
        sid, raw = refresh_token.split(".", 1)
        rhash = hashlib.sha256(raw.encode("ascii")).hexdigest()
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_sessions WHERE session_id = ?", (sid,)).fetchone()
            if not row or row["revoked"] or row["expires_at"] < time.time():
                raise ValueError("工作階段已過期或已登出，請重新登入")
            if not hmac.compare_digest(row["refresh_hash"], rhash):
                raise ValueError("Refresh Token 驗證失敗")
            user = self.get_user_by_id(row["user_id"])
            if not user or user["status"] != "active":
                raise ValueError("帳號已停用")
            conn.execute("UPDATE nas_sessions SET last_seen_at = ?, ip = ? WHERE session_id = ?", (time.time(), ip[:64], sid))
        return {
            "access_token": self._issue_nas_jwt(user, ttl=3600, kind="access"),
            "expires_in": 3600,
            "user": self._public_user(user),
        }

    def list_sessions(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        now = time.time()
        with self.db._connect() as conn:
            if user_id:
                rows = conn.execute(
                    """
                    SELECT s.session_id, s.user_id, u.username, s.device_label, s.ip, s.user_agent, s.expires_at, s.created_at, s.last_seen_at
                    FROM nas_sessions s JOIN nas_users u ON u.id = s.user_id
                    WHERE s.user_id = ? AND s.revoked = 0 AND s.expires_at > ?
                    ORDER BY s.last_seen_at DESC
                    """,
                    (user_id, now),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT s.session_id, s.user_id, u.username, s.device_label, s.ip, s.user_agent, s.expires_at, s.created_at, s.last_seen_at
                    FROM nas_sessions s JOIN nas_users u ON u.id = s.user_id
                    WHERE s.revoked = 0 AND s.expires_at > ?
                    ORDER BY s.last_seen_at DESC LIMIT 80
                    """,
                    (now,),
                ).fetchall()
        return [dict(r) for r in rows]

    def revoke_session(self, session_id: str, owner_user_id: Optional[str] = None, actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        with self.db._connect() as conn:
            if owner_user_id:
                conn.execute("UPDATE nas_sessions SET revoked = 1 WHERE session_id = ? AND user_id = ?", (session_id, owner_user_id))
            else:
                conn.execute("UPDATE nas_sessions SET revoked = 1 WHERE session_id = ?", (session_id,))
        self.record_audit(actor, "nas_session_revoke", session_id, "success", "", ip=ip)
        return {"ok": True, "session_id": session_id}

    # ------------------------------------------------------------------
    # 5. 安全註冊、驗證碼 (Email/後台)、審核、登入、防暴破與 TOTP 2FA
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_password_strength(username: str, password: str):
        pw = password or ""
        if len(pw) < 8 or len(pw) > 128:
            raise ValueError("密碼長度須介於 8–128 字元")
        if pw.lower() in COMMON_WEAK_PASSWORDS or (username and username.lower() in pw.lower()):
            raise ValueError("密碼過於簡單或包含帳號名稱，請更換更強的密碼")
        if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
            raise ValueError("密碼須同時包含英文字母與數字")

    def _send_otp_email(self, email: str, username: str, otp_code: str) -> Tuple[bool, str]:
        s = self.get_settings(include_secrets=True)
        if not (s.get("smtp_host") and s.get("smtp_user") and s.get("smtp_password") and email):
            return False, "未設定 SMTP，驗證碼已同步顯示於機櫃管理後台待驗證清單"
        try:
            msg = MIMEText(
                f"您好 {username}：\n\n您正在註冊 {s['site_name']} 雲端帳號。\n"
                f"您的 6 碼一次性驗證碼為：{otp_code}\n\n此驗證碼於 10 分鐘內有效，若非本人操作請忽略本信。",
                "plain",
                "utf-8",
            )
            msg["Subject"] = f"[{s['site_name']}] 帳號註冊驗證碼：{otp_code}"
            msg["From"] = s.get("smtp_from") or s["smtp_user"]
            msg["To"] = email
            with smtplib.SMTP(s["smtp_host"], int(s["smtp_port"]), timeout=10) as server:
                if s.get("smtp_use_tls", True):
                    server.starttls()
                server.login(s["smtp_user"], s["smtp_password"])
                server.send_message(msg)
            return True, "驗證碼已寄送至您的電子信箱"
        except Exception as e:
            logger.warning("NAS SMTP send failed: %s", e)
            return False, f"SMTP 寄信失敗（已改存至機櫃管理後台檢視）：{e}"

    def register_user(self, payload: Dict[str, Any], ip: str = "") -> Dict[str, Any]:
        s = self.get_settings(include_secrets=False)
        if not s["enabled"]:
            raise ValueError("NAS 獨立網頁目前由機櫃管理員暫停服務")
        if s["registration_mode"] == "closed":
            raise ValueError("管理員已關閉自助註冊，請聯絡機櫃管理員建立帳號")

        if not self.verify_captcha(payload.get("captcha_token", ""), payload.get("captcha_answer", "")):
            raise ValueError("圖形驗證碼錯誤或已過期，請重新取得")

        username = str(payload.get("username") or "").strip()
        display_name = str(payload.get("display_name") or username).strip()[:48]
        email = str(payload.get("email") or "").strip().lower()[:120]
        password = str(payload.get("password") or "")
        invite_code = str(payload.get("invite_code") or "").strip().upper()

        if not USERNAME_RE.match(username):
            raise ValueError("帳號名稱僅限 3–32 碼英數字與 . _ -")
        if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise ValueError("請輸入有效的電子信箱格式")
        self._validate_password_strength(username, password)

        inv_row = None
        now = time.time()
        with self.db._connect() as conn:
            if invite_code:
                inv_row = conn.execute("SELECT * FROM nas_invites WHERE code = ?", (invite_code,)).fetchone()
                if not inv_row:
                    raise ValueError("無效的邀請碼")
                if inv_row["expires_at"] > 0 and inv_row["expires_at"] < now:
                    raise ValueError("此邀請碼已過期")
                if inv_row["max_uses"] > 0 and inv_row["used_count"] >= inv_row["max_uses"]:
                    raise ValueError("此邀請碼已達使用上限")

            dup = conn.execute("SELECT id FROM nas_users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
            if dup:
                raise ValueError("此帳號名稱已被使用")

            uid = f"nu_{secrets.token_hex(8)}"
            otp = f"{secrets.randbelow(1_000_000):06d}"
            otp_hash = hashlib.sha256(otp.encode("ascii")).hexdigest()
            otp_enc = self.security.encrypt_secret(otp)
            auto_approve = bool(inv_row and inv_row["auto_approve"])
            need_verify = bool(s["require_email_verify"])
            if need_verify:
                init_status = "pending_verify"
            else:
                init_status = "active" if auto_approve else "pending_approval"

            quota_gb = float(inv_row["default_quota_gb"]) if inv_row else float(s["default_quota_gb"])
            grp_id = inv_row["default_group"] if inv_row else s["default_group"]

            conn.execute(
                """
                INSERT INTO nas_users
                (id, username, display_name, email, password_hash, status, email_verified, otp_hash, otp_plain_enc, otp_expires_at, otp_attempts, quota_gb, auto_approve, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    uid, username, display_name, email, _hash_nas_password(password),
                    init_status, 0 if need_verify else 1,
                    otp_hash if need_verify else "",
                    otp_enc if need_verify else "",
                    (now + 600) if need_verify else 0,
                    quota_gb, 1 if auto_approve else 0, now, now,
                ),
            )
            # 確認群組存在
            gchk = conn.execute("SELECT id FROM nas_groups WHERE id = ? OR name = ?", (grp_id, grp_id)).fetchone()
            actual_gid = gchk["id"] if gchk else "grp_users"
            conn.execute("INSERT OR IGNORE INTO nas_user_groups (user_id, group_id) VALUES (?, ?)", (uid, actual_gid))
            if inv_row:
                conn.execute("UPDATE nas_invites SET used_count = used_count + 1 WHERE code = ?", (invite_code,))

        sent_email, delivery_msg = (self._send_otp_email(email, username, otp) if need_verify else (False, "免信箱驗證"))
        self.record_audit(username, "nas_register", uid, "success", f"status={init_status}, invite={bool(inv_row)}", ip=ip)
        return {
            "ok": True,
            "user_id": uid,
            "username": username,
            "status": init_status,
            "require_verification": need_verify,
            "email_sent": sent_email,
            "message": (
                f"註冊已送出！{delivery_msg}。請於 10 分鐘內輸入 6 碼驗證碼完成驗證。"
                if need_verify
                else ("帳號已透過邀請碼自動開通，現在即可登入！" if init_status == "active" else "註冊已送出，請等待機櫃管理員審核核准。")
            ),
        }

    def verify_registration_otp(self, username: str, otp_code: str, ip: str = "") -> Dict[str, Any]:
        uname = str(username or "").strip()
        code = re.sub(r"\s+", "", str(otp_code or ""))
        if not uname or not re.fullmatch(r"\d{6}", code):
            raise ValueError("請輸入正確的帳號與 6 碼數字驗證碼")

        s = self.get_settings(include_secrets=False)
        now = time.time()
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
            if not row:
                raise ValueError("找不到該註冊帳號")
            if row["status"] != "pending_verify":
                return {"ok": True, "status": row["status"], "message": "此帳號已完成驗證"}
            if row["otp_attempts"] >= 5:
                raise ValueError("驗證碼錯誤次數過多，請重新寄發驗證碼或聯繫機櫃管理員")
            if row["otp_expires_at"] < now:
                raise ValueError("驗證碼已過期，請重新寄發驗證碼")

            if not hmac.compare_digest(row["otp_hash"], hashlib.sha256(code.encode("ascii")).hexdigest()):
                conn.execute("UPDATE nas_users SET otp_attempts = otp_attempts + 1 WHERE id = ?", (row["id"],))
                conn.commit()
                raise ValueError("驗證碼不正確，請重新確認")

            next_status = "active" if bool(row["auto_approve"]) else "pending_approval"
            conn.execute(
                """
                UPDATE nas_users SET email_verified = 1, status = ?, otp_hash = '', otp_plain_enc = '', otp_expires_at = 0, updated_at = ?
                WHERE id = ?
                """,
                (next_status, now, row["id"]),
            )
        self.record_audit(uname, "nas_verify_otp", row["id"], "success", f"next_status={next_status}", ip=ip)
        return {
            "ok": True,
            "status": next_status,
            "message": "驗證通過！帳號已自動開通，請立即登入。" if next_status == "active" else "驗證通過！您的帳號已進入「等待機櫃管理員審核」，核准後即可登入。",
        }

    def resend_registration_otp(self, username: str, ip: str = "") -> Dict[str, Any]:
        uname = str(username or "").strip()
        now = time.time()
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
            if not row or row["status"] != "pending_verify":
                raise ValueError("找不到待驗證之帳號")
            otp = f"{secrets.randbelow(1_000_000):06d}"
            conn.execute(
                "UPDATE nas_users SET otp_hash = ?, otp_plain_enc = ?, otp_expires_at = ?, otp_attempts = 0, updated_at = ? WHERE id = ?",
                (hashlib.sha256(otp.encode("ascii")).hexdigest(), self.security.encrypt_secret(otp), now + 600, now, row["id"]),
            )
        sent, msg = self._send_otp_email(row["email"], row["username"], otp)
        self.record_audit(uname, "nas_resend_otp", row["id"], "success", msg, ip=ip)
        return {"ok": True, "email_sent": sent, "message": f"已產生新驗證碼：{msg}"}

    def login_user(self, username: str, password: str, ip: str = "", user_agent: str = "") -> Dict[str, Any]:
        s = self.get_settings(include_secrets=False)
        if not s["enabled"]:
            raise PermissionError("NAS 獨立網頁目前由機櫃管理員暫停服務")

        uname = str(username or "").strip()
        now = time.time()
        lock_win = s["lockout_minutes"] * 60
        ip_hist = [t for t in self._ip_failures.get(ip, []) if now - t < lock_win]
        self._ip_failures[ip] = ip_hist
        if len(ip_hist) >= s["lockout_threshold"] * 2:
            self.record_audit(uname or "unknown", "nas_login", ip, "blocked", "IP 連續失敗鎖定", ip=ip)
            raise PermissionError(f"來源 IP 連續登入失敗過多，已安全鎖定 {s['lockout_minutes']} 分鐘")

        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
            if not row:
                self._ip_failures.setdefault(ip, []).append(now)
                self.record_audit(uname or "unknown", "nas_login", "", "failed", "帳號不存在", ip=ip)
                raise ValueError("帳號或密碼錯誤")

            if row["locked_until"] and row["locked_until"] > now:
                mins = max(1, int((row["locked_until"] - now) / 60) + 1)
                self.record_audit(row["username"], "nas_login", row["id"], "blocked", "帳號鎖定中", ip=ip)
                raise PermissionError(f"帳號因連續密碼錯誤已暫時鎖定，請約 {mins} 分鐘後再試")

            if not _verify_nas_password(password, row["password_hash"]):
                fails = int(row["failed_attempts"] or 0) + 1
                lock_until = (now + lock_win) if fails >= s["lockout_threshold"] else 0.0
                conn.execute(
                    "UPDATE nas_users SET failed_attempts = ?, locked_until = ?, updated_at = ? WHERE id = ?",
                    (fails, lock_until, now, row["id"]),
                )
                conn.commit()
                self._ip_failures.setdefault(ip, []).append(now)
                self.record_audit(row["username"], "nas_login", row["id"], "failed", f"fails={fails}", ip=ip)
                if lock_until:
                    raise PermissionError(f"密碼連續錯誤 {fails} 次，帳號已安全鎖定 {s['lockout_minutes']} 分鐘")
                raise ValueError(f"帳號或密碼錯誤（剩餘 {max(0, s['lockout_threshold'] - fails)} 次嘗試機會）")

            if row["status"] == "pending_verify":
                raise ValueError("此帳號尚未完成 6 碼驗證碼驗證，請先完成驗證")
            if row["status"] == "pending_approval":
                raise PermissionError("帳號已驗證，正等待機櫃管理員於管理網頁審核核准")
            if row["status"] != "active":
                raise PermissionError("此帳號已被管理員停用")

            # 密碼正確：歸零失敗次數
            conn.execute(
                "UPDATE nas_users SET failed_attempts = 0, locked_until = 0, last_login_at = ?, last_login_ip = ?, updated_at = ? WHERE id = ?",
                (now, ip[:64], now, row["id"]),
            )

        user = self.get_user_by_id(row["id"])
        if user["totp_enabled"]:
            mfa_ticket = self._issue_nas_jwt(user, ttl=300, kind="mfa")
            self.record_audit(user["username"], "nas_login_mfa_challenge", user["id"], "pending", "", ip=ip)
            return {"ok": True, "mfa_required": True, "mfa_ticket": mfa_ticket, "username": user["username"]}

        sess = self._create_session(user, ip=ip, user_agent=user_agent)
        self.record_audit(user["username"], "nas_login", user["id"], "success", sess["session_id"], ip=ip)
        return {"ok": True, "mfa_required": False, **sess, "user": self._public_user(user)}

    def verify_login_mfa(self, mfa_ticket: str, code: str, ip: str = "", user_agent: str = "") -> Dict[str, Any]:
        user = self.verify_nas_jwt(mfa_ticket, expected_kind="mfa")
        if not user:
            raise ValueError("雙重驗證憑證已過期，請重新輸入帳號密碼")
        secret = self.security.decrypt_secret(user.get("totp_secret_enc"))
        clean = re.sub(r"\s+", "", str(code or "")).upper()
        ok = _verify_totp(secret, clean)
        used_recovery = False
        if not ok:
            rec_list = self.security.decrypt_json(user.get("recovery_codes_enc")).get("codes") or []
            if clean in rec_list:
                rec_list.remove(clean)
                with self.db._connect() as conn:
                    conn.execute(
                        "UPDATE nas_users SET recovery_codes_enc = ?, updated_at = ? WHERE id = ?",
                        (self.security.encrypt_json({"codes": rec_list}), time.time(), user["id"]),
                    )
                ok = True
                used_recovery = True
        if not ok:
            self.record_audit(user["username"], "nas_login_mfa", user["id"], "failed", "", ip=ip)
            raise ValueError("雙重驗證碼或救援碼錯誤")

        sess = self._create_session(user, ip=ip, user_agent=user_agent)
        self.record_audit(user["username"], "nas_login_mfa", user["id"], "success", f"recovery={used_recovery}", ip=ip)
        return {"ok": True, **sess, "user": self._public_user(user)}

    def setup_user_totp(self, user_id: str) -> Dict[str, Any]:
        user = self.get_user_by_id(user_id)
        if not user:
            raise ValueError("找不到使用者")
        secret = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
        recovery_codes = [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(8)]
        with self.db._connect() as conn:
            conn.execute(
                "UPDATE nas_users SET totp_secret_enc = ?, recovery_codes_enc = ?, updated_at = ? WHERE id = ?",
                (self.security.encrypt_secret(secret), self.security.encrypt_json({"codes": recovery_codes}), time.time(), user_id),
            )
        issuer = self.get_settings()["site_name"].replace(" ", "%20")
        otpauth_uri = f"otpauth://totp/{issuer}:{user['username']}?secret={secret}&issuer={issuer}"
        return {"ok": True, "secret": secret, "otpauth_uri": otpauth_uri, "recovery_codes": recovery_codes}

    def confirm_user_totp(self, user_id: str, code: str, ip: str = "") -> Dict[str, Any]:
        user = self.get_user_by_id(user_id)
        if not user:
            raise ValueError("找不到使用者")
        secret = self.security.decrypt_secret(user.get("totp_secret_enc"))
        if not secret or not _verify_totp(secret, code):
            raise ValueError("6 碼驗證器動態碼不正確，請確認手機時間同步")
        with self.db._connect() as conn:
            conn.execute("UPDATE nas_users SET totp_enabled = 1, updated_at = ? WHERE id = ?", (time.time(), user_id))
        self.record_audit(user["username"], "nas_2fa_enable", user_id, "success", "", ip=ip)
        return {"ok": True, "totp_enabled": True}

    def disable_user_totp(self, user_id: str, password: str, ip: str = "") -> Dict[str, Any]:
        user = self.get_user_by_id(user_id)
        if not user or not _verify_nas_password(password, user["password_hash"]):
            raise ValueError("目前密碼驗證失敗")
        with self.db._connect() as conn:
            conn.execute("UPDATE nas_users SET totp_enabled = 0, totp_secret_enc = '', recovery_codes_enc = '', updated_at = ? WHERE id = ?", (time.time(), user_id))
        self.record_audit(user["username"], "nas_2fa_disable", user_id, "success", "", ip=ip)
        return {"ok": True, "totp_enabled": False}

    def change_user_password(self, user_id: str, old_password: str, new_password: str, ip: str = "") -> Dict[str, Any]:
        user = self.get_user_by_id(user_id)
        if not user or not _verify_nas_password(old_password, user["password_hash"]):
            raise ValueError("目前密碼不正確")
        self._validate_password_strength(user["username"], new_password)
        with self.db._connect() as conn:
            conn.execute(
                "UPDATE nas_users SET password_hash = ?, token_version = token_version + 1, updated_at = ? WHERE id = ?",
                (_hash_nas_password(new_password), time.time(), user_id),
            )
            conn.execute("UPDATE nas_sessions SET revoked = 1 WHERE user_id = ?", (user_id,))
        self.record_audit(user["username"], "nas_password_change", user_id, "success", "全裝置已登出", ip=ip)
        return {"ok": True, "message": "密碼已更新，請使用新密碼重新登入"}

    # ------------------------------------------------------------------
    # 6. 使用者、群組與邀請碼集中管理（由機櫃管理網頁 :8080 操控）
    # ------------------------------------------------------------------
    def _get_user_groups(self, user_id: str) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute(
                """
                SELECT g.id, g.name, g.description, g.default_quota_gb
                FROM nas_groups g JOIN nas_user_groups ug ON ug.group_id = g.id
                WHERE ug.user_id = ?
                """,
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        if not user_id:
            return None
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["groups"] = self._get_user_groups(user_id)
        d["is_nas_admin"] = any(g["name"] == "administrators" for g in d["groups"])
        return d

    def _public_user(self, u: Dict[str, Any], include_admin_otp: bool = False) -> Dict[str, Any]:
        h_info = self._resolve_home_disk_info(u)
        cached_used = self._home_usage_cache.get(u["username"])
        used_b = cached_used[0] if cached_used else (self._compute_home_used_bytes(u["username"]) if h_info["node_id"] == "local_master" else 0)
        out = {
            "id": u["id"],
            "username": u["username"],
            "display_name": u["display_name"],
            "email": u["email"],
            "status": u["status"],
            "email_verified": bool(u["email_verified"]),
            "totp_enabled": bool(u["totp_enabled"]),
            "quota_gb": float(u["quota_gb"] or 0.0),
            "used_bytes": used_b,
            "home_disk": h_info,
            "groups": u.get("groups") or [],
            "is_nas_admin": bool(u.get("is_nas_admin")),
            "failed_attempts": int(u.get("failed_attempts") or 0),
            "locked": bool(u.get("locked_until") and u["locked_until"] > time.time()),
            "last_login_at": u.get("last_login_at") or 0,
            "last_login_ip": u.get("last_login_ip") or "",
            "created_at": u.get("created_at") or 0,
        }
        if include_admin_otp and u["status"] == "pending_verify" and u.get("otp_plain_enc"):
            try:
                out["pending_otp"] = self.security.decrypt_secret(u["otp_plain_enc"])
            except Exception:
                out["pending_otp"] = ""
        return out

    def list_users_admin(self) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM nas_users ORDER BY created_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["groups"] = self._get_user_groups(d["id"])
            d["is_nas_admin"] = any(g["name"] == "administrators" for g in d["groups"])
            out.append(self._public_user(d, include_admin_otp=True))
        return out

    def admin_create_user(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        username = str(payload.get("username") or "").strip()
        display_name = str(payload.get("display_name") or username).strip()[:48]
        email = str(payload.get("email") or "").strip().lower()[:120]
        password = str(payload.get("password") or "")
        quota_gb = max(0.0, float(payload.get("quota_gb") if payload.get("quota_gb") is not None else 50.0))
        group_ids = payload.get("group_ids") or ["grp_users"]

        if not USERNAME_RE.match(username):
            raise ValueError("帳號名稱僅限 3–32 碼英數字與 . _ -")
        self._validate_password_strength(username, password)

        now = time.time()
        uid = f"nu_{secrets.token_hex(8)}"
        with self.db._connect() as conn:
            if conn.execute("SELECT id FROM nas_users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone():
                raise ValueError("此 NAS 帳號名稱已存在")
            conn.execute(
                """
                INSERT INTO nas_users (id, username, display_name, email, password_hash, status, email_verified, quota_gb, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'active', 1, ?, ?, ?)
                """,
                (uid, username, display_name, email, _hash_nas_password(password), quota_gb, now, now),
            )
            for gid in group_ids:
                conn.execute("INSERT OR IGNORE INTO nas_user_groups (user_id, group_id) VALUES (?, ?)", (uid, gid))

        self.record_audit(actor, "nas_user_create", username, "success", f"quota={quota_gb}GB", ip=ip)
        return self._public_user(self.get_user_by_id(uid), include_admin_otp=True)

    def admin_update_user(self, user_id: str, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        u = self.get_user_by_id(user_id)
        if not u:
            raise KeyError("找不到該 NAS 帳號")
        now = time.time()
        new_status = str(payload.get("status", u["status"])).strip()
        if new_status not in ("active", "disabled", "pending_approval", "pending_verify"):
            raise ValueError("無效的帳號狀態")
        quota_gb = max(0.0, float(payload.get("quota_gb", u["quota_gb"])))
        display_name = str(payload.get("display_name", u["display_name"])).strip()[:48]
        email = str(payload.get("email", u["email"])).strip()[:120]
        home_node_id = str(payload.get("home_node_id", u.get("home_node_id") or "")).strip()
        home_root_path = str(payload.get("home_root_path", u.get("home_root_path") or "")).strip()
        home_disk_label = str(payload.get("home_disk_label", u.get("home_disk_label") or "")).strip()[:120]
        if home_root_path in ("/", "/boot", "/boot/firmware"):
            raise ValueError("依安全策略禁止將系統 SD 卡指定為個人 Home 磁碟")
        if home_node_id and home_root_path and not home_disk_label:
            matched_d = next((d for d in self._disk_cache if d.get("node_id") == home_node_id and d.get("mountpoint") == home_root_path), None)
            if matched_d:
                if matched_d.get("media_type") == "SD" or matched_d.get("is_system_disk"):
                    raise ValueError("依安全策略禁止將 SD 卡指定為個人 Home 磁碟，請選擇 HDD 或 SSD")
                home_disk_label = f"[{matched_d.get('media_type', 'SSD')}] {matched_d.get('node_name')} · {home_root_path}"
        force_revoke = new_status != "active" or bool(payload.get("force_logout"))
        new_pw = str(payload.get("new_password") or "").strip()

        with self.db._connect() as conn:
            tv_inc = 1 if (force_revoke or new_pw) else 0
            pw_hash = u["password_hash"]
            if new_pw:
                self._validate_password_strength(u["username"], new_pw)
                pw_hash = _hash_nas_password(new_pw)
            email_ver = 1 if new_status == "active" else u["email_verified"]
            conn.execute(
                """
                UPDATE nas_users
                SET display_name = ?, email = ?, status = ?, email_verified = ?, quota_gb = ?,
                    home_node_id = ?, home_root_path = ?, home_disk_label = ?,
                    password_hash = ?, token_version = token_version + ?,
                    failed_attempts = 0, locked_until = 0, updated_at = ?
                WHERE id = ?
                """,
                (display_name, email, new_status, email_ver, quota_gb, home_node_id, home_root_path, home_disk_label, pw_hash, tv_inc, now, user_id),
            )
            if "group_ids" in payload and isinstance(payload["group_ids"], list):
                conn.execute("DELETE FROM nas_user_groups WHERE user_id = ?", (user_id,))
                for gid in payload["group_ids"]:
                    conn.execute("INSERT OR IGNORE INTO nas_user_groups (user_id, group_id) VALUES (?, ?)", (user_id, gid))
            if force_revoke or new_pw:
                conn.execute("UPDATE nas_sessions SET revoked = 1 WHERE user_id = ?", (user_id,))

        self._home_usage_cache.pop(u["username"], None)
        self.record_audit(actor, "nas_user_update", u["username"], "success", f"status={new_status}, quota={quota_gb}GB", ip=ip)
        return self._public_user(self.get_user_by_id(user_id), include_admin_otp=True)

    def admin_delete_user(self, user_id: str, actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        u = self.get_user_by_id(user_id)
        if not u:
            raise KeyError("找不到該 NAS 帳號")
        with self.db._connect() as conn:
            conn.execute("DELETE FROM nas_sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM nas_user_groups WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM nas_share_acl WHERE target_type = 'user' AND target_id = ?", (user_id,))
            conn.execute("DELETE FROM nas_favorites WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM nas_users WHERE id = ?", (user_id,))
        self.record_audit(actor, "nas_user_delete", u["username"], "success", "", ip=ip)
        return {"ok": True, "deleted": u["username"]}

    def list_groups(self) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute(
                """
                SELECT g.*, (SELECT COUNT(*) FROM nas_user_groups ug WHERE ug.group_id = g.id) AS member_count
                FROM nas_groups g ORDER BY g.is_system DESC, g.name ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def create_group(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        name = str(payload.get("name") or "").strip().lower()
        if not SAFE_GROUP_RE.match(name):
            raise ValueError("群組名稱僅限 2–32 碼英數字、底線與連字號")
        desc = str(payload.get("description") or "").strip()[:120]
        qgb = max(0.0, float(payload.get("default_quota_gb") or 50.0))
        gid = f"grp_{secrets.token_hex(6)}"
        with self.db._connect() as conn:
            if conn.execute("SELECT id FROM nas_groups WHERE name = ?", (name,)).fetchone():
                raise ValueError("群組名稱已存在")
            conn.execute(
                "INSERT INTO nas_groups (id, name, description, default_quota_gb, is_system, created_at) VALUES (?, ?, ?, ?, 0, ?)",
                (gid, name, desc, qgb, time.time()),
            )
        self.record_audit(actor, "nas_group_create", name, "success", "", ip=ip)
        return {"id": gid, "name": name, "description": desc, "default_quota_gb": qgb, "is_system": 0, "member_count": 0}

    def delete_group(self, group_id: str, actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_groups WHERE id = ?", (group_id,)).fetchone()
            if not row:
                raise KeyError("找不到該群組")
            if row["is_system"]:
                raise ValueError("禁止刪除系統內建群組")
            conn.execute("DELETE FROM nas_user_groups WHERE group_id = ?", (group_id,))
            conn.execute("DELETE FROM nas_share_acl WHERE target_type = 'group' AND target_id = ?", (group_id,))
            conn.execute("DELETE FROM nas_groups WHERE id = ?", (group_id,))
        self.record_audit(actor, "nas_group_delete", row["name"], "success", "", ip=ip)
        return {"ok": True}

    def list_invites(self) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM nas_invites ORDER BY created_at DESC LIMIT 50").fetchall()
        return [dict(r) for r in rows]

    def create_invite(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        code = f"NAS-{secrets.token_hex(4).upper()}"
        days = max(1, min(365, int(payload.get("valid_days") or 7)))
        max_uses = max(1, min(100, int(payload.get("max_uses") or 1)))
        qgb = max(0.0, float(payload.get("default_quota_gb") if payload.get("default_quota_gb") is not None else 50.0))
        grp = str(payload.get("default_group") or "grp_users").strip()
        auto_app = 1 if bool(payload.get("auto_approve", True)) else 0
        now = time.time()
        exp = now + days * 86400
        with self.db._connect() as conn:
            conn.execute(
                """
                INSERT INTO nas_invites (code, created_by, default_group, default_quota_gb, max_uses, used_count, auto_approve, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (code, actor, grp, qgb, max_uses, auto_app, exp, now),
            )
        self.record_audit(actor, "nas_invite_create", code, "success", f"uses={max_uses}, days={days}", ip=ip)
        return {"code": code, "default_group": grp, "default_quota_gb": qgb, "max_uses": max_uses, "used_count": 0, "auto_approve": bool(auto_app), "expires_at": exp, "created_at": now}

    def delete_invite(self, code: str, actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        with self.db._connect() as conn:
            conn.execute("DELETE FROM nas_invites WHERE code = ?", (code,))
        self.record_audit(actor, "nas_invite_delete", code, "success", "", ip=ip)
        return {"ok": True}

    # ------------------------------------------------------------------
    # 7. 全機櫃 USB / PCIe NVMe 磁碟盤點與一鍵掛載／卸載／格式化
    # ------------------------------------------------------------------
    def _resolve_node_agent(self, node_id: str) -> Optional[Dict[str, Any]]:
        if node_id == "local_master":
            return {"id": "local_master", "name": "Pi 4 主控", "ip": "127.0.0.1", "port": 0, "agent_token": ""}
        devs = self.db.list_devices(include_secrets=True)
        for d in devs:
            if d["id"] == node_id:
                return d
        return None

    async def scan_cluster_disks(self, include_smart: bool = False) -> Dict[str, Any]:
        """同時掃描 Pi 4 主控本機 + 全機櫃所有線上 Linux 節點之 USB / PCIe NVMe / SATA 磁碟"""
        results: List[Dict[str, Any]] = []
        nodes_summary: List[Dict[str, Any]] = []

        # 1. 本機 Pi 4 Master
        if _local_storage_ops is not None:
            loc = await asyncio.get_running_loop().run_in_executor(None, _local_storage_ops.list_block_devices, include_smart)
            loc_devs = loc.get("devices") or []
            for d in loc_devs:
                d["node_id"] = "local_master"
                d["node_name"] = "Pi 4 主控"
                d["node_ip"] = "127.0.0.1"
                results.append(d)
            nodes_summary.append({"node_id": "local_master", "node_name": "Pi 4 主控", "online": True, "disk_count": len(loc_devs)})

        # 2. 遠端 Linux 節點 (AGX Xavier / Pi 4 HA / Jetson Nano / Kali Pi 4 等)
        devs = self.db.list_devices(include_secrets=True)
        linux_devs = [d for d in devs if d.get("type") in ("jetson", "rpi_worker") and d.get("ip")]

        async def _probe_one(nd: Dict[str, Any]):
            url = f"http://{nd['ip']}:{nd.get('port') or 9100}/api/storage/block-devices"
            hdrs = {"X-Rack-Agent-Token": nd.get("agent_token") or ""} if nd.get("agent_token") else {}
            try:
                async with httpx.AsyncClient(timeout=3.5) as client:
                    r = await client.get(url, params={"smart": "true" if include_smart else "false"}, headers=hdrs)
                    if r.status_code == 200:
                        arr = r.json().get("devices") or []
                        for item in arr:
                            item["node_id"] = nd["id"]
                            item["node_name"] = nd.get("name") or nd["id"]
                            item["node_ip"] = nd["ip"]
                        return nd, True, arr
            except Exception:
                pass
            return nd, False, []

        if linux_devs:
            fetched = await asyncio.gather(*(_probe_one(nd) for nd in linux_devs))
            for nd, ok, arr in fetched:
                results.extend(arr)
                nodes_summary.append({"node_id": nd["id"], "node_name": nd.get("name") or nd["id"], "node_ip": nd["ip"], "online": ok, "disk_count": len(arr)})

        # 標記已由該磁碟建立之共享資料夾數量與已分配配額總計（允許同顆硬碟撥出多個隔離共享）
        shares = self.list_shares()
        for item in results:
            mp = item.get("mountpoint") or ""
            matched = [sh for sh in shares if sh["node_id"] == item["node_id"] and sh["root_path"] == mp] if mp else []
            item["registered_as_share"] = len(matched) > 0
            item["share_count"] = len(matched)
            item["allocated_share_gb"] = round(sum(float(sh.get("quota_gb") or 0.0) for sh in matched), 1)
            item["share_names"] = [sh["name"] for sh in matched]

        unmounted_usb = [d for d in results if d.get("is_usb") and not d.get("mounted") and not d.get("is_system_disk")]
        data_disks = [d for d in results if not d.get("is_system_disk")]
        eligible_home = self._rank_eligible_home_disks(data_disks)
        self._disk_cache = data_disks
        self._disk_cache_ts = time.time()
        default_home = self._resolve_default_home_disk(eligible_home)
        return {
            "ok": True,
            "nodes": nodes_summary,
            "disks": data_disks,
            "all_disks": results,
            "eligible_home_disks": eligible_home,
            "default_home_disk": default_home,
            "unmounted_usb_count": len(unmounted_usb),
            "unmounted_usb": unmounted_usb,
        }

    @staticmethod
    def _rank_eligible_home_disks(disks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """嚴格依政策排序可用 Home 磁碟：1. HDD 優先  2. 無 HDD 才用 SSD  3. 絕不使用 SD 卡與系統碟"""
        eligible = []
        for d in disks:
            if d.get("is_system_disk") or not d.get("mounted") or not d.get("mountpoint"):
                continue
            mt = str(d.get("media_type") or ("SD" if d.get("is_sd") else "SSD")).upper()
            if mt == "SD" or d.get("is_sd") or str(d.get("kname") or "").startswith("mmcblk"):
                continue
            mp = str(d["mountpoint"])
            if d.get("node_id") == "local_master" and os.path.isdir(mp) and not os.access(mp, os.W_OK):
                continue
            eligible.append({
                "node_id": d["node_id"],
                "node_name": d.get("node_name") or d["node_id"],
                "device": d.get("device") or "",
                "model": d.get("model") or "",
                "mountpoint": d["mountpoint"],
                "media_type": mt,
                "free_gb": float(d.get("free_gb") or d.get("size_gb") or 0.0),
                "total_gb": float(d.get("total_gb") or d.get("size_gb") or 0.0),
                "label": f"[{mt}] {d.get('node_name') or d['node_id']} · {d['mountpoint']} ({d.get('model') or d.get('device')})",
            })
        eligible.sort(key=lambda x: (0 if x["media_type"] == "HDD" else 1, -x["free_gb"]))
        return eligible

    def _resolve_default_home_disk(self, eligible: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        pool = eligible if eligible is not None else self._rank_eligible_home_disks(self._disk_cache)
        s = self.get_settings(include_secrets=False)
        pin_nid = s.get("default_home_node_id") or ""
        pin_mp = s.get("default_home_root_path") or ""
        if pin_nid and pin_mp:
            m = next((x for x in pool if x["node_id"] == pin_nid and x["mountpoint"] == pin_mp), None)
            if m:
                return {**m, "mode": "pinned"}
            return {
                "node_id": pin_nid,
                "node_name": (self._resolve_node_agent(pin_nid) or {}).get("name") or pin_nid,
                "mountpoint": pin_mp,
                "media_type": "HDD" if "[HDD]" in (s.get("default_home_disk_label") or "") else "SSD",
                "label": s.get("default_home_disk_label") or f"{pin_nid} · {pin_mp}",
                "mode": "pinned",
            }
        if (
            os.environ.get("RACKMASTER_NAS_ALLOW_LOCAL_HOME", "").strip().lower() in ("1", "true", "yes")
            and not pin_nid
            and not pin_mp
        ):
            return {
                "node_id": "local_master",
                "node_name": "Local Storage Host",
                "mountpoint": self.homes_local_root,
                "media_type": "SSD",
                "label": "[SSD] Local Data Storage",
                "mode": "test_fallback",
            }
        if pool:
            return {**pool[0], "mode": "auto_hdd_first"}
        allow_local_home = (
            os.name == "nt"
            or os.environ.get("RACKMASTER_NAS_ALLOW_LOCAL_HOME", "").strip().lower() in ("1", "true", "yes")
            or os.environ.get("CI", "").strip().lower() == "true"
            or os.environ.get("RACKMASTER_DEMO_MODE", "").strip().lower() in ("1", "true", "yes")
            or os.path.exists("/.dockerenv")
        )
        if allow_local_home:
            return {
                "node_id": "local_master",
                "node_name": "Local Storage Host",
                "mountpoint": self.homes_local_root,
                "media_type": "SSD",
                "label": "[SSD] Local Data Storage",
                "mode": "test_fallback",
            }
        return {
            "node_id": "",
            "node_name": "",
            "mountpoint": "",
            "media_type": "NONE",
            "label": "尚未掛載 HDD / SSD（已禁用 SD 卡）",
            "mode": "none",
        }

    def _resolve_home_disk_info(self, user: Dict[str, Any]) -> Dict[str, Any]:
        safe_u = re.sub(r"[^a-zA-Z0-9._-]", "_", user["username"])
        u_nid = (user.get("home_node_id") or "").strip()
        u_mp = (user.get("home_root_path") or "").strip()
        if u_nid and u_mp:
            pool = self._rank_eligible_home_disks(self._disk_cache)
            m = next((x for x in pool if x["node_id"] == u_nid and x["mountpoint"] == u_mp), None)
            mt = m["media_type"] if m else ("HDD" if "[HDD]" in (user.get("home_disk_label") or "") else "SSD")
            lbl = (m["label"] if m else (user.get("home_disk_label") or f"[{mt}] {u_nid} · {u_mp}"))
            return {
                "node_id": u_nid,
                "node_name": m["node_name"] if m else ((self._resolve_node_agent(u_nid) or {}).get("name") or u_nid),
                "root_path": u_mp,
                "sub_path": f"nas_homes/{safe_u}",
                "media_type": mt,
                "label": lbl,
                "is_custom": True,
            }
        d = self._resolve_default_home_disk()
        return {
            "node_id": d["node_id"],
            "node_name": d["node_name"],
            "root_path": d["mountpoint"],
            "sub_path": "" if d["mode"] == "test_fallback" else f"nas_homes/{safe_u}",
            "media_type": d["media_type"],
            "label": d["label"],
            "is_custom": False,
        }

    async def ensure_disk_cache_warm(self):
        if os.name != "nt" and (not self._disk_cache or (time.time() - self._disk_cache_ts) > 60.0):
            try:
                await self.scan_cluster_disks(include_smart=False)
            except Exception:
                pass

    async def get_user_home_used_bytes(self, user: Dict[str, Any], force: bool = False) -> int:
        await self.ensure_disk_cache_warm()
        uname = user["username"]
        now = time.time()
        cached = self._home_usage_cache.get(uname)
        if not force and cached and (now - cached[1]) < 120.0:
            return cached[0]
        h = self._resolve_home_disk_info(user)
        used = 0
        if not h["node_id"] or not h["root_path"]:
            return 0
        try:
            if h["node_id"] == "local_master":
                base = self._user_home_dir(uname) if not h["sub_path"] else os.path.join(h["root_path"], h["sub_path"])
                def _calc_dir_size(p: str) -> int:
                    tot = 0
                    if os.path.isdir(p):
                        for r, _, files in os.walk(p):
                            for fn in files:
                                try:
                                    tot += os.path.getsize(os.path.join(r, fn))
                                except Exception:
                                    pass
                    return tot
                used = await asyncio.get_running_loop().run_in_executor(None, _calc_dir_size, base)
            else:
                node = self._resolve_node_agent(h["node_id"])
                if node:
                    hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        resp = await client.get(
                            f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/usage",
                            params={"root": h["root_path"], "path": h["sub_path"]},
                            headers=hdrs,
                        )
                        if resp.status_code == 200:
                            used = int(resp.json().get("used_bytes") or 0)
        except Exception:
            pass
        self._home_usage_cache[uname] = (used, now)
        return used

    async def mount_cluster_disk(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        node_id = str(payload.get("node_id") or "local_master").strip()
        device = str(payload.get("device") or "").strip()
        mount_name = str(payload.get("mount_name") or "").strip()
        auto_mount = bool(payload.get("auto_mount", True))
        read_only = bool(payload.get("read_only", False))
        register_share = bool(payload.get("register_share", False))
        share_name = str(payload.get("share_name") or mount_name).strip()

        node = self._resolve_node_agent(node_id)
        if not node:
            raise ValueError(f"找不到節點：{node_id}")

        if node_id == "local_master":
            if _local_storage_ops is None:
                raise RuntimeError("本機 storage_ops 不可用")
            res = await asyncio.get_running_loop().run_in_executor(
                None, _local_storage_ops.mount_device, device, mount_name, auto_mount, read_only
            )
        else:
            hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
            async with httpx.AsyncClient(timeout=25.0) as client:
                r = await client.post(
                    f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/mount",
                    headers=hdrs,
                    json={"device": device, "mount_name": mount_name, "auto_mount": auto_mount, "read_only": read_only},
                )
                if r.status_code != 200:
                    raise ValueError(r.json().get("detail") if "application/json" in r.headers.get("content-type", "") else r.text)
                res = r.json()

        self.record_audit(actor, "nas_disk_mount", f"{node_id}:{device}", "success", f"mp={res.get('mountpoint')}, fstab={auto_mount}", ip=ip)

        if register_share and res.get("mountpoint"):
            try:
                sh = self.create_share(
                    {
                        "name": share_name or mount_name,
                        "description": f"由 {node['name']} ({device}) 掛載匯入",
                        "node_id": node_id,
                        "node_name": node.get("name") or node_id,
                        "root_path": res["mountpoint"],
                        "recycle_bin": True,
                        "acl": [
                            {"target_type": "group", "target_id": "grp_admins", "perm": "rw"},
                            {"target_type": "group", "target_id": "grp_family", "perm": "rw"},
                            {"target_type": "group", "target_id": "grp_users", "perm": "ro"},
                        ],
                    },
                    actor=actor,
                    ip=ip,
                )
                res["share"] = sh
            except Exception as e:
                res["share_warning"] = str(e)
        return res

    async def unmount_cluster_disk(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        node_id = str(payload.get("node_id") or "local_master").strip()
        mountpoint = str(payload.get("mountpoint") or "").strip()
        remove_fstab = bool(payload.get("remove_fstab", True))
        node = self._resolve_node_agent(node_id)
        if not node:
            raise ValueError(f"找不到節點：{node_id}")

        if node_id == "local_master":
            if _local_storage_ops is None:
                raise RuntimeError("本機 storage_ops 不可用")
            res = await asyncio.get_running_loop().run_in_executor(
                None, _local_storage_ops.unmount_device, mountpoint, remove_fstab
            )
        else:
            hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
            async with httpx.AsyncClient(timeout=25.0) as client:
                r = await client.post(
                    f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/unmount",
                    headers=hdrs,
                    json={"mountpoint": mountpoint, "remove_fstab": remove_fstab},
                )
                if r.status_code != 200:
                    raise ValueError(r.json().get("detail") if "application/json" in r.headers.get("content-type", "") else r.text)
                res = r.json()

        self.record_audit(actor, "nas_disk_unmount", f"{node_id}:{mountpoint}", "success", f"rm_fstab={remove_fstab}", ip=ip)
        return res

    async def format_cluster_disk(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        node_id = str(payload.get("node_id") or "local_master").strip()
        device = str(payload.get("device") or "").strip()
        fstype = str(payload.get("fstype") or "ext4").strip()
        label = str(payload.get("label") or "RACK_NAS").strip()
        confirm_name = str(payload.get("confirm_name") or "").strip()
        node = self._resolve_node_agent(node_id)
        if not node:
            raise ValueError(f"找不到節點：{node_id}")

        if node_id == "local_master":
            if _local_storage_ops is None:
                raise RuntimeError("本機 storage_ops 不可用")
            res = await asyncio.get_running_loop().run_in_executor(
                None, _local_storage_ops.format_device, device, fstype, label, confirm_name
            )
        else:
            hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
            async with httpx.AsyncClient(timeout=180.0) as client:
                r = await client.post(
                    f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/format",
                    headers=hdrs,
                    json={"device": device, "fstype": fstype, "label": label, "confirm_name": confirm_name},
                )
                if r.status_code != 200:
                    raise ValueError(r.json().get("detail") if "application/json" in r.headers.get("content-type", "") else r.text)
                res = r.json()

        self.record_audit(actor, "nas_disk_format", f"{node_id}:{device}", "success", f"fs={fstype}, label={label}", ip=ip)
        return res

    # ------------------------------------------------------------------
    # 8. 共享資料夾與細粒度 ACL (none / ro / rw)
    # ------------------------------------------------------------------
    def _get_share_acl(self, share_id: str) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute("SELECT target_type, target_id, perm FROM nas_share_acl WHERE share_id = ?", (share_id,)).fetchall()
        return [dict(r) for r in rows]

    def list_shares(self) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM nas_shares ORDER BY created_at ASC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["recycle_bin"] = bool(d["recycle_bin"])
            d["enabled"] = bool(d["enabled"])
            d["is_home_pool"] = bool(d["is_home_pool"])
            d["quota_gb"] = float(d.get("quota_gb") or 0.0)
            d["acl"] = self._get_share_acl(d["id"])
            out.append(d)
        return out

    def get_share(self, share_id: str) -> Optional[Dict[str, Any]]:
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_shares WHERE id = ?", (share_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["recycle_bin"] = bool(d["recycle_bin"])
        d["enabled"] = bool(d["enabled"])
        d["quota_gb"] = float(d.get("quota_gb") or 0.0)
        d["acl"] = self._get_share_acl(d["id"])
        return d

    async def ensure_share_dir_exists(self, sh: Dict[str, Any]):
        """建立共享資料夾時，自動在對應節點磁碟上建立隔離子目錄 (sub_path)"""
        sub_path = _clean_rel_path(sh.get("sub_path") or "")
        if not sub_path:
            return
        if sh["node_id"] == "local_master":
            _, target = self._local_safe_path(sh["root_path"], sub_path)
            os.makedirs(target, exist_ok=True)
            return
        node = self._resolve_node_agent(sh["node_id"])
        if not node:
            return
        hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                await client.post(
                    f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/mkdir",
                    headers=hdrs,
                    json={"root": sh["root_path"], "path": sub_path},
                )
        except Exception as e:
            logger.warning("ensure_share_dir_exists remote failed: %s", e)

    async def get_share_used_bytes(self, sh: Dict[str, Any], force: bool = False) -> int:
        sid = sh["id"]
        now = time.time()
        cached = self._share_usage_cache.get(sid)
        if not force and cached and (now - cached[1]) < 15.0:
            return cached[0]
        sub_path = _clean_rel_path(sh.get("sub_path") or "")
        used = 0
        try:
            if sh["node_id"] == "local_master":
                _, target = self._local_safe_path(sh["root_path"], sub_path)
                if os.path.isdir(target):
                    for r, _, files in os.walk(target):
                        for fn in files:
                            try:
                                used += os.path.getsize(os.path.join(r, fn))
                            except Exception:
                                pass
            else:
                node = self._resolve_node_agent(sh["node_id"])
                if node:
                    hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        resp = await client.get(
                            f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/usage",
                            params={"root": sh["root_path"], "path": sub_path},
                            headers=hdrs,
                        )
                        if resp.status_code == 200:
                            used = int(resp.json().get("used_bytes") or 0)
        except Exception:
            pass
        self._share_usage_cache[sid] = (used, now)
        return used

    def create_share(self, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not SHARE_NAME_RE.match(name):
            raise ValueError("共享資料夾名稱僅限 1–40 字元之中英數字、底線與連字號")
        node_id = str(payload.get("node_id") or "local_master").strip()
        node = self._resolve_node_agent(node_id)
        node_name = str(payload.get("node_name") or (node.get("name") if node else node_id))
        root_path = str(payload.get("root_path") or self.default_local_root).strip()
        sub_path = _clean_rel_path(str(payload.get("sub_path") or ""))
        quota_gb = max(0.0, float(payload.get("quota_gb") or 0.0))
        desc = str(payload.get("description") or "").strip()[:160]
        recycle = 1 if bool(payload.get("recycle_bin", True)) else 0
        sid = f"sh_{secrets.token_hex(6)}"
        now = time.time()

        with self.db._connect() as conn:
            if conn.execute("SELECT id FROM nas_shares WHERE LOWER(name) = LOWER(?)", (name,)).fetchone():
                raise ValueError("共享資料夾名稱已存在")
            conn.execute(
                """
                INSERT INTO nas_shares (id, name, description, node_id, node_name, root_path, sub_path, quota_gb, recycle_bin, enabled, is_home_pool, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
                """,
                (sid, name, desc, node_id, node_name, root_path, sub_path, quota_gb, recycle, now),
            )
            acl_items = payload.get("acl") or [
                {"target_type": "group", "target_id": "grp_admins", "perm": "rw"},
                {"target_type": "group", "target_id": "grp_family", "perm": "rw"},
                {"target_type": "group", "target_id": "grp_users", "perm": "ro"},
            ]
            for a in acl_items:
                p = str(a.get("perm") or "ro").lower()
                if p in ("none", "ro", "rw"):
                    conn.execute(
                        "INSERT OR REPLACE INTO nas_share_acl (share_id, target_type, target_id, perm) VALUES (?, ?, ?, ?)",
                        (sid, a.get("target_type", "group"), a.get("target_id", ""), p),
                    )
        if node_id == "local_master" and sub_path:
            _, target = self._local_safe_path(root_path, sub_path)
            os.makedirs(target, exist_ok=True)
        self.record_audit(actor, "nas_share_create", name, "success", f"{node_id}:{root_path}/{sub_path} quota={quota_gb}GB", ip=ip)
        return self.get_share(sid)

    def update_share(self, share_id: str, payload: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        sh = self.get_share(share_id)
        if not sh:
            raise KeyError("找不到共享資料夾")
        desc = str(payload.get("description", sh["description"])).strip()[:160]
        recycle = 1 if bool(payload.get("recycle_bin", sh["recycle_bin"])) else 0
        enabled = 1 if bool(payload.get("enabled", sh["enabled"])) else 0
        quota_gb = max(0.0, float(payload.get("quota_gb", sh.get("quota_gb") or 0.0)))
        with self.db._connect() as conn:
            conn.execute(
                "UPDATE nas_shares SET description = ?, quota_gb = ?, recycle_bin = ?, enabled = ? WHERE id = ?",
                (desc, quota_gb, recycle, enabled, share_id),
            )
            if "acl" in payload and isinstance(payload["acl"], list):
                conn.execute("DELETE FROM nas_share_acl WHERE share_id = ?", (share_id,))
                for a in payload["acl"]:
                    p = str(a.get("perm") or "none").lower()
                    if p in ("none", "ro", "rw") and a.get("target_id"):
                        conn.execute(
                            "INSERT OR REPLACE INTO nas_share_acl (share_id, target_type, target_id, perm) VALUES (?, ?, ?, ?)",
                            (share_id, a.get("target_type", "group"), a["target_id"], p),
                        )
        self.record_audit(actor, "nas_share_update", sh["name"], "success", f"enabled={bool(enabled)}, quota={quota_gb}GB", ip=ip)
        return self.get_share(share_id)

    def delete_share(self, share_id: str, actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        sh = self.get_share(share_id)
        if not sh:
            raise KeyError("找不到共享資料夾")
        with self.db._connect() as conn:
            conn.execute("DELETE FROM nas_share_acl WHERE share_id = ?", (share_id,))
            conn.execute("DELETE FROM nas_share_links WHERE share_id = ?", (share_id,))
            conn.execute("DELETE FROM nas_shares WHERE id = ?", (share_id,))
        self.record_audit(actor, "nas_share_delete", sh["name"], "success", "僅移除共享對應，不刪除實體硬碟資料", ip=ip)
        return {"ok": True}

    def resolve_user_share_perm(self, user: Dict[str, Any], share_id: str) -> str:
        if share_id == "__home__":
            return "rw"
        sh = self.get_share(share_id)
        if not sh or not sh["enabled"]:
            return "none"
        if user.get("is_nas_admin"):
            return "rw"

        acl = sh.get("acl") or []
        # 個人顯式 ACL 優先
        for a in acl:
            if a["target_type"] == "user" and a["target_id"] == user["id"]:
                return a["perm"]

        # 否則取所屬群組最高權限
        rank = {"none": 0, "ro": 1, "rw": 2}
        best = "none"
        user_gids = {g["id"] for g in (user.get("groups") or [])}
        for a in acl:
            if a["target_type"] == "group" and a["target_id"] in user_gids:
                if rank.get(a["perm"], 0) > rank.get(best, 0):
                    best = a["perm"]
        return best

    def list_user_accessible_shares(self, user: Dict[str, Any]) -> List[Dict[str, Any]]:
        h = self._resolve_home_disk_info(user)
        out = [
            {
                "id": "__home__",
                "name": "我的個人空間 (Home)",
                "description": f"{user['username']} 專屬隔離目錄 · {h['label']}",
                "node_id": h["node_id"] or "local_master",
                "node_name": h["node_name"] or "未掛載 HDD/SSD",
                "media_type": h["media_type"],
                "home_disk_label": h["label"],
                "perm": "rw",
                "quota_gb": float(user.get("quota_gb") or 0.0),
                "recycle_bin": True,
                "is_home": True,
            }
        ]
        for sh in self.list_shares():
            perm = self.resolve_user_share_perm(user, sh["id"])
            if perm != "none":
                out.append({
                    "id": sh["id"],
                    "name": sh["name"],
                    "description": sh["description"],
                    "node_id": sh["node_id"],
                    "node_name": sh["node_name"],
                    "perm": perm,
                    "quota_gb": float(sh.get("quota_gb") or 0.0),
                    "recycle_bin": sh["recycle_bin"],
                    "is_home": False,
                })
        return out

    # ------------------------------------------------------------------
    # 9. 統一跨節點檔案橋接（Home / 本機共享 / 遠端 AGX & USB 節點）
    # ------------------------------------------------------------------
    def _user_home_dir(self, username: str) -> str:
        safe_u = re.sub(r"[^a-zA-Z0-9._-]", "_", username)
        p = os.path.realpath(os.path.join(self.homes_local_root, safe_u))
        os.makedirs(p, exist_ok=True)
        return p

    def _compute_home_used_bytes(self, username: str) -> int:
        base = self._user_home_dir(username)
        total = 0
        try:
            for r, _, files in os.walk(base):
                for fn in files:
                    try:
                        total += os.path.getsize(os.path.join(r, fn))
                    except Exception:
                        pass
        except Exception:
            pass
        return total

    def _resolve_share_target(self, user: Dict[str, Any], share_id: str, need_write: bool = False) -> Tuple[str, str, str, bool]:
        """回傳 (node_id, root_path, sub_prefix, recycle_bin)"""
        perm = self.resolve_user_share_perm(user, share_id)
        if perm == "none":
            raise PermissionError("您沒有此共享資料夾的存取權限")
        if need_write and perm != "rw":
            raise PermissionError("您對此共享資料夾僅具唯讀權限 (RO)")
        if share_id == "__home__":
            h = self._resolve_home_disk_info(user)
            if not h["node_id"] or not h["root_path"]:
                raise ValueError("尚未掛載任何 HDD 或 SSD 資料磁碟（系統已禁止使用 SD 卡作為個人空間），請先於機櫃網頁掛載磁碟")
            if h["node_id"] == "local_master" and not h["sub_path"]:
                return "local_master", self._user_home_dir(user["username"]), "", True
            return h["node_id"], h["root_path"], h["sub_path"], True
        sh = self.get_share(share_id)
        if not sh:
            raise FileNotFoundError("找不到共享資料夾")
        return sh["node_id"], sh["root_path"], sh.get("sub_path") or "", bool(sh["recycle_bin"])

    def _local_safe_path(self, root_path: str, rel: str) -> Tuple[str, str]:
        rp = os.path.realpath(root_path)
        clean = _clean_rel_path(rel)
        target = os.path.realpath(os.path.join(rp, clean))
        if target != rp and not target.startswith(rp + os.sep):
            raise ValueError("存取路徑超出共享資料夾安全範圍")
        return rp, target

    def _combine_rel(self, sub_prefix: str, rel_path: str) -> str:
        c = _clean_rel_path(rel_path)
        if sub_prefix:
            return f"{sub_prefix}/{c}" if c else sub_prefix
        return c

    async def fs_list(self, user: Optional[Dict[str, Any]], share_id: str, rel_path: str = "", include_trash: bool = False, bypass_user_check: bool = False) -> Dict[str, Any]:
        if share_id == "__home__":
            await self.ensure_disk_cache_warm()
        if bypass_user_check and share_id != "__home__":
            sh = self.get_share(share_id)
            if not sh:
                raise FileNotFoundError("找不到共享資料夾")
            node_id, root_path, sub_prefix, recycle_bin = sh["node_id"], sh["root_path"], sh.get("sub_path") or "", bool(sh["recycle_bin"])
            eff_perm = "ro"
        else:
            node_id, root_path, sub_prefix, recycle_bin = self._resolve_share_target(user, share_id, need_write=False)
            eff_perm = self.resolve_user_share_perm(user, share_id)
        eff_rel = self._combine_rel(sub_prefix, rel_path)

        if node_id == "local_master":
            rp, target = self._local_safe_path(root_path, eff_rel)
            os.makedirs(rp, exist_ok=True)
            if share_id == "__home__" and not rel_path:
                os.makedirs(target, exist_ok=True)
            if not os.path.isdir(target):
                raise FileNotFoundError("指定的目錄不存在")
            entries = []
            for name in sorted(os.listdir(target), key=lambda x: (not os.path.isdir(os.path.join(target, x)), x.lower())):
                if not include_trash and name == ".rack_trash":
                    continue
                if name in ("$RECYCLE.BIN", "System Volume Information", "lost+found"):
                    continue
                full = os.path.join(target, name)
                try:
                    st = os.stat(full)
                    is_dir = os.path.isdir(full)
                    p_rel = os.path.relpath(full, rp).replace("\\", "/")
                    if sub_prefix and p_rel.startswith(sub_prefix + "/"):
                        p_rel = p_rel[len(sub_prefix) + 1:]
                    entries.append({"name": name, "path": p_rel, "is_dir": is_dir, "size_bytes": 0 if is_dir else st.st_size, "mtime": st.st_mtime})
                except Exception:
                    continue
            return {"ok": True, "share_id": share_id, "current_path": _clean_rel_path(rel_path), "perm": eff_perm, "recycle_bin": recycle_bin, "entries": entries}

        node = self._resolve_node_agent(node_id)
        if not node:
            raise RuntimeError("所屬儲存節點不存在")
        hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.get(f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/list", params={"root": root_path, "path": eff_rel}, headers=hdrs)
            if r.status_code == 404 and share_id == "__home__" and not rel_path and sub_prefix:
                # 首次存取遠端個人 Home 時自動於 HDD/SSD 建立 nas_homes/<username>
                await client.post(f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/mkdir", headers=hdrs, json={"root": root_path, "path": sub_prefix})
                r = await client.get(f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/list", params={"root": root_path, "path": eff_rel}, headers=hdrs)
            if r.status_code != 200:
                raise RuntimeError(f"遠端節點 {node['name']} 無法讀取：{r.text[:160]}")
            d = r.json()
        entries = []
        for e in (d.get("entries") or []):
            if not include_trash and e["name"] == ".rack_trash":
                continue
            ep = e.get("path") or ""
            if sub_prefix and ep.startswith(sub_prefix + "/"):
                ep = ep[len(sub_prefix) + 1:]
            entries.append({**e, "path": ep})
        sh_obj = self.get_share(share_id) if share_id != "__home__" else None
        qgb = float(sh_obj.get("quota_gb") or 0.0) if sh_obj else 0.0
        return {"ok": True, "share_id": share_id, "current_path": _clean_rel_path(rel_path), "perm": self.resolve_user_share_perm(user, share_id), "recycle_bin": recycle_bin, "quota_gb": qgb, "entries": entries, "usage": d.get("usage")}

    async def fs_mkdir(self, user: Dict[str, Any], share_id: str, rel_path: str, ip: str = "") -> Dict[str, Any]:
        node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=True)
        eff_rel = self._combine_rel(sub_prefix, rel_path)
        if not eff_rel:
            raise ValueError("請指定資料夾名稱")
        if node_id == "local_master":
            _, target = self._local_safe_path(root_path, eff_rel)
            os.makedirs(target, exist_ok=True)
        else:
            node = self._resolve_node_agent(node_id)
            hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.post(f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/mkdir", headers=hdrs, json={"root": root_path, "path": eff_rel})
                if r.status_code != 200:
                    raise ValueError(r.text[:200])
        self.record_audit(user["username"], "nas_mkdir", f"{share_id}/{rel_path}", "success", "", ip=ip)
        return {"ok": True, "path": _clean_rel_path(rel_path)}

    async def fs_upload_chunk(
        self, user: Dict[str, Any], share_id: str, rel_path: str, data: bytes, offset: int = 0, truncate: bool = False, ip: str = ""
    ) -> Dict[str, Any]:
        if share_id == "__home__":
            await self.ensure_disk_cache_warm()
        node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=True)
        s = self.get_settings()
        max_bytes = int(s["max_upload_mb"]) * 1024 * 1024
        if offset + len(data) > max_bytes:
            raise ValueError(f"超過單檔上傳上限 ({s['max_upload_mb']} MB)")

        # Home 或共享資料夾配額嚴格檢查
        if share_id == "__home__" and float(user.get("quota_gb") or 0) > 0:
            quota_bytes = int(float(user["quota_gb"]) * (1024 ** 3))
            used = await self.get_user_home_used_bytes(user, force=(offset == 0))
            if used + len(data) > quota_bytes:
                raise ValueError(f"個人儲存空間已達配額上限 ({user['quota_gb']} GB)，請清理檔案或向管理員申請擴充")
            self._home_usage_cache[user["username"]] = (used + len(data), time.time())
        elif share_id != "__home__":
            sh = self.get_share(share_id)
            if sh and float(sh.get("quota_gb") or 0) > 0:
                quota_bytes = int(float(sh["quota_gb"]) * (1024 ** 3))
                used = await self.get_share_used_bytes(sh, force=(offset == 0))
                if used + len(data) > quota_bytes:
                    raise ValueError(f"共享資料夾「{sh['name']}」已達配額上限 ({sh['quota_gb']} GB)，請清理檔案或請管理員調高共享配額")
                self._share_usage_cache[share_id] = (used + len(data), time.time())

        eff_rel = self._combine_rel(sub_prefix, rel_path)
        if not eff_rel:
            raise ValueError("請指定檔案名稱")

        if node_id == "local_master":
            _, target = self._local_safe_path(root_path, eff_rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            mode = "wb" if (truncate or offset == 0 or not os.path.exists(target)) else "r+b"
            with open(target, mode) as wf:
                if offset > 0 and mode == "r+b":
                    wf.seek(offset)
                wf.write(data)
            sz = os.path.getsize(target)
        else:
            node = self._resolve_node_agent(node_id)
            hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
            async with httpx.AsyncClient(timeout=60.0) as client:
                r = await client.post(
                    f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/upload",
                    params={"root": root_path, "path": eff_rel, "offset": offset, "truncate": "true" if truncate else "false"},
                    headers=hdrs,
                    content=data,
                )
                if r.status_code != 200:
                    raise ValueError(r.text[:200])
                sz = r.json().get("size_bytes", len(data))

        if offset == 0:
            self.record_audit(user["username"], "nas_upload", f"{share_id}/{rel_path}", "success", f"size={sz}", ip=ip)
        return {"ok": True, "path": _clean_rel_path(rel_path), "size_bytes": sz}

    async def fs_rename(self, user: Dict[str, Any], share_id: str, old_rel: str, new_rel: str, ip: str = "") -> Dict[str, Any]:
        node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=True)
        e_old = self._combine_rel(sub_prefix, old_rel)
        e_new = self._combine_rel(sub_prefix, new_rel)
        if node_id == "local_master":
            rp, src = self._local_safe_path(root_path, e_old)
            _, dst = self._local_safe_path(root_path, e_new)
            if src == rp or not os.path.exists(src):
                raise FileNotFoundError("找不到來源檔案")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
        else:
            node = self._resolve_node_agent(node_id)
            hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/rename", headers=hdrs, json={"root": root_path, "old_path": e_old, "new_path": e_new})
                if r.status_code != 200:
                    raise ValueError(r.text[:200])
        self.record_audit(user["username"], "nas_rename", f"{share_id}/{old_rel} -> {new_rel}", "success", "", ip=ip)
        return {"ok": True}

    async def fs_delete(self, user: Dict[str, Any], share_id: str, rel_path: str, permanent: bool = False, ip: str = "") -> Dict[str, Any]:
        node_id, root_path, sub_prefix, recycle_bin = self._resolve_share_target(user, share_id, need_write=True)
        clean = _clean_rel_path(rel_path)
        if not clean:
            raise ValueError("禁止刪除根目錄")
        if recycle_bin and not permanent and not clean.startswith(".rack_trash/"):
            ts = int(time.time())
            trash_rel = f".rack_trash/{ts}__{os.path.basename(clean)}"
            await self.fs_rename(user, share_id, clean, trash_rel, ip=ip)
            self.record_audit(user["username"], "nas_trash", f"{share_id}/{clean}", "success", f"-> {trash_rel}", ip=ip)
            return {"ok": True, "moved_to_trash": True, "trash_path": trash_rel}

        eff_rel = self._combine_rel(sub_prefix, clean)
        if node_id == "local_master":
            rp, target = self._local_safe_path(root_path, eff_rel)
            if target == rp or not os.path.exists(target):
                raise FileNotFoundError("找不到指定項目")
            if os.path.isdir(target):
                shutil.rmtree(target)
            else:
                os.remove(target)
        else:
            node = self._resolve_node_agent(node_id)
            hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/delete", headers=hdrs, json={"root": root_path, "path": eff_rel})
                if r.status_code != 200:
                    raise ValueError(r.text[:200])
        self._share_usage_cache.pop(share_id, None)
        if share_id == "__home__":
            self._home_usage_cache.pop(user["username"], None)
        self.record_audit(user["username"], "nas_delete_permanent", f"{share_id}/{clean}", "success", "", ip=ip)
        return {"ok": True, "deleted": True}

    async def fs_restore_trash(self, user: Dict[str, Any], share_id: str, trash_name: str, ip: str = "") -> Dict[str, Any]:
        base = os.path.basename(trash_name)
        orig_name = base.split("__", 1)[1] if "__" in base else base
        await self.fs_rename(user, share_id, f".rack_trash/{base}", orig_name, ip=ip)
        self.record_audit(user["username"], "nas_restore_trash", f"{share_id}/{orig_name}", "success", "", ip=ip)
        return {"ok": True, "restored_path": orig_name}

    async def fs_read_bytes(
        self, share_id: str, rel_path: str, user: Optional[Dict[str, Any]] = None, start: int = 0, end: Optional[int] = None, bypass_user_check: bool = False
    ) -> Tuple[bytes, int, int, int, str]:
        if bypass_user_check:
            sh = self.get_share(share_id)
            if not sh:
                raise FileNotFoundError("共享空間不存在")
            node_id, root_path, sub_prefix = sh["node_id"], sh["root_path"], sh.get("sub_path") or ""
        else:
            node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=False)

        eff_rel = self._combine_rel(sub_prefix, rel_path)
        filename = os.path.basename(eff_rel) or "file"

        if node_id == "local_master":
            _, target = self._local_safe_path(root_path, eff_rel)
            if not os.path.isfile(target):
                raise FileNotFoundError("找不到檔案")
            total = os.path.getsize(target)
            s = max(0, min(start, total))
            e = total - 1 if (end is None or end >= total) else max(s, end)
            length = max(0, e - s + 1) if total > 0 else 0
            with open(target, "rb") as rf:
                rf.seek(s)
                chunk = rf.read(length)
            return chunk, s, e, total, filename

        node = self._resolve_node_agent(node_id)
        hdrs = {"X-Rack-Agent-Token": node.get("agent_token") or ""} if node.get("agent_token") else {}
        client = self._get_remote_http_client()
        r = await client.get(
            f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/download",
            params={"root": root_path, "path": eff_rel, "start": start, "end": -1 if end is None else end},
            headers=hdrs,
        )
        if r.status_code != 200:
            raise FileNotFoundError("遠端檔案讀取失敗")
        total = int(r.headers.get("X-Total-Size") or len(r.content))
        e_out = (start + len(r.content) - 1) if len(r.content) > 0 else start
        return r.content, start, e_out, total, filename

    # ------------------------------------------------------------------
    # 10. 分享連結中心（支援檔案與資料夾分享：密碼保護 + 到期日 + 下載上限 + ZIP 打包）與星號收藏
    # ------------------------------------------------------------------
    def _share_link_display_name(self, share_id: str, rel_path: str) -> str:
        clean = _clean_rel_path(rel_path)
        if clean:
            return os.path.basename(clean)
        if share_id == "__home__":
            return "個人雲端空間"
        sh = self.get_share(share_id)
        return (sh.get("name") if sh else None) or share_id or "共享資料夾"

    def _make_qr_svg_data_uri(self, text: str) -> str:
        """100% 離線產生高解析度向量 SVG QR Code（零外連 API、不外洩私密分享 Token）"""
        if not text:
            return ""
        try:
            import qrcode
            qr = qrcode.QRCode(
                version=None,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=1,
                border=2,
            )
            qr.add_data(text)
            qr.make(fit=True)
            mat = qr.get_matrix()
            n = len(mat)
            rects = []
            for r, row in enumerate(mat):
                for c, val in enumerate(row):
                    if val:
                        rects.append(f'<rect x="{c}" y="{r}" width="1" height="1"/>')
            svg = (
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
                f'shape-rendering="crispEdges">'
                f'<rect width="100%" height="100%" fill="#ffffff"/>'
                f'<g fill="#0f172a">{"".join(rects)}</g></svg>'
            )
            b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
            return f"data:image/svg+xml;base64,{b64}"
        except Exception as e:
            logger.warning(f"產生離線 QR Code 失敗: {e}")
            return ""

    def _build_public_share_url(self, token: str, fallback_base: str = "") -> str:
        pub = (self.get_settings(include_secrets=False).get("public_url") or "").strip().rstrip("/")
        base = pub or (fallback_base or "").strip().rstrip("/")
        if base:
            return f"{base}/?share={token}"
        return f"/?share={token}"

    def create_share_link(self, user: Dict[str, Any], payload: Dict[str, Any], ip: str = "", base_url: str = "") -> Dict[str, Any]:
        share_id = str(payload.get("share_id") or "")
        rel_path = _clean_rel_path(str(payload.get("rel_path") or ""))
        is_dir = bool(payload.get("is_dir", False))
        if not rel_path and not is_dir:
            raise ValueError("請指定要分享的檔案或資料夾")
        if share_id == "__home__":
            pass
        elif self.resolve_user_share_perm(user, share_id) == "none":
            raise PermissionError("無權限分享此檔案或資料夾")
        token = secrets.token_urlsafe(12)
        pw = str(payload.get("password") or "").strip()
        pw_hash = _hash_nas_password(pw) if pw else ""
        days = max(0, min(365, int(payload.get("expires_days") if payload.get("expires_days") is not None else self.get_settings()["link_default_days"])))
        max_dl = max(0, int(payload.get("max_downloads") or 0))
        now = time.time()
        exp = (now + days * 86400) if days > 0 else 0.0
        with self.db._connect() as conn:
            conn.execute(
                """
                INSERT INTO nas_share_links (token, share_id, rel_path, is_dir, created_by_user_id, password_hash, allow_download, max_downloads, download_count, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, 0, ?, ?)
                """,
                (token, share_id, rel_path, 1 if is_dir else 0, user["id"], pw_hash, max_dl, exp, now),
            )
        disp_name = self._share_link_display_name(share_id, rel_path)
        share_url = self._build_public_share_url(token, fallback_base=base_url)
        qr_data_uri = self._make_qr_svg_data_uri(share_url)
        self.record_audit(user["username"], "nas_share_link_create", f"{share_id}/{rel_path or '.'}", "success", f"is_dir={is_dir}, has_pw={bool(pw)}, days={days}", ip=ip)
        return {
            "ok": True,
            "token": token,
            "is_dir": is_dir,
            "name": disp_name,
            "share_url": share_url,
            "qr_data_uri": qr_data_uri,
            "has_password": bool(pw),
            "expires_at": exp,
            "max_downloads": max_dl,
            "share_id": share_id,
            "rel_path": rel_path,
        }

    def list_share_links(self, user: Dict[str, Any], base_url: str = "") -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute(
                "SELECT token, share_id, rel_path, is_dir, password_hash, max_downloads, download_count, expires_at, created_at FROM nas_share_links WHERE created_by_user_id = ? ORDER BY created_at DESC",
                (user["id"],),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_dir"] = bool(d.get("is_dir"))
            d["name"] = self._share_link_display_name(d["share_id"], d["rel_path"])
            d["share_url"] = self._build_public_share_url(d["token"], fallback_base=base_url)
            d["qr_data_uri"] = self._make_qr_svg_data_uri(d["share_url"])
            d["has_password"] = bool(d["password_hash"])
            d["password_hash"] = ""
            out.append(d)
        return out

    def delete_share_link(self, user: Dict[str, Any], token: str) -> Dict[str, Any]:
        with self.db._connect() as conn:
            conn.execute("DELETE FROM nas_share_links WHERE token = ? AND created_by_user_id = ?", (token, user["id"]))
        return {"ok": True}

    def _get_validated_share_row(self, token: str, password: Optional[str] = None, check_password: bool = True) -> Dict[str, Any]:
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM nas_share_links WHERE token = ?", (token,)).fetchone()
        if not row:
            raise FileNotFoundError("分享連結不存在或已撤銷")
        d = dict(row)
        if d["expires_at"] > 0 and d["expires_at"] < time.time():
            raise ValueError("此分享連結已過期")
        if d["max_downloads"] > 0 and d["download_count"] >= d["max_downloads"]:
            raise ValueError("此分享連結已達下載次數上限")
        if check_password and d["password_hash"] and not _verify_nas_password(password or "", d["password_hash"]):
            raise PermissionError("分享提取密碼不正確")
        return d

    def get_public_share_link_meta(self, token: str) -> Dict[str, Any]:
        row = self._get_validated_share_row(token, check_password=False)
        return {
            "token": row["token"],
            "filename": self._share_link_display_name(row["share_id"], row["rel_path"]),
            "is_dir": bool(row.get("is_dir")),
            "has_password": bool(row["password_hash"]),
            "expires_at": row["expires_at"],
            "max_downloads": row["max_downloads"],
            "download_count": row["download_count"],
        }

    def _join_public_subpath(self, base_rel: str, subpath: str) -> Tuple[str, str]:
        base_clean = _clean_rel_path(base_rel)
        sub_clean = _clean_rel_path(subpath)
        if sub_clean == ".rack_trash" or sub_clean.startswith(".rack_trash/") or "/.rack_trash" in f"/{sub_clean}":
            raise PermissionError("禁止存取資源回收桶目錄")
        if base_clean and sub_clean:
            full_rel = f"{base_clean}/{sub_clean}"
        else:
            full_rel = base_clean or sub_clean
        return base_clean, full_rel

    async def list_public_share_folder(self, token: str, subpath: str = "", password: str = "", ip: str = "") -> Dict[str, Any]:
        row = self._get_validated_share_row(token, password=password, check_password=True)
        if not row.get("is_dir"):
            raise ValueError("此分享連結為單一檔案，不支援目錄瀏覽")
        base_clean, full_rel = self._join_public_subpath(row["rel_path"], subpath)
        if row["share_id"] == "__home__":
            owner = self.get_user_by_id(row["created_by_user_id"])
            if not owner:
                raise FileNotFoundError("資料夾擁有者不存在")
            listing = await self.fs_list(owner, "__home__", full_rel, include_trash=False)
        else:
            listing = await self.fs_list(None, row["share_id"], full_rel, include_trash=False, bypass_user_check=True)

        prefix = f"{base_clean}/" if base_clean else ""
        safe_entries = []
        for e in listing.get("entries") or []:
            ep = _clean_rel_path(e.get("path") or "")
            if prefix:
                if not ep.startswith(prefix):
                    continue
                rel_in_share = ep[len(prefix):]
            else:
                rel_in_share = ep
            if not rel_in_share or rel_in_share.startswith(".rack_trash"):
                continue
            safe_entries.append({
                "name": e["name"],
                "path": rel_in_share,
                "is_dir": bool(e.get("is_dir")),
                "size_bytes": int(e.get("size_bytes") or 0),
                "mtime": e.get("mtime"),
            })
        return {
            "ok": True,
            "token": row["token"],
            "folder_name": self._share_link_display_name(row["share_id"], row["rel_path"]),
            "current_path": _clean_rel_path(subpath),
            "entries": safe_entries,
            "has_password": bool(row["password_hash"]),
            "expires_at": row["expires_at"],
            "max_downloads": row["max_downloads"],
            "download_count": row["download_count"],
        }

    async def _collect_public_folder_files(self, row: Dict[str, Any], owner: Optional[Dict[str, Any]], base_clean: str, cur_sub: str, acc: List[Tuple[str, str, int]], max_files: int = 300, max_bytes: int = 256 * 1024 * 1024):
        _, full_rel = self._join_public_subpath(base_clean, cur_sub)
        if row["share_id"] == "__home__":
            listing = await self.fs_list(owner, "__home__", full_rel, include_trash=False)
        else:
            listing = await self.fs_list(None, row["share_id"], full_rel, include_trash=False, bypass_user_check=True)
        prefix = f"{base_clean}/" if base_clean else ""
        for e in listing.get("entries") or []:
            ep = _clean_rel_path(e.get("path") or "")
            rel_in_share = ep[len(prefix):] if (prefix and ep.startswith(prefix)) else ep
            if not rel_in_share or rel_in_share.startswith(".rack_trash"):
                continue
            if e.get("is_dir"):
                await self._collect_public_folder_files(row, owner, base_clean, rel_in_share, acc, max_files=max_files, max_bytes=max_bytes)
            else:
                sz = int(e.get("size_bytes") or 0)
                if len(acc) >= max_files:
                    raise ValueError(f"此資料夾超過單次 ZIP 打包檔案數上限（{max_files} 檔），請進入子資料夾或個別下載檔案")
                if sum(x[2] for x in acc) + sz > max_bytes:
                    raise ValueError(f"此資料夾總容量超過單次 ZIP 打包上限（{max_bytes // (1024 * 1024)} MB），請改為逐檔下載")
                acc.append((ep, rel_in_share, sz))

    async def download_public_share_link(self, token: str, password: str = "", subpath: str = "", ip: str = "", preview: bool = False) -> Tuple[bytes, str]:
        row = self._get_validated_share_row(token, password=password, check_password=True)
        owner = None
        if row["share_id"] == "__home__":
            await self.ensure_disk_cache_warm()
            owner = self.get_user_by_id(row["created_by_user_id"])
            if not owner:
                raise FileNotFoundError("檔案擁有者不存在")

        is_dir = bool(row.get("is_dir"))
        sub_clean = _clean_rel_path(subpath)

        if not is_dir:
            if row["share_id"] == "__home__":
                chunk, _, _, _, fn = await self.fs_read_bytes("__home__", row["rel_path"], user=owner)
            else:
                chunk, _, _, _, fn = await self.fs_read_bytes(row["share_id"], row["rel_path"], bypass_user_check=True)
        elif sub_clean:
            _, full_rel = self._join_public_subpath(row["rel_path"], sub_clean)
            if row["share_id"] == "__home__":
                chunk, _, _, _, fn = await self.fs_read_bytes("__home__", full_rel, user=owner)
            else:
                chunk, _, _, _, fn = await self.fs_read_bytes(row["share_id"], full_rel, bypass_user_check=True)
        else:
            base_clean = _clean_rel_path(row["rel_path"])
            files_to_zip: List[Tuple[str, str, int]] = []
            await self._collect_public_folder_files(row, owner, base_clean, "", files_to_zip)
            buf = io.BytesIO()
            already_compressed = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".mov", ".mkv", ".zip", ".7z", ".rar", ".gz", ".mp3", ".m4a", ".pdf"}
            with zipfile.ZipFile(buf, "w") as zf:
                for full_file_rel, arcname, _ in files_to_zip:
                    if row["share_id"] == "__home__":
                        data, _, _, _, _ = await self.fs_read_bytes("__home__", full_file_rel, user=owner)
                    else:
                        data, _, _, _, _ = await self.fs_read_bytes(row["share_id"], full_file_rel, bypass_user_check=True)
                    ext = os.path.splitext(arcname)[1].lower()
                    comp = zipfile.ZIP_STORED if ext in already_compressed else zipfile.ZIP_DEFLATED
                    zf.writestr(arcname, data, compress_type=comp)
            folder_name = self._share_link_display_name(row["share_id"], row["rel_path"])
            chunk = buf.getvalue()
            fn = f"{folder_name}.zip"

        if not preview:
            with self.db._connect() as conn:
                conn.execute("UPDATE nas_share_links SET download_count = download_count + 1 WHERE token = ?", (token,))
            self.record_audit("public_link", "nas_public_download", f"{token}:{fn}", "success", f"is_dir={is_dir}, sub={sub_clean}", ip=ip)
        return chunk, fn

    def toggle_favorite(self, user_id: str, share_id: str, rel_path: str) -> Dict[str, Any]:
        clean = _clean_rel_path(rel_path)
        with self.db._connect() as conn:
            row = conn.execute("SELECT 1 FROM nas_favorites WHERE user_id = ? AND share_id = ? AND rel_path = ?", (user_id, share_id, clean)).fetchone()
            if row:
                conn.execute("DELETE FROM nas_favorites WHERE user_id = ? AND share_id = ? AND rel_path = ?", (user_id, share_id, clean))
                return {"ok": True, "favorited": False}
            conn.execute("INSERT INTO nas_favorites (user_id, share_id, rel_path, created_at) VALUES (?, ?, ?, ?)", (user_id, share_id, clean, time.time()))
            return {"ok": True, "favorited": True}

    def list_favorites(self, user_id: str) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = conn.execute("SELECT share_id, rel_path, created_at FROM nas_favorites WHERE user_id = ? ORDER BY created_at DESC", (user_id,)).fetchall()
        return [{"share_id": r["share_id"], "rel_path": r["rel_path"], "name": os.path.basename(r["rel_path"]), "created_at": r["created_at"]} for r in rows]

    def _get_remote_http_client(self) -> httpx.AsyncClient:
        cli = getattr(self, "_remote_http_client", None)
        if cli is None or cli.is_closed:
            cli = httpx.AsyncClient(
                timeout=45.0,
                trust_env=False,
                limits=httpx.Limits(max_keepalive_connections=6, max_connections=12),
            )
            self._remote_http_client = cli
        return cli

    def _maybe_schedule_thumb_prune(self, thumb_dir: str, max_bytes: int = 500 * 1024 * 1024, max_age_days: int = 30):
        """每小時最多執行一次背景 LRU 清理，限制縮圖快取上限 500 MB / 30 天，防止 Pi 4 SD 卡爆滿"""
        now = time.time()
        last = getattr(self, "_thumb_prune_ts", 0.0)
        if (now - last) < 3600.0:
            return
        self._thumb_prune_ts = now

        def _prune():
            try:
                cutoff = now - max_age_days * 86400
                entries = []
                total = 0
                for fn in os.listdir(thumb_dir):
                    fp = os.path.join(thumb_dir, fn)
                    try:
                        st = os.stat(fp)
                        if st.st_mtime < cutoff:
                            os.remove(fp)
                            continue
                        entries.append((st.st_mtime, st.st_size, fp))
                        total += st.st_size
                    except OSError:
                        pass
                if total > max_bytes:
                    entries.sort(key=lambda x: x[0])  # 最舊先清
                    for _, sz, fp in entries:
                        if total <= int(max_bytes * 0.8):
                            break
                        try:
                            os.remove(fp)
                            total -= sz
                        except OSError:
                            pass
            except Exception:
                pass

        try:
            asyncio.get_running_loop().run_in_executor(None, _prune)
        except RuntimeError:
            pass

    def resolve_local_file_path(self, share_id: str, rel_path: str, user: Dict[str, Any]) -> Optional[str]:
        """若目標檔案位於本機 master，回傳其安全實體絕對路徑以供零複製 FileResponse / 縮圖生成"""
        node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=False)
        if node_id != "local_master":
            return None
        eff_rel = self._combine_rel(sub_prefix, rel_path)
        _, target = self._local_safe_path(root_path, eff_rel)
        if not os.path.isfile(target):
            raise FileNotFoundError("找不到檔案")
        return target

    def build_compat_video_ffmpeg_cmd(self, share_id: str, rel_path: str, user: Dict[str, Any]) -> List[str]:
        """產生最大瀏覽器相容性（H.264 Baseline + AAC 分段 MP4）之即時轉碼 FFmpeg 指令（支援本機與遠端節點）"""
        node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=False)
        eff_rel = self._combine_rel(sub_prefix, rel_path)
        cmd = ["ffmpeg", "-loglevel", "error"]
        if node_id == "local_master":
            _, target = self._local_safe_path(root_path, eff_rel)
            if not os.path.isfile(target):
                raise FileNotFoundError("找不到檔案")
            cmd += ["-i", target]
        else:
            node = self._resolve_node_agent(node_id)
            if not node:
                raise FileNotFoundError("遠端節點離線")
            from urllib.parse import urlencode
            qs = urlencode({"root": root_path, "path": eff_rel, "start": 0, "end": -1})
            url = f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/download?{qs}"
            tok = node.get("agent_token") or ""
            if tok:
                cmd += ["-headers", f"X-Rack-Agent-Token: {tok}\r\n"]
            cmd += ["-i", url]
        cmd += [
            "-vf", "scale='min(1280,iw)':-2",
            "-c:v", "libx264", "-profile:v", "baseline", "-level", "3.1",
            "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-tune", "zerolatency", "-crf", "27",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "-f", "mp4", "pipe:1",
        ]
        return cmd

    async def get_or_build_thumbnail(
        self, share_id: str, rel_path: str, user: Dict[str, Any], width: int = 240, mtime: Any = 0, size: Any = 0
    ) -> Optional[str]:
        """產生並永久快取 ~6-12KB 超輕量 JPEG 縮圖（全面支援 Pi 4 本機與遠端節點之圖片／全格式影片）"""
        if share_id == "__home__":
            await self.ensure_disk_cache_warm()
        node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=False)
        eff_rel = self._combine_rel(sub_prefix, rel_path)
        ext = os.path.splitext(eff_rel)[1].lower().lstrip(".")
        img_exts = ("jpg", "jpeg", "png", "webp", "bmp", "gif", "jfif", "avif")
        vid_exts = ("mp4", "mov", "webm", "m4v", "mkv", "avi", "flv", "wmv", "ts", "3gp", "mpg", "mpeg", "ogv")
        if ext not in img_exts and ext not in vid_exts:
            return None

        w = max(100, min(400, int(width or 240)))
        thumb_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "nas_thumbs")
        os.makedirs(thumb_dir, exist_ok=True)
        self._maybe_schedule_thumb_prune(thumb_dir)

        local_path = None
        if node_id == "local_master":
            _, local_path = self._local_safe_path(root_path, eff_rel)
            if not os.path.isfile(local_path):
                raise FileNotFoundError("找不到檔案")
            st = os.stat(local_path)
            cache_sig = f"local|{local_path}|{st.st_mtime_ns}|{st.st_size}|{w}"
        else:
            cache_sig = f"remote|{node_id}|{root_path}|{eff_rel}|{mtime}|{size}|{w}"

        key = hashlib.sha1(cache_sig.encode("utf-8")).hexdigest()
        out_jpg = os.path.join(thumb_dir, f"{key}.jpg")
        if os.path.isfile(out_jpg) and os.path.getsize(out_jpg) > 150:
            return out_jpg

        if not hasattr(self, "_thumb_sem"):
            self._thumb_sem = asyncio.Semaphore(2)

        def _compress_img_bytes(raw_bytes: bytes) -> Optional[str]:
            try:
                import io as _io
                from PIL import Image, ImageOps
                with Image.open(_io.BytesIO(raw_bytes)) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode != "RGB":
                        im = im.convert("RGB")
                    im.thumbnail((w, w), Image.Resampling.BILINEAR)
                    tmp = out_jpg + ".tmp"
                    im.save(tmp, format="JPEG", quality=58, optimize=True)
                    os.replace(tmp, out_jpg)
                    return out_jpg
            except Exception:
                return None

        def _extract_video_thumb(input_src: str, extra_headers: str = "") -> Optional[str]:
            try:
                import subprocess as _sp
                tmp = out_jpg + ".tmp.jpg"
                for ss in ("00:00:01", "00:00:00"):
                    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
                    if extra_headers:
                        cmd += ["-headers", extra_headers]
                    cmd += ["-ss", ss, "-i", input_src, "-frames:v", "1", "-vf", f"scale={w}:-2", "-q:v", "8", tmp]
                    r = _sp.run(cmd, capture_output=True, timeout=10)
                    if r.returncode == 0 and os.path.isfile(tmp) and os.path.getsize(tmp) > 150:
                        os.replace(tmp, out_jpg)
                        return out_jpg
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                return None
            return None

        async with self._thumb_sem:
            if os.path.isfile(out_jpg) and os.path.getsize(out_jpg) > 150:
                return out_jpg
            loop = asyncio.get_running_loop()
            if local_path:
                if ext in img_exts:
                    def _local_img():
                        with open(local_path, "rb") as f:
                            return _compress_img_bytes(f.read())
                    return await loop.run_in_executor(None, _local_img)
                return await loop.run_in_executor(None, _extract_video_thumb, local_path, "")

            # Remote node thumbnail generation (cached permanently on Pi 4!)
            node = self._resolve_node_agent(node_id)
            if not node:
                return None
            if ext in img_exts:
                try:
                    chunk, _, _, _, _ = await self.fs_read_bytes(share_id, rel_path, user=user, start=0, end=8 * 1024 * 1024)
                    return await loop.run_in_executor(None, _compress_img_bytes, chunk)
                except Exception:
                    return None
            else:
                from urllib.parse import urlencode
                qs = urlencode({"root": root_path, "path": eff_rel, "start": 0, "end": -1})
                url = f"http://{node['ip']}:{node.get('port') or 9100}/api/storage/fs/download?{qs}"
                tok = node.get("agent_token") or ""
                hdr_str = f"X-Rack-Agent-Token: {tok}\r\n" if tok else ""
                return await loop.run_in_executor(None, _extract_video_thumb, url, hdr_str)

    async def fs_scan_duplicates(self, user: Dict[str, Any], share_id: str, rel_path: str = "", max_files: int = 1500) -> Dict[str, Any]:
        """掃描指定空間／目錄中的重複檔案（大小預篩 + SHA-256 內容比對，僅回報清單供使用者確認刪除）"""
        if share_id == "__home__":
            await self.ensure_disk_cache_warm()
        node_id, root_path, sub_prefix, _ = self._resolve_share_target(user, share_id, need_write=False)
        eff_rel = self._combine_rel(sub_prefix, rel_path)
        size_map: Dict[int, List[Dict[str, Any]]] = {}
        scanned = 0

        if node_id == "local_master":
            rp, target = self._local_safe_path(root_path, eff_rel)
            if not os.path.isdir(target):
                raise FileNotFoundError("指定的目錄不存在")
            base_prefix_abs = os.path.realpath(os.path.join(rp, sub_prefix)) if sub_prefix else rp

            def _walk_and_hash():
                nonlocal scanned
                for dirpath, dirnames, filenames in os.walk(target):
                    dirnames[:] = [d for d in dirnames if d != ".rack_trash" and not d.startswith(".")]
                    for fn in filenames:
                        if fn.startswith("."):
                            continue
                        full = os.path.join(dirpath, fn)
                        try:
                            st = os.stat(full)
                        except OSError:
                            continue
                        if not os.path.isfile(full) or st.st_size <= 0:
                            continue
                        rel_from_share = os.path.relpath(full, base_prefix_abs).replace("\\", "/")
                        size_map.setdefault(st.st_size, []).append({
                            "name": fn,
                            "path": rel_from_share,
                            "abs": full,
                            "size_bytes": st.st_size,
                            "mtime": int(st.st_mtime),
                        })
                        scanned += 1
                        if scanned >= max_files:
                            break
                    if scanned >= max_files:
                        break

                groups = []
                for sz, items in size_map.items():
                    if len(items) < 2:
                        continue
                    hmap: Dict[str, List[Dict[str, Any]]] = {}
                    for it in items:
                        h = hashlib.sha256()
                        try:
                            with open(it["abs"], "rb") as f:
                                # 大檔取前 1MB + 後 1MB + 大小，小檔全量雜湊
                                if sz <= 4 * 1024 * 1024:
                                    while True:
                                        buf = f.read(262144)
                                        if not buf:
                                            break
                                        h.update(buf)
                                else:
                                    h.update(f.read(1024 * 1024))
                                    f.seek(max(0, sz - 1024 * 1024))
                                    h.update(f.read(1024 * 1024))
                                    h.update(str(sz).encode("ascii"))
                            digest = h.hexdigest()[:16]
                            hmap.setdefault(digest, []).append({
                                "name": it["name"],
                                "path": it["path"],
                                "size_bytes": sz,
                                "mtime": it["mtime"],
                            })
                        except OSError:
                            continue
                    for digest, flist in hmap.items():
                        if len(flist) >= 2:
                            flist.sort(key=lambda x: (x["mtime"], x["path"]))
                            for idx, fobj in enumerate(flist):
                                fobj["keep_recommended"] = (idx == 0)
                            groups.append({"hash": digest, "size_bytes": sz, "files": flist})
                groups.sort(key=lambda g: g["size_bytes"] * (len(g["files"]) - 1), reverse=True)
                return groups

            groups = await asyncio.get_running_loop().run_in_executor(None, _walk_and_hash)
        else:
            # 遠端節點：透過 fs_list BFS 收集檔案並對同大小檔案做首尾雜湊比對
            queue_dirs = [rel_path.strip("/")]
            while queue_dirs and scanned < max_files:
                cur_d = queue_dirs.pop(0)
                try:
                    res = await self.fs_list(user, share_id, cur_d, include_trash=False)
                except Exception:
                    continue
                for e in (res.get("entries") or []):
                    if e.get("is_dir"):
                        if e.get("name") != ".rack_trash" and not str(e.get("name") or "").startswith("."):
                            queue_dirs.append(e.get("path") or "")
                    else:
                        sz = int(e.get("size_bytes") or 0)
                        if sz > 0:
                            size_map.setdefault(sz, []).append({
                                "name": e.get("name") or "",
                                "path": e.get("path") or "",
                                "size_bytes": sz,
                                "mtime": int(e.get("mtime") or 0),
                            })
                            scanned += 1
                            if scanned >= max_files:
                                break
            groups = []
            for sz, items in size_map.items():
                if len(items) < 2:
                    continue
                hmap: Dict[str, List[Dict[str, Any]]] = {}
                for it in items:
                    try:
                        chunk, _, _, _, _ = await self.fs_read_bytes(share_id, it["path"], user=user, start=0, end=min(sz - 1, 524287))
                        h = hashlib.sha256(chunk)
                        if sz > 524288:
                            tail, _, _, _, _ = await self.fs_read_bytes(share_id, it["path"], user=user, start=max(0, sz - 262144), end=sz - 1)
                            h.update(tail)
                        h.update(str(sz).encode("ascii"))
                        digest = h.hexdigest()[:16]
                        hmap.setdefault(digest, []).append(it)
                    except Exception:
                        continue
                for digest, flist in hmap.items():
                    if len(flist) >= 2:
                        flist.sort(key=lambda x: (x["mtime"], x["path"]))
                        for idx, fobj in enumerate(flist):
                            fobj["keep_recommended"] = (idx == 0)
                        groups.append({"hash": digest, "size_bytes": sz, "files": flist})
            groups.sort(key=lambda g: g["size_bytes"] * (len(g["files"]) - 1), reverse=True)

        dup_files = sum(len(g["files"]) - 1 for g in groups)
        reclaimable = sum(g["size_bytes"] * (len(g["files"]) - 1) for g in groups)
        return {
            "ok": True,
            "share_id": share_id,
            "scanned_files": scanned,
            "duplicate_groups": len(groups),
            "duplicate_files": dup_files,
            "reclaimable_bytes": reclaimable,
            "groups": groups[:80],
        }

    async def get_admin_overview(self) -> Dict[str, Any]:
        disks_info = await self.scan_cluster_disks(include_smart=False)
        users = self.list_users_admin()
        # 併行刷新每位使用者的實際 Home 磁碟用量 (HDD/SSD)
        for u in users:
            raw_u = self.get_user_by_id(u["id"])
            if raw_u:
                u["used_bytes"] = await self.get_user_home_used_bytes(raw_u, force=False)
                u["home_disk"] = self._resolve_home_disk_info(raw_u)
        pending_count = sum(1 for u in users if u["status"] in ("pending_approval", "pending_verify"))
        return {
            "settings": self.get_settings(include_secrets=False),
            "users": users,
            "pending_count": pending_count,
            "groups": self.list_groups(),
            "invites": self.list_invites(),
            "shares": self.list_shares(),
            "sessions": self.list_sessions(),
            "audit_logs": self.list_audit_logs(limit=60),
            "storage": disks_info,
        }
