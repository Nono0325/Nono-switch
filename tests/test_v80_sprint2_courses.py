import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER = os.path.join(ROOT, "master")
if MASTER not in sys.path:
    sys.path.insert(0, MASTER)

from core.database import DatabaseManager
from services.course_hub_service import CourseHubService, sanitize_segment


def _make_sample_pptx_bytes() -> bytes:
    """建立最小合法 PPTX ZIP 測試檔（不依賴外部套件也能測試）"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<p:cSld><p:spTree><p:sp><p:txBody>'
            '<a:p><a:r><a:t>Week 3 CPU 排程與 Deadlock</a:t></a:r></a:p>'
            '<a:p><a:r><a:t>死結四個必要條件：Mutual Exclusion, Hold and Wait, No Preemption, Circular Wait。</a:t></a:r></a:p>'
            '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>',
        )
        zf.writestr(
            "ppt/slides/slide2.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<p:cSld><p:spTree><p:sp><p:txBody>'
            '<a:p><a:r><a:t>銀行家演算法 Banker Algorithm</a:t></a:r></a:p>'
            '<a:p><a:r><a:t>透過安全序列避免系統進入不安全狀態，期中考必考題。</a:t></a:r></a:p>'
            '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>',
        )
    return buf.getvalue()


class TestV80Sprint2Courses(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="rm_v80_s2_")
        self.db = DatabaseManager(data_dir=self.tmpdir)
        self.hub = CourseHubService(self.db)

    def test_01_sanitize_segment(self):
        self.assertEqual(sanitize_segment("../../etc/passwd"), "passwd")
        self.assertEqual(sanitize_segment("   "), "未分類課程")
        self.assertEqual(sanitize_segment("作業系統 OS"), "作業系統 OS")

    def test_02_index_pptx_and_md_and_cjk_english_search(self):
        # Index PPTX (via XML fallback or python-pptx)
        from services import course_hub_service as chs
        # Test XML fallback directly + full index pipeline
        xml_pages = chs._extract_pptx_xml_fallback(_make_sample_pptx_bytes())
        self.assertEqual(len(xml_pages), 2)
        self.assertIn("Deadlock", xml_pages[0]["page_title"])

        # Index Markdown & IPYNB lectures
        md_bytes = (
            "# 梯度下降與反向傳播\n梯度下降法透過計算損失函數對權重的偏微分來更新參數。\n\n"
            "# 過擬合與正規化\nDropout 與 L2 Regularization 可有效降低 overfitting。\n"
        ).encode("utf-8")
        doc1 = self.hub.index_document_bytes("機器學習/Week04_Backprop.md", "機器學習", "Week04_Backprop.md", md_bytes)
        self.assertEqual(doc1["page_count"], 2)

        txt_bytes = "作業系統期中考重點：Deadlock 四大必要條件與銀行家演算法 Banker's Algorithm。".encode("utf-8")
        doc2 = self.hub.index_document_bytes("作業系統/Midterm_Notes.txt", "作業系統", "Midterm_Notes.txt", txt_bytes)
        self.assertEqual(doc2["page_count"], 1)

        # CJK search
        res_zh = self.hub.search_pages("梯度下降")
        self.assertEqual(res_zh["total"], 1)
        self.assertEqual(res_zh["hits"][0]["course_name"], "機器學習")
        self.assertEqual(res_zh["hits"][0]["page_num"], 1)

        # English + Course filter search
        res_en = self.hub.search_pages("Deadlock", course_name="作業系統")
        self.assertEqual(res_en["total"], 1)
        self.assertEqual(res_en["hits"][0]["filename"], "Midterm_Notes.txt")

        # Cross-course filter excludes wrong course
        res_empty = self.hub.search_pages("Deadlock", course_name="機器學習")
        self.assertEqual(res_empty["total"], 0)

    def test_03_ai_summarize_and_rag_with_citations(self):
        md_bytes = "# TCP 擁塞控制\nSlow Start 指數成長，超過 ssthresh 後進入 Congestion Avoidance 線性成長。".encode("utf-8")
        doc = self.hub.index_document_bytes("計算機網路/Ch3_TCP.md", "計算機網路", "Ch3_TCP.md", md_bytes)

        self.hub._call_ollama = MagicMock(
            return_value=("#計算機網路 #TCP #擁塞控制\n\n## 3 分鐘核心重點\n- Slow Start [P.1]", "qwen2.5:7b")
        )
        summary = self.hub.ai_summarize_doc(doc["id"])
        self.assertIn("TCP", summary["tags"])
        self.assertIn("Slow Start", summary["ai_summary_md"])

        # RAG Q&A
        self.hub._call_ollama = MagicMock(
            return_value=("Slow Start 超過 ssthresh 後進入 Congestion Avoidance [來源：Ch3_TCP.md 第 1 頁]。", "qwen2.5:7b")
        )
        rag = self.hub.ai_ask_courses("TCP 擁塞控制超過 ssthresh 會怎樣？", course_name="計算機網路")
        self.assertEqual(len(rag["citations"]), 1)
        self.assertEqual(rag["citations"][0]["filename"], "Ch3_TCP.md")
        self.assertEqual(rag["citations"][0]["page_num"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
