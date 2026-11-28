import sys
import os
import asyncio
import json
import traceback
import importlib.util
from fastapi.testclient import TestClient
from unittest.mock import patch

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(BASE_DIR, "master"))

test_results = []

def record_test(name: str, passed: bool, detail: str = ""):
    test_results.append({
        "name": name,
        "passed": passed,
        "detail": detail
    })
    status_str = "✅ PASS" if passed else "❌ FAIL"
    print(f"[{status_str}] {name} - {detail}", flush=True)

async def run_all_tests():
    print("=" * 70, flush=True)
    print(" 🚀 開始執行 Rack Master & 邊緣運算叢集全面自動化測試", flush=True)
    print("=" * 70, flush=True)

    # -------------------------------------------------------------
    # 測試階段 1: 服務模組與配置解析測試
    # -------------------------------------------------------------
    print("\n--- 階段 1: 核心服務模組單元測試 ---", flush=True)
    try:
        import yaml
        config_path = os.path.join(BASE_DIR, "master", "config.yaml")
        with open(config_path, "r", encoding="utf-8") as f:
            orig_yaml_raw = f.read()
            cfg = yaml.safe_load(orig_yaml_raw)
        record_test("配置檔案解析 (config.yaml)", True, f"成功載入，包含 {len(cfg.get('devices', []))} 個種子設備")
    except Exception as e:
        record_test("配置檔案解析 (config.yaml)", False, str(e))

    # 測試 GPIO 繼電器控制器
    try:
        from services.gpio_controller import GPIOController
        cfg_gpio = dict(cfg.get("gpio", {}))
        cfg_gpio["press_duration_short"] = 0.01
        cfg_gpio["press_duration_long"] = 0.02
        gpio = GPIOController(cfg_gpio)
        p1 = gpio.short_power_press("jetson_agx")
        p2 = gpio.long_power_press("jetson_nano")
        record_test("GPIO 繼電器模擬測試 (短按/長按)", p1 and p2, "短按 0.01s 與長按 0.02s 模擬觸發皆成功")
    except Exception as e:
        record_test("GPIO 繼電器模擬測試", False, str(e))

    # 測試 綠聯 CM754 探測模組
    try:
        from services.cm754_probe import CM754Probe
        probe = CM754Probe("127.0.0.1")
        data = probe.get_switch_data()
        ports_len = len(data.get("ports", []))
        record_test("綠聯 CM754 探測模組", ports_len == 9, f"成功獲取 {ports_len} 個連接埠資訊 (8x 2.5G + 1x 10G SFP+)")
    except Exception as e:
        record_test("綠聯 CM754 探測模組", False, str(e))

    # 測試 ASUS 路由器探測模組 (AsusWRT，使用本機回環避免搶佔實機 Master 單一登入 Token)
    try:
        from services.asus_router_probe import AsusRouterProbe
        rprobe = AsusRouterProbe("127.0.0.1", "", "")
        rdata = rprobe.get_router_data()
        parsed_nd = rprobe._parse_netdev("'INTERNET':{rx:0x1000,tx:0x2000}")
        has_router_keys = ("model" in rdata) and ("cpu_percent" in rdata) and ("memory" in rdata) and ("network" in rdata) and parsed_nd.get("INTERNET", {}).get("rx") == 0x1000
        record_test("ASUS 路由器探測模組 (AsusRouterProbe)", has_router_keys, f"型號: {rdata.get('model')}, 流量解析正常 (INTERNET RX={parsed_nd['INTERNET']['rx']})")
    except Exception as e:
        record_test("ASUS 路由器探測模組", False, str(e))

    # 測試 夜間模式編排與 WoL 魔術封包模組 (NightModeService)
    try:
        from services.night_mode_service import NightModeService
        from services.discovery import DeviceRegistry
        from services.gpio_controller import GPIOController
        nm_reg = DeviceRegistry(initial_devices=cfg.get("devices", []))
        nm_gpio = GPIOController({"enabled": False, "pins": {"jetson_agx": 17, "jetson_nano": 27}})
        nm_svc = NightModeService(dict(cfg), nm_reg, nm_gpio)
        wol_ok = NightModeService.send_wol_magic_packet("00:04:4B:CB:A4:9D", "127.0.0.1")
        sleep_sim = await nm_svc.sleep_all(strategy="suspend", dry_run=True)
        wake_sim = await nm_svc.wake_all(dry_run=True)
        record_test("夜間模式編排與 WoL 喚醒模組 (NightModeService)", wol_ok and sleep_sim.get("active") is True and wake_sim.get("active") is False,
                    f"WoL 魔術封包正常，一鍵休眠 ({len(sleep_sim.get('results', []))} 台) 與一鍵喚醒切換驗證成功")
    except Exception as e:
        record_test("夜間模式編排與 WoL 喚醒模組", False, str(e))

    # 測試 動態發現服務 (DeviceRegistry)
    try:
        from services.discovery import DeviceRegistry
        reg = DeviceRegistry(initial_devices=cfg.get("devices", []))
        await reg.register({
            "id": "dynamic_test_node",
            "name": "測試動態節點",
            "type": "jetson",
            "ip": "192.168.1.99",
            "port": 9100,
            "capabilities": ["gpu", "pcie_nas"]
        })
        dev = await reg.get_device("dynamic_test_node")
        record_test("動態節點註冊 (DeviceRegistry)", dev is not None and dev["ip"] == "192.168.1.99", "動態自適應註冊與特徵適配成功")

        # 測試設備註冊表動態排序
        await reg.reorder_devices(["dynamic_test_node", "master_pi"])
        all_ordered = await reg.get_all_devices()
        first_id = all_ordered[0]["id"] if all_ordered else ""
        record_test("動態設備清單排序 (DeviceRegistry.reorder_devices)", first_id == "dynamic_test_node", f"首位設備已重排為: {first_id}")

        # 測試 IP 智慧校正 (192.168.50.253 必須為 AGX Xavier, 192.168.50.229 必須為 Nano)
        await reg.register({"id": "wrong_nano", "ip": "192.168.50.253", "name": "ubuntu", "port": 9100})
        dev_253 = await reg.get_device("jetson_agx")
        record_test("Discovery 節點 IP 智慧校正 (192.168.50.253 -> AGX Xavier)",
                    dev_253 is not None and "Xavier" in dev_253.get("name", ""),
                    f"253 正確歸屬為: {dev_253.get('name') if dev_253 else 'None'}")
    except Exception as e:
        record_test("動態節點註冊 (DeviceRegistry)", False, str(e))

    # 測試 Pi-hole 服務
    try:
        from services.pihole_service import PiHoleService
        pihole_svc = PiHoleService(cfg)
        pi_sum = await pihole_svc.get_summary()
        pi_ctrl = await pihole_svc.control("disable", 300)
        compose_txt = PiHoleService.get_docker_compose_template()
        record_test("Pi-hole 模組與指令測試", "domains_being_blocked" in pi_sum and pi_ctrl["status"] == "success",
                    f"攔截黑名單: {pi_sum.get('domains_being_blocked')}，Docker 腳本長度: {len(compose_txt)} 字元")
    except Exception as e:
        record_test("Pi-hole 模組與指令測試", False, str(e))

    # 測試 Tailscale 服務
    try:
        from services.tailscale_service import TailscaleService
        ts_svc = TailscaleService(cfg)
        ts_status = await ts_svc.get_status()
        record_test("Tailscale 子網路由與互聯測試", "ipv4" in ts_status and "advertised_routes" in ts_status,
                    f"虛擬專網 IP: {ts_status.get('ipv4')}, 宣告子網: {ts_status.get('advertised_routes')}")
    except Exception as e:
        record_test("Tailscale 子網路由與互聯測試", False, str(e))

    # 測試 Home Assistant 服務
    try:
        from services.homeassistant_service import HomeAssistantService
        ha_svc = HomeAssistantService(cfg)
        ha_status = await ha_svc.get_status()
        ha_yaml = HomeAssistantService.get_ha_yaml_template("192.168.1.50")
        record_test("Home Assistant 智慧實體與 YAML 匯出", len(ha_status.get("switches", [])) > 0 and len(ha_yaml) > 0,
                    f"實體開關數: {len(ha_status.get('switches', []))}，成功生成 REST Sensor YAML")
    except Exception as e:
        record_test("Home Assistant 智慧實體與 YAML 匯出", False, str(e))

    # -------------------------------------------------------------
    # 測試階段 2: 受控端 Agent API 測試 (Jetson & Pi 4 4G)
    # -------------------------------------------------------------
    print("\n--- 階段 2: 受控端 Agent API 測試 ---", flush=True)

    # 獨立載入 Jetson Agent 模組 (避免模組命名衝突)
    try:
        spec_jetson = importlib.util.spec_from_file_location("jetson_agent_mod", os.path.join(BASE_DIR, "agents", "jetson", "agent.py"))
        jetson_mod = importlib.util.module_from_spec(spec_jetson)
        spec_jetson.loader.exec_module(jetson_mod)

        with TestClient(jetson_mod.app) as client_jetson:
            res_status = client_jetson.get("/api/status")
            res_nas = client_jetson.get("/api/nas/storage")
            res_power = client_jetson.post("/api/power-mode/0")

            data_status = res_status.json()
            data_nas = res_nas.json()

            disks_count = len(data_nas.get("disks", []))
            total_cap_tb = data_nas.get("summary", {}).get("total_capacity_tb", 0)

            has_cpu_ram_net = ("cpu_percent" in data_status) and ("memory" in data_status) and ("network" in data_status)
            record_test("Jetson Agent (/api/status)", res_status.status_code == 200 and "gpu_util" in data_status and has_cpu_ram_net,
                        f"型號: {data_status.get('name')}, CPU: {data_status.get('cpu_percent')}%, RAM: {data_status.get('memory', {}).get('percent')}%, 網路: ↓{data_status.get('network', {}).get('rx_speed')}")
            record_test("Jetson PCIe NAS 儲存掃描 (/api/nas/storage)", res_nas.status_code == 200 and disks_count > 0,
                        f"自動識別 {disks_count} 顆 PCIe 實體硬碟 (SSD/HDD 自動分類)，總容量: {total_cap_tb} TB")
            record_test("Jetson 功耗模式切換 (/api/power-mode/0)", res_power.status_code == 200, "MAXN 模式切換響應正常")

            # 測試 Xavier AGX 完整 8 組功耗模式動態適配 (不只兩個)
            with patch.dict(os.environ, {"HOSTNAME": "ubuntu", "USER": "mark"}):
                x_id, x_name, x_modes = jetson_mod.detect_jetson_model()
                record_test("Jetson AGX Xavier 多檔位功耗模式適配", len(x_modes) >= 8 and x_id == "jetson_agx",
                            f"Xavier 功耗檔位數: {len(x_modes)} 組模式 (包含: {[m['name'] for m in x_modes[:3]]}...)")
    except Exception as e:
        record_test("Jetson Agent 測試", False, f"錯誤: {e}\n{traceback.format_exc()}")

    # 獨立載入 樹莓派 4 4G Worker Agent
    try:
        spec_rpi = importlib.util.spec_from_file_location("rpi_worker_agent_mod", os.path.join(BASE_DIR, "agents", "rpi_worker", "agent.py"))
        rpi_module = importlib.util.module_from_spec(spec_rpi)
        spec_rpi.loader.exec_module(rpi_module)

        with TestClient(rpi_module.app) as client_rpi:
            res_rpi = client_rpi.get("/api/status")
            data_rpi = res_rpi.json()

            has_rpi_cpu_ram_net = ("cpu_percent" in data_rpi) and ("memory" in data_rpi) and ("network" in data_rpi)
            record_test("樹莓派 4 4G Worker Agent (/api/status)", res_rpi.status_code == 200 and has_rpi_cpu_ram_net,
                        f"CPU: {data_rpi.get('cpu_percent')}%, RAM: {data_rpi.get('memory', {}).get('percent')}%, 網路: ↓{data_rpi.get('network', {}).get('rx_speed')}")
    except Exception as e:
        record_test("樹莓派 4 4G Worker Agent 測試", False, str(e))

    # -------------------------------------------------------------
    # 測試階段 3: 主控大腦 (樹莓派 4 8GB Master API) 整合測試
    # -------------------------------------------------------------
    print("\n--- 階段 3: 主控端 (Master Controller) 整合測試 ---", flush=True)
    try:
        import main as master_main

        # 模擬 Agent 回報以避免離線實體 IP 連線超時
        async def mock_fetch_agent_metrics(client, dev):
            d = dict(dev)
            d["online"] = True
            d["category"] = "算力" if "gpu" in d.get("capabilities", []) else "節點"
            d["gpu_util"] = 35
            d["cpu_percent"] = 15.0
            d["memory"] = {"total_gb": 8.0, "used_gb": 2.4, "percent": 30.0}
            d["network"] = {"rx_speed": "45.0 KB/s", "tx_speed": "12.0 KB/s", "sparkline": [10, 15, 20, 25, 30, 22, 18, 25]}
            d["temp_c"] = 48.5
            d["power_w"] = 22.4
            if "pcie_nas" in d.get("capabilities", []):
                d["storage"] = {
                    "summary": {"total_ssd_gb": 1000.0, "used_ssd_gb": 250.0, "total_hdd_gb": 8000.0, "used_hdd_gb": 3200.0, "total_capacity_tb": 9.0},
                    "disks": [{"name": "nvme0n1", "model": "Samsung 980 PRO", "drive_type": "NVMe SSD", "is_ssd": True, "total_gb": 1000.0, "used_gb": 250.0, "partitions": []}]
                }
            return d

        with patch.object(master_main.collector, 'fetch_agent_metrics', mock_fetch_agent_metrics):
            with TestClient(master_main.app) as client_master:
                # 0. v2.0 資安驗證：未登入應返回 401，登入後自動帶入 HttpOnly Session Cookie
                r_unauth = client_master.get("/api/devices")
                r_login = client_master.post("/api/auth/login", json={"username": "Nono", "password": "50915133"})
                record_test("Master v2.0 資安閘道 (401 攔截與登入驗證)", r_unauth.status_code == 401 and r_login.status_code == 200,
                            f"未授權攔截: {r_unauth.status_code}, 登入成功授權版本: {r_login.json().get('license', {}).get('edition_label')}")

                # 1. 設備清單 API
                r_devs = client_master.get("/api/devices")
                devs_list = r_devs.json().get("devices", [])
                record_test("Master API: /api/devices (動態設備清單)", r_devs.status_code == 200 and len(devs_list) > 0,
                            f"返回 {len(devs_list)} 個設備定義")

                # 2. 全機架綜合狀態快照 API
                r_status = client_master.get("/api/status")
                s_data = r_status.json()
                has_nodes = "nodes" in s_data and "master_pi" in s_data["nodes"]
                has_nas = "nas_overview" in s_data
                has_pihole = "pihole" in s_data
                has_tailscale = "tailscale" in s_data
                has_ha = "homeassistant" in s_data

                record_test("Master API: /api/status (全機架狀態快照)", r_status.status_code == 200 and has_nodes,
                            f"節點聚合正常 (包含 master_pi, cm754, Xavier, Nano 等)，時間戳: {int(s_data.get('timestamp', 0))}")
                record_test("Master 聚合檢查: PCIe NAS 總覽", has_nas and "disks" in s_data["nas_overview"],
                            f"NAS 聚合容量: {s_data['nas_overview'].get('total_capacity_tb')} TB (SSD: {s_data['nas_overview'].get('total_ssd_gb')}GB, HDD: {s_data['nas_overview'].get('total_hdd_gb')}GB)")

                # 驗證無外接磁碟節點 (storage 為 None 或空陣列) 不會引發 aggregate_nas NoneType 崩潰
                empty_nas_res = master_main.collector.aggregate_nas({
                    "jetson_nano": {"name": "Nono-Jetson_Nano", "storage": None},
                    "jetson_agx": {"name": "Xavier", "storage": {"summary": {"total_ssd_gb": 931.5, "used_ssd_gb": 27.0}, "disks": [{"name": "nvme0n1"}]}}
                })
                record_test("Master 容錯檢查: 無外接硬碟節點 (storage=None) 聚合防禦", empty_nas_res.get("total_ssd_gb") == 931.5 and len(empty_nas_res.get("disks", [])) == 1,
                            "Jetson Nano 無外接硬碟時 NAS 聚合安全通過，絕不拋出 NoneType 異常")
                record_test("Master 聚合檢查: Pi-hole DNS 防護", has_pihole and "domains_being_blocked" in s_data["pihole"],
                            f"攔截規則數: {s_data['pihole'].get('domains_being_blocked')}")
                record_test("Master 聚合檢查: Tailscale 虛擬專網", has_tailscale and "ipv4" in s_data["tailscale"],
                            f"虛擬專網 IP: {s_data['tailscale'].get('ipv4')}")
                record_test("Master 聚合檢查: Home Assistant 智慧家庭", has_ha and "switches" in s_data["homeassistant"],
                            f"實體設備: {len(s_data['homeassistant'].get('switches', []))} 個開關")

                all_nodes_have_metrics = all(
                    ("cpu_percent" in n) and ("memory" in n) and ("network" in n) and ("sparkline" in n.get("network", {}))
                    for n in s_data.get("nodes", {}).values()
                )
                record_test("Master 聚合檢查: 全節點 CPU/RAM/網路波動支援", all_nodes_have_metrics,
                            f"全部 {len(s_data.get('nodes', {}))} 個節點皆具備完整 CPU、RAM 與即時網路波動 Sparkline")

                # 3. 獨立模組 API 測試
                r_nas_overview = client_master.get("/api/nas/overview")
                record_test("Master API: /api/nas/overview", r_nas_overview.status_code == 200, "NAS 獨立總覽端點正常")

                r_pihole_sum = client_master.get("/api/pihole/summary")
                record_test("Master API: /api/pihole/summary", r_pihole_sum.status_code == 200, "Pi-hole 統計端點正常")

                r_pihole_compose = client_master.get("/api/pihole/compose")
                record_test("Master API: /api/pihole/compose", r_pihole_compose.status_code == 200 and "pihole" in r_pihole_compose.text, "Docker Compose 模板導出正常")

                r_ts_status = client_master.get("/api/tailscale/status")
                record_test("Master API: /api/tailscale/status", r_ts_status.status_code == 200, "Tailscale 狀態端點正常")

                r_ha_status = client_master.get("/api/ha/status")
                record_test("Master API: /api/ha/status", r_ha_status.status_code == 200, "Home Assistant 狀態端點正常")

                r_ha_yaml = client_master.get("/api/ha/yaml-sensors")
                record_test("Master API: /api/ha/yaml-sensors", r_ha_yaml.status_code == 200 and "platform: rest" in r_ha_yaml.text, "HA REST Sensor YAML 生成正常")

                # 4. 硬體繼電器控制 API
                r_ctrl = client_master.post("/api/control/jetson_agx/power_short_press")
                record_test("Master API: /api/control/{id}/power_short_press", r_ctrl.status_code == 200 and r_ctrl.json().get("status") == "success", "GPIO 電源鍵短按觸發正常")

                # 5. 主動掃描 API
                async def mock_scan_subnet(subnet_prefix="192.168.1", port=9100):
                    pass
                with patch.object(master_main.listener, 'scan_subnet', mock_scan_subnet):
                    r_scan = client_master.post("/api/discovery/scan?subnet=192.168.1")
                    record_test("Master API: /api/discovery/scan", r_scan.status_code == 200 and r_scan.json().get("status") == "scanning", "局域網背景掃描觸發正常")

                # 5.2 夜間模式 (一鍵休眠 / 一鍵喚醒 / 排程設定) API 測試
                r_nm_status = client_master.get("/api/night-mode/status")
                r_nm_cfg = client_master.post("/api/night-mode/settings", json={
                    "sleep_strategy": "suspend",
                    "target_devices": ["jetson_agx", "jetson_nano", "master_pi"],  # master_pi 必須被自動保護排除
                    "schedule_enabled": False,
                    "sleep_time": "23:30",
                    "wake_time": "07:30"
                })
                nm_targets = r_nm_cfg.json().get("night_mode", {}).get("target_devices", [])
                record_test("Master API: /api/night-mode/settings (主控防誤休眠保護)", r_nm_status.status_code == 200 and "master_pi" not in nm_targets and "jetson_agx" in nm_targets,
                            f"受控休眠清單自動排除核心主控，保留: {nm_targets}")

                r_nm_sleep = client_master.post("/api/night-mode/sleep", json={"strategy": "suspend", "dry_run": True})
                r_nm_wake = client_master.post("/api/night-mode/wake", json={"dry_run": True})
                record_test("Master API: /api/night-mode/sleep & wake (一鍵休眠與一鍵喚醒)",
                            r_nm_sleep.status_code == 200 and r_nm_sleep.json().get("active") is True and r_nm_wake.status_code == 200 and r_nm_wake.json().get("active") is False,
                            "一鍵休眠 -> 夜間生效 -> 一鍵喚醒 -> 恢復日間模式完整閉環通過")
                orig_devices = list(master_main.listener.config.get("devices", []))
                reordered_ids = ["jetson_agx", "jetson_nano", "master_pi", "rpi_4g_ha", "cm754", "asus_router"]
                r_reorder = client_master.post("/api/settings/devices/reorder", json={"order": reordered_ids})
                reorder_ok = r_reorder.status_code == 200 and r_reorder.json().get("status") == "success"
                record_test("Master API: /api/settings/devices/reorder (自訂機器排序)", reorder_ok,
                            f"自訂順序成功持久化: {r_reorder.json().get('order', [])[:3]}")

                # 檢查 /api/status 輸出的節點順序是否與自訂順序完全一致
                r_status_ordered = client_master.get("/api/status")
                node_keys = list(r_status_ordered.json().get("nodes", {}).keys())
                record_test("Master 聚合檢查: 自訂設備排序反映於節點狀態", len(node_keys) > 0 and node_keys[0] == "jetson_agx",
                            f"首位節點正確為: {node_keys[0] if node_keys else 'None'}")

                # 復原原始預設順序
                client_master.post("/api/settings/devices/reorder", json={"order": [d.get("id") for d in orig_devices]})

                # 6. 系統版本與一鍵更新 API
                r_ver = client_master.get("/api/system/version")
                ver_data = r_ver.json() if r_ver.status_code == 200 else {}
                record_test("Master API: /api/system/version", r_ver.status_code == 200 and "commit" in ver_data,
                            f"Git 版本正常: {ver_data.get('commit')} (分支: {ver_data.get('branch')})")

                r_upd = client_master.post("/api/system/update")
                upd_data = r_upd.json() if r_upd.status_code == 200 else {}
                record_test("Master API: /api/system/update", r_upd.status_code == 200 and upd_data.get("status") == "success",
                            f"一鍵更新介面調用正常: {upd_data.get('message')}")

                # 6.5 AI 大模型與智能體整合端點測試
                r_ai = client_master.get("/api/ai/status")
                ai_data = r_ai.json() if r_ai.status_code == 200 else {}
                ollama_ok = ai_data.get("ollama", {}).get("online", False)
                models_cnt = len(ai_data.get("ollama", {}).get("models", []))
                record_test("Master API: /api/ai/status (邊緣 AI 算力中心)", r_ai.status_code == 200 and ollama_ok,
                            f"Ollama 在線: {ollama_ok}, 註冊模型數: {models_cnt} (包含: {[m['name'] for m in ai_data.get('ollama', {}).get('models', [])]})")

                r_ai_pull = client_master.post("/api/ai/pull", json={"name": "test_mock_model"})
                record_test("Master API: /api/ai/pull (非同步模型拉取介面)", r_ai_pull.status_code == 200 and r_ai_pull.json().get("status") == "pulling",
                            f"拉取任務已成功分發至 Xavier: {r_ai_pull.json().get('message')}")

                # 7. 前端靜態網頁託管驗證
                r_ui = client_master.get("/")
                record_test("前端 Web 儀表板託管 (index.html)", r_ui.status_code == 200 and "RACK MASTER" in r_ui.text,
                            f"首頁載入成功 (檔案大小: {len(r_ui.text)} 字元，包含 Vue 3、Tailwind、xterm.js)")
    except Exception as e:
        record_test("Master Controller 整合測試", False, f"錯誤: {e}\n{traceback.format_exc()}")
    finally:
        try:
            if 'orig_yaml_raw' in locals() and orig_yaml_raw:
                with open(config_path, "w", encoding="utf-8") as f:
                    f.write(orig_yaml_raw)
        except Exception:
            pass

    # -------------------------------------------------------------
    # 測試彙總報告
    # -------------------------------------------------------------
    print("\n" + "=" * 70, flush=True)
    print(" 📊 測試結果總結", flush=True)
    print("=" * 70, flush=True)
    total = len(test_results)
    passed = sum(1 for t in test_results if t["passed"])
    failed = total - passed

    print(f"總測試項目數: {total}", flush=True)
    print(f"通過 (PASSED): {passed}", flush=True)
    print(f"失敗 (FAILED): {failed}", flush=True)
    print(f"測試成功率: {(passed/total)*100:.1f}%", flush=True)
    print("=" * 70, flush=True)

if __name__ == "__main__":
    asyncio.run(run_all_tests())
