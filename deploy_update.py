import paramiko
import os

HOST = '192.168.50.105'
USER = 'nono-pi4-4g-02'
PASS = '50915133'

print("Connecting to Pi 4 via SSH/SFTP...")
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect(HOST, port=22, username=USER, password=PASS, timeout=10)
sftp = ssh.open_sftp()

files_to_sync = [
    ('master/main.py', '/home/nono-pi4-4g-02/rack-master/master/main.py'),
    ('master/services/collector.py', '/home/nono-pi4-4g-02/rack-master/master/services/collector.py'),
    ('master/static/index.html', '/home/nono-pi4-4g-02/rack-master/master/static/index.html'),
]

for local_p, remote_p in files_to_sync:
    print(f"Uploading {local_p} -> {remote_p} ...")
    sftp.put(local_p, remote_p)

sftp.close()
print("Uploads complete!")

print("Restarting rack-master.service on Pi 4...")
stdin, stdout, stderr = ssh.exec_command('echo 50915133 | sudo -S systemctl restart rack-master.service')
print("STDOUT:", stdout.read().decode())
print("STDERR:", stderr.read().decode())

stdin, stdout, stderr = ssh.exec_command('systemctl is-active rack-master.service')
print("Service status:", stdout.read().decode().strip())

ssh.close()
