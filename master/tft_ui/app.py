# ==============================================================================
#  Rack Master v5.0 - 2.8" ILI9341 方案 D 雙態觸控主程式 & 電腦端互動模擬器
#  用法：
#    1. 實機執行 (Raspberry Pi 4 SPI0): python master/tft_ui/app.py
#    2. 電腦端互動模擬器 (2× 放大視窗):  python master/tft_ui/app.py --simulate
#    3. 匯出 5 畫面預覽圖 (驗證/設計):   python master/tft_ui/app.py --render-all ./out
# ==============================================================================

import os
import sys
import time
import json
import argparse
import logging
import urllib.request
import urllib.error
from typing import Dict, Any, Optional

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
MASTER_DIR = os.path.dirname(CURRENT_DIR)
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from tft_ui.driver_ili9341 import ILI9341TouchDriver, WIDTH, HEIGHT
from tft_ui.renderer import render_screen, hit_test

logger = logging.getLogger("RackMaster.TFTApp")

DANGEROUS_ACTIONS = {
    "act_night_sleep": ("確定要讓受控節點進入夜間休眠省電模式？", "POST", "/api/night-mode/sleep", {}),
    "act_kill_switch": ("確定啟動量化緊急急停並平倉所有模擬部位？", "POST", "/api/quant/kill-switch", {"close_positions": True}),
}


