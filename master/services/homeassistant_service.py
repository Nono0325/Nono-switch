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

    async def get_status(self) -> dict:
        """探測 Home Assistant 服務是否在線並讀取實體 (實體插座、風扇、溫度感測器)"""
        if not self.enabled:
            return {"installed": False, "online": False, "note": "Home Assistant 模組已停用"}

        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        # 1. 嘗試直接呼叫 HA REST API
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                # 測試 API 是否正常響應
                api_test = await client.get(f"{self.ha_url}/api/", headers=headers)
                if api_test.status_code == 200:
                    states_res = await client.get(f"{self.ha_url}/api/states", headers=headers)
                    entities = states_res.json() if states_res.status_code == 200 else []

                    # 篩選機架常用的實體 (智慧插座、風扇、溫濕度)
                    smart_plugs = []
                    sensors = []
                    switches = []

                    for ent in entities:
                        eid = ent.get("entity_id", "")
                        domain = eid.split(".")[0]
                        friendly_name = ent.get("attributes", {}).get("friendly_name", eid)
                        state = ent.get("state", "off")

                        if domain == "switch":
                            switches.append({
                                "entity_id": eid,
                                "name": friendly_name,
                                "state": state,
                                "power_w": ent.get("attributes", {}).get("current_power_w", None)
                            })
                        elif domain == "sensor" and any(k in eid for k in ("temp", "power", "energy", "humidity")):
                            sensors.append({
                                "entity_id": eid,
                                "name": friendly_name,
                                "state": state,
                                "unit": ent.get("attributes", {}).get("unit_of_measurement", "")
                            })

                    return {
                        "installed": True,
                        "online": True,
                        "ha_url": self.ha_url,
                        "version": api_test.json().get("version", "Home Assistant"),
                        "entity_count": len(entities),
                        "switches": switches,
                        "sensors": sensors[:10]
                    }
        except Exception:
            pass

        # 2. 示範/未連接模式 (讓使用者尚未配置 Token 時也能預覽聯動效果)
        return {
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

    async def toggle_entity(self, entity_id: str, state: str) -> dict:
        """控制 Home Assistant 實體開關 (如開關機架排風扇或智慧插座)"""
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        domain = entity_id.split(".")[0]
        service = "turn_on" if state == "on" else "turn_off"

        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                res = await client.post(
                    f"{self.ha_url}/api/services/{domain}/{service}",
                    headers=headers,
                    json={"entity_id": entity_id}
                )
                if res.status_code == 200:
                    return {"status": "success", "entity_id": entity_id, "state": state}
        except Exception as e:
            return {"status": "error", "message": str(e)}

        return {"status": "mock", "entity_id": entity_id, "state": state}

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
