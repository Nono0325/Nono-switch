# ==============================================================================
#  Rack Master - Rack Audio DSP 預設同步與 Windows 桌面版調音軟體下載模組
#  100% MIT 乾淨自寫 · 支援全系統 Equalizer APO 即時濾波 + 與機櫃網頁同步預設
# ==============================================================================

import io
import json
import os
import zipfile
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse

META_KEY = "rack_audio_dsp_preset_v1"
CAL_META_KEY = "rack_audio_dsp_calibration_v1"
EXE_STORAGE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "RackAudioDSP.exe",
)

DEFAULT_DSP_STATE = {
    "enabled": True,
    "preset": "music",
    "effects": {"clarity": 6, "ambience": 3, "surround": 5, "dynamic": 5, "bass": 5},
    "bands": [3, 2, 1, 0, 1, 2, 3, 3, 2],
}

DESKTOP_APP_PY = r'''# ==============================================================================
#  Rack Audio DSP Studio (Windows Desktop Edition · MIT Clean-Room)
#  功能：對標 FxSound 5 大音效增強 + 9 段 ISO 等化器 + 8 種預設
#  系統全局套用：自動輸出標準 Equalizer APO 濾波配置 (零延遲、支援全系統遊戲/音樂/瀏覽器)
# ==============================================================================

import os
import sys
import json
import math
import ctypes
import urllib.request
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
try:
    import winreg
except Exception:
    winreg = None

EQ_FREQS = [115, 250, 450, 630, 1300, 2700, 5300, 7500, 13000]
EQ_LABELS = ["115Hz", "250Hz", "450Hz", "630Hz", "1.3k", "2.7k", "5.3k", "7.5k", "13k"]

PRESETS = {
    "general": ("一般均衡", {"clarity": 4, "ambience": 2, "surround": 3, "dynamic": 4, "bass": 4}, [2, 1, 0, 0, 1, 2, 2, 2, 1]),
    "music": ("音樂 Hi-Fi", {"clarity": 6, "ambience": 3, "surround": 5, "dynamic": 5, "bass": 5}, [3, 2, 1, 0, 1, 2, 3, 3, 2]),
    "bass": ("重低音強化", {"clarity": 4, "ambience": 2, "surround": 4, "dynamic": 6, "bass": 9}, [7, 5, 2, 0, 0, 1, 2, 2, 1]),
    "voice": ("人聲清晰", {"clarity": 8, "ambience": 1, "surround": 2, "dynamic": 6, "bass": 1}, [-2, -1, 1, 3, 4, 4, 3, 1, 0]),
    "movies": ("電影劇院", {"clarity": 5, "ambience": 6, "surround": 8, "dynamic": 7, "bass": 6}, [4, 2, 0, 1, 2, 2, 2, 1, 1]),
    "gaming": ("遊戲定位", {"clarity": 7, "ambience": 3, "surround": 9, "dynamic": 7, "bass": 5}, [3, 1, 0, 1, 2, 4, 5, 4, 3]),
    "latenight": ("深夜護耳", {"clarity": 5, "ambience": 1, "surround": 2, "dynamic": 8, "bass": 2}, [-1, 0, 1, 2, 2, 1, 0, -1, -2]),
    "flat": ("原音直通", {"clarity": 0, "ambience": 0, "surround": 0, "dynamic": 0, "bass": 0}, [0, 0, 0, 0, 0, 0, 0, 0, 0]),
}

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

def _resolve_data_dir():
    try:
        test_f = os.path.join(APP_DIR, ".write_test")
        with open(test_f, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(test_f)
        return APP_DIR
    except Exception:
        d = os.path.join(os.environ.get("APPDATA", APP_DIR), "RackAudioDSP")
        os.makedirs(d, exist_ok=True)
        return d

DATA_DIR = _resolve_data_dir()
CFG_PATH = os.path.join(DATA_DIR, "dsp_config.json")
STATE_PATH = os.path.join(DATA_DIR, "dsp_state.json")
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_NAME = "RackAudioDSP"


def is_autostart_enabled() -> bool:
    if not winreg:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, RUN_REG_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart_enabled(enable: bool) -> tuple:
    if not winreg:
        return False, "僅支援 Windows 系統"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
            if enable:
                if getattr(sys, "frozen", False):
                    cmd = f'"{os.path.abspath(sys.executable)}"'
                else:
                    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                    exe = pyw if os.path.isfile(pyw) else sys.executable
                    cmd = f'"{exe}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(k, RUN_REG_NAME, 0, winreg.REG_SZ, cmd)
                return True, "已開啟 Windows 開機自動啟動"
            else:
                try:
                    winreg.DeleteValue(k, RUN_REG_NAME)
                except FileNotFoundError:
                    pass
                return True, "已關閉 Windows 開機自動啟動"
    except Exception as e:
        return False, f"設定開機自啟失敗：{e}"


def find_eqapo_config_dir():
    cands = [
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "EqualizerAPO", "config"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "EqualizerAPO", "config"),
    ]
    for c in cands:
        if os.path.isdir(c):
            return c
    return ""


def write_eqapo_filters(enabled: bool, effects: dict, bands: list) -> tuple:
    cfg_dir = find_eqapo_config_dir()
    if not cfg_dir:
        return False, "未偵測到 Equalizer APO（請點上方「安裝系統音效引擎」一次即可全系統生效）"
    rack_txt = os.path.join(cfg_dir, "rack_audio_dsp.txt")
    main_txt = os.path.join(cfg_dir, "config.txt")

    lines = ["# Generated by Rack Audio DSP Studio (MIT)"]
    if not enabled:
        lines.append("# DSP Bypassed")
    else:
        bass_db = round(float(effects.get("bass", 0)) * 0.9, 1)
        clarity_db = round(float(effects.get("clarity", 0)) * 0.75, 1)
        dyn_db = round(float(effects.get("dynamic", 0)) * 0.35, 1)
        max_boost = max([0.0, bass_db, clarity_db] + [float(b) for b in bands])
        preamp = round(-max(0.0, max_boost * 0.45) + dyn_db, 1)
        lines.append(f"Preamp: {preamp} dB")
        if bass_db > 0:
            lines.append(f"Filter: ON LSC Fc 65 Hz Gain {bass_db} dB")
        if clarity_db > 0:
            lines.append(f"Filter: ON HSC Fc 4200 Hz Gain {clarity_db} dB")
        eq_pairs = "; ".join(f"{EQ_FREQS[i]} {round(float(bands[i]), 1)}" for i in range(len(EQ_FREQS)))
        lines.append(f"GraphicEQ: {eq_pairs}")
    try:
        with open(rack_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        include_line = "Include: rack_audio_dsp.txt"
        existing = ""
        if os.path.isfile(main_txt):
            with open(main_txt, "r", encoding="utf-8", errors="ignore") as f:
                existing = f.read()
        if include_line not in existing:
            with open(main_txt, "a", encoding="utf-8") as f:
                if existing and not existing.endswith("\n"):
                    f.write("\n")
                f.write(include_line + "\n")
        return True, f"已即時套用至 Windows 全系統音訊 ({rack_txt})"
    except PermissionError:
        return False, "寫入 Program Files\\EqualizerAPO\\config 需要系統管理員權限（請以系統管理員身分執行或開放該資料夾寫入權限）"
    except Exception as e:
        return False, f"套用失敗：{e}"


def get_foreground_window_title() -> str:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value or ""
    except Exception:
        return ""


class RackDspGui:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Rack Audio DSP Studio")
        self.root.geometry("860x570")
        self.root.minsize(780, 520)

        self.dark = True
        self.auto_profile = False
        self._last_auto_mode = ""
        self._saved_custom_bands = None
        self.enabled = tk.BooleanVar(value=True)
        self.preset_key = tk.StringVar(value="music")
        self.effects = {k: tk.IntVar(value=v) for k, v in PRESETS["music"][1].items()}
        self.bands = [tk.IntVar(value=v) for v in PRESETS["music"][2]]
        self.rack_url = ""
        self._load_config_and_state()
        self._build_ui()
        self._apply_theme()
        self.apply_dsp()
        self.root.after(2500, self._poll_foreground_profile)

    def _load_config_and_state(self):
        try:
            if os.path.isfile(CFG_PATH):
                c = json.load(open(CFG_PATH, "r", encoding="utf-8"))
                self.rack_url = str(c.get("rack_url") or "").rstrip("/")
        except Exception:
            pass
        try:
            if os.path.isfile(STATE_PATH):
                st = json.load(open(STATE_PATH, "r", encoding="utf-8"))
                self.enabled.set(bool(st.get("enabled", True)))
                self.preset_key.set(str(st.get("preset", "music")))
                for k, var in self.effects.items():
                    if k in (st.get("effects") or {}):
                        var.set(int(st["effects"][k]))
                b_list = st.get("bands") or []
                if len(b_list) == len(self.bands):
                    for i, v in enumerate(b_list):
                        self.bands[i].set(int(v))
        except Exception:
            pass

    def _save_state(self):
        try:
            data = {
                "enabled": bool(self.enabled.get()),
                "preset": self.preset_key.get(),
                "effects": {k: int(v.get()) for k, v in self.effects.items()},
                "bands": [int(v.get()) for v in self.bands],
            }
            with open(STATE_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _build_ui(self):
        self.container = tk.Frame(self.root, padx=20, pady=16)
        self.container.pack(fill="both", expand=True)

        # Header
        hdr = tk.Frame(self.container)
        hdr.pack(fill="x", pady=(0, 12))
        self.hdr = hdr

        left = tk.Frame(hdr)
        left.pack(side="left")
        self.title_lbl = tk.Label(left, text="Rack Audio DSP Studio", font=("Segoe UI", 15, "bold"))
        self.title_lbl.pack(anchor="w")
        self.sub_lbl = tk.Label(left, text="Windows 全系統即時音效增強 · 本機零遙測 · 可與機櫃同步", font=("Segoe UI", 9))
        self.sub_lbl.pack(anchor="w")

        right = tk.Frame(hdr)
        right.pack(side="right")
        self.btn_theme = tk.Button(right, text="淺色", command=self.toggle_theme, padx=8, pady=4, relief="solid", bd=1)
        self.btn_theme.pack(side="left", padx=3)
        self.btn_autoprofile = tk.Button(right, text="自動切檔: 關", command=self.toggle_auto_profile, padx=8, pady=4, relief="solid", bd=1)
        self.btn_autoprofile.pack(side="left", padx=3)
        self.btn_autostart = tk.Button(right, text="開機自啟", command=self.toggle_autostart, padx=8, pady=4, relief="solid", bd=1)
        self.btn_autostart.pack(side="left", padx=3)
        self.btn_sync = tk.Button(right, text="從機櫃同步", command=self.sync_from_rack, padx=9, pady=4, relief="solid", bd=1)
        self.btn_sync.pack(side="left", padx=3)
        self.btn_eqapo = tk.Button(right, text="安裝系統音效引擎", command=lambda: webbrowser.open("https://sourceforge.net/projects/equalizerapo/"), padx=9, pady=4, relief="solid", bd=1)
        self.btn_eqapo.pack(side="left", padx=3)
        self.btn_power = tk.Button(right, text="DSP 已啟用", command=self.toggle_power, padx=11, pady=4, relief="solid", bd=1)
        self.btn_power.pack(side="left", padx=3)

        # Preset row
        p_row = tk.Frame(self.container)
        p_row.pack(fill="x", pady=(0, 12))
        self.p_row = p_row
        self.preset_btns = {}
        for key, (label, _, _) in PRESETS.items():
            b = tk.Button(p_row, text=label, command=lambda k=key: self.select_preset(k), padx=10, pady=4, relief="solid", bd=1, font=("Segoe UI", 9))
            b.pack(side="left", padx=(0, 6))
            self.preset_btns[key] = b

        # 5 Effects
        fx_frame = tk.Frame(self.container)
        fx_frame.pack(fill="x", pady=(0, 14))
        self.fx_frame = fx_frame
        fx_meta = [
            ("clarity", "清晰度 Clarity"),
            ("ambience", "空間感 Ambience"),
            ("surround", "環繞 Surround"),
            ("dynamic", "動態增強 Dynamic"),
            ("bass", "重低音 Bass"),
        ]
        self.fx_cards = []
        for idx, (k, lbl) in enumerate(fx_meta):
            card = tk.Frame(fx_frame, padx=10, pady=10, relief="solid", bd=1)
            card.grid(row=0, column=idx, sticky="nsew", padx=(0 if idx == 0 else 6, 0))
            fx_frame.columnconfigure(idx, weight=1)
            l = tk.Label(card, text=lbl, font=("Segoe UI", 9, "bold"))
            l.pack(anchor="w")
            v_lbl = tk.Label(card, textvariable=self.effects[k], font=("Consolas", 12, "bold"))
            v_lbl.pack(anchor="w", pady=(2, 4))
            sc = tk.Scale(card, from_=0, to=10, orient="horizontal", variable=self.effects[k], showvalue=False, command=lambda _v: self.on_manual_change())
            sc.pack(fill="x")
            self.fx_cards.append((card, l, v_lbl, sc))

        # 9-Band EQ
        eq_box = tk.Frame(self.container, padx=12, pady=12, relief="solid", bd=1)
        eq_box.pack(fill="both", expand=True)
        self.eq_box = eq_box
        self.eq_title = tk.Label(eq_box, text="9 段 ISO 圖形等化器 (-12 dB ~ +12 dB)", font=("Segoe UI", 10, "bold"))
        self.eq_title.pack(anchor="w", pady=(0, 8))

        eq_grid = tk.Frame(eq_box)
        eq_grid.pack(fill="both", expand=True)
        self.eq_grid = eq_grid
        self.eq_widgets = []
        for i, lbl in enumerate(EQ_LABELS):
            col = tk.Frame(eq_grid, padx=4)
            col.grid(row=0, column=i, sticky="nsew")
            eq_grid.columnconfigure(i, weight=1)
            eq_grid.rowconfigure(0, weight=1)
            val_l = tk.Label(col, textvariable=self.bands[i], font=("Consolas", 9))
            val_l.pack()
            sc = tk.Scale(col, from_=12, to=-12, orient="vertical", variable=self.bands[i], showvalue=False, length=150, command=lambda _v: self.on_manual_change())
            sc.pack(fill="y", expand=True, pady=4)
            hz_l = tk.Label(col, text=lbl, font=("Consolas", 9))
            hz_l.pack()
            self.eq_widgets.append((col, val_l, sc, hz_l))

        # Status bar
        self.status_lbl = tk.Label(self.container, text="就緒", font=("Segoe UI", 9), anchor="w")
        self.status_lbl.pack(fill="x", pady=(10, 0))

    def _apply_theme(self):
        if self.dark:
            bg, sf, sf2, fg, mut, bd, ac_bg, ac_fg = "#0B0C0E", "#111316", "#181B20", "#F9FAFB", "#9CA3AF", "#262930", "#F9FAFB", "#111827"
            self.btn_theme.config(text="淺色")
        else:
            bg, sf, sf2, fg, mut, bd, ac_bg, ac_fg = "#F8F9FA", "#FFFFFF", "#F3F4F6", "#111827", "#6B7280", "#E5E7EB", "#111827", "#FFFFFF"
            self.btn_theme.config(text="深色")

        self.root.configure(bg=bg)
        for f in (self.container, self.hdr, self.p_row, self.fx_frame):
            f.configure(bg=bg)
        for child in self.hdr.winfo_children():
            child.configure(bg=bg)
        self.title_lbl.configure(bg=bg, fg=fg)
        self.sub_lbl.configure(bg=bg, fg=mut)
        self.status_lbl.configure(bg=bg, fg=mut)

        for b in (self.btn_theme, self.btn_sync, self.btn_eqapo):
            b.configure(bg=sf, fg=fg, activebackground=sf2, activeforeground=fg, highlightbackground=bd)
        auto_on = is_autostart_enabled()
        self.btn_autostart.configure(
            text=("開機自啟: 開" if auto_on else "開機自啟: 關"),
            bg=(ac_bg if auto_on else sf),
            fg=(ac_fg if auto_on else fg),
            activebackground=sf2,
            activeforeground=fg,
            highlightbackground=bd,
        )
        self.btn_autoprofile.configure(
            text=("自動切檔: 開" if self.auto_profile else "自動切檔: 關"),
            bg=(ac_bg if self.auto_profile else sf),
            fg=(ac_fg if self.auto_profile else fg),
            activebackground=sf2,
            activeforeground=fg,
            highlightbackground=bd,
        )
        self.btn_power.configure(
            text=("DSP 已啟用" if self.enabled.get() else "原音直通"),
            bg=(ac_bg if self.enabled.get() else sf),
            fg=(ac_fg if self.enabled.get() else fg),
        )
        cur_p = self.preset_key.get()
        for k, b in self.preset_btns.items():
            active = (k == cur_p)
            b.configure(bg=(ac_bg if active else sf), fg=(ac_fg if active else fg))

        for card, l, vl, sc in self.fx_cards:
            card.configure(bg=sf, highlightbackground=bd)
            l.configure(bg=sf, fg=fg)
            vl.configure(bg=sf, fg=fg)
            sc.configure(bg=sf, fg=fg, troughcolor=sf2, highlightthickness=0)

        self.eq_box.configure(bg=sf, highlightbackground=bd)
        self.eq_title.configure(bg=sf, fg=fg)
        self.eq_grid.configure(bg=sf)
        for col, vl, sc, hl in self.eq_widgets:
            col.configure(bg=sf)
            vl.configure(bg=sf, fg=fg)
            hl.configure(bg=sf, fg=mut)
            sc.configure(bg=sf, fg=fg, troughcolor=sf2, highlightthickness=0)

    def toggle_theme(self):
        self.dark = not self.dark
        self._apply_theme()

    def toggle_power(self):
        self.enabled.set(not self.enabled.get())
        self._apply_theme()
        self.apply_dsp()

    def select_preset(self, key):
        if key not in PRESETS:
            return
        self.preset_key.set(key)
        _, fx, b = PRESETS[key]
        for k, val in fx.items():
            self.effects[k].set(val)
        for i, val in enumerate(b):
            self.bands[i].set(val)
        self._apply_theme()
        self.apply_dsp()

    def on_manual_change(self):
        self.preset_key.set("custom")
        self._apply_theme()
        self.apply_dsp()

    def apply_dsp(self):
        self._save_state()
        ok, msg = write_eqapo_filters(
            bool(self.enabled.get()),
            {k: int(v.get()) for k, v in self.effects.items()},
            [int(v.get()) for v in self.bands],
        )
        self.status_lbl.configure(text=("● " if ok else "○ ") + msg)

    def toggle_autostart(self):
        target = not is_autostart_enabled()
        ok, msg = set_autostart_enabled(target)
        self._apply_theme()
        self.status_lbl.configure(text=("● " if ok else "○ ") + msg)

    def toggle_auto_profile(self):
        self.auto_profile = not self.auto_profile
        if self.auto_profile and self.preset_key.get() == "custom":
            self._saved_custom_bands = [int(v.get()) for v in self.bands]
        self._last_auto_mode = ""
        self._apply_theme()
        self.status_lbl.configure(text=("● 已啟用前景程式自動切檔（遊戲／電影／校正曲線）" if self.auto_profile else "○ 已關閉前景程式自動切檔"))

    def _poll_foreground_profile(self):
        try:
            if self.auto_profile and self.enabled.get():
                title = get_foreground_window_title().lower()
                game_kw = ("valorant", "league of legends", "apex", "counter-strike", "cs2", "genshin", "minecraft", "cyberpunk", "elden ring", "steam", "pubg", "overwatch")
                movie_kw = ("netflix", "disney+", "vlc", "potplayer", "mpv", "plex", "jellyfin")
                mode = "default"
                if any(k in title for k in game_kw):
                    mode = "gaming"
                elif any(k in title for k in movie_kw):
                    mode = "movies"
                if mode != self._last_auto_mode:
                    self._last_auto_mode = mode
                    if mode in ("gaming", "movies"):
                        self.select_preset(mode)
                    elif self._saved_custom_bands and len(self._saved_custom_bands) == len(self.bands):
                        self.preset_key.set("custom")
                        for i, val in enumerate(self._saved_custom_bands):
                            self.bands[i].set(val)
                        self._apply_theme()
                        self.apply_dsp()
        except Exception:
            pass
        self.root.after(2500, self._poll_foreground_profile)

    def sync_from_rack(self):
        if not self.rack_url:
            entered = simpledialog.askstring(
                "設定機櫃主控網址",
                "請輸入機櫃網址（例如 http://192.168.x.x:8080）：",
                parent=self.root,
            )
            if not entered:
                return
            self.rack_url = entered.strip().rstrip("/")
            try:
                with open(CFG_PATH, "w", encoding="utf-8") as f:
                    json.dump({"rack_url": self.rack_url}, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        try:
            url = f"{self.rack_url}/api/audio-dsp/preset"
            req = urllib.request.Request(url, headers={"User-Agent": "RackAudioDSP/1.0"})
            with urllib.request.urlopen(req, timeout=5) as r:
                d = json.loads(r.read().decode("utf-8"))
            self.enabled.set(bool(d.get("enabled", True)))
            self.preset_key.set(str(d.get("preset", "music")))
            for k, var in self.effects.items():
                if k in (d.get("effects") or {}):
                    var.set(int(d["effects"][k]))
            b_list = d.get("bands") or []
            if len(b_list) == len(self.bands):
                for i, v in enumerate(b_list):
                    self.bands[i].set(int(v))
            self._apply_theme()
            self.apply_dsp()
            self.status_lbl.configure(text=f"● 已從機櫃同步最新調音預設 ({url})")
        except Exception as e:
            messagebox.showwarning("同步失敗", f"無法連線機櫃：{e}")


if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    app_root = tk.Tk()
    RackDspGui(app_root)
    app_root.mainloop()
'''


