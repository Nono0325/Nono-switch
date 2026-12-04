# ==============================================================================
#  Rack Master v6.0 - Dueling DDQN 離線追蹤驅動訓練器 (RTX 4070 / PC Trainer)
#  使用本叢集實測異質硬體曲線 (RTX 4070 12GB + Jetson AGX Xavier + Jetson Nano + Cloud)
#  進行 Prioritized Experience Replay (PER) + Double DQN 訓練，並匯出輕量權重至 Pi 4
# ==============================================================================

import os
import sys
import math
import time
import random
import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from services.drl_scheduler import DuelingDDQNScheduler, DEFAULT_WEIGHTS_PATH


def sample_cluster_state(rng: random.Random):
    pc_online = rng.random() < 0.72
    pc_yielding = pc_online and (rng.random() < 0.15)
    pc_hot = ["qwen2.5:14b"] if (pc_online and rng.random() < 0.6) else (["qwen2.5:7b"] if (pc_online and rng.random() < 0.5) else [])
    xav_hot = ["qwen2.5:7b"] if rng.random() < 0.75 else ["qwen2.5:1.5b"]
    return [
        {
            "id": "pc_rtx4070",
            "name": "Nono RTX 4070 PC",
            "online": pc_online,
            "ollama_url": "http://192.168.50.59:11434",
            "gpu_name": "NVIDIA GeForce RTX 4070",
            "vram_total_mb": 12282,
            "vram_free_mb": rng.randint(2500, 9800),
            "gpu_util_pct": rng.uniform(5, 85) if pc_online else 0.0,
            "temp_c": rng.uniform(42, 68),
            "queue_depth": rng.randint(0, 3),
            "models_hot": pc_hot,
            "models_cold": [m for m in ("qwen2.5:14b", "qwen2.5:7b", "deepseek-r1:14b") if m not in pc_hot],
            "yielding": pc_yielding,
            "privacy_zone": "lan_trusted",
            "services": ["llm_ollama"],
        },
        {
            "id": "jetson_agx",
            "name": "Jetson AGX Xavier",
            "online": True,
            "ollama_url": "http://192.168.50.253:11435",
            "gpu_name": "Volta 512-core",
            "vram_total_mb": 16384,
            "vram_free_mb": rng.randint(6000, 12500),
            "gpu_util_pct": rng.uniform(10, 75),
            "temp_c": rng.uniform(48, 76),
            "queue_depth": rng.randint(0, 4),
            "models_hot": xav_hot,
            "models_cold": [m for m in ("qwen2.5:7b", "qwen2.5:1.5b", "qwen2.5-coder:7b") if m not in xav_hot],
            "yielding": False,
            "privacy_zone": "lan_trusted",
            "services": ["llm_ollama"],
        },
        {
            "id": "cloud_sketch_api",
            "name": "Cloud Semantic Sketch",
            "online": rng.random() < 0.95,
            "ollama_url": "",
            "gpu_name": "Cloud H100",
            "vram_total_mb": 81920,
            "vram_free_mb": 65536,
            "gpu_util_pct": 25.0,
            "temp_c": 40.0,
            "queue_depth": rng.randint(0, 1),
            "models_hot": ["qwen2.5:14b", "qwen2.5:7b", "gpt-4o-mini"],
            "models_cold": [],
            "yielding": False,
            "privacy_zone": "external_cloud",
            "services": ["cloud_llm"],
        },
    ]


