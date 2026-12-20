# ==============================================================================
#  Rack Master v5.1 - 2.8 吋 (320×240) 方案 D 全套擴充渲染引擎 (P0+P1+P2)
#  畫面架構：
#    - standby      : 4 風格可切換待機看板 (綜合/翻頁鐘/量化行情/波形牆) + 防殘影微移 + 任務進度條
#    - overview     : 極簡 2×2 工控卡片 (節點/功耗電費/量化/RTX4070或UPS) + 底部 4 鍵導覽
#    - nodes        : 叢集節點清單 (可點擊任一節點進入詳情；彈性電腦離線顯示灰色待命)
#    - node_detail  : 單一節點詳情 (CPU/RAM/GPU/VRAM/溫度 + 一鍵 WoL 喚醒)
#    - quant        : OKX 量化淨值 / 回撤 / UPS 防災狀態 / 急停鍵
#    - quick        : Stream Deck 第 1 頁 3×2 巨型熱鍵 + [2/2 >]
#    - quick2       : Stream Deck 第 2 頁 (RTX4070 併入/WoL、重啟 OpenClaw/WebUI、區網掃描、QR、設定)
#    - settings     : 主題深淺切換、4 段手動亮度、待機風格切換、啟動 4 點觸控校準
#    - calibrate    : 4 角落十字準星互動校準畫面
#    - qr           : 機櫃前掃碼直連頁 (Rack Master / Open WebUI QR Code)
#    - alert_banner : 關鍵告警彈窗 (一鍵已讀消音 / 靜音 1 小時)
#    - confirm      : 危險操作二次確認對話框
#    - pin_lock     : 4 位數觸控安全鎖屏鍵盤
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

STANDBY_STYLE_NAMES = ["綜合看板", "巨字翻頁鐘", "量化行情", "算力波形"]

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
    # 常駐節點與彈性節點分開計算，彈性電腦關機不影響紅綠燈
    perm_nodes = [n for n in nodes.values() if not n.get("ephemeral")]
    online = sum(1 for n in perm_nodes if n.get("online"))
    total = len(perm_nodes) if perm_nodes else len(nodes)
    temps = []
    for n in nodes.values():
        tv = n.get("cpu_temp") or n.get("temp_c") or (n.get("gpu") or {}).get("temp_c")
        if isinstance(tv, (int, float)) and tv > 0:
            temps.append(float(tv))
    max_temp = round(max(temps), 1) if temps else 0.0
    elive = snap.get("energy_live") or {}
    watts = round(float(elive.get("total_watts") or 0), 1)
    monthly_ntd = int(round(watts * 24 * 30 / 1000.0 * 3.5)) if watts > 0 else 0

    qs = snap.get("quant_summary") or {}
    quant_ov = state.get("quant") or {}
    markets = quant_ov.get("markets") or []
    btc_px = next((m.get("last") for m in markets if m.get("inst_id") == "BTC-USDT"), 0)
    btc_chg = next((m.get("change_24h_pct") for m in markets if m.get("inst_id") == "BTC-USDT"), 0)
    eth_px = next((m.get("last") for m in markets if m.get("inst_id") == "ETH-USDT"), 0)
    eth_chg = next((m.get("change_24h_pct") for m in markets if m.get("inst_id") == "ETH-USDT"), 0)

    ups = state.get("ups") or {}
    lan = state.get("lan") or {}
    alerts_cnt = int(snap.get("unread_alerts_count") or 0)
    night_active = bool((snap.get("night_mode") or {}).get("active", False))
    storage_ha = snap.get("storage_ha") or {}
    sd_failover = storage_ha.get("boot_media") == "sd_failover"

    # 彈性電腦算力池 (RTX 4070)
    cpool = state.get("compute_pool") or {}
    pc_list = cpool.get("elastic_pc_nodes") or []
    pc_node = pc_list[0] if pc_list else None

    # 進行中任務 / 模型下載進度條 (P1-2)
    active_task = None
    if pc_node and (pc_node.get("pull_job") or {}).get("active"):
        pj = pc_node["pull_job"]
        active_task = {"title": f"下載 {pj.get('model', '')}", "pct": int(pj.get("percent", 0))}
    else:
        cq = state.get("compute_queue") or {}
        aj = cq.get("active_job")
        if aj:
            active_task = {"title": str(aj.get("title", "AI 任務"))[:16], "pct": int(aj.get("progress_pct", 10))}

    alerts_recent = state.get("alerts_recent") or []
    unread_alert = next((a for a in alerts_recent if not a.get("acknowledged")), None)

    return {
        "online": online,
        "total": total,
        "max_temp": max_temp,
        "watts": watts,
        "monthly_ntd": monthly_ntd,
        "equity": float(qs.get("equity_usdt") or 10000.0),
        "ret_pct": float(qs.get("total_return_pct") or 0.0),
        "positions": int(qs.get("positions_count") or qs.get("open_positions") or 0),
        "kill_switch": bool(qs.get("kill_switch_active") or qs.get("kill_switch") or False),
        "okx_eq_usd": qs.get("okx_total_eq_usd"),
        "okx_delta_usd": float(qs.get("okx_daily_delta_usd") or 0.0),
        "okx_verdict": qs.get("okx_verdict") or "持平",
        "okx_ip_err": bool((qs.get("okx_sync_error") or {}).get("is_ip_whitelist")),
        "okx_new_ip": str((qs.get("okx_sync_error") or {}).get("detected_ip") or ""),
        "btc_px": float(btc_px or 0),
        "btc_chg": float(btc_chg or 0),
        "eth_px": float(eth_px or 0),
        "eth_chg": float(eth_chg or 0),
        "ups_connected": bool(ups.get("connected")),
        "ups_pct": float(ups.get("battery_charge_pct") or 100),
        "ups_on_bat": bool(ups.get("on_battery")),
        "lan_unknown": int(lan.get("unknown_count") or 0),
        "alerts_cnt": alerts_cnt,
        "night_active": night_active,
        "sd_failover": sd_failover,
        "version": state.get("version") or "5.1.0",
        "nodes": nodes,
        "pc_node": pc_node,
        "active_task": active_task,
        "unread_alert": unread_alert,
        "watchdog_open": state.get("watchdog_open"),
        "power_wave": state.get("power_wave") or [68, 72, 71, 75, 74, 77, 73, 74, 76, watts or 74],
        "weather_text": state.get("weather_text") or "台北 26°C 晴",
        "toast": state.get("toast") or "",
        "standby_style": int(state.get("standby_style") or 0) % len(STANDBY_STYLE_NAMES),
        "brightness": int(state.get("brightness") or 100),
        "qr_target": int(state.get("qr_target") or 0),
    }


