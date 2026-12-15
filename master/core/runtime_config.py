# ==============================================================================
#  Rack Master v11.0 - 執行期環境組態解析器 (去個人化硬編碼核心)
#  原則：所有網段、網域、密碼與 Token 均優先取自環境變數或 SQLite 加密設定，
#       原始碼中絕不寫死任何個人環境 IP、網域或明文密碼。
# ==============================================================================

import os
from typing import List, Optional, Tuple


def get_env_str(key: str, default: str = "") -> str:
    val = os.environ.get(key)
    return val.strip() if val is not None else default


def get_cors_origins(db=None) -> List[str]:
    """動態彙整允許的 CORS 來源（環境變數 + SQLite 設定，不含硬編碼個人網域）"""
    origins: List[str] = []
    raw_env = get_env_str("RACKMASTER_CORS_ORIGINS", "")
    for o in raw_env.split(","):
        o = o.strip().rstrip("/")
        if o and o not in origins:
            origins.append(o)
    if db is not None:
        for meta_key in ("public_origin", "nas_public_url", "extra_cors_origins"):
            try:
                val = (db.get_meta(meta_key) or "").strip()
                for part in val.split(","):
                    part = part.strip().rstrip("/")
                    if part.startswith(("http://", "https://")) and part not in origins:
                        origins.append(part)
            except Exception:
                pass
    return origins


def get_openclaw_token(db=None) -> str:
    tok = get_env_str("RACKMASTER_OPENCLAW_TOKEN", "")
    if tok:
        return tok
    if db is not None:
        try:
            saved = db.get_meta("openclaw_gateway_token")
            if saved:
                return db.security.decrypt_secret(saved)
        except Exception:
            pass
    return ""


def get_tft_credentials(config_yaml_path: Optional[str] = None) -> Tuple[str, str]:
    """為本機 2.8 吋實體螢幕讀取登入憑證（環境變數 -> 本機未追蹤 config.yaml -> 空值）"""
    user = get_env_str("RACKMASTER_TFT_USER", "")
    pwd = get_env_str("RACKMASTER_TFT_PASS", "")
    if user and pwd:
        return user, pwd
    cfg_path = config_yaml_path or os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "config.yaml")
    )
    if os.path.exists(cfg_path):
        try:
            import yaml
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            if not user:
                user = str((cfg.get("router") or {}).get("username") or "admin")
            if not pwd:
                pwd = str((cfg.get("master") or {}).get("ssh_pass") or "")
        except Exception:
            pass
    return (user or "admin"), pwd
