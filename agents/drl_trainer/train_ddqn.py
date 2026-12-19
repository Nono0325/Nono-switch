# ==============================================================================
#  Rack Master v6.1 - 多步連續佇列與熱模型親和 MDP 訓練器 (Multi-Step DDQN Trainer)
#  對應 v6.1 改進一：
#    1. 建立連續時間 Poisson 到達多步模擬環境 (HeterogeneousRackMDP)：
#       - 第 t 步派發請求會真實增加目標節點的佇列積壓 (queue_depth) 與溫度
#       - 模型熱駐留狀態 (Model Affinity) 跨步延續：已熱載入模型後續享 L=0
#       - RTX 4070 採用馬可夫鏈平滑切換在線 / 遊戲禮讓 / 離線待命
#    2. 嚴格同種子獨立訓練兩組權重：
#       - Ours : Dueling DDQN + SLA Action-Masking -> drl_pretrained_weights.json
#       - ABL-1: Dueling DDQN w/o Action-Masking   -> drl_abl1_nomask_weights.json
# ==============================================================================

import os
import sys
import math
import time
import random
from typing import Dict, Any, List, Tuple
import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from services.drl_scheduler import DuelingDDQNScheduler, DEFAULT_WEIGHTS_PATH, ABL1_WEIGHTS_PATH
from services.latency_predictor import LatencyCostPredictor


