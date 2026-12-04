# ==============================================================================
#  Rack Master v6.0 - mDNS / DNS-SD 零配置能力註冊表 (Capability Registry)
#  對應 3.1：
#    - 透過 mDNS / DNS-SD (_rackai._tcp.local.) 廣播與動態發現異質節點能力
#      （架構、可用 VRAM、熱駐留模型、佇列深度、TPOT 實測吞吐與隱私區域）
#    - 若系統已安裝 zeroconf 則啟用真實多播 DNS-SD；無套件或測試沙盒環境自動降級
#      為記憶體＋快照同步模式，確保 100% 穩定可測。
# ==============================================================================

import time
import socket
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger("RackMaster.CapabilityRegistry")

SERVICE_TYPE = "_rackai._tcp.local."


class CapabilityRegistry:
    """零配置異質節點能力註冊表（支援 mDNS / DNS-SD + 即時遙測快照同步）"""

    def __init__(self):
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._zc = None
        self._browser = None
        self._mdns_active = False

    def start_mdns_browser(self):
        """啟動背景 mDNS / DNS-SD 瀏覽器監聽 _rackai._tcp.local."""
        try:
            from zeroconf import Zeroconf, ServiceBrowser, ServiceListener

            reg = self

            class _Listener(ServiceListener):
                def add_service(self, zc, stype, name):
                    info = zc.get_service_info(stype, name, timeout=1500)
                    if info:
                        reg._ingest_mdns_info(name, info)

                def update_service(self, zc, stype, name):
                    self.add_service(zc, stype, name)

                def remove_service(self, zc, stype, name):
                    nid = name.split(".")[0]
                    if nid in reg._entries and reg._entries[nid].get("source") == "mdns":
                        reg._entries[nid]["online"] = False
                        reg._entries[nid]["updated_at"] = time.time()

            self._zc = Zeroconf()
            self._browser = ServiceBrowser(self._zc, SERVICE_TYPE, _Listener())
            self._mdns_active = True
            logger.info("✓ mDNS / DNS-SD 零配置能力瀏覽器已啟動 (%s)", SERVICE_TYPE)
        except Exception as e:
            self._mdns_active = False
            logger.info("[CapabilityRegistry] mDNS zeroconf 未安裝或受限，啟用快照融合註冊模式: %s", e)

    def stop(self):
        if self._zc is not None:
            try:
                self._zc.close()
            except Exception:
                pass
            self._zc = None
            self._mdns_active = False

    def _ingest_mdns_info(self, service_name: str, info):
        props = {}
        for k, v in (info.properties or {}).items():
            ks = k.decode("utf-8", errors="ignore") if isinstance(k, bytes) else str(k)
            vs = v.decode("utf-8", errors="ignore") if isinstance(v, bytes) else str(v)
            props[ks] = vs
        ip = ""
        if info.addresses:
            try:
                ip = socket.inet_ntoa(info.addresses[0])
            except Exception:
                ip = ""
        nid = props.get("id") or service_name.split(".")[0]
        self.register_capability({
            "id": nid,
            "name": props.get("name", nid),
            "ip": ip,
            "port": int(info.port or 9100),
            "ollama_port": int(props.get("ollama_port", 11434)),
            "arch": props.get("arch", "unknown"),
            "gpu_name": props.get("gpu", "CPU"),
            "vram_total_mb": int(props.get("vram_total_mb", 0)),
            "vram_free_mb": int(props.get("vram_free_mb", 0)),
            "models_hot": [m for m in props.get("models_hot", "").split(",") if m],
            "models_cold": [m for m in props.get("models_cold", "").split(",") if m],
            "queue_depth": int(props.get("queue_depth", 0)),
            "tpot_ms": float(props.get("tpot_ms", 65.0)),
            "ephemeral": props.get("ephemeral", "0") in ("1", "true", "True"),
            "privacy_zone": props.get("privacy_zone", "lan_trusted"),
            "online": True,
            "source": "mdns",
        })

    def register_capability(self, cap: Dict[str, Any]):
        nid = cap.get("id")
        if not nid:
            return
        entry = dict(self._entries.get(nid) or {})
        entry.update(cap)
        entry["updated_at"] = time.time()
        entry.setdefault("privacy_zone", "lan_trusted")
        entry.setdefault("queue_depth", 0)
        entry.setdefault("models_hot", [])
        entry.setdefault("models_cold", [])
        self._entries[nid] = entry

    def sync_from_snapshot(self, snapshot: Dict[str, Any], pool_overview: Optional[Dict[str, Any]] = None):
        """從現有叢集快照與彈性算力池即時同步能力註冊表，確保零延遲感知硬體狀態"""
        nodes = (snapshot or {}).get("nodes") or {}
        pool_ov = pool_overview or {}
        pc_map = {p["id"]: p for p in (pool_ov.get("elastic_pc_nodes") or [])}
        base = pool_ov.get("base_node") or {}

        for nid, nd in nodes.items():
            # 僅將具備運算／AI／容器能力之節點納入算力能力註冊表
            if nd.get("type") in ("switch", "router"):
                continue
            gpu = nd.get("gpu") or {}
            pc_info = pc_map.get(nid)
            is_xavier = (nid == "jetson_agx")
            is_nano = (nid == "jetson_nano")
            is_master = (nid == "master_pi")

            vram_tot = int(gpu.get("vram_total_mb") or (16384 if is_xavier else (4096 if is_nano else 0)))
            vram_used = int(gpu.get("vram_used_mb") or 0)
            vram_free = int(gpu.get("vram_free_mb") or max(0, vram_tot - vram_used))

            models_hot = []
            models_cold = []
            ollama_url = ""
            compute_active = False

            if pc_info:
                models_hot = [m.get("name") for m in (pc_info.get("running_models") or []) if m.get("name")]
                all_m = [m.get("name") for m in (pc_info.get("models") or []) if m.get("name")]
                models_cold = [m for m in all_m if m not in models_hot]
                ollama_url = pc_info.get("ollama_url", "")
                compute_active = bool(pc_info.get("compute_pool_active"))
            elif is_xavier and base:
                all_m = [m.get("name") for m in (base.get("models") or []) if m.get("name")]
                models_cold = all_m
                ollama_url = base.get("ollama_url", "")
                compute_active = bool(base.get("online"))

            arch = "x86_64" if nd.get("type") in ("x86_minipc", "pc_compute") else "aarch64"
            tpot_default = 37.0 if pc_info else (62.0 if is_xavier else (160.0 if is_nano else 240.0))

            self.register_capability({
                "id": nid,
                "name": nd.get("name", nid),
                "ip": nd.get("ip", ""),
                "arch": arch,
                "gpu_name": gpu.get("name") or ("Volta 512-core" if is_xavier else ("Maxwell 128-core" if is_nano else "ARM CPU")),
                "vram_total_mb": vram_tot,
                "vram_free_mb": vram_free,
                "gpu_util_pct": float(gpu.get("util_pct") or nd.get("gpu_util") or 0.0),
                "temp_c": float(nd.get("temp_c") or gpu.get("temp_c") or 45.0),
                "power_w": float(nd.get("power_w") or 15.0),
                "models_hot": models_hot,
                "models_cold": models_cold,
                "ollama_url": ollama_url,
                "compute_active": compute_active,
                "yielding": bool(pc_info.get("yielding")) if pc_info else False,
                "ephemeral": bool(nd.get("ephemeral", False)),
                "online": bool(nd.get("online", False)),
                "tpot_ms": tpot_default,
                "privacy_zone": "lan_trusted",
                "services": ["llm_ollama"] if (pc_info or is_xavier) else (["cv_yolov8", "openclaw", "webui"] if is_nano else (["control_plane", "soft_gate"] if is_master else ["iot_ha"])),
                "source": self._entries.get(nid, {}).get("source", "snapshot+mdns"),
            })

    def list_capabilities(self) -> List[Dict[str, Any]]:
        items = list(self._entries.values())
        items.sort(key=lambda x: (not x.get("compute_active", False), -x.get("vram_total_mb", 0), x.get("id", "")))
        return items

    def get_status(self) -> Dict[str, Any]:
        caps = self.list_capabilities()
        return {
            "service_type": SERVICE_TYPE,
            "mdns_active": self._mdns_active,
            "total_registered": len(caps),
            "compute_ready_count": sum(1 for c in caps if c.get("online") and c.get("compute_active")),
            "capabilities": caps,
        }
