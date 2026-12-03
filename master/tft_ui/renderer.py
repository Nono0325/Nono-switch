# ==============================================================================
#  Rack Master v5.0 - 2.8 吋 (320×240) 方案 D 雙態旗艦介面渲染引擎 (Pillow)
#  畫面架構：
#    - standby  : 沉浸式機櫃前門看板（大字時鐘 + 功耗波形 + 核心溫度 + BTC/UPS + 告警燈）
#    - overview : 極簡 2×2 工控卡片（節點/功耗/量化/AI與資安）+ 底部 4 鍵導覽
#    - nodes    : 叢集節點健康 + Docker 狀態清單
#    - quant    : OKX 量化淨值 / 回撤 / UPS 防災狀態 / 急停鍵
#    - quick    : Stream Deck 風格 3×2 巨型實體熱鍵（零誤觸）
#    - confirm  : 危險操作二次確認對話框
#    - pin_lock : 4 位數觸控安全鎖屏鍵盤
# ==============================================================================

import io
import os
import datetime
from typing import Dict, Any, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

WIDTH = 320
HEIGHT = 240

PALETTES = {
    "dark": {
        "bg": "#09090b",
        "surface": "#141418",
        "surface2": "#1c1c22",
        "border": "#2a2a32",
        "text": "#fafafa",
        "sub": "#a1a1aa",
        "muted": "#71717a",
        "accent": "#38bdf8",
        "green": "#10b981",
        "amber": "#f59e0b",
        "rose": "#f43f5e",
        "indigo": "#818cf8",
        "nav_active": "#27272a",
    },
    "light": {
        "bg": "#fafafa",
        "surface": "#ffffff",
        "surface2": "#f4f4f5",
        "border": "#d4d4d8",
        "text": "#09090b",
        "sub": "#52525b",
        "muted": "#71717a",
        "accent": "#0284c7",
        "green": "#059669",
        "amber": "#d97706",
        "rose": "#e11d48",
        "indigo": "#4f46e5",
        "nav_active": "#e4e4e7",
    },
}

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    r"C:\Windows\Fonts\msjh.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\segoeui.ttf",
]

_FONT_CACHE: Dict[int, Any] = {}


def _get_font(size: int):
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    for path in FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                f = ImageFont.truetype(path, size=size)
                _FONT_CACHE[size] = f
                return f
            except Exception:
                continue
    f = ImageFont.load_default()
    _FONT_CACHE[size] = f
    return f


def _extract_metrics(state: Dict[str, Any]) -> Dict[str, Any]:
    snap = state.get("snapshot") or {}
    nodes = snap.get("nodes") or {}
    online = sum(1 for n in nodes.values() if n.get("online"))
    total = len(nodes)
    temps = []
    for n in nodes.values():
        tv = n.get("cpu_temp") or n.get("temp_c") or (n.get("gpu") or {}).get("temp_c")
        if isinstance(tv, (int, float)) and tv > 0:
            temps.append(float(tv))
    max_temp = round(max(temps), 1) if temps else 0.0
    watts = round(float((snap.get("energy_live") or {}).get("total_watts") or 0), 1)
    qs = snap.get("quant_summary") or {}
    quant_ov = state.get("quant") or {}
    markets = quant_ov.get("markets") or []
    btc_px = next((m.get("last") for m in markets if m.get("inst_id") == "BTC-USDT"), 0)
    btc_chg = next((m.get("change_24h_pct") for m in markets if m.get("inst_id") == "BTC-USDT"), 0)
    ups = state.get("ups") or {}
    lan = state.get("lan") or {}
    return {
        "nodes": nodes,
        "online": online,
        "total": total,
        "max_temp": max_temp,
        "watts": watts,
        "night_active": bool((snap.get("night_mode") or {}).get("active")),
        "alerts_cnt": int(snap.get("active_alerts_count") or 0),
        "equity": float(qs.get("equity_usdt") or 10000.0),
        "ret_pct": float(qs.get("total_return_pct") or 0.0),
        "kill_switch": bool(qs.get("kill_switch_active")),
        "positions": int(qs.get("positions_count") or 0),
        "btc_px": float(btc_px or 0),
        "btc_chg": float(btc_chg or 0),
        "ups_connected": bool(ups.get("connected")),
        "ups_pct": float(ups.get("battery_pct") or 100.0),
        "ups_on_bat": bool(ups.get("on_battery")),
        "lan_unknown": int(lan.get("unknown_count") or 0),
        "version": state.get("version") or "5.0.0",
        "power_wave": state.get("power_wave") or [62, 68, 74, 71, 80, 78, 84, 79, 82, 85],
        "weather_text": state.get("weather_text") or "台北 27°C 晴",
        "toast": state.get("toast") or "",
    }


