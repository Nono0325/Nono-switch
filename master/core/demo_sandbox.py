"""Zero-hardware Demo Sandbox Mode (RACKMASTER_DEMO_MODE=1) for instant public tryout."""

from __future__ import annotations

import math
import os
import time
from typing import Any, Dict


def is_demo_mode() -> bool:
    return os.environ.get("RACKMASTER_DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on")


def seed_demo_database(db: Any, legal_version: str = "1.0") -> None:
    """Seed a safe, RFC-5737 virtual 6-node cluster when running in Demo Sandbox Mode."""
    if not is_demo_mode():
        return
    if db.count_users() == 0:
        demo_user = os.environ.get("RACKMASTER_DEMO_USER", "demo").strip() or "demo"
        demo_pass = os.environ.get("RACKMASTER_DEMO_PASS", "rackmaster-demo").strip() or "rackmaster-demo"
        db.upsert_user(demo_user, demo_pass, role="admin")
    if not db.is_setup_completed():
        db.set_meta("rack_name", "Rack Master Live Demo")
        db.set_meta("electricity_rate_twd", "3.5")
        db.set_meta("currency", "TWD")
        db.set_meta("legal_accepted_version", legal_version)
        db.set_meta("legal_accepted_at", time.strftime("%Y-%m-%d %H:%M:%S"))
        db.set_meta("setup_completed", "true")

    if not db.list_devices(include_secrets=False):
        demo_devices = [
            {"id": "master_pi", "name": "Pi 4 Master (Demo)", "ip": "192.0.2.10", "type": "master", "category": "中控", "driver": "master", "ssh_user": "demo"},
            {"id": "jetson_agx", "name": "Jetson AGX Xavier (Demo)", "ip": "192.0.2.20", "type": "jetson", "category": "算力", "driver": "linux_agent", "ssh_user": "demo", "ollama_port": 11435},
            {"id": "jetson_nano", "name": "Jetson Nano Edge (Demo)", "ip": "192.0.2.21", "type": "jetson", "category": "算力", "driver": "linux_agent", "ssh_user": "demo", "ollama_port": 11434},
            {"id": "pc_rtx4070", "name": "RTX 4070 GPU Node (Demo)", "ip": "192.0.2.30", "type": "windows", "category": "算力", "driver": "windows_agent", "ssh_user": "demo", "ollama_port": 11434},
            {"id": "kali_pi4_8g", "name": "Security & Apps Pi 4 (Demo)", "ip": "192.0.2.40", "type": "rpi", "category": "資安", "driver": "linux_agent", "ssh_user": "demo"},
            {"id": "rpi_4g_ha", "name": "Home Assistant & Matter (Demo)", "ip": "192.0.2.50", "type": "rpi", "category": "智慧家庭", "driver": "linux_agent", "ssh_user": "demo"},
        ]
        for idx, dev in enumerate(demo_devices):
            try:
                dev["sort_order"] = idx
                db.upsert_device(dev)
            except Exception:
                pass


