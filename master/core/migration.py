# ==============================================================================
#  Rack Master v2.0 - 無痛舊版遷移與執行期配置組裝器 (Config -> Encrypted SQLite)
# ==============================================================================

import os
import yaml
import logging
from typing import Dict, Any

from core.database import DatabaseManager
from core.licensing import LicenseManager

logger = logging.getLogger("RackMaster.Migration")


def bootstrap_or_migrate(db: DatabaseManager, config_path: str) -> Dict[str, Any]:
    """
    啟動時自動判斷：
    1. 若 SQLite 已完成初始化 (setup_completed=true)，直接從加密 SQLite 組裝執行期設定。
    2. 若偵測到舊版 config.yaml 含有既有設備，自動無感遷移至加密 SQLite：
       - 從 config.yaml 或環境變數建立初始管理員帳號
       - 簽發預設 Pro 旗艦永久授權碼
       - 加密匯入所有設備 SSH 帳密、GPIO 腳位、路由器/交換機/HA Token 與夜間模式設定
    3. 若為全新空白安裝，保持 setup_completed=false，引導進入「首次開機設定精靈 (Onboarding Wizard)」。
    """
    raw_yaml = {}
    if config_path and os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                raw_yaml = yaml.safe_load(f) or {}
        except Exception as e:
            logger.warning(f"讀取舊版設定檔失敗: {e}")

    if not db.is_setup_completed():
        legacy_devices = raw_yaml.get("devices") or []
        if len(legacy_devices) > 0:
            logger.info(f"偵測到既有叢集配置 ({len(legacy_devices)} 台設備)，正在無痛升級遷移至加密 SQLite...")
            _migrate_legacy_yaml_to_db(db, raw_yaml)
        else:
            # 全新安裝預設參數
            if db.get_meta("electricity_rate_twd") is None:
                db.set_meta("electricity_rate_twd", "3.5")
            if db.get_meta("currency") is None:
                db.set_meta("currency", "TWD")
            if db.get_meta("rack_name") is None:
                db.set_meta("rack_name", "Rack Master 智慧機櫃")

    return build_runtime_config(db, raw_yaml)