def get_hit_regions(screen: str) -> List[Tuple[str, Tuple[int, int, int, int]]]:
    """回傳每個畫面對應的觸控熱區 [(action_id, (x1, y1, x2, y2)), ...]"""
    if screen == "standby":
        return [("wake_menu", (0, 0, WIDTH, HEIGHT))]

    if screen == "confirm":
        return [
            ("confirm_cancel", (18, 166, 152, 214)),
            ("confirm_ok", (168, 166, 302, 214)),
        ]

    if screen == "pin_lock":
        regs = []
        keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "C", "0", "OK"]
        for idx, k in enumerate(keys):
            col, row = idx % 3, idx // 3
            x1 = 46 + col * 78
            y1 = 68 + row * 40
            regs.append((f"pin_{k}", (x1, y1, x1 + 70, y1 + 34)))
        return regs

    # 共用底部 4 鍵導覽列 (y: 198..239)
    nav = [
        ("tab_overview", (0, 198, 80, 240)),
        ("tab_nodes", (80, 198, 160, 240)),
        ("tab_quant", (160, 198, 240, 240)),
        ("tab_quick", (240, 198, 320, 240)),
    ]
    if screen == "quick":
        # 方案 B: 6 顆 98×76 巨型觸控熱鍵
        buttons = [
            ("act_night_sleep", (8, 32, 106, 108)),
            ("act_night_wake", (111, 32, 209, 108)),
            ("act_kill_switch", (214, 32, 312, 108)),
            ("act_ha_fan", (8, 114, 106, 190)),
            ("act_backup", (111, 114, 209, 190)),
            ("act_morning", (214, 114, 312, 190)),
        ]
        return buttons + nav

    if screen == "quant":
        return [("act_kill_switch", (168, 140, 310, 186)), ("act_ups_dryrun", (10, 140, 156, 186))] + nav

    if screen == "overview":
        return [("go_standby", (260, 0, 320, 26))] + nav

    return nav


def hit_test(screen: str, x: int, y: int) -> Optional[str]:
    for action_id, (x1, y1, x2, y2) in get_hit_regions(screen):
        if x1 <= x <= x2 and y1 <= y <= y2:
            return action_id
    return None


def _draw_top_bar(d: ImageDraw.ImageDraw, pal: dict, m: dict):
    d.rectangle([0, 0, WIDTH, 25], fill=pal["surface"])
    d.line([0, 25, WIDTH, 25], fill=pal["border"], width=1)
    now_str = datetime.datetime.now().strftime("%H:%M")
    d.text((8, 5), f"RACK MASTER v{m['version'][:3]}", fill=pal["text"], font=_get_font(12))
    dot_col = pal["rose"] if (m["alerts_cnt"] > 0 or m["ups_on_bat"]) else (pal["amber"] if m["lan_unknown"] > 0 else pal["green"])
    d.ellipse([162, 8, 170, 16], fill=dot_col)
    d.text((175, 5), f"{m['watts']:.0f}W  {m['max_temp']:.0f}°C", fill=pal["sub"], font=_get_font(12))
    d.text((274, 5), now_str, fill=pal["text"], font=_get_font(12))


def _draw_bottom_nav(d: ImageDraw.ImageDraw, pal: dict, active_screen: str):
    d.rectangle([0, 198, WIDTH, HEIGHT], fill=pal["surface"])
    d.line([0, 198, WIDTH, 198], fill=pal["border"], width=1)
    tabs = [("overview", "總覽"), ("nodes", "節點"), ("quant", "量化"), ("quick", "快控")]
    f = _get_font(13)
    for idx, (tid, label) in enumerate(tabs):
        x1 = idx * 80
        x2 = x1 + 80
        if tid == active_screen:
            d.rectangle([x1 + 3, 202, x2 - 3, 236], fill=pal["nav_active"], outline=pal["accent"], width=1)
            col = pal["text"]
        else:
            col = pal["sub"]
        d.text((x1 + 26, 211), label, fill=col, font=f)