def build_demo_snapshot(base_snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Overlay smooth, realistic live telemetry for a 6-node virtual rack."""
    snap = dict(base_snapshot or {})
    t = time.time()
    wave = lambda phase, lo, hi: round(lo + (hi - lo) * (0.5 + 0.5 * math.sin(t / 7.0 + phase)), 1)

    nodes: Dict[str, Any] = {
        "master_pi": {
            "id": "master_pi",
            "rack_id": "default",
            "name": "Pi 4 Master (Demo)",
            "role": "Master Controller · NVMe SSD HA",
            "type": "master",
            "driver": "master",
            "category": "中控",
            "ip": "192.0.2.10",
            "online": True,
            "cpu_percent": wave(0.0, 9.0, 22.0),
            "temperature_c": wave(0.5, 41.0, 47.0),
            "power_w": wave(0.3, 4.2, 5.6),
            "memory": {"total_gb": 4.0, "used_gb": 1.6, "percent": wave(0.2, 38.0, 44.0)},
            "disk_percent": 28.4,
            "network": {"rx_kbps": wave(0.7, 120.0, 480.0), "tx_kbps": wave(1.1, 80.0, 320.0)},
            "capabilities": ["controller", "nas_manager", "ssh", "storage_ha"],
            "agent_version": "13.0.0",
        },
        "jetson_agx": {
            "id": "jetson_agx",
            "rack_id": "default",
            "name": "Jetson AGX Xavier (Demo)",
            "role": "Always-On Edge AI & NAS Storage",
            "type": "jetson",
            "driver": "linux_agent",
            "category": "算力",
            "ip": "192.0.2.20",
            "online": True,
            "cpu_percent": wave(1.2, 18.0, 46.0),
            "gpu_percent": wave(1.8, 22.0, 68.0),
            "temperature_c": wave(1.5, 44.0, 56.0),
            "power_w": wave(1.1, 14.0, 26.0),
            "memory": {"total_gb": 16.0, "used_gb": 7.8, "percent": wave(1.4, 46.0, 54.0)},
            "disk_percent": 41.2,
            "network": {"rx_kbps": wave(2.0, 340.0, 1200.0), "tx_kbps": wave(2.4, 210.0, 950.0)},
            "capabilities": ["ollama", "gpu", "ssh", "nas"],
            "agent_version": "13.0.0",
        },
        "jetson_nano": {
            "id": "jetson_nano",
            "rack_id": "default",
            "name": "Jetson Nano Edge (Demo)",
            "role": "Lightweight Edge & PWM Fan Node",
            "type": "jetson",
            "driver": "linux_agent",
            "category": "算力",
            "ip": "192.0.2.21",
            "online": True,
            "cpu_percent": wave(2.2, 12.0, 29.0),
            "temperature_c": wave(2.5, 33.0, 39.0),
            "power_w": wave(2.1, 4.8, 7.2),
            "memory": {"total_gb": 4.0, "used_gb": 1.9, "percent": wave(2.3, 45.0, 52.0)},
            "disk_percent": 34.0,
            "network": {"rx_kbps": wave(2.7, 35.0, 140.0), "tx_kbps": wave(3.0, 28.0, 110.0)},
            "capabilities": ["ssh", "pwm_fan"],
            "agent_version": "13.0.0",
        },
        "pc_rtx4070": {
            "id": "pc_rtx4070",
            "rack_id": "default",
            "name": "RTX 4070 GPU Node (Demo)",
            "role": "Elastic LLM Pool · 14B Flagship",
            "type": "windows",
            "driver": "windows_agent",
            "category": "算力",
            "ip": "192.0.2.30",
            "online": True,
            "cpu_percent": wave(3.1, 10.0, 32.0),
            "gpu_percent": wave(3.6, 15.0, 74.0),
            "temperature_c": wave(3.3, 42.0, 58.0),
            "power_w": wave(3.4, 52.0, 138.0),
            "memory": {"total_gb": 32.0, "used_gb": 14.2, "percent": wave(3.2, 42.0, 48.0)},
            "disk_percent": 52.6,
            "network": {"rx_kbps": wave(3.8, 420.0, 1850.0), "tx_kbps": wave(4.1, 310.0, 1400.0)},
            "capabilities": ["ollama", "gpu", "wol", "rdp"],
            "agent_version": "13.0.0",
        },
        "kali_pi4_8g": {
            "id": "kali_pi4_8g",
            "rack_id": "default",
            "name": "Security & Apps Pi 4 (Demo)",
            "role": "AdGuard DNS · Canary Honeypot · Apps",
            "type": "rpi",
            "driver": "linux_agent",
            "category": "資安",
            "ip": "192.0.2.40",
            "online": True,
            "cpu_percent": wave(4.2, 6.0, 18.0),
            "temperature_c": wave(4.5, 39.0, 45.0),
            "power_w": wave(4.3, 3.6, 4.9),
            "memory": {"total_gb": 8.0, "used_gb": 2.4, "percent": wave(4.4, 28.0, 34.0)},
            "disk_percent": 22.8,
            "network": {"rx_kbps": wave(4.8, 90.0, 380.0), "tx_kbps": wave(5.1, 75.0, 310.0)},
            "capabilities": ["adguard", "honeypot", "docker", "ssh"],
            "agent_version": "13.0.0",
        },
        "rpi_4g_ha": {
            "id": "rpi_4g_ha",
            "rack_id": "default",
            "name": "Home Assistant & Matter (Demo)",
            "role": "Smart Home & Matter IPv6 Bridge",
            "type": "rpi",
            "driver": "linux_agent",
            "category": "智慧家庭",
            "ip": "192.0.2.50",
            "online": True,
            "cpu_percent": wave(5.2, 5.0, 15.0),
            "temperature_c": wave(5.5, 40.0, 45.0),
            "power_w": wave(5.3, 3.4, 4.4),
            "memory": {"total_gb": 4.0, "used_gb": 1.3, "percent": wave(5.4, 31.0, 36.0)},
            "disk_percent": 19.5,
            "network": {"rx_kbps": wave(5.7, 40.0, 160.0), "tx_kbps": wave(6.0, 32.0, 120.0)},
            "capabilities": ["homeassistant", "matter", "ssh"],
            "agent_version": "13.0.0",
        },
    }

    total_w = round(sum(float(n.get("power_w") or 0) for n in nodes.values()), 1)
    snap["nodes"] = nodes
    snap["demo_mode"] = True
    snap["energy_live"] = {
        "total_watts": total_w,
        "daily_kwh_est": round(total_w * 24 / 1000.0, 2),
        "monthly_cost_twd_est": round(total_w * 24 * 30 / 1000.0 * 3.5, 1),
    }
    snap["storage_ha"] = {
        "boot_mode": "ssd",
        "boot_device": "/dev/sda2 (NVMe SSD Demo)",
        "failover_active": False,
        "guard_active": True,
        "standby_sd_present": True,
        "last_mirror_status": "ok",
        "demo_mode": True,
    }
    return snap
