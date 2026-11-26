import paramiko
import time

HOST = '192.168.50.105'
USER = 'nono-pi4-4g-02'
PASS = '50915133'

print("Connecting to Master Pi (192.168.50.105)...")
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=10)
sftp = ssh.open_sftp()

files_to_sync = [
    ('master/config.yaml', '/home/nono-pi4-4g-02/rack-master/master/config.yaml'),
    ('master/main.py', '/home/nono-pi4-4g-02/rack-master/master/main.py'),
    ('master/services/discovery.py', '/home/nono-pi4-4g-02/rack-master/master/services/discovery.py'),
    ('master/services/collector.py', '/home/nono-pi4-4g-02/rack-master/master/services/collector.py'),
    ('master/static/index.html', '/home/nono-pi4-4g-02/rack-master/master/static/index.html'),
]

for local_p, remote_p in files_to_sync:
    print(f"Uploading {local_p} -> {remote_p} ...")
    sftp.put(local_p, remote_p)

sftp.close()
print("Uploads complete!")

print("Restarting rack-master.service on Master Pi...")
stdin, stdout, stderr = ssh.exec_command('echo 50915133 | sudo -S systemctl restart rack-master.service')
time.sleep(2)
stdin, stdout, stderr = ssh.exec_command('systemctl is-active rack-master.service')
print("Master service status:", stdout.read().decode().strip())

ssh.close()
