"""Visual-novel style emotion & portrait selector for Femme Soule replies."""

import os
import random
import re
from typing import Dict, List, Optional, Tuple

MOOD_TAG_RE = re.compile(r"\[\s*MOOD\s*:\s*([a-zA-Z_]+)\s*\]", flags=re.IGNORECASE)

# 8 iconic Visual Novel expression slots for Femme Soule
MOOD_CATALOG: List[Dict[str, str]] = [
    {"id": "smug", "label": "微醒魅惑 (微笑晃酒)", "emoji": "🍸"},
    {"id": "happy", "label": "開心乾杯 (舉杯甜笑)", "emoji": "🥂"},
    {"id": "tipsy", "label": "微醺臉紅 (托腮撩人)", "emoji": "🍷"},
    {"id": "yandere", "label": "病嬌狂愛 (紅瞳凝視)", "emoji": "🖤"},
    {"id": "drunk", "label": "醉倒撒嬌 (迷糊趴吧台)", "emoji": "💫"},
    {"id": "pout", "label": "鼓臉嬌嗔 (吃醋撒嬌)", "emoji": "💢"},
    {"id": "gentle", "label": "溫柔關心 (暖心遞飲)", "emoji": "🕯️"},
    {"id": "surprise", "label": "驚訝睜眼 (意外好奇)", "emoji": "✨"},
]

VALID_MOODS = {m["id"] for m in MOOD_CATALOG}

_KEYWORD_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("yandere", ("別想走", "別走", "永遠", "留在我身邊", "屬於我", "只看我", "別看別人", "逃不掉", "鎖", "獨佔", "不准", "只有我", "群魔殿永遠")),
    ("drunk", ("好暈", "醉倒", "斷片", "眼花", "喝掛", "搖搖晃晃", "想睡", "趴", "迷糊", "醉了", "站不穩")),
    ("pout", ("醒酒", "討厭", "不嘛", "壞蛋", "哼", "生氣", "吃醋", "才不要", "過分", "不理你", "小氣", "鼓起臉")),
    ("gentle", ("辛苦了", "累了", "沒關係", "抱抱", "休息", "拍拍", "溫柔", "關心", "暖", "加油", "陪著你", "別難過", "放心", "慢慢來")),
    ("surprise", ("咦", "欸", "竟然", "真的嗎", "嚇", "驚訝", "哇", "沒想到", "居然", "怎麼會")),
    ("happy", ("乾杯", "開心", "太好了", "嘻嘻", "歡迎回來", "早安", "晚安", "恭喜", "慶祝", "好耶", "讚")),
    ("tipsy", ("微醺", "臉紅", "好熱", "靠近", "親", "心跳", "害羞", "呼呼", "耳邊", "微甜", "臉頰")),
]


def extract_mood_tag(raw_text: str) -> Tuple[Optional[str], str]:
    """Extract [MOOD:xxx] tag if present and strip all mood tags from text."""
    if not raw_text:
        return None, ""
    found_mood: Optional[str] = None
    for m in MOOD_TAG_RE.finditer(raw_text):
        cand = m.group(1).strip().lower()
        if cand in VALID_MOODS:
            found_mood = cand
    cleaned = MOOD_TAG_RE.sub("", raw_text).strip()
    return found_mood, cleaned


def classify_mood(reply_text: str, tipsiness: float = 20.0, explicit_mood: Optional[str] = None) -> str:
    """Choose the best matching mood ID from explicit LLM tag, text keywords, or tipsiness stage."""
    if explicit_mood and explicit_mood.lower() in VALID_MOODS:
        return explicit_mood.lower()

    txt = reply_text or ""
    for mood_id, keywords in _KEYWORD_RULES:
        if any(kw in txt for kw in keywords):
            return mood_id

    # Fallback smoothly by current tipsiness
    t = float(tipsiness or 0.0)
    if t >= 92:
        return "drunk"
    if t >= 70:
        return "yandere"
    if t >= 35:
        return "tipsy"
    return "smug"


ALLOWED_EXTS = (".gif", ".webp", ".png", ".jpg", ".jpeg")


def list_mood_image_paths(assets_dir: str, mood_id: str) -> List[str]:
    """Return all candidate image files for mood_id (custom overrides + bundled variants)."""
    m = mood_id if mood_id in VALID_MOODS else "smug"
    custom_dir = os.path.join(assets_dir, "custom")
    found: List[str] = []
    for base_dir in (custom_dir, assets_dir):
        if not os.path.isdir(base_dir):
            continue
        try:
            entries = sorted(os.listdir(base_dir))
        except Exception:
            continue
        for fn in entries:
            stem, ext = os.path.splitext(fn)
            if ext.lower() not in ALLOWED_EXTS:
                continue
            if stem == m or stem.startswith(f"{m}_"):
                full = os.path.join(base_dir, fn)
                if os.path.isfile(full):
                    found.append(full)
    return found


def resolve_mood_image_path(
    assets_dir: str,
    mood_id: str,
    exclude_path: Optional[str] = None,
) -> Optional[str]:
    """Randomly pick a matching sticker from mood's multi-sticker pool without immediate repeats."""
    m = mood_id if mood_id in VALID_MOODS else "smug"
    pool = list_mood_image_paths(assets_dir, m)
    if not pool and m != "smug":
        pool = list_mood_image_paths(assets_dir, "smug")
    if not pool:
        return None
    if exclude_path and len(pool) > 1:
        filtered = [p for p in pool if p != exclude_path]
        if filtered:
            pool = filtered
    return random.choice(pool)