class HeterogeneousRackMDP:
    """連續時間 Poisson 到達、真實佇列積壓與熱模型親和 (Model Affinity) 異質機櫃模擬環境"""

    def __init__(self, seed: int = 2026):
        self.rng = random.Random(seed)
        self.truth = LatencyCostPredictor()
        self.reset()

    def reset(self):
        self.pc_online = self.rng.random() < 0.80
        self.pc_yielding = False
        self.pc_hot = ["qwen2.5:14b"] if self.pc_online else []
        self.xav_hot = ["qwen2.5:7b"]
        self.backlog = {"pc_rtx4070": 0.0, "jetson_agx": 0.0, "jetson_nano": 0.0, "cloud_sketch_api": 0.0}
        self.temp = {"pc_rtx4070": 48.0, "jetson_agx": 52.0, "jetson_nano": 45.0, "cloud_sketch_api": 40.0}
        self.burst_remaining = 0

    def advance_clock(self, dt: float):
        """推進系統時間 dt 秒：各節點佇列真實消化、晶片降溫、RTX 4070 馬可夫狀態轉移"""
        for k in self.backlog:
            self.backlog[k] = max(0.0, self.backlog[k] - dt)
        self.temp["pc_rtx4070"] = max(44.0, self.temp["pc_rtx4070"] - dt * 0.45)
        self.temp["jetson_agx"] = max(47.0, self.temp["jetson_agx"] - dt * 0.35)

        # 馬可夫切換 RTX 4070 在線與遊戲禮讓狀態
        if self.pc_online:
            if self.rng.random() < 0.025:
                self.pc_online = False
                self.pc_yielding = False
                self.backlog["pc_rtx4070"] = 0.0
                self.pc_hot = []
            elif self.pc_yielding:
                if self.rng.random() < 0.25:
                    self.pc_yielding = False
            elif self.rng.random() < 0.06:
                self.pc_yielding = True
        else:
            if self.rng.random() < 0.14:
                self.pc_online = True
                self.pc_yielding = False
                self.pc_hot = ["qwen2.5:14b"]

    def get_capabilities(self) -> List[Dict[str, Any]]:
        pc_q = min(6, int(math.ceil(self.backlog["pc_rtx4070"] / 3.0))) if self.pc_online else 0
        xav_q = min(6, int(math.ceil(self.backlog["jetson_agx"] / 3.0)))
        cld_q = min(3, int(math.ceil(self.backlog["cloud_sketch_api"] / 2.5)))
        return [
            {
                "id": "pc_rtx4070",
                "name": "GPU Workstation (RTX 4070)",
                "online": self.pc_online,
                "ollama_url": "http://192.0.2.59:11434",
                "gpu_name": "NVIDIA GeForce RTX 4070",
                "vram_total_mb": 12282,
                "vram_free_mb": 2600 if self.pc_hot else 9600,
                "gpu_util_pct": 78.0 if self.pc_yielding else min(98.0, 12.0 + pc_q * 22.0),
                "temp_c": round(self.temp["pc_rtx4070"], 1),
                "queue_depth": pc_q,
                "models_hot": list(self.pc_hot),
                "models_cold": [m for m in ("qwen2.5:14b", "qwen2.5:7b") if m not in self.pc_hot],
                "yielding": self.pc_yielding,
                "ephemeral": True,
                "privacy_zone": "lan_trusted",
                "services": ["llm_ollama"],
            },
            {
                "id": "jetson_agx",
                "name": "Jetson AGX Xavier",
                "online": True,
                "ollama_url": "http://192.0.2.253:11435",
                "gpu_name": "Volta 512-core",
                "vram_total_mb": 16384,
                "vram_free_mb": 9800 if self.xav_hot else 12800,
                "gpu_util_pct": min(98.0, 15.0 + xav_q * 24.0),
                "temp_c": round(self.temp["jetson_agx"], 1),
                "queue_depth": xav_q,
                "models_hot": list(self.xav_hot),
                "models_cold": [m for m in ("qwen2.5:7b", "qwen2.5:1.5b") if m not in self.xav_hot],
                "yielding": False,
                "ephemeral": False,
                "privacy_zone": "lan_trusted",
                "services": ["llm_ollama"],
            },
            {
                "id": "jetson_nano",
                "name": "Jetson Nano Edge (1.5B)",
                "online": True,
                "ollama_url": "http://192.0.2.229:11434",
                "gpu_name": "Maxwell 128-core",
                "vram_total_mb": 4096,
                "vram_free_mb": 2600,
                "gpu_util_pct": min(95.0, 10.0 + min(4, int(math.ceil(self.backlog["jetson_nano"] / 3.0))) * 22.0),
                "temp_c": round(self.temp["jetson_nano"], 1),
                "queue_depth": min(4, int(math.ceil(self.backlog["jetson_nano"] / 3.0))),
                "models_hot": ["qwen2.5:1.5b"],
                "models_cold": [],
                "tpot_ms": 58.0,
                "yielding": False,
                "ephemeral": False,
                "privacy_zone": "lan_trusted",
                "services": ["llm_ollama"],
            },
            {
                "id": "cloud_sketch_api",
                "name": "Cloud Semantic Sketch",
                "online": True,
                "ollama_url": "",
                "gpu_name": "Cloud H100",
                "vram_total_mb": 81920,
                "vram_free_mb": 65536,
                "gpu_util_pct": 22.0,
                "temp_c": 40.0,
                "queue_depth": cld_q,
                "models_hot": ["qwen2.5:14b", "qwen2.5:7b"],
                "models_cold": [],
                "yielding": False,
                "ephemeral": False,
                "privacy_zone": "external_cloud",
                "services": ["cloud_llm"],
            },
        ]

    def sample_request(self) -> Dict[str, Any]:
        # 突發流量波峰模擬 (Open WebUI + OpenClaw 併發)
        if self.burst_remaining > 0:
            self.burst_remaining -= 1
            dt = self.rng.expovariate(1.0 / 1.35)
        else:
            if self.rng.random() < 0.12:
                self.burst_remaining = self.rng.randint(4, 9)
            dt = self.rng.expovariate(1.0 / 3.8)

        kind = self.rng.choice(["urgent_realtime", "short_qa", "medium_analysis", "heavy_code"])
        if kind == "urgent_realtime":
            model, in_t, out_t, dl = "qwen2.5:1.5b", self.rng.randint(30, 80), self.rng.randint(20, 45), 3.6
        elif kind == "short_qa":
            model, in_t, out_t, dl = "qwen2.5:7b", self.rng.randint(40, 120), self.rng.randint(25, 65), 6.0
        elif kind == "medium_analysis":
            model, in_t, out_t, dl = "qwen2.5:7b", self.rng.randint(120, 320), self.rng.randint(65, 115), 11.0
        else:
            model, in_t, out_t, dl = "qwen2.5:14b", self.rng.randint(180, 400), self.rng.randint(80, 145), 16.5

        priv = self.rng.choice(["low", "medium", "high", "secret"])
        allow_cloud = (priv == "low" and self.rng.random() < 0.45)
        jitter = self.rng.uniform(0.92, 1.08)
        return {
            "dt": dt,
            "model": model,
            "in_tok": in_t,
            "out_tok": out_t,
            "deadline": dl,
            "privacy": priv,
            "allow_cloud": allow_cloud,
            "jitter": jitter,
        }

    def apply_dispatch(self, chosen_node: Dict[str, Any], req: Dict[str, Any]) -> Dict[str, Any]:
        """實際將請求派發到選定節點，計算物理真實耗時並推進節點佇列、溫度與熱模型狀態"""
        real = self.truth.predict(
            chosen_node,
            requested_model=req["model"],
            est_input_tokens=req["in_tok"],
            est_output_tokens=req["out_tok"],
            privacy_level=req["privacy"],
            allow_cloud=req["allow_cloud"],
            enable_queue_cold_model=True,
        )
        service_time = (real["L_secs"] + real["E_secs"]) * req["jitter"]
        actual_e2e = round((real["Q_secs"] + real["X_secs"]) + service_time, 3)
        ttft_ms = round((real["Q_secs"] + real["L_secs"] + real["X_secs"] + 0.32) * 1000.0 * req["jitter"], 1)
        tpot_ms = round(real["tpot_ms"] * req["jitter"], 1)

        # 更新真實狀態轉移 (佇列積壓、升溫、熱模型駐留切換)
        nid = chosen_node["id"]
        if nid in self.backlog:
            self.backlog[nid] = min(22.0, self.backlog[nid] + service_time * 0.72)
        if nid == "pc_rtx4070":
            self.temp["pc_rtx4070"] = min(80.0, self.temp["pc_rtx4070"] + 2.4)
            self.pc_hot = [real["effective_model"]]
        elif nid == "jetson_agx":
            self.temp["jetson_agx"] = min(82.0, self.temp["jetson_agx"] + 2.8)
            self.xav_hot = [real["effective_model"]]

        return {
            "actual_e2e": actual_e2e,
            "ttft_ms": ttft_ms,
            "tpot_ms": tpot_ms,
            "cold_loaded": real["L_secs"] > 0.1,
            "privacy_violation": bool(real["P_forbidden"]),
            "sla_miss": actual_e2e > req["deadline"],
            "real_pred": real,
        }


