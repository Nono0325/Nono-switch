import os
import sys
import time
import stat
import paramiko

PI_HOST = "192.168.50.105"
PI_USER = "nono-pi4-4g-02"
PI_PASS = "50915133"
REMOTE_BASE = "/home/nono-pi4-4g-02/rack-master"
LOCAL_BASE = r"c:\Nono\NAS"

def run_ssh_cmd(ssh, cmd, sudo=False):
    if sudo:
        cmd = f"echo {PI_PASS} | sudo -S {cmd}"
    print(f"\n[EXEC] {cmd[:120]}...")
    stdin, stdout, stderr = ssh.exec_command(cmd)
    out = stdout.read().decode().strip()
    err = stderr.read().decode().strip()
    if out:
        print("[OUT]", out)
    if err and "password for" not in err:
        print("[ERR]", err)
    return out, err

def sftp_upload_dir(sftp, local_dir, remote_dir):
    try:
        sftp.mkdir(remote_dir)
    except Exception:
        pass

    for item in os.listdir(local_dir):
        if item in [".git", "__pycache__", ".pytest_cache", "venv", ".idea", ".vscode"]:
            continue
        lpath = os.path.join(local_dir, item)
        rpath = remote_dir + "/" + item
        if os.path.isdir(lpath):
            sftp_upload_dir(sftp, lpath, rpath)
        else:
            print(f"  Uploading {item} -> {rpath}")
            sftp.put(lpath, rpath)

def main():
    print("=" * 60)
    print(f"🚀 開始自動化部署 Rack Master 主系統至樹莓派 4 4GB ({PI_HOST})")
    print("=" * 60)

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    print(f"正在連線至 {PI_HOST} (使用者: {PI_USER})...")
    ssh.connect(PI_HOST, port=22, username=PI_USER, password=PI_PASS, timeout=10)
    print("✅ SSH 連線成功！")

    # 1. 建立目標資料夾
    run_ssh_cmd(ssh, f"mkdir -p {REMOTE_BASE}")

    # 2. 透過 SFTP 上傳 master, agents, tests, README.md
    print("\n📦 開始透過 SFTP 上傳專案檔案...")
    sftp = ssh.open_sftp()
    
    dirs_to_upload = ["master", "agents", "tests"]
    for d in dirs_to_upload:
        ld = os.path.join(LOCAL_BASE, d)
        rd = f"{REMOTE_BASE}/{d}"
        if os.path.exists(ld):
            sftp_upload_dir(sftp, ld, rd)

    # 上傳 README.md
    l_readme = os.path.join(LOCAL_BASE, "README.md")
    if os.path.exists(l_readme):
        sftp.put(l_readme, f"{REMOTE_BASE}/README.md")
        print("  Uploading README.md")

    sftp.close()
    print("✅ 所有核心程式碼檔案上傳完成！")

    # 3. 建立 Python 虛擬環境與安裝依賴套件
    print("\n🐍 正在建立樹莓派專屬 Python 虛擬環境 (venv)...")
    run_ssh_cmd(ssh, f"python3 -m venv {REMOTE_BASE}/venv")

    print("\n📦 正在透過 pip 安裝依賴套件 (fastapi, uvicorn, pyyaml, httpx, psutil, paramiko, websockets, pytest)...")
    pip_cmd = (
        f"{REMOTE_BASE}/venv/bin/pip install --upgrade pip && "
        f"{REMOTE_BASE}/venv/bin/pip install -r {REMOTE_BASE}/master/requirements.txt pytest websockets"
    )
    run_ssh_cmd(ssh, pip_cmd)

    # 4. 配置 systemd 守護進程服務
    print("\n⚙️ 配置 systemd 服務 (rack-master.service)...")
    service_content = f"""[Unit]
Description=Rack Master - Home Server Rack Controller
After=network.target network-online.target
Wants=network-online.target

[Service]
Type=simple
User={PI_USER}
WorkingDirectory={REMOTE_BASE}/master
ExecStart={REMOTE_BASE}/venv/bin/python main.py
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
"""
    # 寫入暫存檔並搬移到 /etc/systemd/system/
    sftp = ssh.open_sftp()
    with sftp.file(f"/home/{PI_USER}/rack-master.service", "w") as f:
        f.write(service_content)
    sftp.close()

    run_ssh_cmd(ssh, f"mv /home/{PI_USER}/rack-master.service /etc/systemd/system/rack-master.service", sudo=True)
    run_ssh_cmd(ssh, "systemctl daemon-reload", sudo=True)
    run_ssh_cmd(ssh, "systemctl enable rack-master.service", sudo=True)
    run_ssh_cmd(ssh, "systemctl restart rack-master.service", sudo=True)
    time.sleep(2)

    # 5. 檢查 systemd 服務運行狀態
    print("\n🔍 驗證 systemd 服務運行狀態...")
    run_ssh_cmd(ssh, "systemctl status rack-master.service --no-pager")

    # 6. 在本機 (Pi 內部) 測試 HTTP 與 API
    print("\n🌐 驗證本機 API 端點回應...")
    run_ssh_cmd(ssh, "curl -s http://127.0.0.1:8080/api/devices | head -c 200; echo ''")
    run_ssh_cmd(ssh, "curl -s http://127.0.0.1:8080/api/status | head -c 200; echo ''")

    # 7. 在樹莓派上執行測試套件
    print("\n🧪 在樹莓派上執行自動化測試 (test_all.py)...")
    test_cmd = f"cd {REMOTE_BASE} && {REMOTE_BASE}/venv/bin/python tests/test_all.py"
    run_ssh_cmd(ssh, test_cmd)

    ssh.close()
    print("\n" + "=" * 60)
    print("🎉 Rack Master 主系統已成功部署在樹莓派 4 4GB (Nono-PI4-4g-02) 上！")
    print(f"網頁儀表板網址: http://{PI_HOST}:8080/")
    print("=" * 60)

if __name__ == "__main__":
    main()
