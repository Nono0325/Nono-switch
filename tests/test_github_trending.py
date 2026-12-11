"""
Rack Master v8.6 — GitHub Weekly Trending Radar Unit Tests
驗證：
1. github.com/trending HTML 解析器（owner/repo、簡介、語言、Stars、Forks、本週新增星數、built_by）
2. SSRF 域名白名單與非法路徑攔截（路徑穿越 / 內網 IP / 惡意字元）
3. SQLite 快取命中、語言與關鍵字過濾、排序與書籤 CRUD
4. 單一專案離線保底速讀與本週趨勢週報生成與歷史回顧
"""

import asyncio
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.github_trending_service import (
    GithubTrendingService,
    _ensure_allowed_url,
    parse_github_trending_html,
    validate_language_slug,
    validate_repo_parts,
)

SAMPLE_TRENDING_HTML = """
<html><body>
<article class="Box-row">
  <h2 class="h3 lh-condensed">
    <a href="/ollama/ollama">ollama / ollama</a>
  </h2>
  <p class="col-9 color-fg-muted my-1 pr-4">
    Get up and running with Llama 3, Qwen 3, Gemma 3, and other large language models locally.
  </p>
  <div class="f6 color-fg-muted mt-2">
    <span class="d-inline-block ml-0 mr-3">
      <span itemprop="programmingLanguage">Go</span>
    </span>
    <a href="/ollama/ollama/stargazers">128,450</a>
    <a href="/ollama/ollama/forks">10,320</a>
    <span class="d-inline-block mr-3">
      Built by
      <img class="avatar mb-1 avatar-user" src="https://avatars.githubusercontent.com/u/1?s=40" alt="@jmorganca" />
    </span>
    <span class="d-inline-block float-sm-right">
      3,420 stars this week
    </span>
  </div>
</article>
<article class="Box-row">
  <h2 class="h3 lh-condensed">
    <a href="/vllm-project/vllm">vllm-project / vllm</a>
  </h2>
  <p class="col-9 color-fg-muted my-1 pr-4">
    A high-throughput and memory-efficient inference engine for LLMs
  </p>
  <div class="f6 color-fg-muted mt-2">
    <span itemprop="programmingLanguage">Python</span>
    <a href="/vllm-project/vllm/stargazers">45,100</a>
    <a href="/vllm-project/vllm/forks">6,890</a>
    <span class="d-inline-block float-sm-right">1,890 stars this week</span>
  </div>
</article>
</body></html>
"""


class TestGitHubTrending(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)
        self.svc = GithubTrendingService(self.db)

    def tearDown(self):
        self.svc = None
        self.db = None
        self.tmp.cleanup()

    def test_01_parse_trending_html(self):
        items = parse_github_trending_html(SAMPLE_TRENDING_HTML, period="weekly")
        self.assertEqual(len(items), 2)
        first = items[0]
        self.assertEqual(first["rank"], 1)
        self.assertEqual(first["full_name"], "ollama/ollama")
        self.assertEqual(first["language"], "Go")
        self.assertEqual(first["stars"], 128450)
        self.assertEqual(first["forks"], 10320)
        self.assertEqual(first["stars_period"], 3420)
        self.assertEqual(len(first["built_by"]), 1)
        self.assertEqual(items[1]["full_name"], "vllm-project/vllm")
        self.assertEqual(items[1]["language"], "Python")

    def test_02_ssrf_and_input_validation(self):
        self.assertEqual(validate_repo_parts("Nono0325", "Nono-switch"), ("Nono0325", "Nono-switch"))
        with self.assertRaises(ValueError):
            validate_repo_parts("../etc", "passwd")
        with self.assertRaises(ValueError):
            validate_repo_parts("owner", "repo;rm -rf /")
        with self.assertRaises(ValueError):
            validate_language_slug("python;curl evil.com")
        with self.assertRaises(ValueError):
            _ensure_allowed_url("http://192.168.50.1/admin")
        with self.assertRaises(ValueError):
            _ensure_allowed_url("https://evil.example.com/trending")
        self.assertEqual(
            _ensure_allowed_url("https://github.com/trending?since=weekly"),
            "https://github.com/trending?since=weekly",
        )

    def test_03_cache_bookmarks_and_sorting(self):
        sync = asyncio.run(self.svc.sync_repos(period="weekly", language="", mock_html=SAMPLE_TRENDING_HTML))
        self.assertEqual(sync["count"], 2)

        # 收藏第二個專案
        bm = self.svc.upsert_bookmark({
            "full_name": "vllm-project/vllm",
            "description": "Fast LLM inference",
            "language": "Python",
            "stars": 45100,
            "stars_period": 1890,
            "note": "測試 AGX 部署",
        })
        self.assertEqual(bm["status"], "saved")
        self.assertEqual(len(bm["bookmarks"]), 1)

        # 從快取讀取並篩選關鍵字
        res = asyncio.run(self.svc.get_repos(period="weekly", language="", q="vllm", force=False))
        self.assertEqual(res["total"], 1)
        self.assertTrue(res["repos"][0]["bookmarked"])
        self.assertEqual(res["repos"][0]["bookmark_note"], "測試 AGX 部署")

        # 刪除書籤
        del_res = self.svc.delete_bookmark("vllm-project", "vllm")
        self.assertEqual(del_res["status"], "deleted")
        self.assertEqual(len(del_res["bookmarks"]), 0)

    def test_04_weekly_digest_and_settings(self):
        asyncio.run(self.svc.sync_repos(period="weekly", language="", mock_html=SAMPLE_TRENDING_HTML))
        digest = asyncio.run(self.svc.generate_weekly_digest(period="weekly", language="", force_fallback=True))
        self.assertIn("ollama/ollama", digest["digest_md"])
        self.assertEqual(digest["repo_count"], 2)
        self.assertEqual(len(self.svc.list_digests()), 1)

        st = self.svc.update_settings({"auto_sync_hours": 12, "weekly_digest_enabled": True, "github_token": "ghp_secret123"})
        self.assertEqual(st["auto_sync_hours"], 12)
        self.assertTrue(st["weekly_digest_enabled"])
        self.assertTrue(st["has_github_token"])
        self.assertNotIn("github_token", st)  # 絕不回傳明文 Token

        st2 = self.svc.update_settings({"clear_github_token": True})
        self.assertFalse(st2["has_github_token"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
