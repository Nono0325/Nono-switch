# ==============================================================================
#  Rack Master v11.0 - 微核心插件化管理引擎 (Modular Plugin Manager)
#  功能：
#    1. 區分「受保護核心模組 (Core)」與「可插拔官方/自訂插件 (Add-ons)」
#    2. 支援完整 CRUD：列出、啟用/停用、修改設定與名稱圖示、安裝自訂插件、
#       刪除/卸載非核心插件、從官方目錄一鍵重新安裝、以及還原原廠預設
#    3. 驅動前端側邊欄動態顯示與自訂內嵌插件工作台
# ==============================================================================

import re
import json
import time
import copy
import logging
from typing import Dict, Any, List, Optional

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.PluginManager")

PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
VALID_GROUPS = ("home", "ai", "infra", "ops", "extras", "system")

# 官方內建核心模組與可插拔 Add-on 目錄
OFFICIAL_CATALOG: List[Dict[str, Any]] = [
    # --- Core OS (受保護，不可刪除，但可微調顯示標籤與設定) ---
    {
        "id": "core_rack",
        "tab_id": "rack",
        "name": "總覽與快捷啟動",
        "icon": "🏠",
        "group": "home",
        "version": "11.0.0",
        "description": "全機櫃節點監控、狀態卡片與快速導覽中樞（系統核心）",
        "tier": "community",
        "core": True,
        "removable": False,
        "enabled": True,
        "source": "core",
        "config": {},
    },
    {
        "id": "core_nas",
        "tab_id": "nas",
        "name": "NAS 與時光機",
        "icon": "💾",
        "group": "infra",
        "version": "11.0.0",
        "description": "獨立 Cloud NAS 私有雲、PCIe/USB 磁碟掛載、Restic 快照與 QR 分享",
        "tier": "community",
        "core": True,
        "removable": False,
        "enabled": True,
        "source": "core",
        "config": {},
    },
    {
        "id": "core_netsec",
        "tab_id": "netsec",
        "name": "網安、AdGuard 與蜜罐",
        "icon": "🛡️",
        "group": "ops",
        "version": "11.0.0",
        "description": "雙層防火牆、AdGuard 去廣告 DNS、Canary 誘捕蜜罐與 SSH TOFU 安全防護",
        "tier": "community",
        "core": True,
        "removable": False,
        "enabled": True,
        "source": "core",
        "config": {},
    },
    {
        "id": "core_energy",
        "tab_id": "energy",
        "name": "電費月報與溫控",
        "icon": "⚡",
        "group": "ops",
        "version": "11.0.0",
        "description": "即時功耗估算、夜間省電排程、主動溫控與 AI 維運看門狗",
        "tier": "community",
        "core": True,
        "removable": False,
        "enabled": True,
        "source": "core",
        "config": {},
    },
    {
        "id": "core_settings",
        "tab_id": "settings",
        "name": "系統設定與 OTA",
        "icon": "⚙️",
        "group": "system",
        "version": "11.0.0",
        "description": "Ed25519 授權、Auto-OTA v2 自動更新、RBAC 權限與插件管理中心",
        "tier": "community",
        "core": True,
        "removable": False,
        "enabled": True,
        "source": "core",
        "config": {},
    },
    # --- Official Add-ons (可啟用/停用、可修改、可刪除卸載、可一鍵重裝) ---
    {
        "id": "addon_courses",
        "tab_id": "courses",
        "name": "課程講義秒查",
        "icon": "🎓",
        "group": "ai",
        "version": "1.2.0",
        "description": "課程 PPT / PDF / 講義自動分類整理、重複偵測、快速預覽與本地 AI 秒查",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {"auto_classify": True},
    },
    {
        "id": "addon_openwebui",
        "tab_id": "openwebui",
        "name": "Open WebUI 對話",
        "icon": "💬",
        "group": "ai",
        "version": "1.1.0",
        "description": "內嵌式私有 AI 對話工作台（承載於 8GB RAM 節點）",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_openclaw",
        "tab_id": "openclaw",
        "name": "OpenClaw 代理",
        "icon": "🤖",
        "group": "ai",
        "version": "1.1.0",
        "description": "自主 AI 代理控制台與區網自動配對整合",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_ai_pool",
        "tab_id": "ai",
        "name": "模型雷達與算力池",
        "icon": "🔥",
        "group": "ai",
        "version": "2.0.0",
        "description": "全機櫃本地模型自動搜尋、RTX 4070 彈性算力池與智慧極速/深度分流",
        "tier": "pro",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {"smart_routing": True},
    },
    {
        "id": "addon_devstudio",
        "tab_id": "devstudio",
        "name": "AI 開發工廠",
        "icon": "🛠️",
        "group": "ai",
        "version": "1.3.0",
        "description": "自然語言多檔生成、AST 安全閘門與隔離沙盒自動修復",
        "tier": "pro",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_docker",
        "tab_id": "docker",
        "name": "容器與私有雲應用",
        "icon": "🐳",
        "group": "infra",
        "version": "1.4.0",
        "description": "跨節點 Docker 艦隊管理、安全升級快照與一鍵失敗回滾",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_ha",
        "tab_id": "ha",
        "name": "智慧家庭 HA",
        "icon": "🏡",
        "group": "ops",
        "version": "1.2.0",
        "description": "Home Assistant 與 Google Home IPv6 Matter 橋接雙向控制",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_quant",
        "tab_id": "quant",
        "name": "OKX 量化模擬",
        "icon": "📈",
        "group": "extras",
        "version": "1.5.0",
        "description": "選裝金融研究模組：紙上/模擬盤策略演練、硬風控熔斷與 Walk-Forward 訓練（非投資建議）",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {"disclaimer_required": True},
    },
    {
        "id": "addon_news",
        "tab_id": "news",
        "name": "每日國際新聞",
        "icon": "📰",
        "group": "extras",
        "version": "1.3.0",
        "description": "自訂關注關鍵字 RSS 情報聚合與每日本地 AI 繁中晨報",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_github",
        "tab_id": "github_trending",
        "name": "GitHub 熱門專案",
        "icon": "🐙",
        "group": "extras",
        "version": "1.1.0",
        "description": "本週 GitHub Trending 趨勢雷達、書籤收藏與本地 AI 30 秒 README 速讀",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_privacy_ai",
        "tab_id": "privacy_ai",
        "name": "隱私 AI 實驗室",
        "icon": "🧪",
        "group": "system",
        "version": "1.0.0",
        "description": "去中心化隱私授權帳本、雙層 LDP 與 Dueling DDQN 實驗沙盒（可自由停用或刪除）",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    {
        "id": "addon_tft",
        "tab_id": "tft",
        "name": "2.8 吋實體螢幕",
        "icon": "🖥️",
        "group": "system",
        "version": "1.2.0",
        "description": "ILI9341 機櫃正面實體觸控面板遠端畫面、背光、息屏與 AI 告警聯動",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    # --- v11.1 原生輕量插件 (P1–P4) ---
    {
        "id": "addon_voice_notes",
        "tab_id": "voice_notes",
        "name": "語音轉文字 AI 筆記",
        "icon": "🎙️",
        "group": "ai",
        "version": "1.0.0",
        "description": "P1 原生插件：上傳課堂／會議錄音或貼上逐字稿，由本地 Whisper + Ollama 自動整理重點與待辦",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {"default_model": "auto:fast"},
    },
    {
        "id": "addon_subscriptions",
        "tab_id": "subscriptions",
        "name": "訂閱與保固管家",
        "icon": "📦",
        "group": "extras",
        "version": "1.0.0",
        "description": "P2 原生插件：集中管理每月訂閱、固定帳單與機櫃硬體保固，到期前 3 天自動告警防忘記退訂",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {"default_remind_days": 3},
    },
    {
        "id": "addon_web_clipper",
        "tab_id": "web_clipper",
        "name": "AI 網頁剪藏庫",
        "icon": "🔖",
        "group": "ai",
        "version": "1.0.0",
        "description": "P3 原生插件：貼上網址即離線永久存檔全文，並以本地 AI 自動摘要重點與分類標籤（內建 SSRF 防護）",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {"default_model": "auto:fast"},
    },
    {
        "id": "addon_net_diag",
        "tab_id": "net_diag",
        "name": "網路診斷工具箱",
        "icon": "📡",
        "group": "ops",
        "version": "1.0.0",
        "description": "P4 原生插件：Ping、TCP 埠口檢測、DNS／AdGuard 去廣告驗證、區網測速與 Wake-on-LAN 紀錄",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
    # --- v11.2 原生插件 (P11 資工碩班二階報名雷達 & AI 書審顧問) ---
    {
        "id": "addon_cs_grad_hub",
        "tab_id": "cs_grad",
        "name": "資工碩班書審雷達",
        "icon": "🎓",
        "group": "ai",
        "version": "1.0.0",
        "description": "P11 原生插件：全台 20+ 所資工所二階報名搜尋雷達、書審 7 大分類整理、多校一鍵 PDF 合併打包，以及本地 Ollama AI 審查委員 6 維度建議與二階口試模擬",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {"default_model": "auto:deep", "remind_days": [7, 3, 1]},
    },
    # --- v12.3 原生插件 (Femme Soule Discord AI 陪聊設定中樞) ---
    {
        "id": "addon_femme_soule_bot",
        "tab_id": "femme_soule",
        "name": "Femme Soule 陪聊機器人",
        "icon": "🍷",
        "group": "ai",
        "version": "1.0.0",
        "description": "《酒鬼女神的酒詭》病嬌酒鬼女神 Discord AI 陪聊控制中心：服務啟停、機櫃本地模型切換、病嬌度與自訂人設熱更新、常客好感與日誌檢視",
        "tier": "community",
        "core": False,
        "removable": True,
        "enabled": True,
        "source": "official",
        "config": {},
    },
]

# Plugin SDK v2：一鍵容器化插件目錄 (P5–P10)，支援安裝前資源防呆、SSH TOFU 部署與安全卸載
DOCKER_PLUGIN_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "docker_stirling_pdf",
        "code": "P5",
        "name": "離線 PDF 全能工具箱",
        "icon": "📄",
        "group": "ai",
        "container_name": "rack-stirling-pdf",
        "image": "frooodle/s-pdf:latest",
        "default_node": "kali_pi4_8g",
        "host_port": 8085,
        "container_port": 8080,
        "min_ram_mb": 300,
        "data_dir": "/opt/rack-plugins/stirling-pdf",
        "volumes": ["/opt/rack-plugins/stirling-pdf/configs:/configs"],
        "env": ["DOCKER_ENABLE_SECURITY=false", "LANGS=zh_TW,en_US"],
        "description": "Stirling-PDF 100% 離線合併、拆分、壓縮、轉 Word、OCR 與去浮水印，敏感文件絕不上傳雲端",
    },
    {
        "id": "docker_vaultwarden",
        "code": "P6",
        "name": "Vaultwarden 密碼保險箱",
        "icon": "🔐",
        "group": "ops",
        "container_name": "rack-vaultwarden",
        "image": "vaultwarden/server:latest",
        "default_node": "kali_pi4_8g",
        "host_port": 8222,
        "container_port": 80,
        "min_ram_mb": 80,
        "data_dir": "/opt/rack-plugins/vaultwarden",
        "volumes": ["/opt/rack-plugins/vaultwarden/data:/data"],
        "env": ["SIGNUPS_ALLOWED=true"],
        "description": "極輕量 (~40MB RAM) 私有密碼庫，100% 相容 Bitwarden 官方手機 App 與瀏覽器自動填寫",
    },
    {
        "id": "docker_immich",
        "code": "P7",
        "name": "Immich 私有智慧相簿",
        "icon": "📸",
        "group": "infra",
        "container_name": "rack-immich",
        "image": "ghcr.io/immich-app/immich-server:release",
        "default_node": "jetson_agx",
        "host_port": 2283,
        "container_port": 2283,
        "min_ram_mb": 1200,
        "data_dir": "/mnt/Xavier/immich",
        "volumes": ["/mnt/Xavier/immich/library:/usr/src/app/upload"],
        "env": ["TZ=Asia/Taipei"],
        "description": "取代 Google Photos：手機回家自動備份照片影片至 AGX 1TB NVMe，支援時間軸與 AI 搜圖",
    },
    {
        "id": "docker_ariang",
        "code": "P8",
        "name": "AriaNg 離線下載中心",
        "icon": "📥",
        "group": "infra",
        "container_name": "rack-ariang",
        "image": "p3terx/ariang:latest",
        "default_node": "kali_pi4_8g",
        "host_port": 6880,
        "container_port": 6880,
        "min_ram_mb": 64,
        "data_dir": "/opt/rack-plugins/ariang",
        "volumes": [],
        "env": [],
        "description": "輕量網頁下載管理介面（搭配 Aria2 RPC），背景靜音離線下載檔案免開高耗電電腦",
    },
    {
        "id": "docker_kavita",
        "code": "P9",
        "name": "Kavita 電子書與漫畫庫",
        "icon": "📚",
        "group": "ai",
        "container_name": "rack-kavita",
        "image": "jvmilazz0/kavita:latest",
        "default_node": "kali_pi4_8g",
        "host_port": 5050,
        "container_port": 5000,
        "min_ram_mb": 180,
        "data_dir": "/opt/rack-plugins/kavita",
        "volumes": [
            "/opt/rack-plugins/kavita/config:/kavita/config",
            "/opt/rack-plugins/kavita/library:/manga",
        ],
        "env": ["TZ=Asia/Taipei"],
        "description": "跨手機／平板同步進度的 EPUB、PDF、漫畫 CBZ/CBR 私有圖書館與線上閱讀器",
    },
    {
        "id": "docker_jellyfin",
        "code": "P10",
        "name": "Jellyfin 家庭影音劇院",
        "icon": "🎬",
        "group": "infra",
        "container_name": "rack-jellyfin",
        "image": "jellyfin/jellyfin:latest",
        "default_node": "jetson_agx",
        "host_port": 8096,
        "container_port": 8096,
        "min_ram_mb": 350,
        "data_dir": "/mnt/Xavier/jellyfin",
        "volumes": [
            "/mnt/Xavier/jellyfin/config:/config",
            "/mnt/Xavier/jellyfin/cache:/cache",
            "/mnt/Xavier/media:/media",
        ],
        "env": ["TZ=Asia/Taipei"],
        "description": "私人家庭影院伺服器，自動刮削海報與字幕，手機／電腦／電視直連 AGX NVMe 順暢播放",
    },
]

_DOCKER_PLUGIN_MAP = {p["id"]: p for p in DOCKER_PLUGIN_CATALOG}

_OFFICIAL_MAP = {p["id"]: p for p in OFFICIAL_CATALOG}


class PluginManager:
    """管理 Rack Master 微核心與可插拔官方/自訂插件的完整生命週期 (安裝/修改/啟停/刪除)"""

    META_KEY = "rack_plugins_registry_v1"

    def __init__(self, db: DatabaseManager):
        self.db = db
        self._list_cache: Optional[Dict[str, Any]] = None
        self._ensure_initialized()

    def _ensure_initialized(self) -> List[Dict[str, Any]]:
        raw = self.db.get_meta(self.META_KEY)
        if raw:
            try:
                items = json.loads(raw)
                if isinstance(items, list) and items:
                    # 確保核心模組及 v11.1 新增官方插件自動納入（保留使用者既有修改或已刻意刪除的項目）
                    seen_key = "rack_plugins_seen_official_v1"
                    seen_raw = self.db.get_meta(seen_key)
                    seen_ids = set(json.loads(seen_raw)) if seen_raw else set()
                    existing_ids = {p.get("id") for p in items}
                    changed = False
                    now = int(time.time())
                    for c in OFFICIAL_CATALOG:
                        if c["core"] and c["id"] not in existing_ids:
                            item = copy.deepcopy(c)
                            item["installed_at"] = now
                            item["updated_at"] = now
                            items.append(item)
                            changed = True
                        elif not c["core"] and c["id"] not in existing_ids and c["id"] not in seen_ids:
                            item = copy.deepcopy(c)
                            item["installed_at"] = now
                            item["updated_at"] = now
                            items.append(item)
                            changed = True
                        seen_ids.add(c["id"])
                    if changed or not seen_raw:
                        self.db.set_meta(seen_key, json.dumps(sorted(seen_ids)))
                    if changed:
                        self._save_all(items)
                    return items
            except Exception as e:
                logger.warning(f"[PluginManager] 讀取插件註冊表異常，將重建預設值: {e}")

        defaults = []
        now = int(time.time())
        for p in OFFICIAL_CATALOG:
            item = copy.deepcopy(p)
            item["installed_at"] = now
            item["updated_at"] = now
            defaults.append(item)
        self._save_all(defaults)
        return defaults

    def _save_all(self, items: List[Dict[str, Any]]) -> None:
        self.db.set_meta(self.META_KEY, json.dumps(items, ensure_ascii=False))
        self._list_cache = None

    def list_plugins(self) -> Dict[str, Any]:
        if self._list_cache is not None:
            return dict(self._list_cache)
        installed = self._ensure_initialized()
        installed_ids = {p["id"] for p in installed}
        available_catalog = [
            copy.deepcopy(c) for c in OFFICIAL_CATALOG
            if c["id"] not in installed_ids
        ]
        enabled_tabs = [p["tab_id"] for p in installed if p.get("enabled", True) and p.get("tab_id")]
        custom_nav = [
            {
                "id": p["tab_id"],
                "plugin_id": p["id"],
                "icon": p.get("icon") or "🧩",
                "label": p.get("name") or p["id"],
                "group": p.get("group") or "extras",
                "embed_url": p.get("embed_url") or "",
                "open_mode": p.get("open_mode") or "iframe",
                "description": p.get("description") or "",
            }
            for p in installed
            if p.get("source") == "custom" and p.get("enabled", True)
        ]
        overrides = {
            p["tab_id"]: {"name": p.get("name"), "icon": p.get("icon"), "group": p.get("group")}
            for p in installed
            if p.get("tab_id")
        }
        res = {
            "plugins": installed,
            "available_catalog": available_catalog,
            "enabled_tabs": enabled_tabs,
            "custom_nav": custom_nav,
            "tab_overrides": overrides,
            "counts": {
                "installed": len(installed),
                "enabled": sum(1 for p in installed if p.get("enabled", True)),
                "removable": sum(1 for p in installed if p.get("removable", True)),
                "custom": sum(1 for p in installed if p.get("source") == "custom"),
                "catalog_available": len(available_catalog),
            },
        }
        self._list_cache = res
        return dict(res)

    def install_plugin(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """安裝官方目錄中已卸載的插件，或建立全新的自訂外掛插件"""
        items = self._ensure_initialized()
        existing_ids = {p["id"] for p in items}
        pid = str(payload.get("id") or "").strip().lower()
        now = int(time.time())

        # 情況 A：從官方目錄重新安裝
        if pid in _OFFICIAL_MAP:
            if pid in existing_ids:
                raise ValueError(f"官方插件 `{pid}` 已經安裝")
            item = copy.deepcopy(_OFFICIAL_MAP[pid])
            item["enabled"] = True
            item["installed_at"] = now
            item["updated_at"] = now
            items.append(item)
            self._save_all(items)
            return item

        # 情況 B：建立自訂插件
        if not pid:
            slug = re.sub(r"[^a-z0-9]+", "_", str(payload.get("name") or "custom").lower()).strip("_") or "app"
            pid = f"custom_{slug[:24]}_{now % 10000}"
        if not PLUGIN_ID_RE.match(pid):
            raise ValueError("插件 ID 僅允許小寫英數、底線與連字號 (2-48 字元)")
        if pid in existing_ids:
            raise ValueError(f"插件 ID `{pid}` 已存在")

        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("請填寫插件顯示名稱")

        group = str(payload.get("group") or "extras").strip().lower()
        if group not in VALID_GROUPS:
            group = "extras"

        embed_url = str(payload.get("embed_url") or "").strip()
        if embed_url and not embed_url.startswith(("http://", "https://", "/")):
            raise ValueError("嵌入網址必須以 http://、https:// 或 / 開頭")

        open_mode = str(payload.get("open_mode") or "iframe").strip().lower()
        if open_mode not in ("iframe", "new_tab"):
            open_mode = "iframe"

        cfg = payload.get("config")
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg) if cfg.strip() else {}
            except Exception:
                raise ValueError("自訂設定 JSON 格式錯誤")
        if not isinstance(cfg, dict):
            cfg = {}

        item = {
            "id": pid,
            "tab_id": f"plugin_{pid}",
            "name": name[:48],
            "icon": str(payload.get("icon") or "🧩").strip()[:8],
            "group": group,
            "version": str(payload.get("version") or "1.0.0").strip()[:24],
            "description": str(payload.get("description") or "使用者自訂機櫃插件").strip()[:200],
            "tier": "community",
            "core": False,
            "removable": True,
            "enabled": bool(payload.get("enabled", True)),
            "source": "custom",
            "embed_url": embed_url,
            "open_mode": open_mode,
            "config": cfg,
            "installed_at": now,
            "updated_at": now,
        }
        items.append(item)
        self._save_all(items)
        return item

    def update_plugin(self, plugin_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        """修改已安裝插件之名稱、圖示、分組、描述、嵌入網址、啟停狀態或 JSON 設定"""
        items = self._ensure_initialized()
        target = next((p for p in items if p["id"] == plugin_id), None)
        if not target:
            raise KeyError(f"找不到插件：{plugin_id}")

        if "name" in patch and str(patch["name"]).strip():
            target["name"] = str(patch["name"]).strip()[:48]
        if "icon" in patch and str(patch["icon"]).strip():
            target["icon"] = str(patch["icon"]).strip()[:8]
        if "description" in patch:
            target["description"] = str(patch["description"] or "").strip()[:200]
        if "version" in patch and str(patch["version"]).strip():
            target["version"] = str(patch["version"]).strip()[:24]
        if "group" in patch and str(patch["group"]).strip().lower() in VALID_GROUPS:
            if not target.get("core"):
                target["group"] = str(patch["group"]).strip().lower()
        if "enabled" in patch:
            if target.get("core") and not bool(patch["enabled"]):
                raise ValueError("核心系統模組不可停用，以防中控無法操作")
            target["enabled"] = bool(patch["enabled"])
        if "embed_url" in patch and target.get("source") == "custom":
            url = str(patch["embed_url"] or "").strip()
            if url and not url.startswith(("http://", "https://", "/")):
                raise ValueError("嵌入網址必須以 http://、https:// 或 / 開頭")
            target["embed_url"] = url
        if "open_mode" in patch and target.get("source") == "custom":
            om = str(patch["open_mode"] or "iframe").strip().lower()
            if om in ("iframe", "new_tab"):
                target["open_mode"] = om
        if "config" in patch:
            cfg = patch["config"]
            if isinstance(cfg, str):
                try:
                    cfg = json.loads(cfg) if cfg.strip() else {}
                except Exception:
                    raise ValueError("插件設定 JSON 格式錯誤")
            if isinstance(cfg, dict):
                target["config"] = cfg

        target["updated_at"] = int(time.time())
        self._save_all(items)
        return target

    def toggle_plugin(self, plugin_id: str, enabled: Optional[bool] = None) -> Dict[str, Any]:
        items = self._ensure_initialized()
        target = next((p for p in items if p["id"] == plugin_id), None)
        if not target:
            raise KeyError(f"找不到插件：{plugin_id}")
        next_state = (not bool(target.get("enabled", True))) if enabled is None else bool(enabled)
        return self.update_plugin(plugin_id, {"enabled": next_state})

    def delete_plugin(self, plugin_id: str) -> Dict[str, Any]:
        """徹底刪除/卸載非核心插件（官方插件刪除後仍可從目錄一鍵重裝；自訂插件直接移除）"""
        items = self._ensure_initialized()
        target = next((p for p in items if p["id"] == plugin_id), None)
        if not target:
            raise KeyError(f"找不到插件：{plugin_id}")
        if target.get("core") or not target.get("removable", True):
            raise ValueError(f"核心系統模組 `{target['name']}` 受到保護，不可刪除")
        remaining = [p for p in items if p["id"] != plugin_id]
        self._save_all(remaining)
        return {"status": "deleted", "id": plugin_id, "name": target["name"], "source": target.get("source")}

    def reset_defaults(self) -> Dict[str, Any]:
        """保留既有自訂插件並還原所有官方預設插件"""
        cur = self._ensure_initialized()
        customs = [p for p in cur if p.get("source") == "custom"]
        now = int(time.time())
        fresh = []
        for p in OFFICIAL_CATALOG:
            item = copy.deepcopy(p)
            item["installed_at"] = now
            item["updated_at"] = now
            fresh.append(item)
        fresh.extend(customs)
        self._save_all(fresh)
        return self.list_plugins()

    # ==========================================================================
    #  Plugin SDK v2：一鍵容器化插件商店 (P5–P10)
    # ==========================================================================
    def list_docker_catalog(self, docker_fleet=None) -> List[Dict[str, Any]]:
        fleet_containers = []
        try:
            cache = getattr(docker_fleet, "_cache", None) or {}
            fleet_containers = cache.get("containers") or []
        except Exception:
            pass
        installed_plugins = {p["id"]: p for p in self._ensure_initialized()}
        devices = {d["id"]: d for d in self.db.list_devices(include_secrets=False)}

        out = []
        for spec in DOCKER_PLUGIN_CATALOG:
            cname = spec["container_name"].lower()
            match_c = next((c for c in fleet_containers if str(c.get("name") or "").lower() == cname), None)
            dev_id = (match_c.get("device_id") if match_c else None) or spec["default_node"]
            dev = devices.get(dev_id) or {}
            ip = dev.get("ip") or ""
            url = f"http://{ip}:{spec['host_port']}" if ip else ""
            out.append({
                **spec,
                "target_node": dev_id,
                "target_node_name": dev.get("name") or dev_id,
                "target_ip": ip,
                "service_url": url,
                "installed": bool(match_c) or (spec["id"] in installed_plugins),
                "running": bool(match_c and match_c.get("state") == "running"),
                "container_status": match_c.get("status", "") if match_c else "",
            })
        return out

    def install_docker_plugin_sync(self, plugin_id: str, node_id: Optional[str] = None, dry_run: bool = False) -> Dict[str, Any]:
        spec = _DOCKER_PLUGIN_MAP.get(plugin_id)
        if not spec:
            raise KeyError(f"找不到容器插件規格：{plugin_id}")
        target_node = (node_id or spec["default_node"]).strip()
        dev = self.db.get_device(target_node, include_secrets=True)
        if not dev or not dev.get("ip") or not dev.get("ssh_pass"):
            raise ValueError(f"目標節點 {target_node} 缺少 SSH 憑證或未登錄")

        import shlex
        cname = spec["container_name"]
        vol_flags = " ".join(f"-v {shlex.quote(v)}" for v in spec.get("volumes", []))
        env_flags = " ".join(f"-e {shlex.quote(e)}" for e in spec.get("env", []))
        mkdir_cmd = f"mkdir -p {shlex.quote(spec['data_dir'])}"
        for v in spec.get("volumes", []):
            host_p = v.split(":")[0]
            mkdir_cmd += f" && mkdir -p {shlex.quote(host_p)}"
        run_cmd = (
            f"{mkdir_cmd} && "
            f"(docker rm -f {shlex.quote(cname)} 2>/dev/null || true) && "
            f"docker run -d --name {shlex.quote(cname)} --restart unless-stopped "
            f"-p {int(spec['host_port'])}:{int(spec['container_port'])} "
            f"{vol_flags} {env_flags} {shlex.quote(spec['image'])}"
        )
        service_url = f"http://{dev['ip']}:{spec['host_port']}"
        if dry_run:
            return {"status": "dry_run", "id": plugin_id, "node_id": target_node, "service_url": service_url, "command": run_cmd}

        from core.ssh_security import connect_ssh, exec_sudo
        ssh = connect_ssh(dev["ip"], username=dev.get("ssh_user", "root"), password=dev["ssh_pass"], db=self.db, timeout=12)
        try:
            _, out_m, _ = ssh.exec_command("free -m | awk '/^Mem:/ {print $7}'", timeout=6)
            avail_str = out_m.read().decode("utf-8", errors="ignore").strip()
            if avail_str.isdigit() and int(avail_str) < int(spec["min_ram_mb"]):
                raise RuntimeError(
                    f"節點 {dev['name']} 目前可用記憶體僅 {avail_str} MB，低於插件需求 {spec['min_ram_mb']} MB，已中止安裝以防 OOM"
                )
            rc, out, err = exec_sudo(ssh, run_cmd, password=dev["ssh_pass"], timeout=240)
            if rc != 0:
                raise RuntimeError(f"容器部署失敗 (rc={rc}): {(err or out)[:240]}")
            exec_sudo(
                ssh,
                f"ufw allow from 192.168.0.0/16 to any port {int(spec['host_port'])} proto tcp comment {shlex.quote('RackPlugin ' + spec['name'])} 2>/dev/null || true",
                password=dev["ssh_pass"],
                timeout=12,
            )
        finally:
            ssh.close()

        cur_ids = {p["id"] for p in self._ensure_initialized()}
        if plugin_id not in cur_ids:
            self.install_plugin({
                "id": plugin_id,
                "name": spec["name"],
                "icon": spec["icon"],
                "group": spec["group"],
                "description": spec["description"],
                "embed_url": service_url,
                "open_mode": "new_tab",
                "config": {"docker_container": cname, "node_id": target_node, "port": spec["host_port"]},
            })
        return {"status": "installed", "id": plugin_id, "node_id": target_node, "service_url": service_url}

    def uninstall_docker_plugin_sync(self, plugin_id: str, node_id: Optional[str] = None, purge_data: bool = False) -> Dict[str, Any]:
        spec = _DOCKER_PLUGIN_MAP.get(plugin_id)
        if not spec:
            raise KeyError(f"找不到容器插件規格：{plugin_id}")
        target_node = (node_id or spec["default_node"]).strip()
        dev = self.db.get_device(target_node, include_secrets=True)
        if dev and dev.get("ip") and dev.get("ssh_pass"):
            import shlex
            from core.ssh_security import connect_ssh, exec_sudo
            ssh = connect_ssh(dev["ip"], username=dev.get("ssh_user", "root"), password=dev["ssh_pass"], db=self.db, timeout=12)
            try:
                cmd = f"docker rm -f {shlex.quote(spec['container_name'])} 2>/dev/null || true"
                if purge_data and spec.get("data_dir") and spec["data_dir"].startswith(("/opt/rack-plugins/", "/mnt/Xavier/")):
                    cmd += f" && rm -rf {shlex.quote(spec['data_dir'])}"
                exec_sudo(ssh, cmd, password=dev["ssh_pass"], timeout=30)
            finally:
                ssh.close()
        try:
            self.delete_plugin(plugin_id)
        except Exception:
            pass
        return {"status": "uninstalled", "id": plugin_id, "purge_data": purge_data}
