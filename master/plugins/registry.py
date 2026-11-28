# ==============================================================================
#  Rack Master v2.0 - 綠聯 UGREEN CM754 與 ASUS 路由器插件適配器 + 驅動註冊總線
# ==============================================================================

from typing import Dict, Any, List, Type
from plugins.base import BaseNetworkDriver
from plugins.snmp_driver import SNMPGenericDriver
from plugins.openwrt_driver import OpenWrtDriver
from plugins.unifi_driver import UniFiDriver
from plugins.mikrotik_driver import MikroTikDriver
from services.cm754_probe import CM754Probe
from services.asus_router_probe import AsusRouterProbe


class CM754Driver(BaseNetworkDriver):
    driver_id = "cm754"
    display_name = "綠聯 UGREEN CM754 (8×2.5G + 1×10G 網管交換機)"
    device_kind = "switch"
    tier = "community"
    fields_schema = [
        {"key": "ip", "label": "交換機 IP", "type": "text", "default": "192.168.50.8"},
        {"key": "username", "label": "帳號", "type": "text", "default": "admin"},
        {"key": "password", "label": "密碼", "type": "password"},
    ]

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self._probe = CM754Probe(
            self.ip or "192.168.50.8",
            self.config.get("username", "Nono_Switch"),
            self.config.get("password", ""),
        )

    def probe(self) -> Dict[str, Any]:
        data = self._probe.get_switch_data()
        data["id"] = self.config.get("id", "cm754")
        data["name"] = self.name or data.get("name", "UGREEN CM754")
        data["driver"] = self.driver_id
        data["type"] = "switch"
        data["category"] = "網路"
        data["capabilities"] = ["switch", "2.5g_ports", "10g_sfp", "web_managed"]
        data["has_gpio_relay"] = False
        return data


class AsusRouterDriver(BaseNetworkDriver):
    driver_id = "asus_router"
    display_name = "ASUS 華碩路由器 (ASUSWRT / Merlin)"
    device_kind = "router"
    tier = "community"
    fields_schema = [
        {"key": "ip", "label": "路由器 IP", "type": "text", "default": "192.168.50.1"},
        {"key": "username", "label": "管理員帳號", "type": "text", "default": "admin"},
        {"key": "password", "label": "密碼", "type": "password"},
    ]

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self._probe = AsusRouterProbe(
            self.ip or "192.168.50.1",
            self.config.get("username", "admin"),
            self.config.get("password", ""),
        )

    def probe(self) -> Dict[str, Any]:
        data = self._probe.get_router_data()
        data["id"] = self.config.get("id", "asus_router")
        data["name"] = self.name or data.get("name", "ASUS Router")
        data["driver"] = self.driver_id
        data["type"] = "router"
        data["category"] = "網路"
        data["capabilities"] = ["router", "wifi", "wan_gateway", "dhcp", "web_managed"]
        data["has_gpio_relay"] = False
        return data


DRIVER_CLASSES: Dict[str, Type[BaseNetworkDriver]] = {
    CM754Driver.driver_id: CM754Driver,
    AsusRouterDriver.driver_id: AsusRouterDriver,
    SNMPGenericDriver.driver_id: SNMPGenericDriver,
    OpenWrtDriver.driver_id: OpenWrtDriver,
    UniFiDriver.driver_id: UniFiDriver,
    MikroTikDriver.driver_id: MikroTikDriver,
}


class PluginRegistry:
    """管理所有網通與儲存設備插件之查詢、實例化與連線測試"""

    @staticmethod
    def list_catalog(is_pro: bool = True) -> List[Dict[str, Any]]:
        out = []
        for did, cls in DRIVER_CLASSES.items():
            out.append({
                "driver_id": did,
                "display_name": cls.display_name,
                "device_kind": cls.device_kind,
                "tier": cls.tier,
                "available": (cls.tier == "community" or is_pro),
                "fields_schema": cls.fields_schema,
            })
        return out

    @staticmethod
    def create_driver(driver_id: str, config: Dict[str, Any]) -> BaseNetworkDriver:
        cls = DRIVER_CLASSES.get(driver_id)
        if not cls:
            raise ValueError(f"不支援的驅動插件: {driver_id}")
        return cls(config)
