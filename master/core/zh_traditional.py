# ==============================================================================
#  Rack Master v3.4 - 台灣繁體中文強制標準化模組 (zh_traditional.py)
#  功能：
#    1. 優先採用 OpenCC (s2twp) 將任何簡體中文轉為標準台灣繁體中文與台灣慣用語
#    2. 補充台灣新聞/科技/財經專有名詞修正（川普、聯準會、人工智慧、晶片、駭客、波克夏等）
#    3. 若環境未安裝 opencc，自動退回內建零依賴常見簡繁字詞對照表，確保絕不崩潰
# ==============================================================================

from typing import Optional

_OPENCC_CONVERTER = None
_OPENCC_INIT_DONE = False

# 台灣新聞 / 科技 / 財經慣用專有名詞補全（在 OpenCC s2twp 之後執行）
_TW_NEWS_GLOSSARY = [
    ("特朗普", "川普"),
    ("唐納德·川普", "唐納·川普"),
    ("澤連斯基", "澤倫斯基"),
    ("哈馬斯", "哈瑪斯"),
    ("普京", "普丁"),
    ("美聯儲", "聯準會"),
    ("伯克希爾哈撒韋", "波克夏海瑟威"),
    ("伯克希爾", "波克夏"),
    ("英偉達", "輝達"),
    ("人工智能", "人工智慧"),
    ("網絡安全", "網路安全"),
    ("互聯網", "網際網路"),
    ("區塊鏈", "區塊鏈"),
    ("黑客", "駭客"),
    ("芯片", "晶片"),
    ("激光", "雷射"),
    ("視頻", "影片"),
    ("軟件", "軟體"),
    ("硬件", "硬體"),
    ("數據庫", "資料庫"),
    ("服務器", "伺服器"),
    ("內存", "記憶體"),
    ("信息", "資訊"),
    ("項目", "專案"),
    ("默認", "預設"),
    ("操作系統", "作業系統"),
    ("算法", "演算法"),
    ("代碼", "程式碼"),
    ("網絡", "網路"),
]

# 零依賴保底簡繁映射表（當 OpenCC 未安裝時至少轉換最常見簡體字）
_FALLBACK_CHAR_MAP = str.maketrans(
    "国发经时为这会说对进动现来着问体长实学与机处点产电业关并从当义专头书车马风飞龙门间关新闻网线数软件硬体服务器内存信息项目默认支持",
    "國發經時為這會說對進動現來著問體長實學與機處點產電業關並從當義專頭書車馬風飛龍門間關新聞網線數軟體硬體伺服器內存信息項目默認支持",
)


def _get_opencc():
    global _OPENCC_CONVERTER, _OPENCC_INIT_DONE
    if not _OPENCC_INIT_DONE:
        _OPENCC_INIT_DONE = True
        try:
            from opencc import OpenCC
            _OPENCC_CONVERTER = OpenCC("s2tw")
        except Exception:
            _OPENCC_CONVERTER = None
    return _OPENCC_CONVERTER


def to_traditional_tw(text: Optional[str]) -> str:
    """將輸入字串中的所有簡體中文轉換為台灣正體中文（繁體中文）"""
    if text is None:
        return ""
    s = str(text)
    if not s:
        return s

    cc = _get_opencc()
    if cc is not None:
        try:
            s = cc.convert(s)
        except Exception:
            s = s.translate(_FALLBACK_CHAR_MAP)
    else:
        s = s.translate(_FALLBACK_CHAR_MAP)

    for src, dst in _TW_NEWS_GLOSSARY:
        if src in s:
            s = s.replace(src, dst)
    return s


def has_opencc() -> bool:
    return _get_opencc() is not None