def get_hit_regions(screen: str) -> List[Tuple[str, Tuple[int, int, int, int]]]:
    """回傳每個畫面對應的觸控熱區 [(action_id, (x1, y1, x2, y2)), ...]"""
    if screen == "standby":
        return [
            ("cycle_standby_style", (0, 0, 155, 76)),
            ("wake_menu", (0, 0, WIDTH, HEIGHT)),
        ]

    if screen == "confirm":
        return [
            ("confirm_cancel", (18, 166, 152, 214)),
            ("confirm_ok", (168, 166, 302, 214)),
        ]

    if screen == "alert_banner":
        return [
            ("alert_ai_heal", (12, 168, 118, 216)),
            ("alert_ack", (124, 168, 212, 216)),
            ("alert_silence", (218, 168, 308, 216)),
        ]

    if screen == "calibrate":
        return [("cal_tap", (0, 0, WIDTH, HEIGHT))]

    if screen == "pin_lock":
        regs = []
        keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "C", "0", "OK"]
        for idx, k in enumerate(keys):
            col, row = idx % 3, idx // 3
            x1 = 46 + col * 78
            y1 = 68 + row * 40
            regs.append((f"pin_{k}", (x1, y1, x1 + 70, y1 + 34)))
        return regs

    if screen == "node_detail":
        return [
            ("act_node_wol", (14, 176, 154, 224)),
            ("tab_nodes", (166, 176, 306, 224)),
        ]

    if screen == "qr":
        return [
            ("qr_switch", (14, 184, 154, 226)),
            ("tab_quick2", (166, 184, 306, 226)),
        ]

    if screen == "settings":
        return [
            ("set_theme_toggle", (12, 38, 154, 84)),
            ("set_standby_style", (166, 38, 308, 84)),
            ("set_bright_15", (12, 98, 82, 136)),
            ("set_bright_50", (88, 98, 158, 136)),
            ("set_bright_80", (164, 98, 234, 136)),
            ("set_bright_100", (240, 98, 308, 136)),
            ("start_calibrate", (12, 152, 186, 194)),
            ("tab_quick2", (196, 152, 308, 194)),
            ("tab_overview", (0, 198, 80, 240)),
            ("tab_nodes", (80, 198, 160, 240)),
            ("tab_quant", (160, 198, 240, 240)),
            ("tab_quick", (240, 198, 320, 240)),
        ]

    nav = [
        ("tab_overview", (0, 198, 80, 240)),
        ("tab_nodes", (80, 198, 160, 240)),
        ("tab_quant", (160, 198, 240, 240)),
        ("tab_quick", (240, 198, 320, 240)),
    ]

    if screen == "nodes":
        rows = [(f"node_row_{i}", (8, 33 + i * 40, 312, 33 + i * 40 + 36)) for i in range(4)]
        return rows + nav

    if screen == "quick":
        buttons = [
            ("tab_quick2", (254, 0, 320, 26)),
            ("act_night_sleep", (8, 32, 106, 108)),
            ("act_night_wake", (111, 32, 209, 108)),
            ("act_kill_switch", (214, 32, 312, 108)),
            ("act_ha_fan", (8, 114, 106, 190)),
            ("act_backup", (111, 114, 209, 190)),
            ("act_morning", (214, 114, 312, 190)),
        ]
        return buttons + nav

    if screen == "quick2":
        buttons = [
            ("tab_quick", (254, 0, 320, 26)),
            ("act_pc_toggle_or_wol", (8, 32, 106, 108)),
            ("act_restart_openclaw", (111, 32, 209, 108)),
            ("act_restart_webui", (214, 32, 312, 108)),
            ("act_scan_lan", (8, 114, 106, 190)),
            ("open_qr", (111, 114, 209, 190)),
            ("open_settings", (214, 114, 312, 190)),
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


def _draw_top_bar(d: ImageDraw.ImageDraw, pal: dict, m: dict, right_badge: str = ""):
    is_sd_fo = bool(m.get("sd_failover"))
    bar_bg = "#7f1d1d" if is_sd_fo else pal["surface"]
    d.rectangle([0, 0, WIDTH, 25], fill=bar_bg)
    d.line([0, 25, WIDTH, 25], fill=pal["rose"] if is_sd_fo else pal["border"], width=1)
    now_str = datetime.datetime.now().strftime("%H:%M")
    if is_sd_fo:
        d.text((8, 5), "SD FAILOVER MODE", fill="#fef08a", font=_get_font(12))
        dot_col = pal["rose"]
    else:
        d.text((8, 5), f"RACK MASTER v{m['version'][:3]}", fill=pal["text"], font=_get_font(12))
        dot_col = pal["rose"] if (m["alerts_cnt"] > 0 or m["ups_on_bat"]) else (pal["amber"] if m["lan_unknown"] > 0 else pal["green"])
    d.ellipse([156, 8, 164, 16], fill=dot_col)
    d.text((169, 5), f"{m['watts']:.0f}W {m['max_temp']:.0f}°C", fill="#fecdd3" if is_sd_fo else pal["sub"], font=_get_font(12))
    if right_badge:
        d.rounded_rectangle([258, 3, 314, 22], radius=4, fill=pal["nav_active"], outline=pal["accent"])
        d.text((266, 5), right_badge, fill=pal["text"], font=_get_font(11))
    else:
        d.text((274, 5), now_str, fill="#ffffff" if is_sd_fo else pal["text"], font=_get_font(12))


def _draw_bottom_nav(d: ImageDraw.ImageDraw, pal: dict, active_screen: str):
    d.rectangle([0, 198, WIDTH, HEIGHT], fill=pal["surface"])
    d.line([0, 198, WIDTH, 198], fill=pal["border"], width=1)
    norm = "quick" if active_screen in ("quick", "quick2", "settings", "qr") else ("nodes" if active_screen == "node_detail" else active_screen)
    tabs = [("overview", "總覽"), ("nodes", "節點"), ("quant", "量化"), ("quick", "快控")]
    f = _get_font(13)
    for idx, (tid, label) in enumerate(tabs):
        x1 = idx * 80
        x2 = x1 + 80
        if tid == norm:
            d.rectangle([x1 + 3, 202, x2 - 3, 236], fill=pal["nav_active"], outline=pal["accent"], width=1)
            col = pal["text"]
        else:
            col = pal["sub"]
        d.text((x1 + 26, 211), label, fill=col, font=f)


def _draw_task_bar(d: ImageDraw.ImageDraw, pal: dict, task: dict, y: int = 204):
    pct = max(0, min(100, int(task.get("pct") or 0)))
    d.rounded_rectangle([12, y, 308, y + 26], radius=6, fill=pal["surface2"], outline=pal["accent"])
    fill_w = max(8, int(292 * pct / 100.0))
    d.rounded_rectangle([14, y + 2, 14 + fill_w, y + 24], radius=5, fill=pal["indigo"])
    d.text((22, y + 6), f"{task.get('title', '任務進行中')}  {pct}%", fill="#ffffff", font=_get_font(12))


def _draw_qr_matrix(d: ImageDraw.ImageDraw, url: str, x0: int, y0: int, box_px: int = 124):
    d.rectangle([x0 - 4, y0 - 4, x0 + box_px + 4, y0 + box_px + 4], fill="#ffffff")
    try:
        import qrcode
        qr = qrcode.QRCode(border=1, box_size=1)
        qr.add_data(url)
        qr.make(fit=True)
        mat = qr.get_matrix()
        n = len(mat)
        cell = max(2, box_px // n)
        off = (box_px - cell * n) // 2
        for r, row in enumerate(mat):
            for c, val in enumerate(row):
                if val:
                    px = x0 + off + c * cell
                    py = y0 + off + r * cell
                    d.rectangle([px, py, px + cell - 1, py + cell - 1], fill="#000000")
        return True
    except Exception:
        # 找不到 qrcode 套件時繪製定位框與提示，維持畫面整潔
        d.rectangle([x0 + 6, y0 + 6, x0 + 36, y0 + 36], outline="#000000", width=4)
        d.rectangle([x0 + box_px - 36, y0 + 6, x0 + box_px - 6, y0 + 36], outline="#000000", width=4)
        d.rectangle([x0 + 6, y0 + box_px - 36, x0 + 36, y0 + box_px - 6], outline="#000000", width=4)
        d.text((x0 + 26, y0 + 54), "QR READY", fill="#000000", font=_get_font(13))
        return False


def render_screen(
    state: Dict[str, Any],
    screen: str = "standby",
    theme: str = "dark",
    confirm_msg: str = "",
    pin_entered: str = "",
    selected_node_id: str = "",
    cal_step: int = 0,
) -> Image.Image:
    pal = PALETTES.get(theme, PALETTES["dark"])
    m = _extract_metrics(state)
    img = Image.new("RGB", (WIDTH, HEIGHT), pal["bg"])
    d = ImageDraw.Draw(img)

    # P2-2: 待機防殘影每 5 分鐘微幅位移 (-2..+2 px)
    now = datetime.datetime.now()
    shifts = [(0, 0), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0)]
    sx, sy = shifts[(now.minute // 5) % len(shifts)] if screen == "standby" else (0, 0)

    if screen == "standby":
        wds = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]
        style = m["standby_style"]

        if style == 1:
            # 風格 2: 極簡巨字翻頁鐘
            d.rounded_rectangle([14 + sx, 18 + sy, 306 + sx, 146 + sy], radius=12, fill=pal["surface"], outline=pal["border"])
            d.text((46 + sx, 28 + sy), now.strftime("%H:%M"), fill=pal["text"], font=_get_font(76))
            d.text((28 + sx, 118 + sy), f"{now.strftime('%Y/%m/%d')} {wds[now.weekday()]} · {m['weather_text']}", fill=pal["sub"], font=_get_font(12))
            d.rounded_rectangle([14 + sx, 158 + sy, 306 + sx, 200 + sy], radius=8, fill=pal["surface2"], outline=pal["border"])
            pc = m["pc_node"]
            pc_txt = "RTX4070 併入中" if (pc and pc.get("compute_pool_active")) else f"常駐 {m['online']}/{m['total']} 線上"
            d.text((24 + sx, 171 + sy), f"{m['watts']:.0f}W (約${m['monthly_ntd']}/月) · {pc_txt}", fill=pal["accent"], font=_get_font(13))
            d.text((22, 212), "點時鐘切換風格 · 點下方進操控 >>", fill=pal["muted"], font=_get_font(11))
            if m["active_task"]:
                _draw_task_bar(d, pal, m["active_task"], y=206)
            return img

        if style == 2:
            # 風格 3: 量化與加密微型看板
            d.text((14 + sx, 10 + sy), now.strftime("%H:%M"), fill=pal["text"], font=_get_font(22))
            d.text((92 + sx, 14 + sy), "量化與加密行情看板", fill=pal["sub"], font=_get_font(13))
            d.rounded_rectangle([12, 42, 156, 126], radius=8, fill=pal["surface"], outline=pal["border"])
            d.text((22, 50), "BTC / USDT", fill=pal["muted"], font=_get_font(11))
            d.text((22, 70), f"${m['btc_px']:,.0f}" if m["btc_px"] else "--", fill=pal["green"] if m["btc_chg"] >= 0 else pal["rose"], font=_get_font(18))
            d.text((22, 100), f"24h {m['btc_chg']:+.2f}%", fill=pal["sub"], font=_get_font(12))
            d.rounded_rectangle([164, 42, 308, 126], radius=8, fill=pal["surface"], outline=pal["border"])
            d.text((174, 50), "ETH / USDT", fill=pal["muted"], font=_get_font(11))
            d.text((174, 70), f"${m['eth_px']:,.0f}" if m["eth_px"] else "--", fill=pal["green"] if m["eth_chg"] >= 0 else pal["rose"], font=_get_font(18))
            d.text((174, 100), f"24h {m['eth_chg']:+.2f}%", fill=pal["sub"], font=_get_font(12))
            d.rounded_rectangle([12, 136, 308, 198], radius=8, fill=pal["surface2"], outline=pal["rose"] if m["okx_ip_err"] else pal["border"])
            if m["okx_ip_err"]:
                d.text((22, 146), f"OKX IP 變更: {m['okx_new_ip'] or '50110'}", fill=pal["amber"], font=_get_font(15))
                d.text((22, 172), "白名單阻擋中 · 請更新 OKX API 白名單", fill=pal["rose"], font=_get_font(12))
            elif m["okx_eq_usd"] is not None:
                okx_col = pal["green"] if m["okx_delta_usd"] > 0 else (pal["rose"] if m["okx_delta_usd"] < 0 else pal["accent"])
                d.text((22, 146), f"OKX 真實資產  ${float(m['okx_eq_usd']):,.2f} USD", fill=pal["text"], font=_get_font(16))
                d.text((22, 172), f"今日{m['okx_verdict']} {m['okx_delta_usd']:+.2f} · NVMe SSD {'異常' if m['sd_failover'] else '正常'}", fill=okx_col, font=_get_font(12))
            else:
                d.text((22, 146), f"模擬總淨值  {m['equity']:,.2f} USDT", fill=pal["text"], font=_get_font(16))
                d.text((22, 172), f"累計報酬 {m['ret_pct']:+.2f}% · 持倉 {m['positions']} 筆 · 風控正常", fill=pal["green"] if m["ret_pct"] >= 0 else pal["rose"], font=_get_font(12))
            d.text((22, 212), "點左上切換風格 · 點下方進操控 >>", fill=pal["muted"], font=_get_font(11))
            return img

        if style == 3:
            # 風格 4: 算力與功耗波形牆
            d.text((14 + sx, 10 + sy), now.strftime("%H:%M"), fill=pal["text"], font=_get_font(22))
            d.text((92 + sx, 14 + sy), f"算力功耗牆 · {m['watts']:.0f}W", fill=pal["accent"], font=_get_font(13))
            d.rounded_rectangle([12, 42, 308, 148], radius=8, fill=pal["surface"], outline=pal["border"])
            wave = m["power_wave"]
            if len(wave) >= 2:
                mn, mx = min(wave), max(wave)
                span = max(1.0, mx - mn)
                pts = [(22 + int(i * 274 / (len(wave) - 1)), 134 - int((v - mn) / span * 72)) for i, v in enumerate(wave)]
                d.line(pts, fill=pal["accent"], width=3)
            d.text((22, 50), f"整櫃功耗曲線 (約 NT${m['monthly_ntd']}/月)", fill=pal["sub"], font=_get_font(11))
            pc = m["pc_node"]
            gpu = (pc or {}).get("gpu") or {}
            pc_line = f"RTX4070: {gpu.get('util_pct', 0):.0f}% · {gpu.get('vram_used_mb', 0)}/{gpu.get('vram_total_mb', 0)}MB · {gpu.get('temp_c', 0):.0f}°C" if (pc and pc.get("online")) else "彈性電腦節點：休眠待命 (不告警)"
            d.rounded_rectangle([12, 158, 308, 198], radius=8, fill=pal["surface2"], outline=pal["border"])
            d.text((20, 171), pc_line[:34], fill=pal["green"] if (pc and pc.get("compute_pool_active")) else pal["sub"], font=_get_font(12))
            d.text((22, 212), "點左上切換風格 · 點下方進操控 >>", fill=pal["muted"], font=_get_font(11))
            return img

        # 預設風格 0: 經典綜合看板 (含真實天氣 + 彈性 RTX 4070 狀態 + 進度條)
        d.text((14 + sx, 10 + sy), now.strftime("%H:%M"), fill=pal["text"], font=_get_font(38))
        d.text((14 + sx, 54 + sy), f"{now.strftime('%m/%d')} {wds[now.weekday()]} · {m['weather_text']}"[:22], fill=pal["sub"], font=_get_font(11))

        d.rounded_rectangle([166 + sx, 10 + sy, 308 + sx, 72 + sy], radius=8, fill=pal["surface"], outline=pal["border"])
        d.text((176 + sx, 16 + sy), f"{m['watts']:.0f} W", fill=pal["accent"], font=_get_font(20))
        d.text((246 + sx, 20 + sy), f"{m['online']}/{m['total']} 線上", fill=pal["green"], font=_get_font(11))
        wave = m["power_wave"]
        if len(wave) >= 2:
            mn, mx = min(wave), max(wave)
            span = max(1.0, mx - mn)
            pts = [(176 + sx + int(i * 122 / (len(wave) - 1)), 65 + sy - int((v - mn) / span * 18)) for i, v in enumerate(wave)]
            d.line(pts, fill=pal["accent"], width=2)

        pc = m["pc_node"]
        if pc and pc.get("online"):
            gpu = pc.get("gpu") or {}
            c1_title = "RTX 4070"
            c1_val = f"{gpu.get('temp_c', m['max_temp']):.0f}°C"
            c1_sub = "算力已併入" if pc.get("compute_pool_active") else "本機獨佔"
            c1_col = pal["green"] if pc.get("compute_pool_active") else pal["indigo"]
        else:
            c1_title = "XAVIER GPU"
            c1_val = f"{m['max_temp']:.1f}°C"
            c1_sub = "32K 常駐"
            c1_col = pal["green"]

        cards = [
            (c1_title, c1_val, c1_sub, c1_col),
            ("BTC 行情", f"${m['btc_px']:,.0f}" if m["btc_px"] else "--", f"{m['btc_chg']:+.1f}%", pal["green"] if m["btc_chg"] >= 0 else pal["rose"]),
            ("UPS / 網安", f"{m['ups_pct']:.0f}%" if m["ups_connected"] else "市電", f"陌生:{m['lan_unknown']}", pal["amber"] if m["lan_unknown"] > 0 else pal["accent"]),
        ]
        for i, (t1, v1, sub1, col1) in enumerate(cards):
            x1 = 12 + sx + i * 100
            d.rounded_rectangle([x1, 82 + sy, x1 + 94, 168 + sy], radius=8, fill=pal["surface"], outline=pal["border"])
            d.text((x1 + 8, 90 + sy), t1, fill=pal["muted"], font=_get_font(11))
            d.text((x1 + 8, 110 + sy), v1, fill=col1, font=_get_font(16))
            d.text((x1 + 8, 144 + sy), sub1, fill=pal["sub"], font=_get_font(11))

        if m["active_task"]:
            _draw_task_bar(d, pal, m["active_task"], y=184)
            d.text((22, 216), "輕觸螢幕進入操控面板 >>", fill=pal["muted"], font=_get_font(11))
        else:
            bar_outline = pal["rose"] if (m["sd_failover"] or m["okx_ip_err"]) else pal["border"]
            d.rounded_rectangle([12, 178, 308, 228], radius=8, fill=pal["surface2"], outline=bar_outline, width=2 if (m["sd_failover"] or m["okx_ip_err"]) else 1)
            if m["sd_failover"]:
                d.text((22, 186), "🚨 備援 SD 運行中！請檢查主 NVMe SSD", fill=pal["rose"], font=_get_font(12))
                d.text((22, 206), f"整櫃 {m['watts']:.0f}W · 輕觸進入容災控台 >>", fill=pal["amber"], font=_get_font(11))
            elif m["okx_ip_err"]:
                d.text((22, 186), f"⚠️ OKX IP 變更 {m['okx_new_ip'] or '50110'} (白名單攔截)", fill=pal["amber"], font=_get_font(12))
                d.text((22, 206), f"NVMe SSD 正常 · 月估${m['monthly_ntd']} · 輕觸操控 >>", fill=pal["sub"], font=_get_font(11))
            elif m["okx_eq_usd"] is not None:
                okx_col = pal["green"] if m["okx_delta_usd"] > 0 else (pal["rose"] if m["okx_delta_usd"] < 0 else pal["accent"])
                d.text((22, 186), f"OKX ${float(m['okx_eq_usd']):,.2f} ({m['okx_verdict']}) · SSD OK · 月估${m['monthly_ntd']}", fill=okx_col, font=_get_font(12))
                d.text((22, 206), "點時鐘換風格 · 輕觸任一處進操控 >>", fill=pal["sub"], font=_get_font(11))
            else:
                ret_col = pal["green"] if m["ret_pct"] >= 0 else pal["rose"]
                d.text((22, 186), f"量化模擬 {m['equity']:,.0f} U ({m['ret_pct']:+.2f}%) · 月估${m['monthly_ntd']}", fill=ret_col, font=_get_font(12))
                d.text((22, 206), "點時鐘換風格 · 輕觸任一處進操控 >>", fill=pal["sub"], font=_get_font(11))
        return img

    if screen == "alert_banner":
        wd = m.get("watchdog_open")
        if wd:
            al = {
                "title": f"AI守護: {wd.get('target_name', '服務異常')}",
                "message": f"{wd.get('error_detail', '')} ({wd.get('recommended_action', 'alert_only')})",
                "severity": wd.get("severity") or "critical",
            }
        else:
            al = m["unread_alert"] or {"title": "機櫃系統告警", "message": "請檢視系統狀態並確認是否需處置", "severity": "warning"}
        sev_col = pal["rose"] if al.get("severity") == "critical" else pal["amber"]
        d.rounded_rectangle([10, 14, 310, 226], radius=10, fill=pal["surface"], outline=sev_col, width=3)
        d.text((24, 28), "[!] 機櫃 AI 異常告警通知" if wd else "[!] 機櫃即時告警通知", fill=sev_col, font=_get_font(15))
        d.text((24, 60), str(al.get("title", ""))[:24], fill=pal["text"], font=_get_font(14))
        msg = str(al.get("message", ""))
        d.text((24, 90), msg[:26], fill=pal["sub"], font=_get_font(12))
        if len(msg) > 26:
            d.text((24, 112), msg[26:52], fill=pal["sub"], font=_get_font(12))
        if wd:
            d.text((24, 138), "點下方 [AI 修復] 立即執行安全白名單修復", fill=pal["accent"], font=_get_font(11))
        d.rounded_rectangle([12, 168, 118, 216], radius=8, fill=pal["indigo"])
        d.text((26, 184), "AI 修復", fill="#ffffff", font=_get_font(14))
        d.rounded_rectangle([124, 168, 212, 216], radius=8, fill=pal["green"])
        d.text((146, 184), "已讀", fill="#ffffff", font=_get_font(14))
        d.rounded_rectangle([218, 168, 308, 216], radius=8, fill=pal["surface2"], outline=pal["border"])
        d.text((232, 184), "靜音1h", fill=pal["text"], font=_get_font(13))
        return img

    if screen == "calibrate":
        corners = [(24, 24, "左上角"), (WIDTH - 24, 24, "右上角"), (WIDTH - 24, HEIGHT - 24, "右下角"), (24, HEIGHT - 24, "左下角")]
        idx = max(0, min(3, cal_step))
        cx, cy, label = corners[idx]
        d.line([cx - 14, cy, cx + 14, cy], fill=pal["accent"], width=2)
        d.line([cx, cy - 14, cx, cy + 14], fill=pal["accent"], width=2)
        d.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], outline=pal["rose"], width=2)
        d.text((66, 92), f"4 點觸控精準校準 ({idx + 1}/4)", fill=pal["text"], font=_get_font(15))
        d.text((66, 122), f"請輕點螢幕【{label}】十字準星", fill=pal["accent"], font=_get_font(13))
        return img

    if screen == "confirm":
        d.rounded_rectangle([10, 22, 310, 222], radius=10, fill=pal["surface"], outline=pal["amber"], width=2)
        d.text((26, 38), "[!] 危險操作二次確認", fill=pal["amber"], font=_get_font(16))
        d.text((26, 76), (confirm_msg or "確定要執行此項機櫃控制指令？")[:24], fill=pal["text"], font=_get_font(13))
        d.text((26, 110), "為防止誤觸，請點擊下方確認鍵執行。", fill=pal["sub"], font=_get_font(12))
        d.rounded_rectangle([18, 166, 152, 214], radius=8, fill=pal["surface2"], outline=pal["border"])
        d.text((66, 181), "取消", fill=pal["text"], font=_get_font(15))
        d.rounded_rectangle([168, 166, 302, 214], radius=8, fill=pal["rose"])
        d.text((206, 181), "確認執行", fill="#ffffff", font=_get_font(15))
        return img

    if screen == "pin_lock":
        d.text((88, 14), "輸入 4 碼安全鎖屏 PIN", fill=pal["text"], font=_get_font(14))
        dots = "* " * len(pin_entered) + "- " * max(0, 4 - len(pin_entered))
        d.text((120, 40), dots.strip(), fill=pal["accent"], font=_get_font(18))
        keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "C", "0", "OK"]
        for idx, k in enumerate(keys):
            col, row = idx % 3, idx // 3
            x1 = 46 + col * 78
            y1 = 68 + row * 40
            fill = pal["accent"] if k == "OK" else pal["surface"]
            d.rounded_rectangle([x1, y1, x1 + 70, y1 + 34], radius=6, fill=fill, outline=pal["border"])
            d.text((x1 + 26, y1 + 8), k, fill="#ffffff" if k == "OK" else pal["text"], font=_get_font(14))
        return img

    if screen == "node_detail":
        _draw_top_bar(d, pal, m)
        nd = m["nodes"].get(selected_node_id) or (list(m["nodes"].values())[0] if m["nodes"] else {})
        online = bool(nd.get("online"))
        eph = bool(nd.get("ephemeral"))
        st_txt = "在線運作中" if online else ("休眠待命 (彈性節點)" if eph else "離線")
        st_col = pal["green"] if online else (pal["sub"] if eph else pal["rose"])
        d.rounded_rectangle([10, 34, 310, 166], radius=8, fill=pal["surface"], outline=pal["border"])
        d.text((20, 44), str(nd.get("name") or selected_node_id)[:22], fill=pal["text"], font=_get_font(15))
        d.text((20, 68), f"IP: {nd.get('ip', '--')}  ·  {st_txt}", fill=st_col, font=_get_font(12))
        cpu = nd.get("cpu_percent") or nd.get("cpu_usage") or 0
        mem = (nd.get("memory") or {}).get("percent", 0)
        temp = nd.get("temp_c") or nd.get("cpu_temp") or 0
        d.text((20, 94), f"CPU: {cpu}%   RAM: {mem}%   溫度: {temp}°C", fill=pal["sub"], font=_get_font(12))
        gpu = nd.get("gpu") or {}
        if gpu:
            d.text((20, 118), f"GPU: {str(gpu.get('name', ''))[:18]} {gpu.get('vram_used_mb', 0)}/{gpu.get('vram_total_mb', 0)}MB", fill=pal["accent"], font=_get_font(11))
        else:
            d.text((20, 118), f"MAC: {nd.get('mac') or '--'}", fill=pal["muted"], font=_get_font(11))
        d.text((20, 140), f"類型: {nd.get('category', '節點')} · 功耗: {nd.get('power_w', 0)}W", fill=pal["muted"], font=_get_font(11))

        d.rounded_rectangle([14, 176, 154, 224], radius=8, fill=pal["green"])
        d.text((48, 192), "WoL 喚醒", fill="#ffffff", font=_get_font(14))
        d.rounded_rectangle([166, 176, 306, 224], radius=8, fill=pal["surface2"], outline=pal["border"])
        d.text((204, 192), "返回清單", fill=pal["text"], font=_get_font(14))
        return img

    if screen == "qr":
        _draw_top_bar(d, pal, m)
        from core.net_env import detect_local_ip
        master_ip = m.get("master_ip") or detect_local_ip("127.0.0.1")
        webui_ip = m.get("webui_ip") or master_ip
        targets = [
            ("Rack Master 主控台", f"http://{master_ip}:8080"),
            ("Open WebUI AI 對話", f"http://{webui_ip}:3000"),
        ]
        label, url = targets[m["qr_target"] % len(targets)]
        _draw_qr_matrix(d, url, 18, 40, box_px=124)
        d.text((156, 46), "手機掃碼直連", fill=pal["accent"], font=_get_font(15))
        d.text((156, 74), label, fill=pal["text"], font=_get_font(13))
        d.text((156, 102), url.replace("http://", ""), fill=pal["sub"], font=_get_font(11))
        d.text((156, 130), "同區網免輸入網址", fill=pal["muted"], font=_get_font(11))
        d.rounded_rectangle([14, 184, 154, 226], radius=8, fill=pal["surface2"], outline=pal["accent"])
        d.text((46, 198), "切換 QR 網址", fill=pal["text"], font=_get_font(13))
        d.rounded_rectangle([166, 184, 306, 226], radius=8, fill=pal["surface2"], outline=pal["border"])
        d.text((210, 198), "返回快控", fill=pal["text"], font=_get_font(13))
        return img

    # 操控模式共用頂部與底部列
    badge = "2/2 >" if screen == "quick" else ("< 1/2" if screen == "quick2" else "")
    _draw_top_bar(d, pal, m, right_badge=badge)
    _draw_bottom_nav(d, pal, screen)

    if screen == "overview":
        pc = m["pc_node"]
        if pc:
            pc_val = "已併入算力" if pc.get("compute_pool_active") else ("本機獨佔" if pc.get("online") else "休眠待命")
            pc_sub = f"RTX4070 {(pc.get('gpu') or {}).get('temp_c', 0):.0f}°C" if pc.get("online") else "彈性節點不告警"
            pc_col = pal["green"] if pc.get("compute_pool_active") else pal["indigo"]
            box4 = ("彈性算力 PC", pc_val, pc_sub, pc_col)
        else:
            box4 = ("網安 / UPS", f"陌生 {m['lan_unknown']} 台", f"UPS {m['ups_pct']:.0f}% · 告警 {m['alerts_cnt']}", pal["amber"] if m["lan_unknown"] > 0 else pal["indigo"])

        boxes = [
            ("常駐節點", f"{m['online']} / {m['total']}", f"最高溫 {m['max_temp']:.1f}°C", pal["green"]),
            ("整櫃功耗", f"{m['watts']:.0f} W", f"月估 NT${m['monthly_ntd']}", pal["accent"]),
            ("量化模擬", f"{m['equity']:,.0f} U", f"累計 {m['ret_pct']:+.2f}%", pal["green"] if m["ret_pct"] >= 0 else pal["rose"]),
            box4,
        ]
        for idx, (title, val, sub, col) in enumerate(boxes):
            col_i, row_i = idx % 2, idx // 2
            x1 = 8 + col_i * 155
            y1 = 33 + row_i * 80
            d.rounded_rectangle([x1, y1, x1 + 149, y1 + 74], radius=8, fill=pal["surface"], outline=pal["border"])
            d.text((x1 + 10, y1 + 8), title, fill=pal["muted"], font=_get_font(11))
            d.text((x1 + 10, y1 + 26), val, fill=col, font=_get_font(17))
            d.text((x1 + 10, y1 + 52), sub, fill=pal["sub"], font=_get_font(11))

    elif screen == "nodes":
        y = 33
        for nid, nd in list(m["nodes"].items())[:4]:
            online = bool(nd.get("online"))
            eph = bool(nd.get("ephemeral"))
            name = (nd.get("name") or nid)[:14]
            cpu = nd.get("cpu_percent") or nd.get("cpu_usage") or 0
            temp = nd.get("temp_c") or nd.get("cpu_temp") or 0
            dot_c = pal["green"] if online else (pal["muted"] if eph else pal["rose"])
            d.rounded_rectangle([8, y, 312, y + 36], radius=6, fill=pal["surface"], outline=pal["border"])
            d.ellipse([16, y + 13, 24, y + 21], fill=dot_c)
            d.text((30, y + 9), name, fill=pal["text"], font=_get_font(12))
            right_txt = "休眠待命" if (not online and eph) else f"CPU {cpu}%  {temp}°C"
            d.text((192, y + 9), right_txt, fill=pal["sub"], font=_get_font(11))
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

    elif screen == "quick2":
        pc = m["pc_node"]
        if pc and pc.get("online"):
            pc_lbl = "釋放顯卡" if pc.get("compute_pool_active") else "併入算力"
            pc_sub = "RTX4070 切換"
            pc_col = pal["green"] if pc.get("compute_pool_active") else pal["indigo"]
        else:
            pc_lbl = "喚醒電腦"
            pc_sub = "RTX4070 WoL"
            pc_col = pal["accent"]
        tiles = [
            ((8, 32, 106, 108), pc_lbl, pc_sub, pc_col),
            ((111, 32, 209, 108), "OpenClaw", "一鍵重啟", pal["amber"]),
            ((214, 32, 312, 108), "WebUI AI", "一鍵重啟", pal["accent"]),
            ((8, 114, 106, 190), "區網掃描", f"陌生 {m['lan_unknown']} 台", pal["green"]),
            ((111, 114, 209, 190), "掃碼直連", "QR Code", pal["indigo"]),
            ((214, 114, 312, 190), "螢幕設定", "校準/主題", pal["surface2"]),
        ]
        for (x1, y1, x2, y2), label, sub, col in tiles:
            d.rounded_rectangle([x1, y1, x2, y2], radius=8, fill=pal["surface"], outline=col, width=2)
            d.text((x1 + 14, y1 + 18), label, fill=pal["text"], font=_get_font(15))
            d.text((x1 + 14, y1 + 46), sub, fill=col if col != pal["surface2"] else pal["sub"], font=_get_font(11))

    elif screen == "settings":
        d.rounded_rectangle([12, 38, 154, 84], radius=8, fill=pal["surface"], outline=pal["accent"])
        d.text((26, 53), f"主題: {'深色' if theme == 'dark' else '亮色'}", fill=pal["text"], font=_get_font(13))
        d.rounded_rectangle([166, 38, 308, 84], radius=8, fill=pal["surface"], outline=pal["indigo"])
        d.text((178, 53), f"待機: {STANDBY_STYLE_NAMES[m['standby_style']]}", fill=pal["text"], font=_get_font(12))

        for x1, val in [(12, 15), (88, 50), (164, 80), (240, 100)]:
            active = m["brightness"] == val
            d.rounded_rectangle([x1, 98, x1 + 70, 136], radius=6, fill=pal["accent"] if active else pal["surface"], outline=pal["border"])
            d.text((x1 + 18, 110), f"{val}%", fill="#ffffff" if active else pal["text"], font=_get_font(13))

        d.rounded_rectangle([12, 152, 186, 194], radius=8, fill=pal["amber"])
        d.text((34, 166), "4 點觸控校準", fill="#000000", font=_get_font(14))
        d.rounded_rectangle([196, 152, 308, 194], radius=8, fill=pal["surface2"], outline=pal["border"])
        d.text((224, 166), "返回快控", fill=pal["text"], font=_get_font(13))

    if m["toast"]:
        d.rounded_rectangle([18, 168, 302, 194], radius=6, fill=pal["accent"])
        d.text((26, 174), m["toast"][:26], fill="#ffffff", font=_get_font(12))

    return img


def render_screen_png_bytes(state: Dict[str, Any], screen: str = "standby", theme: str = "dark") -> bytes:
    img = render_screen(state, screen=screen, theme=theme)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
