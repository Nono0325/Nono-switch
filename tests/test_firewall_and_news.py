#!/usr/bin/env python3
# ==============================================================================
#  Rack Master v2.0 - 雙層智慧防火牆 & 每日國際新聞情報中心 自動化驗證套件
# ==============================================================================

import os
import sys
import time
import shutil
import asyncio
import datetime
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from fastapi.testclient import TestClient
from listener import RackListener
from server import create_app
from services.news_service import parse_rss_or_atom_xml

RESULTS = []


def check(name: str, ok: bool, detail: str = ""):
    status = "✅ PASS" if ok else "❌ FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))
    RESULTS.append((name, ok, detail))
    if not ok:
        raise AssertionError(f"Test failed: {name} ({detail})")


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>BBC World</title>
  <item>
    <title>Global Central Banks Signal Rate Pause Amid Cooling Inflation</title>
    <link>https://example.com/world/1</link>
    <description>&lt;p&gt;Major central banks hold rates steady.&lt;/p&gt;</description>
    <pubDate>Tue, 01 Dec 2026 07:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Global Central Banks Signal Rate Pause Amid Cooling Inflation</title>
    <link>https://example.com/world/1</link>
    <description>Duplicate test</description>
  </item>
</channel></rss>
"""

SAMPLE_ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Tech Feed</title>
  <entry>
    <title>Open-Source Edge AI Models Hit New Efficiency Milestone</title>
    <link href="https://example.com/tech/42"/>
    <updated>2026-12-01T06:30:00Z</updated>
    <summary>Quantized models run smoothly on ARM64 SBCs.</summary>
  </entry>
</feed>
"""


