import requests
import time

print("Testing Xavier Ollama with model resident in memory...")
t0 = time.time()
try:
    r = requests.post("http://192.168.50.253:11435/api/generate", json={
        "model": "qwen2.5:7b",
        "prompt": "請用一句話說：你好！",
        "stream": False
    }, timeout=120)
    dt = time.time() - t0
    print(f"Success in {dt:.2f}s! Response: {r.json().get('response')}")
    print(f"Eval count: {r.json().get('eval_count')} tokens, eval duration: {r.json().get('eval_duration') / 1e9:.2f}s")
except Exception as e:
    print(f"Failed after {time.time() - t0:.2f}s: {e}")