class RackTouchApp:
    """方案 D 雙態旗艦觸控控制器（30 秒自動進待機看板、5 分鐘背光休眠、危險鍵二次確認）"""

    def __init__(
        self,
        api_base: str = "http://127.0.0.1:8080",
        username: str = "Nono",
        password: str = "50915133",
        theme: str = "dark",
        pin_code: str = "",
        idle_standby_secs: float = 30.0,
        idle_sleep_secs: float = 300.0,
    ):
        self.api_base = api_base.rstrip("/")
        self.username = username
        self.password = password
        self.theme = theme
        self.pin_code = pin_code
        self.idle_standby_secs = idle_standby_secs
        self.idle_sleep_secs = idle_sleep_secs

        self.screen = "standby"
        self.pin_entered = ""
        self.pending_confirm_action: Optional[str] = None
        self.pending_confirm_msg = ""
        self.last_touch_ts = time.time()
        self.toast = ""
        self.toast_until = 0.0
        self._jwt = ""
        self._power_wave = [70.0] * 10
        self.state: Dict[str, Any] = {}

    def _login(self):
        try:
            req = urllib.request.Request(
                f"{self.api_base}/api/auth/login",
                data=json.dumps({"username": self.username, "password": self.password}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                self._jwt = json.loads(r.read().decode("utf-8")).get("access_token", "")
        except Exception as e:
            logger.debug(f"TFT login skipped: {e}")

    def _api(self, method: str, path: str, body=None, _retry: bool = True) -> Dict[str, Any]:
        if not self._jwt:
            self._login()
        headers = {"Authorization": f"Bearer {self._jwt}", "Content-Type": "application/json"}
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{self.api_base}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401 and _retry:
                self._jwt = ""
                self._login()
                return self._api(method, path, body=body, _retry=False)
            raise

    def refresh_state(self):
        try:
            data = self._api("GET", "/api/tft/state")
            w = float(((data.get("snapshot") or {}).get("energy_live") or {}).get("total_watts") or 0)
            if w > 0:
                self._power_wave = (self._power_wave + [w])[-10:]
            data["power_wave"] = list(self._power_wave)
            data["toast"] = self.toast if time.time() < self.toast_until else ""
            self.state = data
        except Exception:
            self.state.setdefault("power_wave", list(self._power_wave))
            self.state["toast"] = self.toast if time.time() < self.toast_until else ""

    def set_toast(self, msg: str, secs: float = 3.0):
        self.toast = msg
        self.toast_until = time.time() + secs
        self.state["toast"] = msg

    def handle_touch(self, x: int, y: int) -> Optional[str]:
        self.last_touch_ts = time.time()
        act = hit_test(self.screen, x, y)
        if not act:
            return None

        if act == "wake_menu":
            self.screen = "pin_lock" if self.pin_code else "overview"
            self.pin_entered = ""
            return act
        if act == "go_standby":
            self.screen = "standby"
            return act

        if act.startswith("pin_"):
            key = act[4:]
            if key == "C":
                self.pin_entered = ""
            elif key == "OK":
                if self.pin_entered == self.pin_code:
                    self.screen = "overview"
                    self.pin_entered = ""
                else:
                    self.pin_entered = ""
                    self.set_toast("PIN 錯誤，請重試")
            elif len(self.pin_entered) < 4:
                self.pin_entered += key
            return act

        if act.startswith("tab_"):
            self.screen = act[4:]
            return act

        if act == "confirm_cancel":
            self.pending_confirm_action = None
            self.screen = "quick"
            return act

        if act == "confirm_ok" and self.pending_confirm_action:
            meta = DANGEROUS_ACTIONS.get(self.pending_confirm_action)
            self.pending_confirm_action = None
            self.screen = "quick"
            if meta:
                try:
                    self._api(meta[1], meta[2], meta[3])
                    self.set_toast("✓ 指令已執行")
                except Exception as e:
                    self.set_toast(f"執行失敗: {str(e)[:18]}")
            return act

        if act in DANGEROUS_ACTIONS:
            self.pending_confirm_action = act
            self.pending_confirm_msg = DANGEROUS_ACTIONS[act][0]
            self.screen = "confirm"
            return act

        # 安全非破壞性快控動作
        try:
            if act == "act_night_wake":
                self._api("POST", "/api/night-mode/wake", {})
                self.set_toast("✓ 已發送全櫃喚醒")
            elif act == "act_ha_fan":
                self._api("POST", "/api/ha/toggle", {"entity_id": "switch.rack_exhaust_fan", "state": "toggle"})
                self.set_toast("✓ 已切換排風扇")
            elif act == "act_backup":
                self._api("POST", "/api/backups/create", {"sync_remote": True})
                self.set_toast("✓ 已完成加密備份")
            elif act == "act_morning":
                self._api("POST", "/api/system/morning-briefing?push_alert=true", {})
                self.set_toast("✓ 綜合晨報已推播")
            elif act == "act_ups_dryrun":
                self._api("POST", "/api/ups/test-sequence", {})
                self.set_toast("✓ UPS 關機演練通過")
        except Exception as e:
            self.set_toast(f"操作失敗: {str(e)[:18]}")
        return act

    def current_image(self):
        return render_screen(
            self.state,
            screen=self.screen,
            theme=self.theme,
            confirm_msg=self.pending_confirm_msg,
            pin_entered=self.pin_entered,
        )

    def run_hardware_loop(self):
        drv = ILI9341TouchDriver()
        last_refresh = 0.0
        was_pressed = False
        release_count = 0
        try:
            self.refresh_state()
            drv.display_image(self.current_image())
            last_refresh = time.time()
            logger.info("✓ 首張 320×240 待機看板已推送至 ILI9341 (hw_ready=%s)", drv.hw_ready)
            while True:
                now = time.time()
                pt = drv.read_touch()
                if pt:
                    release_count = 0
                    if not was_pressed:
                        was_pressed = True
                        logger.info("Touch detected at (%d, %d) on screen=%s", pt[0], pt[1], self.screen)
                        if drv.brightness == 0:
                            drv.set_backlight(100)
                            self.last_touch_ts = now
                        else:
                            act = self.handle_touch(pt[0], pt[1])
                            logger.info("Touch action=%s -> screen=%s", act, self.screen)
                        drv.display_image(self.current_image())
                    time.sleep(0.05)
                    continue
                else:
                    if was_pressed:
                        release_count += 1
                        if release_count >= 3:
                            was_pressed = False
                            release_count = 0

                idle = now - self.last_touch_ts
                night = bool(((self.state.get("snapshot") or {}).get("night_mode") or {}).get("active"))
                if idle > self.idle_sleep_secs:
                    drv.set_backlight(0)
                elif night:
                    drv.set_backlight(15)
                else:
                    drv.set_backlight(100)

                if idle > self.idle_standby_secs and self.screen != "standby":
                    self.screen = "standby"

                if (now - last_refresh) >= 2.0:
                    self.refresh_state()
                    if drv.brightness > 0:
                        drv.display_image(self.current_image())
                    last_refresh = now
                time.sleep(0.05)
        finally:
            drv.close()

    def run_desktop_simulator(self, scale: int = 2):
        import tkinter as tk
        from PIL import ImageTk

        root = tk.Tk()
        root.title("Rack Master v5.0 — 2.8\" ILI9341 (320×240) 方案 D 互動模擬器")
        root.resizable(False, False)
        lbl = tk.Label(root, cursor="hand2")
        lbl.pack()

        def redraw():
            self.refresh_state()
            img = self.current_image().resize((WIDTH * scale, HEIGHT * scale))
            tk_img = ImageTk.PhotoImage(img)
            lbl.configure(image=tk_img)
            lbl.image = tk_img
            root.after(2000, redraw)

        def on_click(ev):
            self.handle_touch(ev.x // scale, ev.y // scale)
            img = self.current_image().resize((WIDTH * scale, HEIGHT * scale))
            tk_img = ImageTk.PhotoImage(img)
            lbl.configure(image=tk_img)
            lbl.image = tk_img

        lbl.bind("<Button-1>", on_click)
        redraw()
        root.mainloop()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Rack Master 2.8-inch ILI9341 Touch UI")
    parser.add_argument("--api", default="http://127.0.0.1:8080")
    parser.add_argument("--theme", default="dark", choices=["dark", "light"])
    parser.add_argument("--simulate", action="store_true", help="啟動桌面端 2× 互動觸控模擬視窗")
    parser.add_argument("--render-all", default="", help="輸出全套 5 畫面 320×240 PNG 至指定資料夾")
    args = parser.parse_args()

    app = RackTouchApp(api_base=args.api, theme=args.theme)
    app.refresh_state()
    if args.render_all:
        os.makedirs(args.render_all, exist_ok=True)
        for scr in ("standby", "overview", "nodes", "quant", "quick"):
            out_p = os.path.join(args.render_all, f"tft_{scr}.png")
            render_screen(app.state, screen=scr, theme=args.theme).save(out_p)
            print("Rendered:", out_p)
    elif args.simulate:
        app.run_desktop_simulator(scale=2)
    else:
        app.run_hardware_loop()


if __name__ == "__main__":
    main()