def _migrate_legacy_yaml_to_db(db: DatabaseManager, cfg: Dict[str, Any]):
    # 1. 建立初始管理員（僅從 config.yaml 或環境變數讀取，無硬編碼明文密碼）
    if db.count_users() == 0:
        admin_user = cfg.get("router", {}).get("username") or os.environ.get("RACKMASTER_INIT_ADMIN", "admin")
        admin_pass = str(
            cfg.get("master", {}).get("ssh_pass")
            or os.environ.get("RACKMASTER_INIT_PASS", "")
        )
        if admin_pass:
            db.upsert_user(admin_user, admin_pass, role="admin")

    # 2. 若環境變數指定授權金鑰則自動套用（無則預設 Community 版，避免硬編碼商業金鑰）
    if not db.get_meta("license_key"):
        env_lic = os.environ.get("RACKMASTER_LICENSE_KEY", "").strip()
        if env_lic:
            db.set_meta("license_key", env_lic)

    db.set_meta("electricity_rate_twd", "3.5")
    db.set_meta("currency", "TWD")
    db.set_meta("rack_name", cfg.get("rack_name") or "Rack Master 智慧機櫃")

    # 3. 匯入 GPIO 與已知 MAC
    gpio_pins = cfg.get("gpio", {}).get("pins", {}) or {}
    known_macs = cfg.get("night_mode", {}).get("known_macs", {}) or {}

    # 4. 匯入所有設備與專屬 Agent Token
    for idx, dev in enumerate(cfg.get("devices", [])):
        did = dev.get("id")
        if not did:
            continue
        dtype = dev.get("type", "rpi_worker")
        driver = "agent"
        extra_cfg = {}
        ssh_user = dev.get("ssh_user", "root")
        ssh_pass = str(dev.get("ssh_pass", ""))

        if dtype == "switch" or did == "cm754":
            sw = cfg.get("switch", {})
            driver = "cm754"
            extra_cfg = {
                "username": sw.get("username", "Nono_Switch"),
                "password": str(sw.get("password", "")),
            }
        elif dtype == "router" or did == "asus_router":
            rt = cfg.get("router", {})
            driver = "asus_router"
            extra_cfg = {
                "username": rt.get("username", "Nono"),
                "password": str(rt.get("password", "")),
            }

        db.upsert_device(
            {
                "id": did,
                "rack_id": "default",
                "name": dev.get("name", did),
                "hostname": dev.get("hostname", ""),
                "category": dev.get("category", "節點"),
                "type": dtype,
                "driver": driver,
                "ip": dev.get("ip", "127.0.0.1"),
                "port": int(dev.get("port", 9100)),
                "mac": dev.get("mac") or known_macs.get(did, ""),
                "gpio_pin": gpio_pins.get(did),
                "ssh_user": ssh_user,
                "ssh_pass": ssh_pass,
                "agent_token": db.security.generate_agent_token(),
                "extra_config": extra_cfg,
                "paired": 1,
                "sort_order": idx,
            }
        )

    # 5. 匯入外部整合服務設定 (加密儲存密碼與 Token)
    from core.net_env import detect_default_gateway, detect_local_cidr
    _gw = detect_default_gateway()
    _cidr = detect_local_cidr()
    sw = cfg.get("switch", {})
    if sw:
        db.set_service_config(
            "switch",
            sw.get("enabled", True),
            {"id": sw.get("id", "cm754"), "name": sw.get("name", "Managed Switch"), "ip": sw.get("ip", ""), "driver": sw.get("driver", "cm754"), "username": sw.get("username", "")},
            {"password": str(sw.get("password", ""))},
        )

    rt = cfg.get("router", {})
    if rt:
        db.set_service_config(
            "router",
            rt.get("enabled", True),
            {"id": rt.get("id", "asus_router"), "name": rt.get("name", "ASUS 路由器"), "ip": rt.get("ip", _gw), "driver": rt.get("driver", "asus_router"), "username": rt.get("username", "")},
            {"password": str(rt.get("password", ""))},
        )

    ha = cfg.get("homeassistant", {})
    if ha:
        db.set_service_config(
            "homeassistant",
            ha.get("enabled", True),
            {"url": ha.get("url", "http://homeassistant.local:8123")},
            {"access_token": str(ha.get("access_token", ""))},
        )

    ph = cfg.get("pihole", {})
    if ph:
        db.set_service_config(
            "pihole",
            ph.get("enabled", True),
            {"api_url": ph.get("api_url", "http://127.0.0.1:8081/admin/api.php"), "admin_ui_url": ph.get("admin_ui_url", "http://127.0.0.1:8081/admin")},
            {"api_token": str(ph.get("api_token", ""))},
        )

    ts = cfg.get("tailscale", {})
    if ts:
        db.set_service_config(
            "tailscale",
            ts.get("enabled", True),
            {"subnet_route": ts.get("subnet_route", _cidr), "enable_tailscale_ssh": ts.get("enable_tailscale_ssh", True)},
            {},
        )

    nm = cfg.get("night_mode", {})
    if nm:
        db.set_service_config("night_mode", True, nm, {})

    gpio_cfg = cfg.get("gpio", {})
    if gpio_cfg:
        db.set_service_config("gpio", gpio_cfg.get("enabled", True), gpio_cfg, {})

    master_cfg = cfg.get("master", {})
    if master_cfg:
        pub_m = {k: v for k, v in master_cfg.items() if k != "ssh_pass"}
        db.set_service_config("master", True, pub_m, {"ssh_pass": str(master_cfg.get("ssh_pass", ""))})

    db.set_meta("setup_completed", "true")
    logger.info("✓ 舊版 config.yaml 已完整加密遷移至 SQLite (rackmaster.db)！")


def build_runtime_config(db: DatabaseManager, fallback_yaml: Dict[str, Any] = None) -> Dict[str, Any]:
    """從加密 SQLite 組裝記憶體內的執行期字典，讓既有 Collector / NightMode / HA / PiHole 無縫運作"""
    base = dict(fallback_yaml or {})
    base.setdefault("server", {"host": "0.0.0.0", "port": 8080, "refresh_interval": 2.0})

    devices = db.list_devices(include_secrets=True)
    if devices or db.is_setup_completed():
        base["devices"] = devices

        gpio_pins = {d["id"]: d["gpio_pin"] for d in devices if d.get("gpio_pin") is not None}
        gpio_svc = db.get_service_config("gpio", include_secrets=True)
        base["gpio"] = {
            "enabled": gpio_svc.get("enabled", True),
            "press_duration_short": gpio_svc.get("press_duration_short", 0.5),
            "press_duration_long": gpio_svc.get("press_duration_long", 5.0),
            "pins": gpio_pins or gpio_svc.get("pins", {}),
        }

        for key in ("master", "switch", "router", "homeassistant", "pihole", "tailscale", "night_mode"):
            svc = db.get_service_config(key, include_secrets=True)
            if svc:
                base[key] = svc

        # 同步 known_macs 給夜間模式 WoL 使用
        nm = base.setdefault("night_mode", {})
        macs = dict(nm.get("known_macs") or {})
        for d in devices:
            if d.get("mac"):
                macs[d["id"]] = d["mac"]
        nm["known_macs"] = macs

    return base
