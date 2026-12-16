# ==============================================================================
#  Rack Master v6.0 — 去中心化兩平面隱私、mDNS、Dueling DDQN 調度與雙層 LDP 驗收測試
# ==============================================================================

import os
import sys
import tempfile
from fastapi.testclient import TestClient

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from listener import RackListener
from server import create_app


def test_v60_research_platform_suite():
    print("\n=== [Test v6.0] 去中心化兩平面 + mDNS + Dueling DDQN + 雙層 LDP 驗收 ===")

    # 1. 檢查容器化隔離檔案與預訓練權重
    for rel in (
        "agents/docker/docker-compose.agent.yml",
        "agents/docker/Dockerfile.core",
        "agents/docker/Dockerfile.cv",
        "agents/drl_trainer/train_ddqn.py",
        "benchmarks/v60_eval/run_benchmark.py",
        "master/services/drl_pretrained_weights.json",
    ):
        assert os.path.isfile(os.path.join(REPO_ROOT, rel)), f"缺少關鍵檔案: {rel}"
    print("  [PASS] 容器隔離設定檔、DRL 預訓練權重與評估基準模組檢查通過")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        empty_cfg = os.path.join(td, "empty.yaml")
        with open(empty_cfg, "w", encoding="utf-8") as f:
            f.write("{}\n")

        listener = RackListener(config_path=empty_cfg, data_dir=td)
        app = create_app(listener)
        client = TestClient(app)

        ver = client.get("/api/health").json()["version"]
        assert int(ver.split(".")[0]) >= 6, f"unexpected version: {ver}"

        r = client.post("/api/setup/complete", json={"username": "boss", "password": "password123", "rack_name": "v6.0 Research"})
        assert r.status_code == 200
        hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # 2. 目標一：驗證兩平面預設嚴格封閉（未授權絕不外送、訓練樣本拒收）
        ov = client.get("/api/research/overview", headers=hdr).json()
        assert ov["consent"]["policy"]["allow_cloud_direct"] is False
        assert ov["consent"]["policy"]["allow_cloud_hybrid_sketch"] is False
        assert ov["consent"]["policy"]["allow_training_telemetry"] is False
        assert listener.consent.authorize_training_sample() is False
        eg_blocked = listener.consent.authorize_egress("cloud_edge_hybrid", privacy_level="medium")
        assert eg_blocked["allowed"] is False and eg_blocked["effective_mode"] == "edge_only"

        # 模擬斷網 Fail-Closed 測試：即便管理員已開啟授權，斷網時依然強制本地、零靜默外洩
        client.post("/api/research/consent", headers=hdr, json={
            "allow_cloud_hybrid_sketch": True,
            "allow_cloud_direct": True,
            "simulate_wan_outage": True,
        })
        eg_outage = listener.consent.authorize_egress("cloud_edge_hybrid", privacy_level="low")
        assert eg_outage["allowed"] is False and eg_outage["effective_mode"] == "edge_only"
        assert listener.consent.get_status()["stats"]["silent_leaks"] == 0
        print("  [PASS] 目標一：兩平面 Consent Ledger 與斷網 Fail-Closed 絕不靜默外洩通過")

        # 3. 目標三：開啟雲邊協同授權 + 關閉斷網模擬 -> 驗證雙層 LDP 0% 敏感實體外洩與本地還原
        client.post("/api/research/consent", headers=hdr, json={
            "allow_cloud_hybrid_sketch": True,
            "allow_cloud_direct": False,
            "simulate_wan_outage": False,
            "epsilon_l1": 1.5,
            "epsilon_l2": 1.5,
        })
        secret_prompt = "分析 192.168.50.105 異常，管理員 Nono 密碼 password=SuperSecret999，餘額 15000 USDT，路徑 /home/nono/db.sqlite，請設計高可用重構架構計畫書。"
        prot = listener.ldp.protect_request(secret_prompt, tool_trace={"temp_c": 58.4, "api_key": "sk-1234567890abcdef"}, epsilon_l1=1.5, epsilon_l2=1.5, seed=7)
        assert prot["entity_leakage_rate_pct"] == 0.0, f"偵測到實體外洩: {prot['leaked_entities']}"
        assert "SuperSecret999" not in prot["scrubbed_prompt"]
        assert "192.168.50.105" not in prot["scrubbed_prompt"]
        assert prot["abstracted_tool_trace"]["api_key"] == "[REDACTED_L2]"
        recon = listener.ldp.reconstruct_locally(f"草圖建議檢查 {prot['scrubbed_prompt']}", prot["vault_id"])
        assert "192.168.50.105" in recon["reconstructed_text"]
        assert "SuperSecret999" not in recon["reconstructed_text"]  # 密碼永不回顯明文
        print("  [PASS] 目標三：雙層 LDP 0% 外洩、密碼硬屏蔽與語義草圖本地重建通過")

        # 4. 目標二：驗證 mDNS 能力註冊表 + Dueling DDQN 四因子預測 + SLA 動作遮罩
        listener.cap_registry.register_capability({
            "id": "pc_rtx4070", "name": "RTX 4070 PC", "online": True, "compute_active": True,
            "ollama_url": "http://192.168.50.59:11434", "gpu_name": "NVIDIA GeForce RTX 4070",
            "vram_total_mb": 12282, "vram_free_mb": 9600, "models_hot": ["qwen2.5:14b"], "queue_depth": 0,
            "privacy_zone": "lan_trusted", "services": ["llm_ollama"],
        })
        listener.cap_registry.register_capability({
            "id": "jetson_agx", "name": "Jetson Xavier", "online": True, "compute_active": True,
            "ollama_url": "http://192.168.50.253:11435", "gpu_name": "Volta 512-core",
            "vram_total_mb": 16384, "vram_free_mb": 11000, "models_hot": ["qwen2.5:7b"], "queue_depth": 5,
            "privacy_zone": "lan_trusted", "services": ["llm_ollama"],
        })
        prev = client.post("/api/research/preview", headers=hdr, json={
            "prompt": secret_prompt,
            "model": "qwen2.5:14b",
            "deadline_secs": 8.0,
        })
        assert prev.status_code == 200, prev.text
        pdata = prev.json()
        assert pdata["schedule"]["selected_node_id"] == "pc_rtx4070"
        assert pdata["schedule"]["weights_loaded"] is True
        # 驗證擁塞的 Xavier (queue_depth=5) 在 8s Deadline 下被 SLA 動作遮罩排除
        xav_cand = next(c for c in pdata["schedule"]["candidates"] if c["node_id"] == "jetson_agx")
        assert xav_cand["sla_masked_out"] is True
        print("  [PASS] 目標二：Dueling DDQN 四因子預測與 SLA 動作遮罩精準排除逾時節點通過")

        # 5. 目標四：執行完整基準對比、消融實驗與異常測試
        bm = client.post("/api/research/benchmark/run", headers=hdr, json={"num_requests": 120, "epsilon": 3.0})
        assert bm.status_code == 200, bm.text
        bdata = bm.json()
        assert len(bdata["scheduling_comparison"]) == 5
        assert len(bdata["privacy_comparison"]) == 4
        assert bdata["highlights"]["entity_leakage_pct"] == 0.0
        assert bdata["highlights"]["adversarial_asr_pct"] == 0.0
        assert bdata["outage_tests"]["OUT-1_wan_outage_zero_leak"]["silent_leaks"] == 0
        print(f"  [PASS] 目標四：完整對比與消融測試通過 (SLA Miss 降幅 {bdata['highlights']['sla_miss_reduction_vs_las_pct']}%, ASR 0.0%, 外洩率 0.0%)")

        # 6. v6.1 升級驗證：RLS 線上自校準 + 自訂機密詞庫 + 自適應軟閘門回饋 + A/B 調度與 CSV 匯出
        assert os.path.isfile(os.path.join(REPO_ROOT, "master", "services", "drl_abl1_nomask_weights.json"))
        for _ in range(4):
            listener.drl_scheduler.predictor.update_rls_observation("pc_rtx4070", "qwen2.5:14b", 120, 100, 3.2, actual_load_secs=2.4, actual_tpot_ms=26.0)
        cal = listener.drl_scheduler.predictor.get_calibration_stats()
        assert cal["calibrated_pairs"] >= 1
        assert cal["entries"][0]["rls_samples"] == 4

        # 自訂機密詞庫
        g_add = client.post("/api/research/glossary", headers=hdr, json={"term": "ProjectPhoenix", "category": "CUSTOM_SECRET", "hard_redact": True})
        assert g_add.status_code == 200
        g_prot = listener.ldp.protect_request("請評估 ProjectPhoenix 的部署風險與架構。", epsilon_l1=1.5, epsilon_l2=1.5)
        assert "ProjectPhoenix" not in g_prot["scrubbed_prompt"]
        assert g_prot["entity_leakage_rate_pct"] == 0.0
        client.delete("/api/research/glossary/ProjectPhoenix", headers=hdr)

        # 自適應 Soft Gating 回饋學習 (開啟 Training Consent 後權重更新)
        client.post("/api/research/consent", headers=hdr, json={"allow_training_telemetry": True})
        fb = client.post("/api/research/feedback", headers=hdr, json={"mode": "edge_only", "rating": "good", "features": {"complexity_score": 0.4, "local_capacity_score": 0.8}})
        assert fb.status_code == 200 and fb.json()["applied_to_weights"] is True

        # A/B 調度切換與 SQLite Telemetry CSV 匯出
        rm_res = client.post("/api/compute-pool/routing-mode", headers=hdr, json={"mode": "static_priority"})
        assert rm_res.status_code == 200 and rm_res.json()["routing_mode"] == "static_priority"
        client.post("/api/compute-pool/routing-mode", headers=hdr, json={"mode": "dueling_ddqn"})
        listener.db.record_scheduler_telemetry({
            "source": "ollama_pool", "routing_mode": "dueling_ddqn", "requested_model": "qwen2.5:14b",
            "effective_model": "qwen2.5:14b", "selected_node_id": "pc_rtx4070", "shadow_node_id": "pc_rtx4070",
            "agreed": True, "predicted_t_secs": 4.8, "actual_elapsed_secs": 4.95, "ttft_ms": 150.0, "tpot_ms": 22.0,
            "load_secs": 0.0, "deadline_secs": 15.0, "sla_hit": True, "status_code": 200,
        })
        tel = client.get("/api/compute-pool/telemetry", headers=hdr)
        assert tel.status_code == 200 and tel.json()["summary"]["total_samples"] >= 1
        csv_r = client.get("/api/compute-pool/telemetry/export.csv", headers=hdr)
        assert csv_r.status_code == 200 and "routing_mode,requested_model" in csv_r.text
        print("  [PASS] v6.1 升級：RLS 自校準、自訂機密詞庫、自適應軟閘門與 /api/ollama-pool A/B CSV 匯出全數通過")

    print("=== [Test v6.0] ALL RESEARCH PLATFORM CHECKS PASSED! ===\n")


if __name__ == "__main__":
    test_v60_research_platform_suite()
