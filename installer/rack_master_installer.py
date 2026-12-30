# ==============================================================================
#  Rack Master OS - Windows 獨立一鍵安裝與啟動精靈 (RackMaster-Installer.exe)
#  功能：免預裝 Git，自動偵測/安裝 Python、從 GitHub 拉取最新 Rack Master OS、
#        建立隔離 .venv、安裝依賴、建立桌面捷徑／開機自啟並一鍵啟動瀏覽器。
# ==============================================================================

import io
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile
import tkinter as tk
from tkinter import filedialog, messagebox

REPO_ZIP_URL = "https://github.com/Nono0325/Nono-switch/archive/refs/heads/main.zip"
DEFAULT_INSTALL_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
    "RackMasterOS",
)


def find_system_python() -> str:
    """尋找本機可用的 Python 3.10+（跳過 Microsoft Store 佔位符與自身 frozen exe）"""
    candidates = []
    for cmd in ("python", "py"):
        p = shutil.which(cmd)
        if p and "WindowsApps" not in p:
            candidates.append(p)
    local_py = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python")
    if os.path.isdir(local_py):
        for sub in sorted(os.listdir(local_py), reverse=True):
            exe = os.path.join(local_py, sub, "python.exe")
            if os.path.isfile(exe):
                candidates.append(exe)
    for c in candidates:
        try:
            args = [c, "-3", "-c", "import sys;print(sys.executable);print(sys.version_info[:2])"] if c.lower().endswith("py.exe") else [c, "-c", "import sys;print(sys.executable);print(sys.version_info[:2])"]
            r = subprocess.run(args, capture_output=True, text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0 and "(" in r.stdout:
                lines = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
                if len(lines) >= 2 and os.path.isfile(lines[0]):
                    ver = eval(lines[1])
                    if isinstance(ver, tuple) and ver >= (3, 10):
                        return lines[0]
        except Exception:
            continue
    return ""


class RackInstallerGui:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Rack Master OS 安裝程式")
        self.root.geometry("680x520")
        self.root.minsize(640, 480)
        self.dark = True
        self.installing = False

        self.install_dir = tk.StringVar(value=DEFAULT_INSTALL_DIR)
        self.demo_mode = tk.BooleanVar(value=False)
        self.create_shortcut = tk.BooleanVar(value=True)
        self.auto_start = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="就緒：點選「開始一鍵安裝」將自動從 GitHub 取得最新版並完成部署。")

        self._build_ui()
        self._apply_theme()

    def _build_ui(self):
        self.wrap = tk.Frame(self.root, padx=22, pady=18)
        self.wrap.pack(fill="both", expand=True)

        # Header
        self.hdr = tk.Frame(self.wrap)
        self.hdr.pack(fill="x", pady=(0, 14))
        left = tk.Frame(self.hdr)
        left.pack(side="left")
        self.title_lbl = tk.Label(left, text="Rack Master OS 安裝精靈", font=("Segoe UI", 16, "bold"))
        self.title_lbl.pack(anchor="w")
        self.sub_lbl = tk.Label(left, text="自動從 GitHub 抓取最新主控＋獨立雲端 NAS · 隔離虛擬環境 · 零手動設定", font=("Segoe UI", 9))
        self.sub_lbl.pack(anchor="w", pady=(2, 0))

        self.btn_theme = tk.Button(self.hdr, text="淺色", command=self.toggle_theme, padx=10, pady=4, relief="solid", bd=1)
        self.btn_theme.pack(side="right")

        # Install Path Card
        self.path_card = tk.Frame(self.wrap, padx=14, pady=12, relief="solid", bd=1)
        self.path_card.pack(fill="x", pady=(0, 12))
        self.path_lbl = tk.Label(self.path_card, text="安裝目錄", font=("Segoe UI", 9, "bold"))
        self.path_lbl.pack(anchor="w", pady=(0, 6))
        prow = tk.Frame(self.path_card)
        prow.pack(fill="x")
        self.prow = prow
        self.path_entry = tk.Entry(prow, textvariable=self.install_dir, font=("Consolas", 10), relief="solid", bd=1)
        self.path_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.btn_browse = tk.Button(prow, text="瀏覽...", command=self.browse_dir, padx=12, pady=3, relief="solid", bd=1)
        self.btn_browse.pack(side="left", padx=(8, 0))

        # Options
        self.opt_card = tk.Frame(self.wrap, padx=14, pady=10, relief="solid", bd=1)
        self.opt_card.pack(fill="x", pady=(0, 12))
        self.chk_shortcut = tk.Checkbutton(self.opt_card, text="建立桌面捷徑（Rack Master OS.lnk）", variable=self.create_shortcut, anchor="w")
        self.chk_shortcut.pack(fill="x")
        self.chk_autostart = tk.Checkbutton(self.opt_card, text="設定 Windows 開機自動背景啟動", variable=self.auto_start, anchor="w")
        self.chk_autostart.pack(fill="x")
        self.chk_demo = tk.Checkbutton(self.opt_card, text="以零硬體 Demo 沙盒模式啟動（6 節點虛擬機櫃展示）", variable=self.demo_mode, anchor="w")
        self.chk_demo.pack(fill="x")

        # Log console
        self.log_box = tk.Text(self.wrap, height=11, font=("Consolas", 9), relief="solid", bd=1, wrap="word", state="disabled")
        self.log_box.pack(fill="both", expand=True, pady=(0, 12))

        # Bottom controls
        self.foot = tk.Frame(self.wrap)
        self.foot.pack(fill="x")
        self.status_lbl = tk.Label(self.foot, textvariable=self.status_var, font=("Segoe UI", 9), anchor="w")
        self.status_lbl.pack(side="left", fill="x", expand=True)

        self.btn_open = tk.Button(self.foot, text="開啟機櫃網頁", command=lambda: webbrowser.open("http://127.0.0.1:8080"), padx=12, pady=6, relief="solid", bd=1)
        self.btn_open.pack(side="right", padx=(6, 0))
        self.btn_install = tk.Button(self.foot, text="開始一鍵安裝", command=self.start_install, padx=16, pady=6, relief="solid", bd=1, font=("Segoe UI", 9, "bold"))
        self.btn_install.pack(side="right")

    def _apply_theme(self):
        if self.dark:
            bg, sf, sf2, fg, mut, ac_bg, ac_fg = "#0B0C0E", "#111316", "#181B20", "#F9FAFB", "#9CA3AF", "#F9FAFB", "#111827"
            self.btn_theme.config(text="淺色")
        else:
            bg, sf, sf2, fg, mut, ac_bg, ac_fg = "#F8F9FA", "#FFFFFF", "#F3F4F6", "#111827", "#6B7280", "#111827", "#FFFFFF"
            self.btn_theme.config(text="深色")

        self.root.configure(bg=bg)
        for f in (self.wrap, self.hdr, self.foot):
            f.configure(bg=bg)
        for c in self.hdr.winfo_children():
            if isinstance(c, tk.Frame):
                c.configure(bg=bg)
        self.title_lbl.configure(bg=bg, fg=fg)
        self.sub_lbl.configure(bg=bg, fg=mut)
        self.status_lbl.configure(bg=bg, fg=mut)

        for card in (self.path_card, self.opt_card, self.prow):
            card.configure(bg=sf)
        self.path_lbl.configure(bg=sf, fg=fg)
        self.path_entry.configure(bg=sf2, fg=fg, insertbackground=fg)
        for chk in (self.chk_shortcut, self.chk_autostart, self.chk_demo):
            chk.configure(bg=sf, fg=fg, selectcolor=sf2, activebackground=sf, activeforeground=fg)
        self.log_box.configure(bg=sf, fg=fg)

        for b in (self.btn_theme, self.btn_browse, self.btn_open):
            b.configure(bg=sf, fg=fg, activebackground=sf2, activeforeground=fg)
        self.btn_install.configure(bg=ac_bg, fg=ac_fg, activebackground=sf2, activeforeground=fg)

    def toggle_theme(self):
        self.dark = not self.dark
        self._apply_theme()

    def browse_dir(self):
        d = filedialog.askdirectory(initialdir=self.install_dir.get())
        if d:
            self.install_dir.set(d)

    def log(self, msg: str):
        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(0, _append)

    def set_status(self, msg: str):
        self.root.after(0, lambda: self.status_var.set(msg))

    def start_install(self):
        if self.installing:
            return
        self.installing = True
        self.btn_install.configure(state="disabled", text="安裝中...")
        threading.Thread(target=self._run_install_worker, daemon=True).start()

    def _run_install_worker(self):
        target_dir = os.path.abspath(self.install_dir.get().strip() or DEFAULT_INSTALL_DIR)
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.log(f"[1/6] 準備安裝目錄：{target_dir}")
            os.makedirs(target_dir, exist_ok=True)

            self.set_status("正在檢查本機 Python 3.10+ 環境...")
            py_exe = find_system_python()
            if not py_exe:
                self.log("[2/6] 未偵測到 Python 3.10+，嘗試透過 winget 自動安裝 Python 3.12...")
                self.set_status("正在透過 winget 安裝 Python 3.12（約 1 分鐘）...")
                r = subprocess.run(
                    ["winget", "install", "-e", "--id", "Python.Python.3.12", "--accept-package-agreements", "--accept-source-agreements", "--silent"],
                    capture_output=True, text=True, timeout=300, creationflags=no_win,
                )
                if r.returncode != 0:
                    raise RuntimeError("自動安裝 Python 失敗，請先至 python.org 安裝 Python 3.12 後重試。")
                py_exe = find_system_python()
                if not py_exe:
                    raise RuntimeError("Python 已安裝但尚未生效，請重新開啟本安裝程式一次。")
            self.log(f"[2/6] 已偵測 Python：{py_exe}")

            self.set_status("正在從 GitHub 下載最新 Rack Master OS 原始碼與前端...")
            self.log(f"[3/6] 下載最新封包：{REPO_ZIP_URL}")
            req = urllib.request.Request(REPO_ZIP_URL, headers={"User-Agent": "RackMaster-Installer/1.0"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                zip_data = resp.read()
            self.log(f"      下載完成 ({len(zip_data) / (1024 * 1024):.2f} MB)，正在解壓縮...")

            with zipfile.ZipFile(io.BytesIO(zip_data), "r") as zf:
                names = zf.namelist()
                root_prefix = names[0].split("/")[0] + "/" if names else ""
                for member in zf.infolist():
                    rel = member.filename[len(root_prefix):] if member.filename.startswith(root_prefix) else member.filename
                    if not rel or rel.endswith("/"):
                        continue
                    dest = os.path.join(target_dir, rel.replace("/", os.sep))
                    # 保留既有的資料庫與設定檔，更新時絕不覆蓋使用者資料
                    if os.path.exists(dest) and (rel.startswith("master/data/") or rel == "master/config.yaml"):
                        continue
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with zf.open(member, "r") as src, open(dest, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            self.log("[3/6] 檔案部署完成（已保護既有資料庫與設定）。")

            venv_dir = os.path.join(target_dir, ".venv")
            venv_py = os.path.join(venv_dir, "Scripts", "python.exe")
            if not os.path.isfile(venv_py):
                self.set_status("正在建立隔離虛擬環境 (.venv)...")
                self.log("[4/6] 建立 Python 虛擬環境...")
                subprocess.run([py_exe, "-m", "venv", venv_dir], check=True, creationflags=no_win)
            else:
                self.log("[4/6] 沿用既有虛擬環境 .venv")

            req_file = os.path.join(target_dir, "master", "requirements.txt")
            self.set_status("正在安裝系統依賴套件（首次約 30-90 秒）...")
            uv_bin = shutil.which("uv")
            if uv_bin:
                self.log("[5/6] 偵測到 uv，使用極速模式安裝依賴...")
                subprocess.run([uv_bin, "pip", "install", "--python", venv_py, "-r", req_file], check=True, creationflags=no_win)
            else:
                self.log("[5/6] 使用 pip 安裝依賴套件...")
                subprocess.run([venv_py, "-m", "pip", "install", "--upgrade", "pip", "--quiet"], creationflags=no_win)
                subprocess.run([venv_py, "-m", "pip", "install", "-r", req_file, "--quiet"], check=True, creationflags=no_win)
            self.log("[5/6] 所有相依套件安裝完成。")

            # 建立啟動腳本
            demo_env = "set RACKMASTER_DEMO_MODE=1\r\n" if self.demo_mode.get() else ""
            bat_path = os.path.join(target_dir, "啟動_RackMaster.bat")
            with open(bat_path, "w", encoding="utf-8") as f:
                f.write(
                    "@echo off\r\n"
                    "chcp 65001 >nul\r\n"
                    f"cd /d \"{os.path.join(target_dir, 'master')}\"\r\n"
                    f"{demo_env}"
                    f"\"{venv_py}\" main.py\r\n"
                    "pause\r\n"
                )

            if self.create_shortcut.get():
                ps_sc = (
                    f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Rack Master OS.lnk'));"
                    f"$s.TargetPath='{bat_path}';$s.WorkingDirectory='{target_dir}';$s.Save()"
                )
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_sc], creationflags=no_win)
                self.log("[6/6] 已建立桌面捷徑：Rack Master OS.lnk")

            if self.auto_start.get():
                venv_pyw = os.path.join(venv_dir, "Scripts", "pythonw.exe")
                runner = venv_pyw if os.path.isfile(venv_pyw) else venv_py
                ps_auto = (
                    f"Set-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run' "
                    f"'RackMasterOS' ('\\\"{runner}\\\" \\\"{os.path.join(target_dir, 'master', 'main.py')}\\\"')"
                )
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_auto], creationflags=no_win)
                self.log("[6/6] 已註冊 Windows 開機自動啟動。")

            # 背景啟動 Rack Master 並等待 /api/health 就緒
            self.set_status("正在啟動 Rack Master 主控與獨立 NAS...")
            env = os.environ.copy()
            if self.demo_mode.get():
                env["RACKMASTER_DEMO_MODE"] = "1"
            subprocess.Popen(
                [venv_py, "main.py"],
                cwd=os.path.join(target_dir, "master"),
                env=env,
                creationflags=no_win,
            )

            ready = False
            for _ in range(25):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8080/api/health", timeout=2) as r:
                        if r.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(1)

            if ready:
                self.log("[完成] Rack Master 已啟動！")
                self.log("       主控台：http://127.0.0.1:8080")
                self.log("       雲端 NAS：http://127.0.0.1:8090")
                self.set_status("安裝與啟動成功！已自動開啟瀏覽器。")
                webbrowser.open("http://127.0.0.1:8080")
            else:
                self.log("[提示] 服務正在背景初始化，請稍候點擊「開啟機櫃網頁」。")
                self.set_status("安裝完成，可點擊右下角開啟機櫃網頁。")

        except Exception as e:
            self.log(f"[錯誤] {e}")
            self.set_status(f"安裝中斷：{e}")
            self.root.after(0, lambda err=str(e): messagebox.showerror("安裝失敗", err))
        finally:
            self.installing = False
            self.root.after(0, lambda: self.btn_install.configure(state="normal", text="重新安裝／更新"))


if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    app = tk.Tk()
    RackInstallerGui(app)
    app.mainloop()