def train_dueling_ddqn(episodes: int = 4000, output_path: str = DEFAULT_WEIGHTS_PATH, seed: int = 2026) -> dict:
    t0 = time.time()
    rng = random.Random(seed)
    sched = DuelingDDQNScheduler(weights_path="", enable_action_masking=True, enable_queue_cold_model=True)
    sched.weights_loaded = True  # 訓練中直接使用網路輸出做 epsilon-greedy

    replay = []
    gamma = 0.85
    hits = 0
    total_reward = 0.0

    for ep in range(1, episodes + 1):
        eps = max(0.05, 0.55 * (1.0 - ep / episodes))
        caps = sample_cluster_state(rng)
        req_model = rng.choice(["qwen2.5:14b", "qwen2.5:7b", "qwen2.5:1.5b"])
        in_tok = rng.randint(40, 480)
        out_tok = rng.randint(30, 200)
        deadline = rng.choice([3.5, 6.0, 10.0, 16.0])
        priv = rng.choice(["low", "medium", "high", "secret"])
        allow_cloud = (priv == "low" and rng.random() < 0.5)

        dec = sched.select_node(
            capabilities=caps,
            requested_model=req_model,
            est_input_tokens=in_tok,
            est_output_tokens=out_tok,
            deadline_secs=deadline,
            privacy_level=priv,
            allow_cloud=allow_cloud,
            epsilon_explore=eps,
        )
        ctx = sched._pending_decisions.pop(dec["decision_id"], None)
        if not ctx:
            continue

        # 模擬實體雜訊下之實際完成時間
        pred_t = ctx["pred"]["T_pred_secs"]
        actual_t = max(0.25, pred_t * rng.uniform(0.88, 1.14))
        miss = 1.0 if actual_t > deadline else 0.0
        if miss == 0.0:
            hits += 1
        g_pen = float(ctx["pred"]["G_resource"])
        p_pen = 0.0 if ctx["pred"]["P_forbidden"] else float(ctx["pred"]["P_privacy"])
        reward = -(1.2 * (actual_t / max(1.0, deadline)) + 4.5 * miss + 0.2 * g_pen + 0.3 * p_pen)
        total_reward += reward

        # 下一狀態 (Double DQN target)
        next_caps = sample_cluster_state(rng)
        next_preds = [
            sched.predictor.predict(nd, req_model, in_tok, out_tok, priv, allow_cloud)
            for nd in next_caps
        ]
        next_mask = np.array([bool(p["online"] and not p["P_forbidden"] and p["vram_fit"] and p["T_pred_secs"] <= deadline) for p in next_preds], dtype=bool)
        if not np.any(next_mask):
            next_mask = np.array([bool(p["online"] and not p["P_forbidden"]) for p in next_preds], dtype=bool)
        next_X = sched.build_feature_matrix(next_preds, next_caps, deadline)

        q_next_online, _ = sched.online_net.forward(next_X, next_mask)
        best_next_a = int(np.argmax(q_next_online))
        q_next_target, _ = sched.target_net.forward(next_X, next_mask)
        next_val = float(q_next_target[best_next_a]) if np.any(next_mask) else 0.0
        target_q = reward + gamma * max(-8.0, min(2.0, next_val))

        td_err = sched.online_net.train_step(ctx["X"], ctx["mask"], ctx["action_idx"], target_q, lr=0.004)
        replay.append((td_err + 0.05, ctx["X"], ctx["mask"], ctx["action_idx"], target_q))
        if len(replay) > 800:
            replay.pop(0)

        # PER 優先經驗回放批次更新
        if len(replay) >= 32 and ep % 4 == 0:
            prios = np.array([r[0] for r in replay], dtype=np.float64)
            probs = prios / np.sum(prios)
            idxs = np.random.choice(len(replay), size=12, p=probs)
            for bi in idxs:
                _, bx, bm, ba, bt = replay[int(bi)]
                new_td = sched.online_net.train_step(bx, bm, ba, bt, lr=0.0025)
                replay[int(bi)] = (new_td + 0.05, bx, bm, ba, bt)

        if ep % 60 == 0:
            sched.target_net.copy_from(sched.online_net)

    sched.trained_episodes = episodes
    sched.save_weights(output_path)
    dt = round(time.time() - t0, 2)
    return {
        "episodes": episodes,
        "sla_hit_rate_pct": round((hits / max(1, episodes)) * 100.0, 2),
        "avg_reward": round(total_reward / max(1, episodes), 4),
        "elapsed_secs": dt,
        "weights_path": output_path,
    }


if __name__ == "__main__":
    res = train_dueling_ddqn()
    print("Dueling DDQN training complete:", res)