def create_audio_dsp_router(listener) -> APIRouter:
    router = APIRouter(tags=["AudioDSP"])

    @router.get("/api/audio-dsp/preset")
    def get_audio_dsp_preset():
        raw = listener.db.get_meta(META_KEY)
        if not raw:
            return dict(DEFAULT_DSP_STATE)
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else dict(DEFAULT_DSP_STATE)
        except Exception:
            return dict(DEFAULT_DSP_STATE)

    @router.post("/api/audio-dsp/preset")
    def save_audio_dsp_preset(payload: dict = None):
        p = payload or {}
        fx = p.get("effects") if isinstance(p.get("effects"), dict) else DEFAULT_DSP_STATE["effects"]
        bands = p.get("bands") if isinstance(p.get("bands"), list) and len(p.get("bands")) == 9 else DEFAULT_DSP_STATE["bands"]
        state = {
            "enabled": bool(p.get("enabled", True)),
            "preset": str(p.get("preset") or "custom")[:32],
            "effects": {k: max(0, min(10, int(fx.get(k, 0)))) for k in ("clarity", "ambience", "surround", "dynamic", "bass")},
            "bands": [max(-12, min(12, int(v))) for v in bands],
        }
        listener.db.set_meta(META_KEY, json.dumps(state, ensure_ascii=False))
        return {"status": "ok", **state}

    @router.get("/api/audio-dsp/calibration")
    def get_speaker_calibration():
        raw = listener.db.get_meta(CAL_META_KEY)
        if not raw:
            return {"has_data": False}
        try:
            d = json.loads(raw)
            return d if isinstance(d, dict) else {"has_data": False}
        except Exception:
            return {"has_data": False}

    @router.post("/api/audio-dsp/calibration")
    def save_speaker_calibration(payload: dict = None):
        p = payload or {}
        measured = p.get("measured_db")
        correction = p.get("correction_db")
        if not isinstance(measured, list) or len(measured) != 9 or not isinstance(correction, list) or len(correction) != 9:
            raise HTTPException(status_code=400, detail="measured_db 與 correction_db 必須為 9 段數值")
        import time as _t
        rec = {
            "has_data": True,
            "source_device": str(p.get("source_device") or "電腦麥克風")[:40],
            "mode": str(p.get("mode") or "pink_noise")[:24],
            "target_curve": str(p.get("target_curve") or "harman")[:24],
            "measured_db": [round(float(v), 1) for v in measured],
            "correction_db": [max(-9, min(9, int(round(float(v))))) for v in correction],
            "updated_at": int(_t.time()),
        }
        listener.db.set_meta(CAL_META_KEY, json.dumps(rec, ensure_ascii=False))
        return {"status": "ok", **rec}

    @router.get("/api/audio-dsp/RackAudioDSP.exe")
    def download_windows_audio_dsp_exe():
        if not os.path.isfile(EXE_STORAGE_PATH):
            raise HTTPException(status_code=404, detail="尚未在主控端建置 RackAudioDSP.exe，請先改下載 .zip 版本")
        return FileResponse(
            EXE_STORAGE_PATH,
            media_type="application/octet-stream",
            filename="RackAudioDSP.exe",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/audio-dsp/windows-package.zip")
    def download_windows_audio_dsp_package(request: Request):
        scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
        host = request.headers.get("host") or ""
        rack_url = f"{scheme}://{host}" if host else ""

        cfg_json = json.dumps({"rack_url": rack_url}, ensure_ascii=False, indent=2)
        bat_launch = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "where pythonw >nul 2>nul\r\n"
            "if errorlevel 1 (\r\n"
            "  python \"%~dp0rack_audio_dsp_app.py\"\r\n"
            ") else (\r\n"
            "  start \"\" pythonw \"%~dp0rack_audio_dsp_app.py\"\r\n"
            ")\r\n"
        )
        bat_autostart = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "powershell -NoProfile -ExecutionPolicy Bypass -Command \""
            "$d='%~dp0'.TrimEnd('\\');$py=(Get-Command python).Source;$pyw=Join-Path (Split-Path $py) 'pythonw.exe';if(-not(Test-Path $pyw)){$pyw=$py};"
            "$app=Join-Path $d 'rack_audio_dsp_app.py';"
            "Set-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run' 'RackAudioDSP' ('\\\"'+$pyw+'\\\" \\\"'+$app+'\\\"');"
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Startup')) 'RackAudioDSP.lnk'));"
            "$s.TargetPath=$pyw;$s.Arguments=('\\\"'+$app+'\\\"');$s.WorkingDirectory=$d;$s.Save();"
            "Write-Host '[完成] 已註冊 Rack Audio DSP 開機自動啟動！' -ForegroundColor Green\"\r\n"
            "pause\r\n"
        )
        readme = (
            "Rack Audio DSP Studio (Windows 桌面版)\n"
            "======================================\n\n"
            "1. 點兩下「啟動_Rack_Audio_DSP.bat」即可開啟黑白極簡調音介面（支援深色/淺色切換）。\n"
            "2. 若要讓調音效果作用於 Windows 全系統（遊戲、瀏覽器、Spotify、影片），請點介面右上角「安裝系統音效引擎」安裝免費開源的 Equalizer APO 一次，之後本軟體會即時寫入無延遲濾波器。\n"
            "3. 點「從機櫃同步預設」即可直接套用你在機櫃網頁調整好的等化器與預設。\n"
            "4. 若希望開機自動啟動，點兩下「安裝開機自動啟動.bat」即可。\n"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("rack_audio_dsp_app.py", DESKTOP_APP_PY.encode("utf-8"))
            zf.writestr("dsp_config.json", cfg_json.encode("utf-8"))
            zf.writestr("啟動_Rack_Audio_DSP.bat", bat_launch.encode("utf-8"))
            zf.writestr("安裝開機自動啟動.bat", bat_autostart.encode("utf-8"))
            zf.writestr("README.txt", readme.encode("utf-8"))

        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="rack-audio-dsp-windows.zip"',
                "Cache-Control": "no-store",
            },
        )

    return router
