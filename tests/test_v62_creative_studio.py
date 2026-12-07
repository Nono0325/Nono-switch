# ==============================================================================
#  Rack Master v6.2 - AI 多模態創作工廠 (Comic / Image / Voice / Script) 自動化驗收
# ==============================================================================

import os
import sys
import time
import tempfile
from fastapi.testclient import TestClient

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from listener import RackListener
from server import create_app


def _wait_job(client, hdr, job_id, timeout=15.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = client.get(f"/api/creative/jobs/{job_id}", headers=hdr)
        assert r.status_code == 200
        j = r.json()["job"]
        if j["status"] in ("completed", "failed"):
            return j
        time.sleep(0.25)
    raise AssertionError(f"Creative job {job_id} timed out")


def test_v62_creative_studio_suite():
    print("\n=== [Test v6.2] AI 多模態創作工廠 (漫畫 / 圖片 / 語音 / 分鏡) 驗收 ===")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        empty_cfg = os.path.join(td, "empty.yaml")
        with open(empty_cfg, "w", encoding="utf-8") as f:
            f.write("{}\n")

        listener = RackListener(config_path=empty_cfg, data_dir=td)
        # 測試期間啟用斷網模擬與本地快速分鏡，驗證 100% 離線保底引擎仍可產出真實 PNG / WAV / MD
        listener.consent.update_policy({"simulate_wan_outage": True}, actor="test", ip="127.0.0.1")
        async def _fast_offline_llm(sys_p, user_p, max_tokens=200):
            return "", "offline_template"
        listener.creative_studio._call_llm = _fast_offline_llm
        app = create_app(listener)
        client = TestClient(app)

        r = client.post("/api/setup/complete", json={"username": "boss", "password": "password123", "rack_name": "Creative Test"})
        assert r.status_code == 200
        hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}

        ov = client.get("/api/creative/overview", headers=hdr).json()
        assert len(ov["styles"]) >= 5 and len(ov["voices"]) >= 4
        print("  [PASS] /api/creative/overview 能力與風格聲線載入正常")

        # 1. 分鏡腳本生成 + 下載
        r_sc = client.post("/api/creative/jobs", headers=hdr, json={"kind": "script", "prompt": "智慧機櫃守護資料隱私", "script_format": "comic_4"})
        assert r_sc.status_code == 200
        j_sc = _wait_job(client, hdr, r_sc.json()["job"]["job_id"])
        assert j_sc["status"] == "completed" and len(j_sc["script"]["panels"]) == 4
        f_sc = client.get(f"/api/creative/files/{j_sc['job_id']}/script.md", headers=hdr)
        assert f_sc.status_code == 200 and "Scene 1" in f_sc.text
        print("  [PASS] 分鏡腳本生成與 Markdown 檔案下載通過")

        # 2. 四格漫畫生成 (含 1280x1500 PNG 合成與對話氣泡)
        r_cm = client.post("/api/creative/jobs", headers=hdr, json={"kind": "comic", "prompt": "半夜 RTX 4070 幫論文訓練模型", "style": "manga"})
        assert r_cm.status_code == 200
        j_cm = _wait_job(client, hdr, r_cm.json()["job"]["job_id"])
        assert j_cm["status"] == "completed", j_cm
        f_cm = client.get(f"/api/creative/files/{j_cm['job_id']}/comic_page.png", headers=hdr)
        assert f_cm.status_code == 200 and f_cm.content[:8] == b"\x89PNG\r\n\x1a\n" and len(f_cm.content) > 15000
        print(f"  [PASS] 四格漫畫 2x2 排版與 PNG 輸出通過 ({len(f_cm.content)} bytes)")

        # 3. 圖片生成
        r_im = client.post("/api/creative/jobs", headers=hdr, json={"kind": "image", "prompt": "賽博龐克機櫃實驗室", "style": "cyberpunk", "aspect": "16:9"})
        assert r_im.status_code == 200
        j_im = _wait_job(client, hdr, r_im.json()["job"]["job_id"])
        assert j_im["status"] == "completed"
        f_im = client.get(f"/api/creative/files/{j_im['job_id']}/artwork.png", headers=hdr)
        assert f_im.status_code == 200 and f_im.content[:8] == b"\x89PNG\r\n\x1a\n"
        print(f"  [PASS] AI 圖片生成與檔案串流通過 ({len(f_im.content)} bytes)")

        # 4. 語音合成 (離線保底 WAV/MP3)
        r_vo = client.post("/api/creative/jobs", headers=hdr, json={"kind": "voice", "prompt": "早安，全機櫃運作正常。", "voice": "zh-TW-HsiaoChenNeural"})
        assert r_vo.status_code == 200
        j_vo = _wait_job(client, hdr, r_vo.json()["job"]["job_id"])
        assert j_vo["status"] == "completed" and j_vo["outputs"].get("audio_file")
        f_vo = client.get(f"/api/creative/files/{j_vo['job_id']}/{j_vo['outputs']['audio_file']}", headers=hdr)
        assert f_vo.status_code == 200 and len(f_vo.content) > 2000
        print(f"  [PASS] AI 語音配音合成與檔案串流通過 ({j_vo['outputs']['audio_file']}, {len(f_vo.content)} bytes)")

        # 5. 路徑穿越安全防護
        assert client.get(f"/api/creative/files/{j_cm['job_id']}/..%2F..%2Fempty.yaml", headers=hdr).status_code == 404
        print("  [PASS] 路徑穿越防護驗證通過")

    print("=== [Test v6.2] ALL CREATIVE STUDIO CHECKS PASSED! ===\n")


if __name__ == "__main__":
    test_v62_creative_studio_suite()