def _train_single_agent(
    episodes: int,
    steps_per_ep: int,
    enable_action_masking: bool,
    output_path: str,
    seed: int = 2026,
) -> Dict[str, Any]:
    t0 = time.time()
    env = HeterogeneousRackMDP(seed=seed)
    sched = DuelingDDQNScheduler(
        weights_path="",
        enable_action_masking=enable_action_masking,
        enable_queue_cold_model=True,
    )
    sched.weights_loaded = True
    rng = random.Random(seed + 7)
    np.random.seed(seed)

    replay: List[Tuple[float, np.ndarray, np.ndarray, int, float]] = []
    gamma = 0.88
    total_steps = episodes * steps_per_ep
    step_global = 0
    hits = 0
    total_reward = 0.0
    convergence_curve = []

    for ep in range(1, episodes + 1):
        env.reset()
        ep_hits = 0
        ep_reward = 0.0
        for _ in range(steps_per_ep):
            step_global += 1
            eps = max(0.04, 0.50 * (1.0 - step_global / total_steps))
            req = env.sample_request()
            env.advance_clock(req["dt"])
            caps = env.get_capabilities()

            dec = sched.select_node(
                capabilities=caps,
                requested_model=req["model"],
                est_input_tokens=req["in_tok"],
                est_output_tokens=req["out_tok"],
                deadline_secs=req["deadline"],
                privacy_level=req["privacy"],
                allow_cloud=req["allow_cloud"],
                epsilon_explore=eps,
            )
            ctx = sched._pending_decisions.pop(dec["decision_id"], None)
            if not ctx or not dec.get("selected_node"):
                continue

            outcome = env.apply_dispatch(dec["selected_node"], req)
            miss = 1.0 if outcome["sla_miss"] else 0.0
            if miss == 0.0:
                hits += 1
                ep_hits += 1

            g_pen = float(ctx["pred"]["G_resource"])
            p_pen = 0.0 if ctx["pred"]["P_forbidden"] else float(ctx["pred"]["P_privacy"])
            cold_pen = 0.45 if outcome["cold_loaded"] else 0.0
            reward = -(1.25 * (outcome["actual_e2e"] / max(1.0, req["deadline"])) + 5.0 * miss + 0.25 * g_pen + 0.3 * p_pen + cold_pen)
            total_reward += reward
            ep_reward += reward

            # 真實多步下一狀態 s_{t+1} (已受本次派發的佇列積壓與熱模型切換影響！)
            next_caps = env.get_capabilities()
            next_preds = [
                sched.predictor.predict(nd, req["model"], req["in_tok"], req["out_tok"], req["privacy"], req["allow_cloud"])
                for nd in next_caps
            ]
            next_priv_mask = np.array([bool(p["online"] and not p["P_forbidden"] and p["vram_fit"]) for p in next_preds], dtype=bool)
            if enable_action_masking:
                next_act_mask = np.array([bool(next_priv_mask[i] and next_preds[i]["T_pred_secs"] <= req["deadline"]) for i in range(len(next_preds))], dtype=bool)
                if not np.any(next_act_mask):
                    next_act_mask = next_priv_mask.copy()
            else:
                next_act_mask = next_priv_mask.copy()

            next_X = sched.build_feature_matrix(next_preds, next_caps, req["deadline"])
            q_next_online_raw, _ = sched.online_net.forward(next_X, next_priv_mask)
            q_next_online = np.where(next_act_mask, q_next_online_raw, -1e9)
            best_next_a = int(np.argmax(q_next_online))
            q_next_target_raw, _ = sched.target_net.forward(next_X, next_priv_mask)
            next_val = float(q_next_target_raw[best_next_a]) if np.any(next_act_mask) else 0.0
            target_q = reward + gamma * max(-10.0, min(2.0, next_val))

            lr_now = max(0.0006, 0.0025 * (1.0 - 0.7 * (step_global / total_steps)))
            td_err = sched.online_net.train_step(ctx["X"], ctx["mask"], ctx["action_idx"], target_q, lr=lr_now)
            replay.append((td_err + 0.05, ctx["X"], ctx["mask"], ctx["action_idx"], target_q))
            if len(replay) > 1500:
                replay.pop(0)

            if len(replay) >= 32 and step_global % 4 == 0:
                prios = np.array([r[0] for r in replay], dtype=np.float64)
                probs = prios / np.sum(prios)
                idxs = np.random.choice(len(replay), size=12, p=probs)
                for bi in idxs:
                    _, bx, bm, ba, bt = replay[int(bi)]
                    new_td = sched.online_net.train_step(bx, bm, ba, bt, lr=lr_now * 0.7)
                    replay[int(bi)] = (new_td + 0.05, bx, bm, ba, bt)

            if step_global % 80 == 0:
                sched.target_net.copy_from(sched.online_net)

        if ep % max(1, episodes // 10) == 0:
            convergence_curve.append({
                "episode": ep,
                "sla_hit_pct": round((ep_hits / steps_per_ep) * 100.0, 1),
                "avg_reward": round(ep_reward / steps_per_ep, 3),
            })

    sched.trained_episodes = total_steps
    sched.save_weights(output_path)
    return {
        "mode": "Ours (Action-Masked Multi-Step DDQN)" if enable_action_masking else "ABL-1 (No-Mask Multi-Step DDQN)",
        "episodes": episodes,
        "total_transitions": total_steps,
        "sla_hit_rate_pct": round((hits / max(1, total_steps)) * 100.0, 2),
        "avg_reward": round(total_reward / max(1, total_steps), 4),
        "elapsed_secs": round(time.time() - t0, 2),
        "convergence": convergence_curve,
        "weights_path": output_path,
    }


def train_dueling_ddqn(episodes: int = 160, steps_per_ep: int = 40, seed: int = 2026) -> Dict[str, Any]:
    """同隨機種子獨立訓練 Ours (Action-Masked) 與 ABL-1 (無遮罩)"""
    ours = _train_single_agent(episodes, steps_per_ep, enable_action_masking=True, output_path=DEFAULT_WEIGHTS_PATH, seed=seed)
    abl1 = _train_single_agent(episodes, steps_per_ep, enable_action_masking=False, output_path=ABL1_WEIGHTS_PATH, seed=seed)
    return {"ours": ours, "abl1_no_mask": abl1}


if __name__ == "__main__":
    res = train_dueling_ddqn()
    print("Multi-Step MDP Dueling DDQN training complete:")
    print("  Ours :", {k: v for k, v in res["ours"].items() if k != "convergence"})
    print("  ABL-1:", {k: v for k, v in res["abl1_no_mask"].items() if k != "convergence"})
