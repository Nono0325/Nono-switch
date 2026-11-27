import requests

print("Pulling qwen2.5:1.5b on Xavier Ollama...")
try:
    r = requests.post("http://192.168.50.253:11435/api/pull", json={"name": "qwen2.5:1.5b", "stream": False}, timeout=300)
    print("Pull result:", r.json())
except Exception as e:
    print("Pull error:", e)
