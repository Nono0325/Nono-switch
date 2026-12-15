# ==============================================================================
#  Rack Master v5.1 - 2.8" ILI9341 方案 D 全套觸控主程式 (P0+P1+P2) & 桌面模擬器
#  用法：
#    1. 實機執行 (Raspberry Pi 4 SPI0+SPI1): python master/tft_ui/app.py
#    2. 電腦端互動模擬器 (2× 放大視窗):       python master/tft_ui/app.py --simulate
#    3. 匯出多畫面預覽圖:                     python master/tft_ui/app.py --render-all ./out
# ==============================================================================

import os
import sys
import time
import json
import datetime
import argparse
import logging
import urllib.request
import urllib.error
from typing import Dict, Any, Optional, List

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
MASTER_DIR = os.path.dirname(CURRENT_DIR)
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from tft_ui.driver_ili9341 import ILI9341TouchDriver, WIDTH, HEIGHT
from tft_ui.renderer import render_screen, hit_test, STANDBY_STYLE_NAMES

logger = logging.getLogger("RackMaster.TFTApp")

DANGEROUS_ACTIONS = {
    "act_night_sleep": ("確定要讓受控節點進入夜間休眠省電模式？", "POST", "/api/night-mode/sleep", {}),
    "act_kill_switch": ("確定啟動量化緊急急停並平倉所有模擬部位？", "POST", "/api/quant/kill-switch", {"close_positions": True}),
}


