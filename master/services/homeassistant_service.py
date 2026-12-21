import time
import httpx
import logging

logger = logging.getLogger("RackMaster.HomeAssistant")

class HomeAssistantService:
    """Home Assistant 智慧家庭中樞對接服務 (支援 REST API 雙向聯動與 Docker 部署)"""

    def __init__(self, config: dict):
        self.config = config.get("homeassistant", {})
        self.enabled = self.config.get("enabled", True)
        self.ha_url = self.config.get("url", "http://127.0.0.1:8123").rstrip("/")
        self.token = self.config.get("access_token", "")
        self._http_client = None
        self._status_cache = None
        self._status_cache_ts = 0.0

    def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=1.8,
                trust_env=False,
                limits=httpx.Limits(max_keepalive_connections=6, max_connections=12),
            )
        return self._http_client

    async def get_status(self, force: bool = False) -> dict:
        """探測 Home Assistant 服務是否在線並讀取實體（內建持久連線池與 6 秒 TTL 快取）"""
        if not self.enabled:
            return {"installed": False, "online": False, "note": "Home Assistant 模組已停用"}

        now = time.time()
        if not force and self._status_cache is not None and (now - self._status_cache_ts) < 6.0:
            return self._status_cache

        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        # 1. 嘗試直接呼叫 HA REST API (省去多餘 /api/ 往返，直接抓 /api/states)
        try:
            client = self._get_client()
            states_res = await client.get(f"{self.ha_url}/api/states", headers=headers)
            if states_res.status_code == 200:
                entities = states_res.json() if isinstance(states_res.json(), list) else []

                # 篩選機架與 Google Home 常用的實體 (智慧開關、腳本、感測器)
                sensors = []
                switches = []
                scripts = []

                for ent in entities:
                    eid = ent.get("entity_id", "")
                    if "pre_release" in eid:
                        continue
                    domain = eid.split(".")[0]
                    friendly_name = ent.get("attributes", {}).get("friendly_name", eid)
                    state = ent.get("state", "off")

                    if domain == "switch":
                        switches.append({
                            "entity_id": eid,
                            "name": friendly_name,
                            "friendly_name": friendly_name,
                            "state": state,
                            "power_w": ent.get("attributes", {}).get("current_power_w", None)
                        })
                    elif domain == "script":
                        scripts.append({
                            "entity_id": eid,
                            "name": friendly_name,
                            "friendly_name": friendly_name,
                            "state": state,
                        })
                    elif domain == "sensor" and any(k in eid for k in ("temp", "power", "energy", "humidity")):
                        sensors.append({
                            "entity_id": eid,
                            "name": friendly_name,
                            "state": state,
                            "unit": ent.get("attributes", {}).get("unit_of_measurement", "")
                        })

                # 探測同主機的 Google Home Matter Bridge (home-assistant-matter-hub :8482)
                matter_info = {"online": False, "url": "", "bridges": []}
                try:
                    from urllib.parse import urlparse
                    ha_host = urlparse(self.ha_url).hostname or "127.0.0.1"
                    matter_url = f"http://{ha_host}:8482"
                    mr = await client.get(f"{matter_url}/api/matter/bridges", timeout=1.2)
                    if mr.status_code == 200:
                        b_list = mr.json() if isinstance(mr.json(), list) else []
                        matter_info = {
                            "online": True,
                            "url": matter_url,
                            "bridges": [
                                {
                                    "id": b.get("id", ""),
                                    "name": b.get("name", "Matter Bridge"),
                                    "status": b.get("status", "unknown"),
                                    "port": b.get("port", 5540),
                                    "device_count": b.get("deviceCount", 0),
                                    "commissioned": bool((b.get("commissioning") or {}).get("isCommissioned")),
                                    "fabrics_count": len((b.get("commissioning") or {}).get("fabrics") or []),
                                    "manual_pairing_code": (b.get("commissioning") or {}).get("manualPairingCode", ""),
                                    "qr_pairing_code": (b.get("commissioning") or {}).get("qrPairingCode", ""),
                                }
                                for b in b_list
                            ],
                        }
                except Exception:
                    pass

                res_obj = {
                    "installed": True,
                    "online": True,
                    "url": self.ha_url,
                    "ha_url": self.ha_url,
                    "version": "Home Assistant",
                    "entity_count": len(entities),
                    "switches": switches,
                    "scripts": scripts,
                    "sensors": sensors[:10],
                    "matter_hub": matter_info,
                }
                self._status_cache = res_obj
                self._status_cache_ts = time.time()
                return res_obj
        except Exception:
            pass

        # 2. 示範/未連接模式 (讓使用者尚未配置 Token 時也能預覽聯動效果)
        fallback = {
            "installed": False,
            "online": False,
            "ha_url": self.ha_url,
            "version": "Home Assistant (未連線/待設定 Token)",
            "entity_count": 5,
            "switches": [
                {
                    "entity_id": "switch.rack_main_power",
                    "name": "機架智慧排插總電源 (PDU)",
                    "state": "on",
                    "power_w": 58.4
                },
                {
                    "entity_id": "switch.rack_exhaust_fan",
                    "name": "機架頂部 12V 排風扇",
                    "state": "off",
                    "power_w": 0.0
                }
            ],
            "sensors": [
                {
                    "entity_id": "sensor.room_temperature",
                    "name": "機房/客廳環境溫度",
                    "state": "24.5",
                    "unit": "°C"
                },
                {
                    "entity_id": "sensor.room_humidity",
                    "name": "機房環境濕度",
                    "state": "55",
                    "unit": "%"
                }
            ],
            "note": "尚未偵測到 HA API 響應，可在 config.yaml 填入 Home Assistant 長期存取權杖"
        }
        self._status_cache = fallback
        self._status_cache_ts = time.time()
        return fallback

    async def toggle_entity(self, entity_id: str, state: str = "toggle") -> dict:
        """控制 Home Assistant 實體開關或執行腳本 (支援 on / off / toggle / script)"""
        self._status_cache_ts = 0.0
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        domain = entity_id.split(".")[0]
        if domain == "script":
            service = "turn_on"
        elif state == "toggle":
            service = "toggle"
        elif state == "on":
            service = "turn_on"
        else:
            service = "turn_off"

        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                res = await client.post(
                    f"{self.ha_url}/api/services/{domain}/{service}",
                    headers=headers,
                    json={"entity_id": entity_id}
                )
                if res.status_code == 200:
                    return {"status": "success", "entity_id": entity_id, "service": f"{domain}.{service}"}
        except Exception as e:
            return {"status": "error", "message": str(e)}

        return {"status": "mock", "entity_id": entity_id, "state": state}

    async def call_service(self, domain: str, service: str, data: dict) -> dict:
        """呼叫任意 Home Assistant 服務（供 Nest Mini 音箱音量、播放控制與媒體投放使用）"""
        if not self.enabled or not self.ha_url:
            raise RuntimeError("Home Assistant 未啟用")
        self._status_cache_ts = 0.0
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        async with httpx.AsyncClient(timeout=8.0, trust_env=False) as client:
            res = await client.post(
                f"{self.ha_url}/api/services/{domain}/{service}",
                headers=headers,
                json=data or {},
            )
            if res.status_code >= 400:
                raise RuntimeError(f"HA 服務呼叫失敗 ({res.status_code}): {res.text[:180]}")
            return {"status": "ok", "service": f"{domain}.{service}", "data": data}

    async def list_media_players(self) -> list:
        """讀取 Home Assistant 內所有智慧音箱 / 媒體播放器 (如 Google Nest Mini)"""
        if not self.enabled or not self.ha_url:
            return []
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            async with httpx.AsyncClient(timeout=4.0, trust_env=False) as client:
                res = await client.get(f"{self.ha_url}/api/states", headers=headers)
                if res.status_code != 200:
                    return []
                out = []
                for ent in (res.json() if isinstance(res.json(), list) else []):
                    eid = str(ent.get("entity_id") or "")
                    if not eid.startswith("media_player."):
                        continue
                    attrs = ent.get("attributes") or {}
                    vol = attrs.get("volume_level")
                    vol_pct = int(round(float(vol) * 100)) if vol is not None else None
                    out.append({
                        "entity_id": eid,
                        "name": str(attrs.get("friendly_name") or eid),
                        "state": str(ent.get("state") or "off"),
                        "volume_pct": vol_pct,
                        "is_muted": bool(attrs.get("is_volume_muted", False)),
                        "media_title": str(attrs.get("media_title") or ""),
                        "media_artist": str(attrs.get("media_artist") or ""),
                        "app_name": str(attrs.get("app_name") or ""),
                    })
                return out
        except Exception as e:
            logger.debug(f"[HA] list_media_players 略過: {e}")
            return []

    @staticmethod
    def get_ha_yaml_template(master_ip: str = "192.168.1.50") -> str:
        """提供將本機架控制系統的 GPU/溫度/NAS 指標自動導入 Home Assistant 的 YAML 設定檔"""
        return f"""# 貼在 Home Assistant 的 configuration.yaml 中
# 自動將機架監控系統的各節點數據導入為 HA 感測器實體！

sensor:
  - platform: rest
    name: "AGX Xavier GPU"
    resource: "http://{master_ip}:8080/api/status"
    value_template: "{{{{ value_json.nodes.jetson_agx.gpu_util }}}}"
    unit_of_measurement: "%"
    scan_interval: 5

  - platform: rest
    name: "AGX Xavier 功耗"
    resource: "http://{master_ip}:8080/api/status"
    value_template: "{{{{ value_json.nodes.jetson_agx.power_w }}}}"
    unit_of_measurement: "W"
    scan_interval: 5

  - platform: rest
    name: "AGX Xavier 溫度"
    resource: "http://{master_ip}:8080/api/status"
    value_template: "{{{{ value_json.nodes.jetson_agx.temp_c }}}}"
    unit_of_measurement: "°C"
    scan_interval: 5

  - platform: rest
    name: "PCIe NAS 儲存總容量"
    resource: "http://{master_ip}:8080/api/nas/overview"
    value_template: "{{{{ value_json.total_capacity_tb }}}}"
    unit_of_measurement: "TB"
    scan_interval: 60
"""

    @staticmethod
    def get_docker_compose_template() -> str:
        """提供在樹莓派 4 8G 上使用 Docker 運行 Home Assistant 的標準腳本"""
        return """version: '3'

services:
  homeassistant:
    container_name: homeassistant
    image: "ghcr.io/home-assistant/home-assistant:stable"
    volumes:
      - ./ha-config:/config
      - /etc/localtime:/etc/localtime:ro
      - /run/dbus:/run/dbus:ro
    restart: unless-stopped
    privileged: true
    network_mode: host    # 必須使用 host 模式以自動探索米家、HomeKit、Matter 與局域網設備
"""