def run_all_tests():
    print("=" * 76)
    print(" 🛡️🌍 Rack Master v2.0 (智慧防火牆防鎖死 + 每日國際新聞) 自動化驗證")
    print("=" * 76)

    tmp_dir = tempfile.mkdtemp(prefix="rack_fw_news_")
    try:
        listener = RackListener(config_path=os.path.join(tmp_dir, "none.yaml"), data_dir=tmp_dir)
        app = create_app(listener)
        client = TestClient(app)

        # 1. 未登入存取攔截 (401)
        check(
            "未登入存取 /api/firewall/overview 與 /api/news/overview 遭 JWT 攔截 (401)",
            client.get("/api/firewall/overview").status_code == 401 and client.get("/api/news/overview").status_code == 401,
        )

        # 初始化帳號取得管理員 Token
        tok = client.post(
            "/api/setup/complete",
            json={"username": "admin", "password": "StrongPassword123", "rack_name": "FWTest"},
        ).json()["access_token"]
        admin_hdr = {"Authorization": f"Bearer {tok}", "X-Real-IP": "192.168.50.99"}

        # 2. 核心防鎖死白名單規則不可刪除 & 禁止新增封鎖 22/8080 規則
        fw_ov = client.get("/api/firewall/overview", headers=admin_hdr).json()
        lan_cidr = (fw_ov.get("config") or {}).get("lan_subnet") or "any"
        r_del_core = client.delete("/api/firewall/rules/core_ssh_lan", headers=admin_hdr)
        r_deny_ssh = client.post(
            "/api/firewall/rules",
            json={"name": "BadRule", "action": "deny", "port": "22", "proto": "tcp", "source_cidr": lan_cidr},
            headers=admin_hdr,
        )
        check(
            "防鎖死保護：禁止刪除核心 SSH/8080/Tailscale 規則且禁止新增封鎖管理埠規則",
            len(fw_ov["rules"]) >= 7 and r_del_core.status_code == 403 and r_deny_ssh.status_code == 403,
            f"rules={len(fw_ov['rules'])}, del_core={r_del_core.status_code}, deny_ssh={r_deny_ssh.status_code}",
        )

        # 3. 防自鎖保護：禁止封鎖 127.0.0.1 或當前管理員自身 IP
        r_self = client.post("/api/firewall/block-ip", json={"ip": "192.168.50.99"}, headers=admin_hdr)
        r_loop = client.post("/api/firewall/block-ip", json={"ip": "127.0.0.1"}, headers=admin_hdr)
        check(
            "防自鎖保護：禁止封鎖管理員當前 IP 與 Loopback (403)",
            r_self.status_code == 403 and r_loop.status_code == 403,
            f"self={r_self.status_code}, loop={r_loop.status_code}",
        )

        # 4. 登入連錯 5 次自動封鎖暴力破解 IP + 手動解封恢復
        attacker_hdr = {"X-Real-IP": "203.0.113.88"}
        statuses = []
        for _ in range(5):
            r = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}, headers=attacker_hdr)
            statuses.append(r.status_code)
        # 第 6 次連公開端點 /api/health 都會直接被應用層防火牆 403 攔截
        r_blocked = client.get("/api/health", headers=attacker_hdr)
        # 管理員解封後恢復存取
        client.delete("/api/firewall/block-ip/203.0.113.88", headers=admin_hdr)
        r_restored = client.get("/api/health", headers=attacker_hdr)
        check(
            "登入防暴力破解：連錯 5 次自動封鎖來源 IP (403) 並支援管理員即時解封",
            statuses[-1] == 403 and r_blocked.status_code == 403 and r_blocked.json().get("firewall_blocked") is True and r_restored.status_code == 200,
            f"attempts={statuses}, blocked={r_blocked.status_code}, restored={r_restored.status_code}",
        )

        # 5. 30 秒防鎖死自動回滾確認機制 (Dead-Man's Switch)
        r_apply = client.post("/api/firewall/ufw/apply", json={"dry_run": True, "enable": True}, headers=admin_hdr)
        confirm_tok = (r_apply.json().get("pending_confirm") or {}).get("token", "")
        r_confirm = client.post("/api/firewall/ufw/confirm", json={"token": confirm_tok}, headers=admin_hdr)
        check(
            "30 秒防鎖死確認保險 (Dead-Man's Switch) 啟動與手動確認通過",
            r_apply.status_code == 200 and bool(confirm_tok) and r_confirm.status_code == 200 and r_confirm.json()["overview"]["pending_confirm"] is None,
            f"token={confirm_tok}",
        )

        # 6. 國際新聞 RSS 2.0 & Atom XML 解析 + SQLite 去重 + 關鍵字搜尋 + 收藏
        rss_arts = parse_rss_or_atom_xml(SAMPLE_RSS, "bbc_world", "BBC World", "world")
        atom_arts = parse_rss_or_atom_xml(SAMPLE_ATOM, "hn_front", "Hacker News", "tech")
        asyncio.run(listener.news.sync_all_sources(mock_xml_by_source={"bbc_world": SAMPLE_RSS, "hn_front": SAMPLE_ATOM}))
        all_arts = client.get("/api/news/overview", headers=admin_hdr).json()["articles"]
        world_arts = client.get("/api/news/overview?category=world", headers=admin_hdr).json()["articles"]
        bbc_dedup = [a for a in world_arts if a["source_id"] == "bbc_world"]
        search_arts = client.get("/api/news/overview?q=Edge%20AI", headers=admin_hdr).json()["articles"]
        bm_res = client.post(f"/api/news/articles/{all_arts[0]['id']}/bookmark", headers=admin_hdr).json()
        check(
            "國際新聞 RSS/Atom 解析、重複文章自動去重、關鍵字搜尋與收藏驗證",
            len(rss_arts) == 2 and len(atom_arts) == 1 and len(bbc_dedup) == 1 and len(search_arts) >= 1 and bm_res["bookmarked"] is True,
            f"total_live={len(all_arts)}, bbc_dedup={len(bbc_dedup)}, search_hits={len(search_arts)}",
        )

        # 7. 每日國際晨報生成 + 08:00 排程準時觸發且同日防重複
        async def _test_news_brief_and_sched():
            brief = await listener.news.generate_daily_briefing(sync_first=False, push_alert=False, force_fallback=True)
            morning = datetime.datetime(2026, 12, 2, 8, 0, 0)
            s1 = await listener.news.check_schedule(now_dt=morning)
            s2 = await listener.news.check_schedule(now_dt=morning)
            return brief, s1, s2

        brief, s1, s2 = asyncio.run(_test_news_brief_and_sched())
        check(
            "每日國際重點晨報生成寫入 SQLite + 08:00 排程防同日重複觸發",
            ("國際焦點精選晨報" in brief["briefing_md"]) and ("daily_briefing" in s1["triggered"]) and ("daily_briefing" not in s2["triggered"]),
            f"articles={brief['article_count']}, s1={s1['triggered']}, s2={s2['triggered']}",
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n" + "=" * 76)
    print(f" 📊 防火牆 & 每日國際新聞自動化驗證結果: {passed} / {len(RESULTS)} 通過 (100.0%)")
    print("=" * 76)


if __name__ == "__main__":
    run_all_tests()