def render_screen(
    state: Dict[str, Any],
    screen: str = "standby",
    theme: str = "dark",
    confirm_msg: str = "",
    pin_entered: str = "",
) -> Image.Image:
    pal = PALETTES.get(theme, PALETTES["dark"])
    m = _extract_metrics(state)
    img = Image.new("RGB", (WIDTH, HEIGHT), pal["bg"])
    d = ImageDraw.Draw(img)

    if screen == "standby":
        # 方案 C 沉浸式機櫃前門待機看板
        now = datetime.datetime.now()
        wds = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
        d.text((14, 10), now.strftime("%H:%M"), fill=pal["text"], font=_get_font(38))
        d.text((14, 54), f"{now.strftime('%m/%d')} {wds[now.weekday()]} · {m['weather_text']}", fill=pal["sub"], font=_get_font(12))

        # 右上：即時功耗與波形卡片
        d.rounded_rectangle([166, 10, 308, 72], radius=8, fill=pal["surface"], outline=pal["border"])
        d.text((176, 16), f"{m['watts']:.0f} W", fill=pal["accent"], font=_get_font(20))
        d.text((246, 20), f"{m['online']}/{m['total']} 線上", fill=pal["green"], font=_get_font(11))
        wave = m["power_wave"]
        if len(wave) >= 2:
            mn, mx = min(wave), max(wave)
            span = max(1.0, mx - mn)
            pts = [
                (176 + int(i * 122 / (len(wave) - 1)), 65 - int((v - mn) / span * 18))
                for i, v in enumerate(wave)
            ]
            d.line(pts, fill=pal["accent"], width=2)

        # 中排：三顆關鍵硬體卡片 (Xavier / Nano / UPS&安全)
        cards = [
            ("XAVIER GPU", f"{m['max_temp']:.1f}°C", "32K 就緒", pal["green"]),
            ("BTC 行情", f"${m['btc_px']:,.0f}" if m["btc_px"] else "--", f"{m['btc_chg']:+.1f}%", pal["green"] if m["btc_chg"] >= 0 else pal["rose"]),
            ("UPS / 網安", f"{m['ups_pct']:.0f}%" if m["ups_connected"] else "市電", f"陌生:{m['lan_unknown']}", pal["amber"] if m["lan_unknown"] > 0 else pal["accent"]),
        ]
        for i, (t1, v1, sub1, col1) in enumerate(cards):
            x1 = 12 + i * 100
            d.rounded_rectangle([x1, 82, x1 + 94, 168], radius=8, fill=pal["surface"], outline=pal["border"])
            d.text((x1 + 8, 90), t1, fill=pal["muted"], font=_get_font(11))
            d.text((x1 + 8, 110), v1, fill=col1, font=_get_font(16))
            d.text((x1 + 8, 144), sub1, fill=pal["sub"], font=_get_font(11))

        # 底部：量化淨值摘要 + 觸控提示
        d.rounded_rectangle([12, 178, 308, 228], radius=8, fill=pal["surface2"], outline=pal["border"])
        ret_col = pal["green"] if m["ret_pct"] >= 0 else pal["rose"]
        d.text((22, 186), f"量化模擬 {m['equity']:,.0f} U ({m['ret_pct']:+.2f}%)", fill=ret_col, font=_get_font(13))
        d.text((22, 206), "輕觸螢幕任一處進入操控面板 >>", fill=pal["sub"], font=_get_font(11))
        return img

    if screen == "confirm":
        d.rounded_rectangle([10, 22, 310, 222], radius=10, fill=pal["surface"], outline=pal["amber"], width=2)
        d.text((26, 38), "[!] 危險操作二次確認", fill=pal["amber"], font=_get_font(16))
        d.text((26, 76), confirm_msg or "確定要執行此項機櫃控制指令？", fill=pal["text"], font=_get_font(13))
        d.text((26, 110), "為防止誤觸，請點擊下方確認鍵執行。", fill=pal["sub"], font=_get_font(12))
        d.rounded_rectangle([18, 166, 152, 214], radius=8, fill=pal["surface2"], outline=pal["border"])
        d.text((66, 181), "取消", fill=pal["text"], font=_get_font(15))
        d.rounded_rectangle([168, 166, 302, 214], radius=8, fill=pal["rose"])
        d.text((206, 181), "確認執行", fill="#ffffff", font=_get_font(15))
        return img

    if screen == "pin_lock":
        d.text((92, 14), "🔒 輸入 4 碼鎖屏 PIN", fill=pal["text"], font=_get_font(14))
        dots = "● " * len(pin_entered) + "○ " * max(0, 4 - len(pin_entered))
        d.text((116, 40), dots.strip(), fill=pal["accent"], font=_get_font(16))
        keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "C", "0", "OK"]
        for idx, k in enumerate(keys):
            col, row = idx % 3, idx // 3
            x1 = 46 + col * 78
            y1 = 68 + row * 40
            fill = pal["accent"] if k == "OK" else pal["surface"]
            d.rounded_rectangle([x1, y1, x1 + 70, y1 + 34], radius=6, fill=fill, outline=pal["border"])
            d.text((x1 + 26, y1 + 8), k, fill="#ffffff" if k == "OK" else pal["text"], font=_get_font(14))
        return img

    # 操控模式共用頂部與底部列
    _draw_top_bar(d, pal, m)
    _draw_bottom_nav(d, pal, screen)

    if screen == "overview":
        boxes = [
            ("節點在線", f"{m['online']} / {m['total']}", f"最高溫 {m['max_temp']:.1f}°C", pal["green"]),
            ("整櫃功耗", f"{m['watts']:.0f} W", f"夜間模式：{'開' if m['night_active'] else '關'}", pal["accent"]),
            ("量化模擬", f"{m['equity']:,.0f} U", f"累計 {m['ret_pct']:+.2f}%", pal["green"] if m["ret_pct"] >= 0 else pal["rose"]),
            ("網安 / UPS", f"陌生 {m['lan_unknown']} 台", f"UPS {m['ups_pct']:.0f}% · 告警 {m['alerts_cnt']}", pal["amber"] if m["lan_unknown"] > 0 else pal["indigo"]),
        ]
        for idx, (title, val, sub, col) in enumerate(boxes):
            col_i, row_i = idx % 2, idx // 2
            x1 = 8 + col_i * 155
            y1 = 33 + row_i * 80
            d.rounded_rectangle([x1, y1, x1 + 149, y1 + 74], radius=8, fill=pal["surface"], outline=pal["border"])
            d.text((x1 + 10, y1 + 8), title, fill=pal["muted"], font=_get_font(11))
            d.text((x1 + 10, y1 + 26), val, fill=col, font=_get_font(18))
            d.text((x1 + 10, y1 + 52), sub, fill=pal["sub"], font=_get_font(11))

    elif screen == "nodes":
        y = 33
        for nid, nd in list(m["nodes"].items())[:4]:
            online = bool(nd.get("online"))
            name = (nd.get("name") or nid)[:16]
            cpu = nd.get("cpu_usage", 0)
            temp = nd.get("cpu_temp") or nd.get("temp_c") or 0
            d.rounded_rectangle([8, y, 312, y + 36], radius=6, fill=pal["surface"], outline=pal["border"])
            d.ellipse([16, y + 13, 24, y + 21], fill=pal["green"] if online else pal["rose"])
            d.text((30, y + 9), name, fill=pal["text"], font=_get_font(12))
            d.text((196, y + 9), f"CPU {cpu}%  {temp}°C", fill=pal["sub"], font=_get_font(11))
            y += 40

    elif screen == "quant":
        d.rounded_rectangle([8, 33, 312, 132], radius=8, fill=pal["surface"], outline=pal["border"])
        d.text((18, 42), "OKX 自我學習量化模擬 & UPS 防災", fill=pal["sub"], font=_get_font(12))
        d.text((18, 64), f"{m['equity']:,.2f} USDT", fill=pal["text"], font=_get_font(22))
        d.text((18, 96), f"報酬 {m['ret_pct']:+.2f}% · 持倉 {m['positions']} 筆 · 急停: {'已鎖定' if m['kill_switch'] else '待命'}", fill=pal["green"] if not m["kill_switch"] else pal["rose"], font=_get_font(11))
        d.rounded_rectangle([10, 140, 156, 186], radius=8, fill=pal["surface2"], outline=pal["border"])
        d.text((28, 155), "UPS 關機演練", fill=pal["text"], font=_get_font(13))
        d.rounded_rectangle([168, 140, 310, 186], radius=8, fill=pal["rose"])
        d.text((194, 155), "量化緊急急停", fill="#ffffff", font=_get_font(13))

    elif screen == "quick":
        # 方案 B: Stream Deck 風格 3×2 巨型防誤觸熱鍵
        tiles = [
            ((8, 32, 106, 108), "夜間休眠", "省電模式", pal["indigo"]),
            ((111, 32, 209, 108), "全櫃喚醒", "WoL+GPIO", pal["green"]),
            ((214, 32, 312, 108), "量化急停", "KillSwitch", pal["rose"]),
            ((8, 114, 106, 190), "HA 排風扇", "智慧切換", pal["accent"]),
            ((111, 114, 209, 190), "加密備份", "AES-256", pal["amber"]),
            ((214, 114, 312, 190), "綜合晨報", "一鍵推播", pal["surface2"]),
        ]
        for (x1, y1, x2, y2), label, sub, col in tiles:
            d.rounded_rectangle([x1, y1, x2, y2], radius=8, fill=pal["surface"], outline=col, width=2)
            d.text((x1 + 14, y1 + 18), label, fill=pal["text"], font=_get_font(15))
            d.text((x1 + 14, y1 + 46), sub, fill=col if col != pal["surface2"] else pal["sub"], font=_get_font(11))

    if m["toast"]:
        d.rounded_rectangle([18, 168, 302, 194], radius=6, fill=pal["accent"])
        d.text((26, 174), m["toast"][:26], fill="#ffffff", font=_get_font(12))

    return img


def render_screen_png_bytes(state: Dict[str, Any], screen: str = "standby", theme: str = "dark") -> bytes:
    img = render_screen(state, screen=screen, theme=theme)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
