# ==============================================================================
#  Rack Master v2.0 - 通用網通與儲存設備驅動抽象基底 (BaseNetworkDriver)
# ==============================================================================

from abc import ABC, abstractmethod
from typing import Dict, Any, List


class BaseNetworkDriver(ABC):
    driver_id: str = "generic"
    display_name: str = "Generic Network Device"
    device_kind: str = "switch"  # switch | router | nas
    tier: str = "community"      # community | pro
    fields_schema: List[Dict[str, Any]] = []

    def __init__(self, config: Dict[str, Any]):
        self.config = config or {}
        self.ip = self.config.get("ip", "")
        self.name = self.config.get("name", self.display_name)

    @abstractmethod
    def probe(self) -> Dict[str, Any]:
        """採集設備即時狀態並回傳標準化節點字典"""
        raise NotImplementedError

    def test_connection(self) -> Dict[str, Any]:
        data = self.probe()
        return {
            "online": bool(data.get("online")),
            "driver": self.driver_id,
            "ip": self.ip,
            "model": data.get("model", self.display_name),
            "summary": data,
        }
