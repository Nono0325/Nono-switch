import paramiko

with open("agents/jetson/agent.py", "r", encoding="utf-8") as f:
    agent_code = f.read()

hosts = [
    ("192.168.50.229", "nono-jetson-nano", "50915133", "/home/nono-jetson-nano/rack-agent/agent.py"),
    ("192.168.50.253", "mark", "ingrenn", "/home/mark/rack-agent/agent.py")
]

for ip, user, pwd, remote_path in hosts:
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(ip, username=user, password=pwd, timeout=10)
        sftp = ssh.open_sftp()
        try:
            sftp.mkdir(f"/home/{user}/rack-agent")
        except Exception:
            pass
        with sftp.file(remote_path, "w") as rf:
            rf.write(agent_code)
        sftp.close()
        print(f"[{ip}] Synced {remote_path}")
        
        # Restart rack-agent service
        stdin, stdout, stderr = ssh.exec_command(f"echo {pwd} | sudo -S systemctl restart rack-agent")
        stdin.close()
        print(f"[{ip}] Restarted rack-agent: {stdout.read().decode().strip()}")
        ssh.close()
    except Exception as e:
        print(f"[{ip}] Error: {e}")