class RackTouchApp:
    """方案 D v5.1 雙態旗艦觸控控制器（P0+P1+P2 全套擴充）"""

    def __init__(
        self,
        api_base: str = "http://127.0.0.1:8080",
        username: str = "",
        password: str = "",
        theme: str = "dark",
        pin_code: str = "",
        idle_standby_secs: float = 30.0,
        idle_sleep_secs: float = 300.0,
    ):
        self.api_base = api_base.rstrip("/")
        if not username or not password:
            try:
                from core.runtime_config import get_tft_credentials
                cfg_u, cfg_p = get_tft_credentials()
                username = username or cfg_u
                password = password or cfg_p
            except Exception:
                username = username or os.environ.get("RACKMASTER_TFT_USER", "admin")
                password = password or os.environ.get("RACKMASTER_TFT_PASS", "")
        self.username = username
        self.password = password
        self.theme = theme
        self.pin_code = pin_code
        self.idle_standby_secs = idle_standby_secs
        self.idle_sleep_secs = idle_sleep_secs

        self.screen = "standby"
        self.standby_style = 0
        self.qr_target = 0
        self.manual_brightness: Optional[int] = None
        self.selected_node_id = ""
        self.pin_entered = ""
        self.pending_confirm_action: Optional[str] = None
        self.pending_confirm_msg = ""
        self.cal_points: List[tuple] = []
        self._seen_alert_id: Optional[int] = None
        self._seen_watchdog_id: Optional[str] = None

        self.last_touch_ts = time.time()
        self.toast = ""
        self.toast_until = 0.0
        self._jwt = ""
        self._power_wave = [70.0] * 10
        self.state: Dict[str, Any] = {}
        self._last_remote_seq: int = -1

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

    def _apply_remote_ctrl(self, ctrl: Optional[Dict[str, Any]], drv: Optional[ILI9341TouchDriver] = None) -> bool:
        if not isinstance(ctrl, dict):
            return False
        seq = int(ctrl.get("seq") or 0)
        if seq <= 0 or seq == self._last_remote_seq:
            return False
        self._last_remote_seq = seq
        if ctrl.get("screen"):
            self.screen = str(ctrl["screen"])
        if ctrl.get("theme") in ("dark", "light"):
            self.theme = str(ctrl["theme"])
        if "standby_style" in ctrl and ctrl["standby_style"] is not None:
            self.standby_style = int(ctrl["standby_style"]) % len(STANDBY_STYLE_NAMES)
        if "brightness" in ctrl:
            b = ctrl["brightness"]
            self.manual_brightness = None if b is None else max(0, min(100, int(b)))
        if "idle_standby_secs" in ctrl and ctrl["idle_standby_secs"] is not None:
            self.idle_standby_secs = max(10.0, float(ctrl["idle_standby_secs"]))
        if "idle_sleep_secs" in ctrl and ctrl["idle_sleep_secs"] is not None:
            self.idle_sleep_secs = max(0.0, float(ctrl["idle_sleep_secs"]))
        # 網頁下發控制時立即喚醒螢幕（除非使用者指定息屏 brightness == 0）
        if self.manual_brightness == 0:
            if drv:
                drv.set_backlight(0)
        else:
            self.last_touch_ts = time.time()
            if drv:
                drv.set_backlight(self.manual_brightness if self.manual_brightness is not None else 100)
        logger.info("Applied remote TFT control seq=%d screen=%s theme=%s style=%d bright=%s",
                    seq, self.screen, self.theme, self.standby_style, self.manual_brightness)
        return True

    def refresh_state(self, drv: Optional[ILI9341TouchDriver] = None):
        try:
            data = self._api("GET", "/api/tft/state")
            self._apply_remote_ctrl(data.get("remote_ctrl"), drv=drv)
            w = float(((data.get("snapshot") or {}).get("energy_live") or {}).get("total_watts") or 0)
            if w > 0:
                self._power_wave = (self._power_wave + [w])[-10:]
            data["power_wave"] = list(self._power_wave)
            data["toast"] = self.toast if time.time() < self.toast_until else ""
            data["standby_style"] = self.standby_style
            data["qr_target"] = self.qr_target
            data["brightness"] = self.manual_brightness if self.manual_brightness is not None else 100
            self.state = data
        except Exception:
            self.state.setdefault("power_wave", list(self._power_wave))
            self.state["toast"] = self.toast if time.time() < self.toast_until else ""
            self.state["standby_style"] = self.standby_style
            self.state["qr_target"] = self.qr_target

    def set_toast(self, msg: str, secs: float = 3.0):
        self.toast = msg
        self.toast_until = time.time() + secs
        self.state["toast"] = msg

    def _get_primary_pc(self) -> Optional[Dict[str, Any]]:
        pcs = ((self.state.get("compute_pool") or {}).get("elastic_pc_nodes")) or []
        return pcs[0] if pcs else None

    def handle_touch(self, x: int, y: int, drv: Optional[ILI9341TouchDriver] = None) -> Optional[str]:
        self.last_touch_ts = time.time()
        act = hit_test(self.screen, x, y)
        if not act:
            return None

        if act == "cycle_standby_style":
            self.standby_style = (self.standby_style + 1) % len(STANDBY_STYLE_NAMES)
            self.state["standby_style"] = self.standby_style
            return act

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

        if act.startswith("node_row_"):
            idx = int(act.split("_")[-1])
            nodes = list(((self.state.get("snapshot") or {}).get("nodes") or {}).keys())
            if idx < len(nodes):
                self.selected_node_id = nodes[idx]
                self.screen = "node_detail"
            return act

        if act == "open_qr":
            self.screen = "qr"
            return act

        if act == "qr_switch":
            self.qr_target = (self.qr_target + 1) % 2
            self.state["qr_target"] = self.qr_target
            return act

        if act == "open_settings":
            self.screen = "settings"
            return act

        if act == "set_theme_toggle":
            self.theme = "light" if self.theme == "dark" else "dark"
            self.set_toast(f"已切換為{'亮色' if self.theme == 'light' else '深色'}主題")
            return act

        if act == "set_standby_style":
            self.standby_style = (self.standby_style + 1) % len(STANDBY_STYLE_NAMES)
            self.state["standby_style"] = self.standby_style
            self.set_toast(f"待機風格：{STANDBY_STYLE_NAMES[self.standby_style]}")
            return act

        if act.startswith("set_bright_"):
            val = int(act.split("_")[-1])
            self.manual_brightness = val
            self.state["brightness"] = val
            if drv:
                drv.set_backlight(val)
            self.set_toast(f"背光亮度已設為 {val}%")
            return act

        if act == "start_calibrate":
            self.cal_points = []
            self.screen = "calibrate"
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
                    self.set_toast("指令已執行完成")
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
            if act == "alert_ai_heal":
                wd = self.state.get("watchdog_open")
                if wd and wd.get("id"):
                    self._api("POST", f"/api/ai-watchdog/incidents/{wd['id']}/heal", {})
                    self.set_toast("已執行 AI 白名單修復")
                else:
                    self._api("POST", "/api/ai-watchdog/audit", {})
                    self.set_toast("已啟動 AI 全機櫃健檢")
                self.screen = "overview"
            elif act == "alert_ack":
                wd = self.state.get("watchdog_open")
                if wd and wd.get("id"):
                    self._api("POST", f"/api/ai-watchdog/incidents/{wd['id']}/resolve", {})
                self._api("POST", "/api/alerts/acknowledge", {})
                self.screen = "overview"
                self.set_toast("告警已標記為已讀")
            elif act == "alert_silence":
                self._api("POST", "/api/alerts/silence", {"minutes": 60})
                self.screen = "overview"
                self.set_toast("已靜音告警 1 小時")
            elif act == "act_node_wol":
                if self.selected_node_id:
                    self._api("POST", f"/api/compute-pool/{self.selected_node_id}/wol", {})
                    self.set_toast("已發送 WoL 喚醒封包")
            elif act == "act_pc_toggle_or_wol":
                pc = self._get_primary_pc()
                if not pc:
                    self.set_toast("尚未註冊彈性電腦節點")
                elif pc.get("online"):
                    new_en = not bool(pc.get("compute_pool_active"))
                    self._api("POST", f"/api/compute-pool/{pc['id']}/toggle", {"enabled": new_en})
                    self.set_toast("RTX4070 已併入算力池" if new_en else "已釋放 RTX4070 顯卡")
                    self.refresh_state()
                else:
                    self._api("POST", f"/api/compute-pool/{pc['id']}/wol", {})
                    self.set_toast("已發送電腦 WoL 開機")
            elif act == "act_restart_openclaw":
                self._api("POST", "/api/docker/jetson_nano/openclaw/restart", {})
                self.set_toast("已重啟 OpenClaw 容器")
            elif act == "act_restart_webui":
                self._api("POST", "/api/docker/kali_pi4_8g/open-webui/restart", {})
                self.set_toast("已重啟 Open WebUI 容器")
            elif act == "act_scan_lan":
                self._api("GET", "/api/lan/devices?refresh=true")
                self.set_toast("已完成區網裝置掃描")
            elif act == "act_night_wake":
                self._api("POST", "/api/night-mode/wake", {})
                self.set_toast("已發送全櫃喚醒")
            elif act == "act_ha_fan":
                self._api("POST", "/api/ha/toggle", {"entity_id": "switch.rack_exhaust_fan", "state": "toggle"})
                self.set_toast("已切換排風扇")
            elif act == "act_backup":
                self._api("POST", "/api/backups/create", {"sync_remote": True})
                self.set_toast("已完成加密備份")
            elif act == "act_morning":
                self._api("POST", "/api/system/morning-briefing?push_alert=true", {})
                self.set_toast("綜合晨報已推播")
            elif act == "act_ups_dryrun":
                self._api("POST", "/api/ups/test-sequence", {})
                self.set_toast("UPS 關機演練通過")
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
            selected_node_id=self.selected_node_id,
            cal_step=len(self.cal_points),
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
            logger.info("✓ 首張 v5.1 320×240 待機看板已推送至 ILI9341 (hw_ready=%s)", drv.hw_ready)
            while True:
                now = time.time()
                if self.screen == "calibrate":
                    raw = drv.read_raw_touch()
                    if raw:
                        release_count = 0
                        if not was_pressed:
                            was_pressed = True
                            self.cal_points.append(raw)
                            logger.info("Calibrate point %d/4 raw=%s", len(self.cal_points), raw)
                            if len(self.cal_points) >= 4:
                                drv.apply_4point_calibration(self.cal_points)
                                self.cal_points = []
                                self.screen = "settings"
                                self.set_toast("4 點觸控校準已儲存")
                            drv.display_image(self.current_image())
                        time.sleep(0.05)
                        continue
                    elif was_pressed:
                        release_count += 1
                        if release_count >= 3:
                            was_pressed = False
                            release_count = 0
                    time.sleep(0.05)
                    continue

                pt = drv.read_touch()
                if pt:
                    release_count = 0
                    if not was_pressed:
                        was_pressed = True
                        logger.info("Touch detected at (%d, %d) on screen=%s", pt[0], pt[1], self.screen)
                        if drv.brightness == 0:
                            drv.set_backlight(self.manual_brightness or 100)
                            self.last_touch_ts = now
                        else:
                            act = self.handle_touch(pt[0], pt[1], drv=drv)
                            logger.info("Touch action=%s -> screen=%s", act, self.screen)
                        drv.display_image(self.current_image())
                    time.sleep(0.05)
                    continue
                elif was_pressed:
                    release_count += 1
                    if release_count >= 3:
                        was_pressed = False
                        release_count = 0

                idle = now - self.last_touch_ts
                night = bool(((self.state.get("snapshot") or {}).get("night_mode") or {}).get("active"))
                hr = datetime.datetime.now().hour
                allow_sleep = self.idle_sleep_secs > 0
                deep_night_off = allow_sleep and (1 <= hr < 7) and idle > 60
                if self.manual_brightness == 0:
                    drv.set_backlight(0)
                elif (allow_sleep and idle > self.idle_sleep_secs) or deep_night_off:
                    drv.set_backlight(0)
                elif self.manual_brightness is not None:
                    drv.set_backlight(self.manual_brightness)
                elif night:
                    drv.set_backlight(15)
                else:
                    drv.set_backlight(100)

                if idle > self.idle_standby_secs and self.screen not in ("standby", "alert_banner"):
                    self.screen = "standby"

                if (now - last_refresh) >= 2.0:
                    self.refresh_state(drv=drv)
                    # P0-2 / S3: 新未讀關鍵告警或 AI Watchdog 未解決異常自動亮屏彈窗
                    wd_open = self.state.get("watchdog_open")
                    if wd_open and wd_open.get("id") != self._seen_watchdog_id:
                        self._seen_watchdog_id = wd_open.get("id")
                        self.screen = "alert_banner"
                        self.last_touch_ts = now
                        drv.set_backlight(90)
                    al = next((a for a in (self.state.get("alerts_recent") or []) if not a.get("acknowledged")), None)
                    if al and al.get("id") != self._seen_alert_id:
                        self._seen_alert_id = al.get("id")
                        self.screen = "alert_banner"
                        self.last_touch_ts = now
                        drv.set_backlight(80)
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
        root.title("Rack Master v5.1 — 2.8\" ILI9341 (320×240) 方案 D 全套互動模擬器")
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
    parser = argparse.ArgumentParser(description="Rack Master 2.8-inch ILI9341 Touch UI v5.1")
    parser.add_argument("--api", default="http://127.0.0.1:8080")
    parser.add_argument("--theme", default="dark", choices=["dark", "light"])
    parser.add_argument("--simulate", action="store_true", help="啟動桌面端 2× 互動觸控模擬視窗")
    parser.add_argument("--render-all", default="", help="輸出全套 320×240 PNG 至指定資料夾")
    args = parser.parse_args()

    app = RackTouchApp(api_base=args.api, theme=args.theme)
    app.refresh_state()
    if args.render_all:
        os.makedirs(args.render_all, exist_ok=True)
        for scr in ("standby", "overview", "nodes", "node_detail", "quant", "quick", "quick2", "settings", "qr", "alert_banner"):
            out_p = os.path.join(args.render_all, f"tft_{scr}.png")
            render_screen(app.state, screen=scr, theme=args.theme).save(out_p)
            print("Rendered:", out_p)
    elif args.simulate:
        app.run_desktop_simulator(scale=2)
    else:
        app.run_hardware_loop()


if __name__ == "__main__":
    main()
