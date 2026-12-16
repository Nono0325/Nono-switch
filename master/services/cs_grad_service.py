# ==============================================================================
#  Rack Master v11.2 - 台灣資工碩士班「二階報名雷達 & AI 書審顧問」原生插件核心
#  功能模組：
#    A. 全台 20+ 所指標資工所二階報名／複試簡章雷達（SSRF 防護 + 民國/西元日期解析 + 倒數推播）
#    B. 書審資料 7 大分類自動歸檔、PDF/DOCX/PPTX/MD/圖片抽字、各校缺件核對表與一鍵合併 PDF
#    C. 本地 Ollama AI 審查委員 6 維度評分、STAR 量化紅筆改寫、目標校策略與二階口試 10 題模擬
# ==============================================================================

import io
import os
import re
import html
import json
import time
import uuid
import socket
import hashlib
import zipfile
import asyncio
import logging
import ipaddress
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, date
from typing import Dict, Any, List, Optional, Tuple

import httpx

from core.database import DatabaseManager
from core.zh_traditional import to_traditional_tw

logger = logging.getLogger("RackMaster.CSGrad")

ALLOWED_DOC_EXTS = {".pdf", ".docx", ".pptx", ".md", ".txt", ".png", ".jpg", ".jpeg"}
MAX_UPLOAD_BYTES = 30 * 1024 * 1024  # 30 MB

DOC_CATEGORIES: List[Dict[str, str]] = [
    {"id": "01_cv", "code": "01", "label": "個人簡歷與基本資料 (CV)", "short": "個人簡歷"},
    {"id": "02_transcript", "code": "02", "label": "歷年成績單與名次證明", "short": "成績排名"},
    {"id": "03_sop", "code": "03", "label": "自傳與報考動機 (SOP)", "short": "自傳動機"},
    {"id": "04_research", "code": "04", "label": "研究計畫與讀書計畫", "short": "研究計畫"},
    {"id": "05_projects", "code": "05", "label": "專題作品與系統實作", "short": "專題實作"},
    {"id": "06_awards", "code": "06", "label": "論文、開源與競賽證照", "short": "論文證照"},
    {"id": "07_recommendation", "code": "07", "label": "推薦信與其他有利資料", "short": "推薦信/其他"},
]
VALID_CATEGORY_IDS = {c["id"] for c in DOC_CATEGORIES}

PHASE2_KEYWORDS = (
    "第二階段", "二階", "複試", "口試", "面試", "書審", "審查資料",
    "資料上傳", "資工", "資訊工程", "資訊科學", "碩士班", "甄試", "考試入學", "報名", "簡章",
)

