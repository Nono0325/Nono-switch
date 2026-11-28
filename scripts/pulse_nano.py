import paramiko

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect("192.168.50.105", username="nono-pi4-4g-02", password="50915133", timeout=5)

cmd = "pinctrl set 27 op dl && sleep 0.5 && pinctrl set 27 op dh && echo 'Nano power pulse sent!'"
stdin, stdout, stderr = ssh.exec_command(cmd)
stdin.close()
print("STDOUT:", stdout.read().decode())
print("STDERR:", stderr.read().decode())
ssh.close()
