import paramiko
import time
import urllib.request
import json

HOST = '192.168.50.12'
USER = 'nono-pi4-4g'
PASS = '50915133'

print("Connecting to Nono-PI4-4g (192.168.50.12)...")
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=10)

def run_cmd(cmd):
    print(f">> {cmd}")
    stdin, stdout, stderr = ssh.exec_command(cmd)
    out = stdout.read().decode()
    err = stderr.read().decode()
    if out.strip():
        print("OUT:", out.strip()[-300:])
    if err.strip():
        print("ERR:", err.strip()[-300:])
    return out

# 1. Install packages
print("Installing python3-fastapi, python3-uvicorn, python3-psutil...")
run_cmd(f"echo {PASS} | sudo -S apt-get update -y && echo {PASS} | sudo -S apt-get install -y python3-fastapi python3-uvicorn python3-psutil")

# 2. Setup directory
run_cmd("mkdir -p /home/nono-pi4-4g/rack-agent")

# 3. SFTP upload agent.py
sftp = ssh.open_sftp()
sftp.put("agents/rpi_worker/agent.py", "/home/nono-pi4-4g/rack-agent/agent.py")
sftp.close()
print("Uploaded agent.py successfully!")

# 4. Create systemd unit
service_unit = f"""[Unit]
Description=Rack Master Worker Agent (Nono-PI4-4g Home Assistant)
After=network.target

[Service]
Type=simple
User={USER}
WorkingDirectory=/home/{USER}/rack-agent
Environment=AGENT_ID=rpi_4g_ha
Environment=AGENT_NAME=Nono-PI4-4g (Home Assistant)
Environment=AGENT_PORT=9100
ExecStart=/usr/bin/python3 /home/{USER}/rack-agent/agent.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
"""

unit_cmd = f"echo '{service_unit}' | sudo tee /etc/systemd/system/rack-agent.service"
run_cmd(f"echo {PASS} | sudo -S bash -c \"{unit_cmd}\"")

# 5. Enable & start service
run_cmd(f"echo {PASS} | sudo -S systemctl daemon-reload")
run_cmd(f"echo {PASS} | sudo -S systemctl enable --now rack-agent.service")
time.sleep(2)
run_cmd("systemctl status rack-agent.service --no-pager")

ssh.close()

# 6. Verify HTTP
time.sleep(1)
try:
    with urllib.request.urlopen("http://192.168.50.12:9100/api/status", timeout=3) as resp:
        data = json.loads(resp.read().decode())
        print("\n>>> AGENT STATUS SUCCESS! <<<")
        print(json.dumps(data, indent=2, ensure_ascii=False))
except Exception as e:
    print("\n>>> AGENT HTTP ERROR:", e)