# 預設內建台灣 20 所指標大學資工所招生來源清單（使用者可自由新增/編輯/刪除）
DEFAULT_CS_PROGRAMS: List[Dict[str, Any]] = [
    {
        "id": "ntu_csie",
        "university": "國立臺灣大學",
        "department": "資訊工程學系碩士班",
        "tier": "頂大",
        "track": "推甄二階 / 考試入學",
        "official_url": "https://www.csie.ntu.edu.tw/",
        "admission_url": "https://www.aca.ntu.edu.tw/w/aca/GAAD",
        "research_focus": ["演算法與理論", "作業系統與系統架構", "機器學習與 NLP", "網路與資訊安全", "圖學與多媒體"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects", "06_awards"],
        "max_pdf_mb": 10,
        "notes": "重視資工核心基礎、獨立研究潛力與具體開源／論文成果；審查資料建議精簡量化、30 秒可見亮點。",
    },
    {
        "id": "nthu_cs",
        "university": "國立清華大學",
        "department": "資訊工程學系碩士班",
        "tier": "頂大",
        "track": "推甄二階 / 考試入學",
        "official_url": "https://dcs.site.nthu.edu.tw/",
        "admission_url": "https://adms.site.nthu.edu.tw/",
        "research_focus": ["AI 與深度學習", "EDA 與計算機架構", "雲端與分散式系統", "資安與密碼學", "嵌入式系統"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects", "07_recommendation"],
        "max_pdf_mb": 10,
        "notes": "注重專題實作深度與推薦信評價；系統組與 AI 組競爭激烈，建議提前對照實驗室研究主題撰寫研究計畫。",
    },
    {
        "id": "nycu_cs",
        "university": "國立陽明交通大學",
        "department": "資訊聯招（資工 / 網工 / 多媒體 / 數據）",
        "tier": "頂大",
        "track": "推甄二階 / 考試入學",
        "official_url": "https://www.cs.nycu.edu.tw/",
        "admission_url": "https://exam.nycu.edu.tw/",
        "research_focus": ["網路工程與 SDN/5G", "AI 與電腦視覺", "系統軟體與資安", "數據科學", "生醫資訊"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects", "06_awards"],
        "max_pdf_mb": 15,
        "notes": "資訊聯招各所強項分明（網工重網路/資安、資工重系統/AI），務必依組別調整作品集排序。",
    },
    {
        "id": "ncku_csie",
        "university": "國立成功大學",
        "department": "資訊工程學系暨人工智慧學程",
        "tier": "頂大",
        "track": "推甄二階 / 考試二階書審",
        "official_url": "https://www.csie.ncku.edu.tw/",
        "admission_url": "https://adms-acad.ncku.edu.tw/",
        "research_focus": ["嵌入式與 IoT 系統", "邊緣 AI 與電腦視覺", "軟體工程", "醫療 AI", "資訊安全"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "考試入學與推甄均高度看重實作與專題完整度，硬體＋系統整合專案非常加分。",
    },
    {
        "id": "ncu_csie",
        "university": "國立中央大學",
        "department": "資訊工程學系碩士班（一般 / 軟體 / AI）",
        "tier": "中字輩",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://www.csie.ncu.edu.tw/",
        "admission_url": "https://admission.ncu.edu.tw/",
        "research_focus": ["軟體工程與雲端", "AI 與資料探勘", "網路與資安", "計算機系統", "智慧物聯網"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "軟工與系統實作風氣濃厚，建議附上 GitHub 倉庫架構圖、CI 測試與效能基準數據。",
    },
    {
        "id": "nsysu_cse",
        "university": "國立中山大學",
        "department": "資訊工程學系碩士班（甲/乙組・資安碩士班）",
        "tier": "中字輩",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://cse.nsysu.edu.tw/",
        "admission_url": "https://exam-acad.nsysu.edu.tw/",
        "research_focus": ["資訊安全與攻防", "無線網路與通訊", "AI 與大數據", "嵌入式與晶片設計"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "中山資安所與資工甲組看重資安實作、系統架構與二階口試臨場問答。",
    },
    {
        "id": "nchu_cse",
        "university": "國立中興大學",
        "department": "資訊工程學系碩士班",
        "tier": "中字輩",
        "track": "推甄二階 / 考試二階書審",
        "official_url": "https://www.cs.nchu.edu.tw/",
        "admission_url": "https://recruit.nchu.edu.tw/",
        "research_focus": ["AI 與影像辨識", "網路安全與物聯網", "資料工程", "智慧農業與生醫計算"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "重視專題完整度與明確研究方向，建議在研究計畫列出實驗設計與評估指標。",
    },
    {
        "id": "ccu_csie",
        "university": "國立中正大學",
        "department": "資訊工程學系碩士班（含資安組）",
        "tier": "中字輩",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://cs.ccu.edu.tw/",
        "admission_url": "https://exams.ccu.edu.tw/",
        "research_focus": ["嵌入式與作業系統", "資訊安全", "AI 與多媒體", "超大型積體電路與計算機架構"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "系統底層與嵌入式實力扎實，Linux/Jetson/樹莓派系統專案極具說服力。",
    },
    {
        "id": "ntust_csie",
        "university": "國立臺灣科技大學",
        "department": "資訊工程系碩士班（含資安碩士學程）",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://www.csie.ntust.edu.tw/",
        "admission_url": "https://www.admission.ntust.edu.tw/",
        "research_focus": ["系統開發與實務應用", "資訊安全", "AI 與電腦視覺", "雲端與邊緣計算"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects", "06_awards"],
        "max_pdf_mb": 10,
        "notes": "非常重視動手實作與可運作的系統作品（Demo 影片/架構圖/壓測數據大幅加分）。",
    },
    {
        "id": "ntut_csie",
        "university": "國立臺北科技大學",
        "department": "資訊工程系碩士班",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://csie.ntut.edu.tw/",
        "admission_url": "https://rnd.ntut.edu.tw/",
        "research_focus": ["軟體工程與測試", "AI 與機器學習", "資安與網路", "嵌入式與智慧系統"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "產學合作與實作導向，二階口試常針對專題系統細節與分工進行技術追問。",
    },
    {
        "id": "nfu_csie",
        "university": "國立虎尾科技大學",
        "department": "資訊工程系碩士班",
        "tier": "兩科與國立",
        "track": "甄試入學 / 一般生書審與面試",
        "official_url": "https://csie.nfu.edu.tw/",
        "admission_url": "https://enrollstudents.nfu.edu.tw/",
        "research_focus": ["AI 與電腦視覺", "物聯網與嵌入式系統", "資訊安全與網路", "智慧製造與軟體工程"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects", "06_awards"],
        "max_pdf_mb": 10,
        "notes": "多數管道採免筆試「書面資料審查＋面試」，必附歷年成績單（含名次證明）、研讀計畫、專題製作成果報告與個人貢獻度說明；設有優秀新生入學獎學金。",
    },
    {
        "id": "nccu_cs",
        "university": "國立政治大學",
        "department": "資訊科學系碩士班",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://cs.nccu.edu.tw/",
        "admission_url": "https://www.nccu.edu.tw/p/403-1000-124.php",
        "research_focus": ["AI 與 NLP / 金融科技", "人機互動與多媒體", "資料科學", "系統與資安"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "跨域 AI、NLP 與量化金融／資料科學背景申請者特別有優勢。",
    },
    {
        "id": "ntnu_csie",
        "university": "國立臺灣師範大學",
        "department": "資訊工程學系碩士班",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://www.csie.ntnu.edu.tw/",
        "admission_url": "https://enroll.itc.ntnu.edu.tw/",
        "research_focus": ["自然語言處理與語音", "AI 與電腦視覺", "資訊安全", "數位學習與系統"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "NLP 與 AI 研究產出活躍，考試與推甄二階常搭配書審與技術口試。",
    },
    {
        "id": "ntou_cse",
        "university": "國立臺灣海洋大學",
        "department": "資訊工程學系碩士班",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審",
        "official_url": "https://cse.ntou.edu.tw/",
        "admission_url": "https://admission.ntou.edu.tw/",
        "research_focus": ["網路與分散式系統", "AI 與影像辨識", "軟體工程", "資訊安全"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "書審重視學習動機、專題實作與程式能力佐證。",
    },
    {
        "id": "ntpu_csie",
        "university": "國立臺北大學",
        "department": "資訊工程學系碩士班",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://www.csie.ntpu.edu.tw/",
        "admission_url": "https://www.ntpu.edu.tw/exam/",
        "research_focus": ["資料科學與 AI", "網路與雲端計算", "多媒體處理", "資訊安全"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "書審與口試並重，建議清楚說明研究所兩年修課與論文時程規劃。",
    },
    {
        "id": "nuk_csie",
        "university": "國立高雄大學",
        "department": "資訊工程學系碩士班",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審",
        "official_url": "https://csie.nuk.edu.tw/",
        "admission_url": "https://admissions.nuk.edu.tw/",
        "research_focus": ["智慧運算與 AI", "嵌入式與物聯網", "網路通訊與資安"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "南台灣重點國立資工所，強調實作作品與研究計畫完整性。",
    },
    {
        "id": "ncue_csie",
        "university": "國立彰化師範大學",
        "department": "資訊工程學系碩士班",
        "tier": "兩科與國立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://csie.ncue.edu.tw/",
        "admission_url": "https://acadaff.ncue.edu.tw/",
        "research_focus": ["AI 與深度學習", "網路與資安", "嵌入式與智慧系統"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "書審看重專題成果與二階面試表達清晰度。",
    },
    {
        "id": "yzu_cse",
        "university": "元智大學",
        "department": "資訊工程學系碩士班",
        "tier": "指標私立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://www.cse.yzu.edu.tw/",
        "admission_url": "https://www.yzu.edu.tw/admissions/",
        "research_focus": ["AI 與大數據", "雲端與網路安全", "軟體工程", "智慧生醫"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "重視英文能力與專題實務，附專案程式碼連結與英文檢定加分。",
    },
    {
        "id": "fcu_iecs",
        "university": "逢甲大學",
        "department": "資訊工程學系碩士班",
        "tier": "指標私立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://www.iecs.fcu.edu.tw/",
        "admission_url": "https://www.fcu.edu.tw/admissions/",
        "research_focus": ["AI 與資料科學", "軟體開發與雲端", "資安與 IoT"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "重視系統實作與產學應用潛力。",
    },
    {
        "id": "cycu_ice",
        "university": "中原大學",
        "department": "資訊工程學系碩士班",
        "tier": "指標私立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://ice.cycu.edu.tw/",
        "admission_url": "https://icare.cycu.edu.tw/",
        "research_focus": ["AI 與電腦視覺", "嵌入式系統", "網路安全", "軟體工程"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "系統實作與產學連結佳，建議詳述個人在專題中的核心貢獻。",
    },
    {
        "id": "tku_csie",
        "university": "淡江大學",
        "department": "資訊工程學系碩士班",
        "tier": "指標私立",
        "track": "推甄二階 / 考試二階書審口試",
        "official_url": "https://www.csie.tku.edu.tw/",
        "admission_url": "https://adms.tku.edu.tw/",
        "research_focus": ["AI 與深度學習", "網路與雲端計算", "資訊安全", "智慧型系統"],
        "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
        "max_pdf_mb": 10,
        "notes": "書審著重清晰架構與具體作品集。",
    },
]


def _is_public_http_url(url: str) -> Tuple[bool, str]:
    """嚴格 SSRF 防護：僅允許公開網際網路 http/https 網址，封鎖內網/環回/Link-Local"""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False, "網址格式無效"
    if parsed.scheme not in ("http", "https"):
        return False, "僅支援 http:// 或 https:// 網址"
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain"):
        return False, "基於 SSRF 安全防護，禁止抓取本機位址"
    # 直接檢查是否為 IP 字面值
    try:
        ip_direct = ipaddress.ip_address(host)
        if (
            ip_direct.is_private
            or ip_direct.is_loopback
            or ip_direct.is_link_local
            or ip_direct.is_multicast
            or ip_direct.is_reserved
            or ip_direct.is_unspecified
        ):
            return False, f"基於 SSRF 安全防護，禁止抓取私有或保留 IP ({host})"
        return True, ""
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(
            host,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            proto=socket.IPPROTO_TCP,
        )
    except Exception:
        return False, f"無法解析網域：{host}"
    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
                or ip_obj.is_unspecified
            ):
                return False, f"基於 SSRF 安全防護，禁止抓取私有或保留 IP ({ip_str})"
        except Exception:
            return False, "無效目標 IP"
    return True, ""


def _sanitize_filename(name: str) -> str:
    base = os.path.basename((name or "document.pdf").replace("\\", "/")).strip()
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)
    return base[:140] or "document.pdf"


def _extract_html_text_and_links(raw_html: str, base_url: str = "") -> Tuple[str, str, List[Dict[str, str]]]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else ""

    links: List[Dict[str, str]] = []
    seen_urls = set()
    for m in re.finditer(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw_html, re.IGNORECASE | re.DOTALL):
        href = html.unescape(m.group(1)).strip()
        label = html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))
        label = re.sub(r"\s+", " ", label).strip()
        if not label or len(label) < 4:
            continue
        if any(kw in label for kw in PHASE2_KEYWORDS):
            full_url = urllib.parse.urljoin(base_url, href) if base_url else href
            if full_url.startswith(("http://", "https://")) and full_url not in seen_urls:
                seen_urls.add(full_url)
                links.append({"title": label[:120], "url": full_url[:300]})
                if len(links) >= 12:
                    break

    cleaned = re.sub(r"<(script|style|noscript|svg|iframe)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<(br|p|div|li|h[1-6]|tr|td)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 2]
    return title[:160], "\n".join(lines)[:30000], links


def _extract_dates_from_text(text: str) -> List[str]:
    """從台灣招生簡章／網頁內文解析西元與民國日期，統一轉為 ISO YYYY-MM-DD"""
    found: List[str] = []
    seen = set()

    def _add(y: int, m: int, d: int):
        if 2024 <= y <= 2032 and 1 <= m <= 12 and 1 <= d <= 31:
            try:
                iso = date(y, m, d).isoformat()
                if iso not in seen:
                    seen.add(iso)
                    found.append(iso)
            except ValueError:
                pass

    # 1. 民國年：114年10月15日 / 115.03.10 / 115/2/25
    for m in re.finditer(r"(?:民國\s*)?(11[3-9]|12[0-2])\s*[年./\-]\s*(\d{1,2})\s*[月./\-]\s*(\d{1,2})\s*日?", text):
        _add(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3)))

    # 2. 西元年：2026-12-20 / 2027/03/05 / 2026年12月18日
    for m in re.finditer(r"(202[4-9]|203[0-2])\s*[年./\-]\s*(\d{1,2})\s*[月./\-]\s*(\d{1,2})\s*日?", text):
        _add(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    return sorted(found)


def compute_program_status(phase2_start: str, phase2_deadline: str, today: Optional[date] = None) -> Dict[str, Any]:
    """依二階報名起迄日期計算即時狀態燈號與剩餘天數"""
    ref = today or date.today()
    s_dt = None
    e_dt = None
    for raw, target in ((phase2_start, "s"), (phase2_deadline, "e")):
        val = (raw or "").strip()[:10]
        if val:
            try:
                parsed = date.fromisoformat(val)
                if target == "s":
                    s_dt = parsed
                else:
                    e_dt = parsed
            except ValueError:
                pass

    if e_dt is None:
        return {"status": "monitoring", "status_label": "持續監測中", "days_left": None, "urgent": False}

    days_left = (e_dt - ref).days
    if days_left < 0:
        return {"status": "closed", "status_label": "已截止", "days_left": days_left, "urgent": False}

    if s_dt is not None and ref < s_dt:
        days_to_start = (s_dt - ref).days
        if days_to_start <= 14:
            return {
                "status": "upcoming",
                "status_label": f"{days_to_start} 天後開放",
                "days_left": days_left,
                "urgent": False,
            }
        return {"status": "monitoring", "status_label": "尚未開放", "days_left": days_left, "urgent": False}

    if days_left <= 3:
        return {
            "status": "urgent",
            "status_label": "今日截止！" if days_left == 0 else f"緊急剩 {days_left} 天",
            "days_left": days_left,
            "urgent": True,
        }
    return {
        "status": "open",
        "status_label": f"報名中 · 剩 {days_left} 天",
        "days_left": days_left,
        "urgent": False,
    }


def auto_classify_document(filename: str, text_preview: str = "") -> str:
    """根據檔名與內文關鍵字自動歸類至資工所書審七大模組 (01~07)"""
    hay = f"{filename} {text_preview[:1500]}".lower()
    rules = [
        ("02_transcript", ("成績單", "名次", "排名", "gpa", "transcript", "rank", "歷年成績")),
        ("07_recommendation", ("推薦信", "推薦函", "recommendation", "reference letter")),
        ("04_research", ("研究計畫", "讀書計畫", "學習計畫", "research proposal", "study plan", "論文計畫")),
        ("03_sop", ("自傳", "動機", "個人陳述", "autobiography", "statement of purpose", "sop")),
        ("01_cv", ("簡歷", "履歷", "基本資料", "resume", "cv", "curriculum vitae", "個人資料表")),
        ("06_awards", ("論文", "期刊", "研討會", "競賽", "得獎", "獎狀", "證照", "多益", "toeic", "toefl", "ielts", "cpe", "award", "paper", "certificate")),
        ("05_projects", ("專題", "作品集", "實作", "架構", "github", "系統", "project", "portfolio", "demo")),
    ]
    for cat_id, keywords in rules:
        if any(k in hay for k in keywords):
            return cat_id
    return "05_projects"


def extract_document_text_and_pages(file_path: str, ext: str) -> Tuple[str, int]:
    """本機離線解析文件純文字與頁數（支援 PDF / DOCX / PPTX / MD / TXT / 圖片）"""
    ext = ext.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore
            reader = PdfReader(file_path)
            pages = len(reader.pages)
            parts = []
            for p in reader.pages[:40]:
                try:
                    t = p.extract_text() or ""
                    if t.strip():
                        parts.append(t.strip())
                except Exception:
                    pass
            return to_traditional_tw("\n\n".join(parts))[:40000], pages
        except Exception as e:
            logger.debug(f"[CSGrad] PDF 解析降級: {e}")
            return "", 1

    if ext == ".docx":
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
            joined = " ".join(texts)
            est_pages = max(1, len(joined) // 900 + 1)
            return to_traditional_tw(joined)[:40000], est_pages
        except Exception:
            return "", 1

    if ext == ".pptx":
        try:
            parts = []
            slide_cnt = 0
            with zipfile.ZipFile(file_path, "r") as zf:
                slides = sorted(
                    n for n in zf.namelist()
                    if n.startswith("ppt/slides/slide") and n.endswith(".xml")
                )
                slide_cnt = len(slides)
                for sname in slides[:60]:
                    root = ET.fromstring(zf.read(sname))
                    st = " ".join(el.text for el in root.iter() if el.tag.endswith("}t") and el.text)
                    if st.strip():
                        parts.append(st.strip())
            return to_traditional_tw("\n".join(parts))[:40000], max(1, slide_cnt)
        except Exception:
            return "", 1

    if ext in (".md", ".txt"):
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                txt = f.read()
            est_pages = max(1, len(txt) // 1000 + 1)
            return to_traditional_tw(txt)[:40000], est_pages
        except Exception:
            return "", 1

    if ext in (".png", ".jpg", ".jpeg"):
        return "(圖片掃描檔／證照圖檔)", 1

    return "", 1


def _render_text_to_pdf_bytes(title: str, body: str) -> bytes:
    """將純文字／Markdown 書審稿或封面以 Pillow 轉為單頁／多頁 PDF 位元組（100% 離線）"""
    from PIL import Image, ImageDraw, ImageFont

    width, height = 1240, 1754  # A4 @ 150 DPI
    margin = 90
    font_title = None
    font_body = None
    for cand in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "C:/Windows/Fonts/msjh.ttc",
        "C:/Windows/Fonts/mingliu.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(cand):
            try:
                font_title = ImageFont.truetype(cand, 38)
                font_body = ImageFont.truetype(cand, 24)
                break
            except Exception:
                pass
    if font_title is None:
        font_title = ImageFont.load_default()
        font_body = ImageFont.load_default()

    # 簡易換行
    wrapped: List[str] = []
    for raw_ln in (body or "").splitlines():
        ln = raw_ln.rstrip()
        if not ln:
            wrapped.append("")
            continue
        chunk_size = 38
        while len(ln) > chunk_size:
            wrapped.append(ln[:chunk_size])
            ln = ln[chunk_size:]
        wrapped.append(ln)

    pages: List[Image.Image] = []
    idx = 0
    first = True
    while first or idx < len(wrapped):
        img = Image.new("RGB", (width, height), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        y = margin
        if first:
            draw.text((margin, y), title[:48], fill=(20, 35, 65), font=font_title)
            y += 64
            draw.line((margin, y, width - margin, y), fill=(180, 195, 215), width=2)
            y += 28
            first = False
        while idx < len(wrapped) and y < height - margin - 40:
            draw.text((margin, y), wrapped[idx], fill=(35, 42, 54), font=font_body)
            y += 36
            idx += 1
        pages.append(img)
        if len(pages) >= 15:
            break

    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0)
    return buf.getvalue()


class CSGradAdmissionService:
    """台灣資工碩士班二階報名搜尋雷達、書審整理打包與本地 AI 審查顧問服務"""

    def __init__(
        self,
        db: DatabaseManager,
        local_models=None,
        alert_service=None,
        data_dir: Optional[str] = None,
    ):
        self.db = db
        self.local_models = local_models
        self.alerts = alert_service
        self.data_dir = data_dir or getattr(db, "data_dir", os.path.join(os.path.dirname(__file__), "..", "data"))
        self.docs_dir = os.path.join(self.data_dir, "cs_grad_docs")
        os.makedirs(self.docs_dir, exist_ok=True)
        self._last_reminder_check_ts = 0.0
        self._last_daily_scan_date = ""
        self._bulletins_cache: List[Dict[str, Any]] = []
        self._bulletins_ts: float = 0.0
        self._init_tables()
        self._seed_default_programs()

    def _init_tables(self):
        with self.db._lock, self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS cs_grad_programs (
                    id TEXT PRIMARY KEY,
                    university TEXT NOT NULL,
                    department TEXT NOT NULL,
                    tier TEXT DEFAULT '國立',
                    track TEXT DEFAULT '推甄二階 / 考試入學二階',
                    official_url TEXT DEFAULT '',
                    admission_url TEXT DEFAULT '',
                    phase2_start TEXT DEFAULT '',
                    phase2_deadline TEXT DEFAULT '',
                    interview_date TEXT DEFAULT '',
                    research_focus_json TEXT DEFAULT '[]',
                    required_docs_json TEXT DEFAULT '[]',
                    max_pdf_mb INTEGER DEFAULT 10,
                    tracked INTEGER DEFAULT 0,
                    custom INTEGER DEFAULT 0,
                    notes TEXT DEFAULT '',
                    latest_matches_json TEXT DEFAULT '[]',
                    last_scanned_ts REAL DEFAULT 0,
                    last_reminded_milestone TEXT DEFAULT '',
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cs_grad_documents (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '05_projects',
                    file_path TEXT NOT NULL,
                    ext TEXT NOT NULL DEFAULT '.pdf',
                    size_bytes INTEGER DEFAULT 0,
                    sha256 TEXT DEFAULT '',
                    page_count INTEGER DEFAULT 1,
                    word_count INTEGER DEFAULT 0,
                    extracted_text TEXT DEFAULT '',
                    summary_hint TEXT DEFAULT '',
                    tags_json TEXT DEFAULT '[]',
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cs_grad_school_packs (
                    program_id TEXT PRIMARY KEY,
                    doc_ids_json TEXT DEFAULT '[]',
                    max_mb INTEGER DEFAULT 10,
                    include_cover INTEGER DEFAULT 1,
                    recommendations_json TEXT DEFAULT '[]',
                    custom_notes TEXT DEFAULT '',
                    updated_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cs_grad_reviews (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL DEFAULT 'review',
                    program_id TEXT DEFAULT '',
                    target_label TEXT DEFAULT '',
                    track_focus TEXT DEFAULT '',
                    doc_ids_json TEXT DEFAULT '[]',
                    scores_json TEXT DEFAULT '{}',
                    overall_score INTEGER DEFAULT 0,
                    result_md TEXT DEFAULT '',
                    structured_json TEXT DEFAULT '{}',
                    ai_model TEXT DEFAULT '',
                    created_ts REAL NOT NULL
                );
                """
            )

    def _seed_default_programs(self):
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            existing = {r["id"] for r in conn.execute("SELECT id FROM cs_grad_programs").fetchall()}
            for p in DEFAULT_CS_PROGRAMS:
                if p["id"] in existing:
                    continue
                conn.execute(
                    """INSERT INTO cs_grad_programs
                       (id, university, department, tier, track, official_url, admission_url,
                        research_focus_json, required_docs_json, max_pdf_mb, tracked, custom,
                        notes, created_ts, updated_ts)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)""",
                    (
                        p["id"],
                        p["university"],
                        p["department"],
                        p["tier"],
                        p["track"],
                        p["official_url"],
                        p["admission_url"],
                        json.dumps(p["research_focus"], ensure_ascii=False),
                        json.dumps(p["required_docs"], ensure_ascii=False),
                        int(p.get("max_pdf_mb", 10)),
                        p.get("notes", ""),
                        now,
                        now,
                    ),
                )

    def _row_to_program(self, r) -> Dict[str, Any]:
        st = compute_program_status(r["phase2_start"], r["phase2_deadline"])
        return {
            "id": r["id"],
            "university": r["university"],
            "department": r["department"],
            "tier": r["tier"],
            "track": r["track"],
            "official_url": r["official_url"],
            "admission_url": r["admission_url"],
            "phase2_start": r["phase2_start"],
            "phase2_deadline": r["phase2_deadline"],
            "interview_date": r["interview_date"],
            "research_focus": json.loads(r["research_focus_json"] or "[]"),
            "required_docs": json.loads(r["required_docs_json"] or "[]"),
            "max_pdf_mb": int(r["max_pdf_mb"] or 10),
            "tracked": bool(r["tracked"]),
            "custom": bool(r["custom"]),
            "notes": r["notes"] or "",
            "latest_matches": json.loads(r["latest_matches_json"] or "[]"),
            "last_scanned_ts": r["last_scanned_ts"] or 0.0,
            "status": st["status"],
            "status_label": st["status_label"],
            "days_left": st["days_left"],
            "urgent": st["urgent"],
        }

    def _row_to_doc(self, r, include_text: bool = False) -> Dict[str, Any]:
        item = {
            "id": r["id"],
            "filename": r["filename"],
            "category": r["category"],
            "ext": r["ext"],
            "size_bytes": int(r["size_bytes"] or 0),
            "size_mb": round((r["size_bytes"] or 0) / (1024 * 1024), 2),
            "sha256": r["sha256"] or "",
            "page_count": int(r["page_count"] or 1),
            "word_count": int(r["word_count"] or 0),
            "summary_hint": r["summary_hint"] or "",
            "tags": json.loads(r["tags_json"] or "[]"),
            "created_ts": r["created_ts"],
            "updated_ts": r["updated_ts"],
        }
        if include_text:
            item["extracted_text"] = r["extracted_text"] or ""
            item["file_path"] = r["file_path"]
        return item

    # ==========================================================================
    #  模組 A：全台資工所二階報名雷達 & 志願看板
    # ==========================================================================
    def list_programs(
        self,
        query: str = "",
        status_filter: str = "all",
        tier_filter: str = "all",
        tracked_only: bool = False,
    ) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM cs_grad_programs ORDER BY tracked DESC, rowid ASC").fetchall()
        items = [self._row_to_program(r) for r in rows]
        q = (query or "").strip().lower()
        out = []
        for it in items:
            if tracked_only and not it["tracked"]:
                continue
            if tier_filter and tier_filter != "all" and it["tier"] != tier_filter:
                continue
            if status_filter and status_filter != "all":
                if status_filter == "open" and it["status"] not in ("open", "urgent"):
                    continue
                elif status_filter != "open" and it["status"] != status_filter:
                    continue
            if q:
                hay = f"{it['university']} {it['department']} {it['track']} {' '.join(it['research_focus'])} {it['notes']}".lower()
                if q not in hay:
                    continue
            out.append(it)
        # 依緊急程度、報名中、已追蹤排序
        priority = {"urgent": 0, "open": 1, "upcoming": 2, "monitoring": 3, "closed": 4}
        out.sort(key=lambda x: (0 if x["tracked"] else 1, priority.get(x["status"], 9), x["days_left"] if x["days_left"] is not None else 9999))
        return out

    def upsert_program(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        p = payload or {}
        pid = (p.get("id") or "").strip()
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            existing = conn.execute("SELECT * FROM cs_grad_programs WHERE id = ?", (pid,)).fetchone() if pid else None
            if existing:
                university = (p.get("university") or existing["university"]).strip()[:80]
                department = (p.get("department") or existing["department"]).strip()[:120]
                tier = (p.get("tier") or existing["tier"]).strip()[:30]
                track = (p.get("track") or existing["track"]).strip()[:80]
                official_url = (p.get("official_url") if "official_url" in p else existing["official_url"]).strip()[:300]
                admission_url = (p.get("admission_url") if "admission_url" in p else existing["admission_url"]).strip()[:300]
                phase2_start = (p.get("phase2_start") if "phase2_start" in p else existing["phase2_start"]).strip()[:20]
                phase2_deadline = (p.get("phase2_deadline") if "phase2_deadline" in p else existing["phase2_deadline"]).strip()[:20]
                interview_date = (p.get("interview_date") if "interview_date" in p else existing["interview_date"]).strip()[:20]
                research_focus = p.get("research_focus") if isinstance(p.get("research_focus"), list) else json.loads(existing["research_focus_json"] or "[]")
                required_docs = p.get("required_docs") if isinstance(p.get("required_docs"), list) else json.loads(existing["required_docs_json"] or "[]")
                max_pdf_mb = int(p.get("max_pdf_mb") or existing["max_pdf_mb"] or 10)
                tracked = int(bool(p.get("tracked"))) if "tracked" in p else int(existing["tracked"])
                notes = (p.get("notes") if "notes" in p else existing["notes"]).strip()[:1500]

                conn.execute(
                    """UPDATE cs_grad_programs
                       SET university=?, department=?, tier=?, track=?, official_url=?, admission_url=?,
                           phase2_start=?, phase2_deadline=?, interview_date=?,
                           research_focus_json=?, required_docs_json=?, max_pdf_mb=?,
                           tracked=?, notes=?, updated_ts=?
                       WHERE id=?""",
                    (
                        university, department, tier, track, official_url, admission_url,
                        phase2_start, phase2_deadline, interview_date,
                        json.dumps(research_focus, ensure_ascii=False),
                        json.dumps(required_docs, ensure_ascii=False),
                        max(1, min(100, max_pdf_mb)),
                        tracked, notes, now, pid,
                    ),
                )
            else:
                university = (p.get("university") or "").strip()[:80]
                department = (p.get("department") or "資訊工程學系碩士班").strip()[:120]
                if not university:
                    raise ValueError("請填寫學校名稱")
                pid = pid or f"custom_{uuid.uuid4().hex[:8]}"
                official_url = (p.get("official_url") or "").strip()[:300]
                admission_url = (p.get("admission_url") or official_url).strip()[:300]
                for u in (official_url, admission_url):
                    if u:
                        ok, reason = _is_public_http_url(u)
                        if not ok:
                            raise ValueError(reason)
                conn.execute(
                    """INSERT INTO cs_grad_programs
                       (id, university, department, tier, track, official_url, admission_url,
                        phase2_start, phase2_deadline, interview_date,
                        research_focus_json, required_docs_json, max_pdf_mb, tracked, custom,
                        notes, created_ts, updated_ts)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
                    (
                        pid,
                        university,
                        department,
                        (p.get("tier") or "自訂").strip()[:30],
                        (p.get("track") or "二階報名 / 複試").strip()[:80],
                        official_url,
                        admission_url,
                        (p.get("phase2_start") or "").strip()[:20],
                        (p.get("phase2_deadline") or "").strip()[:20],
                        (p.get("interview_date") or "").strip()[:20],
                        json.dumps(p.get("research_focus") or ["系統與軟體", "AI 與資安"], ensure_ascii=False),
                        json.dumps(p.get("required_docs") or ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"], ensure_ascii=False),
                        max(1, min(100, int(p.get("max_pdf_mb") or 10))),
                        int(bool(p.get("tracked", True))),
                        (p.get("notes") or "").strip()[:1500],
                        now,
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM cs_grad_programs WHERE id = ?", (pid,)).fetchone()
        return self._row_to_program(row)

    def delete_program(self, program_id: str) -> bool:
        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute("DELETE FROM cs_grad_programs WHERE id = ?", (program_id,))
            conn.execute("DELETE FROM cs_grad_school_packs WHERE program_id = ?", (program_id,))
            return cur.rowcount > 0

    async def _fetch_public_text(self, client: httpx.AsyncClient, url: str) -> Tuple[bool, str, str, List[Dict[str, str]]]:
        ok, reason = _is_public_http_url(url)
        if not ok:
            return False, reason, "", []
        try:
            resp = await client.get(url, timeout=8.0, follow_redirects=True)
            # 檢查跳轉後最終網址同樣符合 SSRF 防護
            final_url = str(resp.url)
            ok2, reason2 = _is_public_http_url(final_url)
            if not ok2:
                return False, reason2, "", []
            if resp.status_code >= 400:
                return False, f"HTTP {resp.status_code}", "", []
            ctype = (resp.headers.get("content-type") or "").lower()
            if "application/pdf" in ctype or final_url.lower().endswith(".pdf"):
                try:
                    from pypdf import PdfReader  # type: ignore
                    reader = PdfReader(io.BytesIO(resp.content))
                    txt = "\n".join((pg.extract_text() or "") for pg in reader.pages[:12])
                    return True, os.path.basename(final_url), to_traditional_tw(txt)[:25000], []
                except Exception as pe:
                    return False, f"PDF 解析失敗: {pe}", "", []
            title, text, links = _extract_html_text_and_links(resp.text, base_url=final_url)
            return True, title, to_traditional_tw(text), links
        except Exception as e:
            return False, str(e)[:120], "", []

    async def _fetch_live_news_bulletins(self, client: httpx.AsyncClient) -> List[Dict[str, Any]]:
        """即時抓取台灣資工所二階／複試／書審公開 RSS 公告摘要"""
        rss_url = (
            "https://news.google.com/rss/search?"
            "q=%E8%B3%87%E5%B7%A5+%E7%A2%A9%E5%A3%AB+%E7%AC%AC%E4%BA%8C%E9%9A%8E%E6%AE%B5+OR+%E8%A4%87%E8%A9%A6+OR+%E6%9B%B8%E5%AF%A9"
            "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
        )
        ok, _ = _is_public_http_url(rss_url)
        if not ok:
            return []
        try:
            resp = await client.get(rss_url, timeout=8.0, follow_redirects=True)
            if resp.status_code != 200:
                return []
            root = ET.fromstring(resp.text)
            items = []
            for el in root.findall(".//item")[:15]:
                t = (el.findtext("title") or "").strip()
                link = (el.findtext("link") or "").strip()
                pub = (el.findtext("pubDate") or "").strip()
                if t and link:
                    items.append({
                        "title": to_traditional_tw(t)[:150],
                        "url": link[:300],
                        "published": pub[:40],
                        "source": "即時招生情報 RSS",
                    })
            self._bulletins_cache = items
            self._bulletins_ts = time.time()
            return items
        except Exception as e:
            logger.debug(f"[CSGrad] RSS 抓取略過: {e}")
            return self._bulletins_cache

    async def scan_programs(
        self,
        program_ids: Optional[List[str]] = None,
        use_ai: bool = False,
        model_selection: str = "",
    ) -> Dict[str, Any]:
        """並行安全掃描全台資工所官方招生頁面＋即時情報 RSS，擷取二階報名公告與日期"""
        programs = self.list_programs()
        if program_ids:
            wanted = set(program_ids)
            targets = [p for p in programs if p["id"] in wanted]
        else:
            targets = programs

        sem = asyncio.Semaphore(6)
        now = time.time()
        scanned_ok = 0
        matched_programs = 0
        today = date.today()

        async with httpx.AsyncClient(
            trust_env=False,
            headers={"User-Agent": "RackMaster-CSGradRadar/11.2 (+https://github.com/Nono0325/Nono-switch)"},
        ) as client:
            async def _scan_one(prog: Dict[str, Any]) -> Tuple[str, bool, List[Dict[str, str]], List[str]]:
                async with sem:
                    all_links: List[Dict[str, str]] = []
                    all_dates: List[str] = []
                    any_ok = False
                    for url in [prog.get("admission_url"), prog.get("official_url")]:
                        if not url:
                            continue
                        ok, title, txt, links = await self._fetch_public_text(client, url)
                        if ok:
                            any_ok = True
                            all_links.extend(links)
                            # 僅針對含二階/複試/書審/碩士關鍵字之段落抽日期，避免抽到無關新聞日期
                            relevant_lines = [
                                ln for ln in txt.splitlines()
                                if any(k in ln for k in ("二階", "第二階段", "複試", "口試", "書審", "報名", "截止", "碩士"))
                            ]
                            if relevant_lines:
                                all_dates.extend(_extract_dates_from_text("\n".join(relevant_lines)))
                    # 去重
                    dedup_links = []
                    seen_u = set()
                    for lk in all_links:
                        if lk["url"] not in seen_u:
                            seen_u.add(lk["url"])
                            dedup_links.append(lk)
                    future_dates = sorted({d for d in all_dates if d >= today.isoformat()})
                    return prog["id"], any_ok, dedup_links[:8], future_dates

            scan_results, bulletins = await asyncio.gather(
                asyncio.gather(*[_scan_one(p) for p in targets]),
                self._fetch_live_news_bulletins(client),
            )

        with self.db._lock, self.db._connect() as conn:
            for pid, ok, links, future_dates in scan_results:
                if ok:
                    scanned_ok += 1
                if links:
                    matched_programs += 1
                row = conn.execute(
                    "SELECT phase2_start, phase2_deadline FROM cs_grad_programs WHERE id = ?", (pid,)
                ).fetchone()
                new_start = row["phase2_start"] if row else ""
                new_deadline = row["phase2_deadline"] if row else ""
                # 僅在原本未手動填寫截止日且抓到未來明確日期時自動補入
                if not new_deadline and future_dates:
                    if len(future_dates) >= 2:
                        new_start = new_start or future_dates[0]
                        new_deadline = future_dates[1]
                    else:
                        new_deadline = future_dates[0]
                conn.execute(
                    """UPDATE cs_grad_programs
                       SET latest_matches_json=?, phase2_start=?, phase2_deadline=?, last_scanned_ts=?, updated_ts=?
                       WHERE id=?""",
                    (json.dumps(links, ensure_ascii=False), new_start, new_deadline, now, now, pid),
                )

        # 若使用者開啟本地 AI 簡章補強摘要，對最新抓到的公告做一句重點歸納
        ai_digest = ""
        if use_ai and self.local_models is not None:
            highlights = []
            for p in self.list_programs():
                if p["latest_matches"]:
                    titles = " / ".join(m["title"] for m in p["latest_matches"][:2])
                    highlights.append(f"- {p['university']} {p['department']}: {titles}")
            for b in bulletins[:5]:
                highlights.append(f"- [新聞] {b['title']}")
            if highlights:
                prompt = (
                    "你是台灣資工研究所升學顧問。請根據以下最新抓到的各校資工所招生公告與情報，用繁體中文條列 3–5 點「目前最需要注意的二階報名／書審／複試動向」：\n\n"
                    + "\n".join(highlights[:18])
                )
                try:
                    res = await self.local_models.generate_text(
                        prompt, selection=model_selection or "auto:fast", num_predict=500, num_ctx=4096, temperature=0.25, timeout=60.0
                    )
                    ai_digest = to_traditional_tw((res.get("text") or "").strip())
                except Exception as e:
                    logger.debug(f"[CSGrad] 雷達 AI 摘要略過: {e}")

        self.check_deadline_reminders(force=True)
        return {
            "scanned_total": len(targets),
            "reachable": scanned_ok,
            "matched_programs": matched_programs,
            "bulletins": bulletins,
            "ai_digest": ai_digest,
            "scanned_ts": now,
            "programs": self.list_programs(),
        }

    async def parse_brochure_url(self, url: str, model_selection: str = "") -> Dict[str, Any]:
        """使用者貼上任意學校簡章網址或 PDF 連結，安全抓取並擷取報名日期與必交書審項目"""
        ok, reason = _is_public_http_url(url)
        if not ok:
            raise ValueError(reason)
        async with httpx.AsyncClient(
            trust_env=False,
            headers={"User-Agent": "RackMaster-CSGradRadar/11.2"},
        ) as client:
            fetched_ok, title, txt, links = await self._fetch_public_text(client, url)
        if not fetched_ok:
            raise ValueError(f"無法讀取簡章網址：{title}")

        dates = _extract_dates_from_text(txt)
        parsed: Dict[str, Any] = {
            "url": url,
            "title": title,
            "dates_found": dates[:10],
            "university": "",
            "department": "資訊工程學系碩士班",
            "phase2_start": dates[0] if len(dates) >= 2 else "",
            "phase2_deadline": dates[1] if len(dates) >= 2 else (dates[0] if dates else ""),
            "interview_date": dates[2] if len(dates) >= 3 else "",
            "required_docs": ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"],
            "notes": txt[:320].replace("\n", " "),
            "ai_model": "rule-parser",
        }
        if self.local_models is not None and txt.strip():
            prompt = (
                "你是台灣資工研究所簡章解析專家。請從以下招生公告/簡章節錄萃取資訊，嚴格輸出 JSON：\n"
                '{"university":"學校全名","department":"系所組別","track":"推甄二階/考試二階/在職/產碩",'
                '"phase2_start":"YYYY-MM-DD或空字串","phase2_deadline":"YYYY-MM-DD或空字串",'
                '"interview_date":"YYYY-MM-DD或空字串","max_pdf_mb":10,"notes":"一句話說明二階審查與注意事項"}\n\n'
                f"網頁標題：{title}\n內文：\n{txt[:7000]}"
            )
            try:
                res = await self.local_models.generate_text(
                    prompt, selection=model_selection or "auto:fast", num_predict=450, num_ctx=4096, temperature=0.1, timeout=60.0
                )
                m = re.search(r"\{[\s\S]*\}", res.get("text") or "")
                if m:
                    obj = json.loads(m.group(0))
                    for k in ("university", "department", "track", "phase2_start", "phase2_deadline", "interview_date", "notes"):
                        if obj.get(k):
                            parsed[k] = to_traditional_tw(str(obj[k]).strip())
                    if obj.get("max_pdf_mb"):
                        parsed["max_pdf_mb"] = max(1, min(100, int(obj["max_pdf_mb"])))
                    parsed["ai_model"] = f"{res.get('model', 'local')} ({res.get('node_name', '')})".strip()
            except Exception as e:
                logger.debug(f"[CSGrad] 簡章 AI 萃取降級為規則解析: {e}")
        return parsed

    def check_deadline_reminders(self, force: bool = False) -> int:
        """檢查已追蹤志願校截止倒數（7 天 / 3 天 / 24 小時）並送出 AlertService 提醒"""
        now = time.time()
        if not force and (now - self._last_reminder_check_ts) < 3600.0:
            return 0
        self._last_reminder_check_ts = now
        if self.alerts is None:
            return 0

        fired = 0
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM cs_grad_programs WHERE tracked = 1 AND phase2_deadline != ''").fetchall()
            for r in rows:
                st = compute_program_status(r["phase2_start"], r["phase2_deadline"])
                dl = st["days_left"]
                if dl is None or dl < 0 or dl > 7:
                    continue
                milestone = "24h" if dl <= 1 else ("3d" if dl <= 3 else "7d")
                if r["last_reminded_milestone"] == milestone:
                    continue
                sev = "critical" if dl <= 1 else ("warning" if dl <= 3 else "info")
                title = f"🎓 資工二階報名倒數 ({milestone}): {r['university']} {r['department']}"
                msg = f"二階書審／報名截止日為 {r['phase2_deadline']}（剩餘 {dl} 天），請儘速檢查書審打包清單並完成上傳！"
                try:
                    self.alerts.record_custom_event(
                        rule_id=f"cs_grad_deadline_{r['id']}",
                        severity=sev,
                        title=title,
                        message=msg,
                        node_id="master_pi",
                    )
                    conn.execute(
                        "UPDATE cs_grad_programs SET last_reminded_milestone = ?, updated_ts = ? WHERE id = ?",
                        (milestone, now, r["id"]),
                    )
                    fired += 1
                except Exception as e:
                    logger.debug(f"[CSGrad] 告警推播略過: {e}")
        return fired

    # ==========================================================================
    #  模組 B：書審資料智慧整理、各校核對清單與一鍵 PDF 合併打包
    # ==========================================================================
    def list_documents(self, category: str = "all", query: str = "") -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM cs_grad_documents ORDER BY category ASC, updated_ts DESC").fetchall()
        q = (query or "").strip().lower()
        out = []
        for r in rows:
            if category and category != "all" and r["category"] != category:
                continue
            item = self._row_to_doc(r)
            if q and q not in f"{item['filename']} {item['summary_hint']} {' '.join(item['tags'])}".lower():
                continue
            out.append(item)
        return out

    def upload_document(
        self,
        filename: str,
        raw_bytes: bytes,
        category: str = "",
        tags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not raw_bytes:
            raise ValueError("上傳檔案不可為空")
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError("單檔上限為 30 MB")
        safe_name = _sanitize_filename(filename)
        ext = os.path.splitext(safe_name)[1].lower()
        if ext not in ALLOWED_DOC_EXTS:
            raise ValueError(f"不支援的檔案格式 ({ext})，僅允許 PDF/DOCX/PPTX/MD/TXT/PNG/JPG")

        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        doc_id = f"doc_{uuid.uuid4().hex[:10]}"
        disk_name = f"{doc_id}{ext}"
        disk_path = os.path.join(self.docs_dir, disk_name)
        with open(disk_path, "wb") as f:
            f.write(raw_bytes)

        extracted, pages = extract_document_text_and_pages(disk_path, ext)
        resolved_cat = category if category in VALID_CATEGORY_IDS else auto_classify_document(safe_name, extracted)
        summary_hint = re.sub(r"\s+", " ", extracted[:220]).strip()
        word_count = len(re.sub(r"\s+", "", extracted))
        now = time.time()

        with self.db._lock, self.db._connect() as conn:
            dup = conn.execute("SELECT id, filename FROM cs_grad_documents WHERE sha256 = ?", (sha256,)).fetchone()
            conn.execute(
                """INSERT INTO cs_grad_documents
                   (id, filename, category, file_path, ext, size_bytes, sha256, page_count,
                    word_count, extracted_text, summary_hint, tags_json, created_ts, updated_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    doc_id, safe_name, resolved_cat, disk_path, ext, len(raw_bytes), sha256,
                    pages, word_count, extracted, summary_hint,
                    json.dumps(tags or [], ensure_ascii=False), now, now,
                ),
            )
            row = conn.execute("SELECT * FROM cs_grad_documents WHERE id = ?", (doc_id,)).fetchone()

        res = self._row_to_doc(row)
        res["duplicate_of"] = dup["filename"] if dup else ""
        return res

    def update_document(self, doc_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        p = payload or {}
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM cs_grad_documents WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                raise KeyError(f"找不到書審文件: {doc_id}")
            cat = p.get("category") if p.get("category") in VALID_CATEGORY_IDS else row["category"]
            fname = _sanitize_filename(p.get("filename")) if p.get("filename") else row["filename"]
            tags = p.get("tags") if isinstance(p.get("tags"), list) else json.loads(row["tags_json"] or "[]")
            conn.execute(
                "UPDATE cs_grad_documents SET filename=?, category=?, tags_json=?, updated_ts=? WHERE id=?",
                (fname, cat, json.dumps(tags, ensure_ascii=False), now, doc_id),
            )
            updated = conn.execute("SELECT * FROM cs_grad_documents WHERE id = ?", (doc_id,)).fetchone()
        return self._row_to_doc(updated)

    def delete_document(self, doc_id: str) -> bool:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT file_path FROM cs_grad_documents WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                return False
            fpath = row["file_path"]
            conn.execute("DELETE FROM cs_grad_documents WHERE id = ?", (doc_id,))
        try:
            if fpath and os.path.exists(fpath) and os.path.abspath(fpath).startswith(os.path.abspath(self.docs_dir)):
                os.remove(fpath)
        except Exception:
            pass
        return True

    def get_school_pack(self, program_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            prow = conn.execute("SELECT * FROM cs_grad_programs WHERE id = ?", (program_id,)).fetchone()
            if not prow:
                raise KeyError(f"找不到目標學校: {program_id}")
            prog = self._row_to_program(prow)
            pack_row = conn.execute("SELECT * FROM cs_grad_school_packs WHERE program_id = ?", (program_id,)).fetchone()
            all_docs_rows = conn.execute("SELECT * FROM cs_grad_documents ORDER BY category ASC, created_ts ASC").fetchall()

        all_docs = {r["id"]: self._row_to_doc(r) for r in all_docs_rows}
        if pack_row:
            selected_ids = [did for did in json.loads(pack_row["doc_ids_json"] or "[]") if did in all_docs]
            max_mb = int(pack_row["max_mb"] or prog["max_pdf_mb"] or 10)
            include_cover = bool(pack_row["include_cover"])
            recs = json.loads(pack_row["recommendations_json"] or "[]")
            custom_notes = pack_row["custom_notes"] or ""
        else:
            # 預設自動帶入符合該校必交分類的書審文件（依 01->07 順序）
            req_set = set(prog["required_docs"] or [])
            selected_ids = [d["id"] for d in all_docs.values() if not req_set or d["category"] in req_set]
            max_mb = int(prog["max_pdf_mb"] or 10)
            include_cover = True
            recs = []
            custom_notes = ""

        present_cats = {all_docs[did]["category"] for did in selected_ids if did in all_docs}
        req_docs = prog["required_docs"] or ["01_cv", "02_transcript", "03_sop", "04_research", "05_projects"]
        cat_label_map = {c["id"]: c["label"] for c in DOC_CATEGORIES}
        checklist = [
            {
                "category": cid,
                "label": cat_label_map.get(cid, cid),
                "ready": cid in present_cats,
            }
            for cid in req_docs
        ]
        ready_cnt = sum(1 for c in checklist if c["ready"])
        readiness_pct = int(round((ready_cnt / max(1, len(checklist))) * 100))
        total_bytes = sum(all_docs[did]["size_bytes"] for did in selected_ids if did in all_docs)
        total_pages = sum(all_docs[did]["page_count"] for did in selected_ids if did in all_docs)

        return {
            "program_id": program_id,
            "program": prog,
            "doc_ids": selected_ids,
            "selected_docs": [all_docs[did] for did in selected_ids if did in all_docs],
            "max_mb": max_mb,
            "include_cover": include_cover,
            "recommendations": recs,
            "custom_notes": custom_notes,
            "checklist": checklist,
            "readiness_pct": readiness_pct,
            "total_size_mb": round(total_bytes / (1024 * 1024), 2),
            "size_exceeds_limit": (total_bytes / (1024 * 1024)) > max_mb,
            "total_pages": total_pages,
        }

    def update_school_pack(self, program_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        p = payload or {}
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            prow = conn.execute("SELECT id, max_pdf_mb FROM cs_grad_programs WHERE id = ?", (program_id,)).fetchone()
            if not prow:
                raise KeyError(f"找不到目標學校: {program_id}")
            existing = conn.execute("SELECT * FROM cs_grad_school_packs WHERE program_id = ?", (program_id,)).fetchone()
            doc_ids = p.get("doc_ids") if isinstance(p.get("doc_ids"), list) else (json.loads(existing["doc_ids_json"]) if existing else [])
            max_mb = max(1, min(100, int(p.get("max_mb") or (existing["max_mb"] if existing else prow["max_pdf_mb"]) or 10)))
            include_cover = int(bool(p.get("include_cover"))) if "include_cover" in p else (int(existing["include_cover"]) if existing else 1)
            recs = p.get("recommendations") if isinstance(p.get("recommendations"), list) else (json.loads(existing["recommendations_json"]) if existing else [])
            custom_notes = (p.get("custom_notes") if "custom_notes" in p else (existing["custom_notes"] if existing else "")).strip()[:1500]
            conn.execute(
                """INSERT INTO cs_grad_school_packs
                   (program_id, doc_ids_json, max_mb, include_cover, recommendations_json, custom_notes, updated_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(program_id) DO UPDATE SET
                     doc_ids_json=excluded.doc_ids_json,
                     max_mb=excluded.max_mb,
                     include_cover=excluded.include_cover,
                     recommendations_json=excluded.recommendations_json,
                     custom_notes=excluded.custom_notes,
                     updated_ts=excluded.updated_ts""",
                (
                    program_id,
                    json.dumps(doc_ids, ensure_ascii=False),
                    max_mb,
                    include_cover,
                    json.dumps(recs[:10], ensure_ascii=False),
                    custom_notes,
                    now,
                ),
            )
        return self.get_school_pack(program_id)

    def export_school_pdf(self, program_id: str, doc_ids: Optional[List[str]] = None, include_cover: bool = True) -> Tuple[bytes, str]:
        """100% 本機離線依指定順序合併多份書審為單一 PDF（含封面目錄與 PDF 書籤）"""
        from pypdf import PdfReader, PdfWriter  # type: ignore
        from PIL import Image

        pack = self.get_school_pack(program_id)
        prog = pack["program"]
        target_ids = doc_ids if isinstance(doc_ids, list) and doc_ids else pack["doc_ids"]
        if not target_ids:
            raise ValueError("尚未選取任何要合併的書審文件，請先上傳並勾選文件。")

        with self.db._lock, self.db._connect() as conn:
            placeholders = ",".join("?" for _ in target_ids)
            rows = conn.execute(f"SELECT * FROM cs_grad_documents WHERE id IN ({placeholders})", tuple(target_ids)).fetchall()
        row_map = {r["id"]: r for r in rows}
        ordered_rows = [row_map[did] for did in target_ids if did in row_map]
        if not ordered_rows:
            raise ValueError("找不到選取的書審檔案")

        writer = PdfWriter()
        cat_short = {c["id"]: c["label"] for c in DOC_CATEGORIES}

        if include_cover:
            toc_lines = [
                f"目標系所：{prog['university']} {prog['department']}",
                f"入學管道：{prog['track']}",
                f"匯出日期：{date.today().isoformat()}",
                "",
                "=== 書審資料目錄 ===",
            ]
            for idx, r in enumerate(ordered_rows, 1):
                toc_lines.append(f"{idx}. [{cat_short.get(r['category'], r['category'])}] {r['filename']} ({r['page_count']} 頁)")
            cover_pdf = _render_text_to_pdf_bytes(f"{prog['university']} 書審審查資料", "\n".join(toc_lines))
            c_reader = PdfReader(io.BytesIO(cover_pdf))
            for pg in c_reader.pages:
                writer.add_page(pg)
            try:
                writer.add_outline_item(title="封面與目錄", page_number=0)
            except Exception:
                pass

        for r in ordered_rows:
            fpath = r["file_path"]
            ext = (r["ext"] or "").lower()
            if not fpath or not os.path.exists(fpath):
                continue
            start_page = len(writer.pages)
            if ext == ".pdf":
                reader = PdfReader(fpath)
                for pg in reader.pages:
                    writer.add_page(pg)
            elif ext in (".png", ".jpg", ".jpeg"):
                img = Image.open(fpath).convert("RGB")
                # 壓縮至適中解析度避免單一圖片撐爆 MB 上限
                img.thumbnail((1654, 2339))
                ibuf = io.BytesIO()
                img.save(ibuf, format="PDF", resolution=150.0, quality=85)
                ireader = PdfReader(io.BytesIO(ibuf.getvalue()))
                for pg in ireader.pages:
                    writer.add_page(pg)
            else:
                txt = r["extracted_text"] or "(無可擷取文字內容)"
                tpdf = _render_text_to_pdf_bytes(r["filename"], txt[:12000])
                treader = PdfReader(io.BytesIO(tpdf))
                for pg in treader.pages:
                    writer.add_page(pg)
            try:
                writer.add_outline_item(title=f"{cat_short.get(r['category'], '')} - {r['filename']}"[:70], page_number=start_page)
            except Exception:
                pass

        out_buf = io.BytesIO()
        writer.write(out_buf)
        safe_uni = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", prog["university"])[:24]
        out_name = f"CSGrad_{safe_uni}_{date.today().strftime('%Y%m%d')}.pdf"
        return out_buf.getvalue(), out_name

    # ==========================================================================
    #  模組 C：本地 AI 審查委員 6 維度評分、紅筆改寫與二階口試模擬題庫
    # ==========================================================================
    def _collect_portfolio_context(self, doc_ids: Optional[List[str]] = None) -> Tuple[List[Dict[str, Any]], str]:
        with self.db._lock, self.db._connect() as conn:
            if doc_ids:
                placeholders = ",".join("?" for _ in doc_ids)
                rows = conn.execute(
                    f"SELECT * FROM cs_grad_documents WHERE id IN ({placeholders}) ORDER BY category ASC",
                    tuple(doc_ids),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM cs_grad_documents ORDER BY category ASC, updated_ts DESC").fetchall()

        docs = [self._row_to_doc(r, include_text=True) for r in rows]
        cat_map = {c["id"]: c["label"] for c in DOC_CATEGORIES}
        chunks = []
        total_chars = 0
        for d in docs:
            snippet = (d.get("extracted_text") or d.get("summary_hint") or "").strip()[:2600]
            block = f"### [{cat_map.get(d['category'], d['category'])}] {d['filename']} ({d['page_count']}頁, {d['word_count']}字)\n{snippet}"
            chunks.append(block)
            total_chars += len(block)
            if total_chars >= 12000:
                break
        return docs, "\n\n".join(chunks)

    def _heuristic_review_fallback(
        self,
        docs: List[Dict[str, Any]],
        target_label: str,
        track_focus: str,
        extra_context: str,
    ) -> Dict[str, Any]:
        """當本地 Ollama 暫時離線時，提供具體可執行的規則型 6 維度書審健檢（永不報錯）"""
        present = {d["category"] for d in docs}
        total_words = sum(d["word_count"] for d in docs) + len(extra_context or "")
        all_txt = " ".join((d.get("extracted_text") or "") for d in docs) + " " + (extra_context or "")
        has_metrics = bool(re.search(r"(\d+(\.\d+)?\s*(%|ms|MB|GB|倍|x|FPS|QPS|TOPS))", all_txt, re.I))
        has_github = ("github.com" in all_txt.lower()) or ("開源" in all_txt)

        scores = {
            "cs_fundamentals": 76 if "02_transcript" in present else 55,
            "engineering_depth": 85 if ("05_projects" in present and has_metrics) else (72 if "05_projects" in present else 50),
            "research_potential": 78 if "04_research" in present else 52,
            "school_fit": 75 if target_label else 65,
            "readability": 80 if 1200 <= total_words <= 15000 else 64,
            "differentiation": 84 if (has_metrics and has_github) else (72 if has_metrics or has_github else 58),
        }
        overall = int(round(sum(scores.values()) / len(scores)))

        missing_labels = [
            c["label"] for c in DOC_CATEGORIES[:5]
            if c["id"] not in present
        ]
        strengths = []
        if "05_projects" in present:
            strengths.append("已具備專題／系統實作佐證，符合台灣資工所審查委員重視動手實作的趨勢。")
        if has_metrics:
            strengths.append("書審內文包含量化效能／實驗數據，具備說服力。")
        if has_github:
            strengths.append("附帶 GitHub／開源專案連結，有助審查教授快速驗證程式碼品質。")
        if not strengths:
            strengths.append("已開始建立結構化書審資料庫，建議盡快補齊專題與研究計畫以拉高鑑別度。")

        weaknesses = []
        if missing_labels:
            weaknesses.append(f"核心必交模組尚缺：{'、'.join(missing_labels)}。")
        if not has_metrics:
            weaknesses.append("內文缺乏明確量化指標（如延遲降低 %、記憶體節省 MB、準確率提升、測試覆蓋率），容易流於流水帳。")
        if not has_github:
            weaknesses.append("建議在簡歷與專題首頁附上可掃描之 GitHub QR Code 與系統架構圖。")

        rewrites = [
            {
                "before": "我對人工智慧與系統開發很有興趣，大學期間做過一個監控系統專題，學到了很多後端與網路知識。",
                "after": "針對邊緣異質機櫃（Pi 4 + Jetson AGX Xavier），實作具 Ed25519 驗證與 SQLite WAL 持久連線池之微核心管理平台；經 cProfile 剖析與 httpcore 最佳化後，穩態 CPU 降低 58.8%、常駐記憶體減少 33.2%，並建立 70+ 項自動化 CI 測試門禁。",
                "why": "以「痛點 → 架構解法 → 量化壓測結果」取代空泛形容詞，讓教授 10 秒內看到你的工程與研究深度。",
            },
            {
                "before": "未來進入研究所希望能跟隨教授學習並順利完成碩士論文。",
                "after": f"擬結合 {target_label or '目標實驗室'} 在「{track_focus or '系統架構／AI／資安'}」之研究能量，探討異質邊緣裝置在隱私保護（LDP）與資源受限下的排程最佳化問題，預計第一年完成基準實驗與消融測試，第二年投稿國際頂會。",
                "why": "明確對齊實驗室題目與實驗方法論，展現即戰力與研究自主性。",
            },
        ]

        md = (
            f"## 🎓 資工所書審結構化診斷（規則離線模式 · 目標：{target_label or '一般資工所'}）\n\n"
            f"- **綜合評估分數**：`{overall} / 100`（建議開啟本機 Ollama 進行逐段深度語意批改）\n"
            f"- **已分析文件數**：`{len(docs)}` 份（約 `{total_words}` 字）\n\n"
            f"### ✅ 現有優勢\n" + "\n".join(f"- {s}" for s in strengths) + "\n\n"
            f"### ⚠️ 待補強項目\n" + "\n".join(f"- {w}" for w in weaknesses) + "\n\n"
            f"### 🎯 投遞策略建議（{track_focus or '系統 / AI / 資安'}）\n"
            f"1. **30 秒黃金首頁**：第一頁用一頁式 Summary 呈現「學歷排名 + 核心專題量化成果 + GitHub/論文連結」。\n"
            f"2. **依目標組別調換順序**：投系統／資安組將架構設計、壓測數據與威脅模型置前；投 AI 組將演算法設計、消融實驗與數據指標置前。\n"
            f"3. **弱點主動轉化**：若特定科目或早期 GPA 較低，用大三大四專業核心科目（OS / 演算法 / 計網）進步曲線與大型實作證明實力。\n"
        )
        return {
            "scores": scores,
            "overall_score": overall,
            "strengths": strengths,
            "weaknesses": weaknesses,
            "rewrite_examples": rewrites,
            "school_strategy": f"鎖定 {target_label or '資工所'} 的「{track_focus or '系統與 AI'}」方向，優先凸顯可驗證之系統架構與量化實驗成果。",
            "result_md": md,
            "ai_model": "rule-fallback (離線保底診斷)",
        }

    async def run_ai_review(
        self,
        program_id: str = "",
        track_focus: str = "系統架構 / 邊緣 AI / 資訊安全",
        doc_ids: Optional[List[str]] = None,
        extra_context: str = "",
        model_selection: str = "",
    ) -> Dict[str, Any]:
        """呼叫本地 Ollama 模型以台灣資工所審查委員視角進行 6 維度評分、紅筆改寫與客製策略建議"""
        target_label = "台灣指標資工所（綜合評估）"
        school_focus_hint = ""
        if program_id:
            with self.db._lock, self.db._connect() as conn:
                prow = conn.execute("SELECT * FROM cs_grad_programs WHERE id = ?", (program_id,)).fetchone()
            if prow:
                p = self._row_to_program(prow)
                target_label = f"{p['university']} {p['department']}"
                school_focus_hint = f"該系所重點領域：{', '.join(p['research_focus'])}；審查備註：{p['notes']}"

        docs, portfolio_text = self._collect_portfolio_context(doc_ids)
        if not docs and not (extra_context or "").strip():
            raise ValueError("請先上傳至少一份書審資料，或在補充背景欄填寫您的學經歷與專題簡介。")

        result = None
        if self.local_models is not None:
            prompt = (
                "你是一位嚴格且專業的台灣頂大資工所（台清交成／中字輩）碩士班書審審查委員。\n"
                "請根據申請者的書審內容與目標系所，給出極具實戰價值、犀利且具體的繁體中文診斷，嚴格輸出 JSON：\n"
                "{\n"
                '  "scores": {"cs_fundamentals": 0-100, "engineering_depth": 0-100, "research_potential": 0-100, "school_fit": 0-100, "readability": 0-100, "differentiation": 0-100},\n'
                '  "strengths": ["具體優勢1", "具體優勢2", "具體優勢3"],\n'
                '  "weaknesses": ["關鍵扣分點1", "關鍵扣分點2", "關鍵扣分點3"],\n'
                '  "rewrite_examples": [{"before": "原句或常見弱句", "after": "STAR+量化指標專業改寫版", "why": "審查委員看重點"}],\n'
                '  "school_strategy": "針對該目標校所與組別的專屬排序、研究計畫切入點與弱點補強策略",\n'
                '  "result_md": "完整 Markdown 總評與 7 天書審衝刺行動清單"\n'
                "}\n\n"
                f"目標學校與系所：{target_label}\n"
                f"{school_focus_hint}\n"
                f"申請者鎖定研究方向：{track_focus}\n"
                f"申請者額外補充背景：{(extra_context or '')[:2500]}\n\n"
                f"=== 申請者書審資料節錄 ===\n{portfolio_text[:10000]}"
            )
            try:
                res = await self.local_models.generate_text(
                    prompt,
                    selection=model_selection or "auto:deep",
                    num_predict=1400,
                    num_ctx=8192,
                    temperature=0.25,
                    timeout=140.0,
                )
                txt = res.get("text") or ""
                m = re.search(r"\{[\s\S]*\}", txt)
                if m:
                    obj = json.loads(m.group(0))
                    raw_scores = obj.get("scores") or {}
                    scores = {}
                    for k in ("cs_fundamentals", "engineering_depth", "research_potential", "school_fit", "readability", "differentiation"):
                        val = int(raw_scores.get(k, 70))
                        scores[k] = max(0, min(100, val))
                    overall = int(round(sum(scores.values()) / len(scores)))
                    result = {
                        "scores": scores,
                        "overall_score": overall,
                        "strengths": [to_traditional_tw(str(x)) for x in (obj.get("strengths") or []) if str(x).strip()][:6],
                        "weaknesses": [to_traditional_tw(str(x)) for x in (obj.get("weaknesses") or []) if str(x).strip()][:6],
                        "rewrite_examples": [
                            {
                                "before": to_traditional_tw(str(r.get("before", ""))),
                                "after": to_traditional_tw(str(r.get("after", ""))),
                                "why": to_traditional_tw(str(r.get("why", ""))),
                            }
                            for r in (obj.get("rewrite_examples") or [])
                            if isinstance(r, dict)
                        ][:4],
                        "school_strategy": to_traditional_tw(str(obj.get("school_strategy") or "")),
                        "result_md": to_traditional_tw(str(obj.get("result_md") or "")),
                        "ai_model": f"{res.get('model', 'local')} ({res.get('node_name', '')})".strip(),
                    }
            except Exception as e:
                logger.debug(f"[CSGrad] 本地 AI 書審診斷降級為規則模式: {e}")

        if result is None:
            result = self._heuristic_review_fallback(docs, target_label, track_focus, extra_context)

        rev_id = f"rev_{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO cs_grad_reviews
                   (id, kind, program_id, target_label, track_focus, doc_ids_json, scores_json,
                    overall_score, result_md, structured_json, ai_model, created_ts)
                   VALUES (?, 'review', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rev_id,
                    program_id,
                    target_label,
                    track_focus,
                    json.dumps([d["id"] for d in docs], ensure_ascii=False),
                    json.dumps(result["scores"], ensure_ascii=False),
                    result["overall_score"],
                    result["result_md"],
                    json.dumps(
                        {
                            "strengths": result["strengths"],
                            "weaknesses": result["weaknesses"],
                            "rewrite_examples": result["rewrite_examples"],
                            "school_strategy": result["school_strategy"],
                        },
                        ensure_ascii=False,
                    ),
                    result["ai_model"],
                    now,
                ),
            )
        return {"id": rev_id, "kind": "review", "target_label": target_label, "track_focus": track_focus, "created_ts": now, **result}

    async def generate_mock_interview(
        self,
        program_id: str = "",
        track_focus: str = "系統架構 / 邊緣 AI / 資訊安全",
        doc_ids: Optional[List[str]] = None,
        extra_context: str = "",
        model_selection: str = "",
    ) -> Dict[str, Any]:
        """依據書審內容生成 10 題台灣資工所二階口試技術深挖模擬題庫"""
        target_label = "資工所二階技術口試"
        if program_id:
            with self.db._lock, self.db._connect() as conn:
                prow = conn.execute("SELECT university, department FROM cs_grad_programs WHERE id = ?", (program_id,)).fetchone()
            if prow:
                target_label = f"{prow['university']} {prow['department']}"

        docs, portfolio_text = self._collect_portfolio_context(doc_ids)
        questions: List[Dict[str, str]] = []
        ai_model = "rule-fallback (預設經典題庫)"

        if self.local_models is not None and (portfolio_text.strip() or (extra_context or "").strip()):
            prompt = (
                f"你是 {target_label} 的二階口試教授。請根據申請者書審內容與研究方向「{track_focus}」，"
                "設計 10 題最犀利、最可能被追問的二階口試題目（涵蓋專題技術深挖、資工基礎、系統瓶頸、實驗驗證、研究動機），嚴格輸出 JSON：\n"
                '{"questions": [{"question": "題目", "category": "專題深挖/資工基礎/研究潛力/壓力追問", "professor_intent": "教授想測什麼", "answer_framework": "高分回答架構"}]}\n\n'
                f"申請者背景：{(extra_context or '')[:2000]}\n書審節錄：\n{portfolio_text[:9000]}"
            )
            try:
                res = await self.local_models.generate_text(
                    prompt,
                    selection=model_selection or "auto:deep",
                    num_predict=1500,
                    num_ctx=8192,
                    temperature=0.35,
                    timeout=140.0,
                )
                m = re.search(r"\{[\s\S]*\}", res.get("text") or "")
                if m:
                    obj = json.loads(m.group(0))
                    for q in (obj.get("questions") or [])[:12]:
                        if isinstance(q, dict) and q.get("question"):
                            questions.append({
                                "question": to_traditional_tw(str(q["question"])),
                                "category": to_traditional_tw(str(q.get("category") or "技術深挖")),
                                "professor_intent": to_traditional_tw(str(q.get("professor_intent") or "")),
                                "answer_framework": to_traditional_tw(str(q.get("answer_framework") or "")),
                            })
                    if questions:
                        ai_model = f"{res.get('model', 'local')} ({res.get('node_name', '')})".strip()
            except Exception as e:
                logger.debug(f"[CSGrad] 口試題庫 AI 生成降級: {e}")

        if not questions:
            questions = [
                {"question": "請用 90 秒介紹你最具代表性的系統或研究專題，以及你在其中解決最困難的技術瓶頸。", "category": "專題深挖", "professor_intent": "確認是否真為本人實作與系統思維高度", "answer_framework": "痛點背景 → 架構決策 → 瓶頸數據 → 優化前後對比"},
                {"question": "你的專題效能瓶頸是如何定位的？如果節點數量放大 10 倍，哪個元件會最先崩潰？", "category": "系統擴展", "professor_intent": "測試 Profiling 與 Scalability 觀念", "answer_framework": "說明 Profiler 工具、I/O vs CPU 瓶頸、水平擴展／快取／非同步策略"},
                {"question": "在資料一致性與吞吐量之間，你的設計做了什麼 Trade-off？為什麼選擇現有資料庫或演算法？", "category": "架構權衡", "professor_intent": "檢驗是否懂底層原理而非只會套套件", "answer_framework": "比較 2–3 種替代方案的優缺點，給出實驗或場景依據"},
                {"question": "請說明你專案中的資安威脅模型：如果攻擊者取得區網權限或嘗試 SSRF/注入，系統如何防禦？", "category": "資安防線", "professor_intent": "確認工程嚴謹度與資安素養", "answer_framework": "列出攻擊面 → 認證簽章/隔離機制 → 最小權限與自動化驗證"},
                {"question": "你的實驗評估指標是什麼？有沒有做過消融實驗（Ablation Study）或 Baseline 比較？", "category": "研究潛力", "professor_intent": "評估是否具備寫碩士論文的科學實驗思維", "answer_framework": "定義公平 Baseline、控制變因、說明統計顯著性與失敗案例"},
                {"question": "在作業系統中，Process、Thread 與 Asyncio Coroutine 的排程與記憶體開銷差異為何？", "category": "資工基礎", "professor_intent": "快速抽考核心基礎科目", "answer_framework": "比較 Context Switch 成本、記憶體隔離、GIL / I/O-bound vs CPU-bound 適用情境"},
                {"question": "如果專題中某個外部依賴或 GPU 節點突然斷線，你的系統如何做到優雅降級（Graceful Degradation）？", "category": "容錯設計", "professor_intent": "考察真實系統容錯經驗", "answer_framework": "健康檢查 → 熔斷與逾時控制 → 本地備援節點自動回退"},
                {"question": f"為什麼選擇報考 {target_label}？你有看過本系哪位教授近兩年的論文嗎？", "category": "目標契合", "professor_intent": "確認報考誠意與對系所的了解", "answer_framework": "點名 1–2 位研究方向吻合的教授論文，連結自己既有專案能力"},
                {"question": "大學成績單中表現較弱（或跨領域）的科目是哪一門？你後來如何補強？", "category": "弱點壓力", "professor_intent": "測試抗壓性與誠實自我反思能力", "answer_framework": "不找藉口 → 說明後續修課/自學/專案實踐成果 → 證明目前實力"},
                {"question": "如果錄取後，你希望碩一上學期就開始投入什麼具體的研究題目？預期產出是什麼？", "category": "研究規劃", "professor_intent": "觀察自主規劃能力與執行力", "answer_framework": "短中長期里程碑（修課打底 → 復現 SOTA → 提出改進 → 投稿目標）"},
            ]

        rev_id = f"int_{uuid.uuid4().hex[:10]}"
        now = time.time()
        md = f"## 🎤 {target_label} 二階口試模擬題庫（{len(questions)} 題）\n\n" + "\n\n".join(
            f"### Q{i}. [{q['category']}] {q['question']}\n- **教授看重點**：{q['professor_intent']}\n- **高分回答架構**：{q['answer_framework']}"
            for i, q in enumerate(questions, 1)
        )
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO cs_grad_reviews
                   (id, kind, program_id, target_label, track_focus, doc_ids_json, scores_json,
                    overall_score, result_md, structured_json, ai_model, created_ts)
                   VALUES (?, 'interview', ?, ?, ?, ?, '{}', 0, ?, ?, ?, ?)""",
                (
                    rev_id, program_id, target_label, track_focus,
                    json.dumps([d["id"] for d in docs], ensure_ascii=False),
                    md,
                    json.dumps({"questions": questions}, ensure_ascii=False),
                    ai_model,
                    now,
                ),
            )
        return {
            "id": rev_id,
            "kind": "interview",
            "target_label": target_label,
            "track_focus": track_focus,
            "questions": questions,
            "result_md": md,
            "ai_model": ai_model,
            "created_ts": now,
        }

    def list_reviews(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cs_grad_reviews ORDER BY created_ts DESC LIMIT ?",
                (max(1, min(50, int(limit))),),
            ).fetchall()
        out = []
        for r in rows:
            extra = json.loads(r["structured_json"] or "{}")
            out.append({
                "id": r["id"],
                "kind": r["kind"],
                "program_id": r["program_id"],
                "target_label": r["target_label"],
                "track_focus": r["track_focus"],
                "scores": json.loads(r["scores_json"] or "{}"),
                "overall_score": int(r["overall_score"] or 0),
                "result_md": r["result_md"] or "",
                "ai_model": r["ai_model"] or "",
                "created_ts": r["created_ts"],
                **extra,
            })
        return out

    def get_overview(self) -> Dict[str, Any]:
        programs = self.list_programs()
        docs = self.list_documents()
        reviews = self.list_reviews(limit=10)
        present_cats = {d["category"] for d in docs}
        core_cats = {"01_cv", "02_transcript", "03_sop", "04_research", "05_projects"}
        readiness_pct = int(round((len(present_cats & core_cats) / len(core_cats)) * 100))

        tracked = [p for p in programs if p["tracked"]]
        open_progs = [p for p in programs if p["status"] in ("open", "urgent")]
        urgent_progs = [p for p in programs if p["status"] == "urgent"]
        upcoming_progs = [p for p in programs if p["status"] == "upcoming"]

        nearest_deadline = None
        for p in sorted(
            [x for x in (tracked or programs) if x["days_left"] is not None and x["days_left"] >= 0],
            key=lambda x: x["days_left"],
        ):
            nearest_deadline = {
                "university": p["university"],
                "department": p["department"],
                "phase2_deadline": p["phase2_deadline"],
                "days_left": p["days_left"],
            }
            break

        return {
            "stats": {
                "total_programs": len(programs),
                "tracked_count": len(tracked),
                "open_now_count": len(open_progs),
                "urgent_count": len(urgent_progs),
                "upcoming_count": len(upcoming_progs),
                "documents_count": len(docs),
                "portfolio_readiness_pct": readiness_pct,
                "reviews_count": len(reviews),
                "nearest_deadline": nearest_deadline,
            },
            "categories": DOC_CATEGORIES,
            "programs": programs,
            "documents": docs,
            "bulletins": self._bulletins_cache,
            "recent_reviews": reviews,
        }
