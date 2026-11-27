import paramiko
import time

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.50.229', username='nono-jetson-nano', password='50915133', timeout=15)

print("Connected to Jetson Nano (192.168.50.229)")

# Step 1: Check Docker service and existing containers
cmd = "echo 50915133 | sudo -S docker ps -a"
stdin, stdout, stderr = ssh.exec_command(cmd)
stdin.close()
print("Existing Docker containers:\n" + stdout.read().decode())

# Step 2: Deploy Open WebUI container pointing to Xavier Ollama (192.168.50.253:11435)
deploy_webui_cmd = """
echo 50915133 | sudo -S docker stop open-webui 2>/dev/null || true
echo 50915133 | sudo -S docker rm open-webui 2>/dev/null || true
echo 50915133 | sudo -S docker run -d \
  --name open-webui \
  --restart always \
  -p 3000:8080 \
  -e OLLAMA_BASE_URL=http://192.168.50.253:11435 \
  -e WEBUI_AUTH=False \
  -v open-webui:/app/backend/data \
  ghcr.io/open-webui/open-webui:main
"""
print("Starting Open WebUI deployment...")
stdin, stdout, stderr = ssh.exec_command(deploy_webui_cmd)
stdin.close()
print(stdout.read().decode())
print(stderr.read().decode())

# Step 3: Deploy OpenClaw container pointing to Xavier OpenAI API (192.168.50.253:11435/v1)
deploy_openclaw_cmd = """
echo 50915133 | sudo -S docker stop openclaw 2>/dev/null || true
echo 50915133 | sudo -S docker rm openclaw 2>/dev/null || true
echo 50915133 | sudo -S docker run -d \
  --name openclaw \
  --restart always \
  -p 18789:18789 \
  -e OPENAI_BASE_URL=http://192.168.50.253:11435/v1 \
  -e OPENAI_API_KEY=ollama \
  -v openclaw-data:/data \
  ghcr.io/openclaw/openclaw:latest
"""
print("Starting OpenClaw deployment...")
stdin, stdout, stderr = ssh.exec_command(deploy_openclaw_cmd)
stdin.close()
print(stdout.read().decode())
print(stderr.read().decode())

ssh.close()
print("Deployment commands dispatched.")
