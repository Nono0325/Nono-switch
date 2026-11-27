import paramiko

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.50.105', username='nono-pi4-4g-02', password='50915133', timeout=5)

cmd = """python3 -c "
import glob, gpiod, time
chips = glob.glob('/dev/gpiochip*')
print('Chips:', chips)
chip = gpiod.Chip(chips[0])
line = chip.get_line(27)
line.request(consumer='nano_pwr', type=gpiod.LINE_REQ_DIR_OUT)
line.set_value(1)
time.sleep(0.5)
line.set_value(0)
line.release()
print('Pulsed line 27 on', chips[0])
" """

stdin, stdout, stderr = ssh.exec_command(cmd)
stdin.close()
print("STDOUT:", stdout.read().decode())
print("STDERR:", stderr.read().decode())
ssh.close()
