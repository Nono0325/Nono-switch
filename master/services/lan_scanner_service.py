# ==============================================================================
#  Rack Master v4.3 - 區網裝置盤點與陌生裝置入侵告警 (LanScannerService)
#  對標 NetAlertX / Pi.Alert：掃描區網 ARP/Neighbor 表、比對已知設備與信任名單
# ==============================================================================

import re
import json
import time
import platform
import subprocess
import logging
from typing import Dict, Any, List, Optional

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.LanScanner")

OUI_VENDORS = {
    "00:04:4B": "NVIDIA Jetson",
    "48:B0:2D": "NVIDIA",
    "DC:A6:32": "Raspberry Pi",
    "B8:27:EB": "Raspberry Pi",
    "E4:5F:01": "Raspberry Pi",
    "2C:CF:67": "Raspberry Pi",
    "D8:3A:DD": "Raspberry Pi",
    "00:E0:4C": "Realtek / USB LAN",
    "04:D4:C4": "ASUS",
    "1C:87:2C": "ASUS",
    "2C:FD:A1": "ASUS",
    "F0:2F:74": "ASUS",
    "3C:22:FB": "Apple",
    "A4:83:E7": "Apple",
    "BC:92:6B": "Apple",
    "F4:5C:89": "Apple",
    "24:0A:C4": "Espressif IoT",
    "A4:CF:12": "Espressif IoT",
    "50:C7:BF": "TP-Link",
    "00:11:32": "Synology",
}


def _normalize_mac(mac: str) -> str:
    clean = (mac or "").strip().replace("-", ":").upper()
    parts = [p.zfill(2) for p in clean.split(":") if p]
    return ":".join(parts) if len(parts) == 6 else clean


def _lookup_vendor(mac: str) -> str:
    prefix = _normalize_mac(mac)[:8]
    return OUI_VENDORS.get(prefix, "區網裝置")


class LanScannerService:
    """掃描區網連線裝置，自動區分受控節點、已信任裝置與未知陌生設備"""

    def __init__(self, db: DatabaseManager, alert_service=None, cache_ttl_secs: float = 30.0):
        self.db = db
        self.alerts = alert_service
        self.cache_ttl_secs = cache_ttl_secs
        self._cache: Optional[Dict[str, Any]] = None
        self._cache_ts: float = 0.0

    def _get_trusted_map(self) -> Dict[str, str]:
        raw = self.db.get_meta("lan_trusted_macs", "{}") or "{}"
        try:
            data = json.loads(raw)
            return {_normalize_mac(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_trusted_map(self, data: Dict[str, str]):
        self.db.set_meta("lan_trusted_macs", json.dumps(data, ensure_ascii=False))
        self._cache = None

    def trust_mac(self, mac: str, label: str = "信任裝置", trusted: bool = True) -> Dict[str, Any]:
        norm = _normalize_mac(mac)
        if not re.match(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$", norm):
            raise ValueError("MAC 位址格式不正確 (例：AA:BB:CC:DD:EE:FF)")
        tmap = self._get_trusted_map()
        if trusted:
            tmap[norm] = (label or "信任裝置").strip()[:40]
        else:
            tmap.pop(norm, None)
        self._save_trusted_map(tmap)
        return {"status": "updated", "mac": norm, "trusted": trusted, "trusted_count": len(tmap)}

    def _parse_system_neighbors(self) -> List[Dict[str, str]]:
        found: List[Dict[str, str]] = []
        seen = set()
        if platform.system().lower() == "linux":
            try:
                res = subprocess.run(["ip", "neigh", "show"], capture_output=True, text=True, timeout=4)
                for line in res.stdout.splitlines():
                    m = re.search(r"^(\d+\.\d+\.\d+\.\d+)\s+dev\s+\S+\s+lladdr\s+([0-9a-fA-F:]{17})\s+(\S+)", line.strip())
                    if m:
                        ip, mac, state = m.group(1), _normalize_mac(m.group(2)), m.group(3)
                        if state.upper() == "FAILED" or (ip, mac) in seen:
                            continue
                        seen.add((ip, mac))
                        found.append({"ip": ip, "mac": mac, "state": state})
            except Exception as e:
                logger.debug(f"ip neigh 掃描略過: {e}")
        else:
            try:
                res = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=4)
                for line in res.stdout.splitlines():
                    m = re.search(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F-]{17})", line)
                    if m:
                        ip, mac = m.group(1), _normalize_mac(m.group(2))
                        if mac == "FF:FF:FF:FF:FF:FF" or ip.startswith("224.") or ip.startswith("239."):
                            continue
                        if (ip, mac) not in seen:
                            seen.add((ip, mac))
                            found.append({"ip": ip, "mac": mac, "state": "REACHABLE"})
            except Exception:
                pass
        return found

    def scan(self, force_refresh: bool = False, mock_neighbors: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        now = time.time()
        if not force_refresh and mock_neighbors is None and self._cache is not None and (now - self._cache_ts) < self.cache_ttl_secs:
            return self._cache

        neighbors = mock_neighbors if mock_neighbors is not None else self._parse_system_neighbors()
        rack_devs = self.db.list_devices(include_secrets=False)
        known_by_ip = {d.get("ip"): d.get("name") for d in rack_devs if d.get("ip")}
        known_by_mac = {_normalize_mac(d.get("mac", "")): d.get("name") for d in rack_devs if d.get("mac")}
        trusted_map = self._get_trusted_map()

        items = []
        unknown_list = []
        for nb in neighbors:
            ip = nb.get("ip", "")
            mac = _normalize_mac(nb.get("mac", ""))
            rack_name = known_by_mac.get(mac) or known_by_ip.get(ip) or ""
            trusted_label = trusted_map.get(mac, "")
            is_known = bool(rack_name or trusted_label)
            rec = {
                "ip": ip,
                "mac": mac,
                "vendor": _lookup_vendor(mac),
                "state": nb.get("state", "REACHABLE"),
                "label": rack_name or trusted_label or "未登記陌生裝置",
                "trusted": is_known,
                "is_rack_node": bool(rack_name),
            }
            items.append(rec)
            if not is_known:
                unknown_list.append(rec)

        result = {
            "updated_at": now,
            "total": len(items),
            "trusted_count": len(items) - len(unknown_list),
            "unknown_count": len(unknown_list),
            "devices": items,
            "unknown_devices": unknown_list,
        }
        if mock_neighbors is None:
            self._cache = result
            self._cache_ts = now
        return result
