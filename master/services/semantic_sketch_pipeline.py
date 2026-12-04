# ==============================================================================
#  Rack Master v6.0 - 三模式語義草圖協同執行管線 (Semantic Sketch Pipeline)
#  串接：SoftGateRouter -> ConsentLedger -> TwoLayerLDPEngine ->
#       (Cloud Sketch / Local Reconstruct) + DuelingDDQNScheduler
# ==============================================================================

import time
import httpx
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger("RackMaster.SemanticSketch")


class SemanticSketchPipeline:
    """統一執行 Edge-Only、Cloud-Edge Semantic Sketch 與 Cloud-Direct 三模式推論"""

    def __init__(self, consent_ledger, ldp_engine, soft_gate, drl_scheduler):
        self.consent = consent_ledger
        self.ldp = ldp_engine
        self.soft_gate = soft_gate
        self.scheduler = drl_scheduler

    async def _call_cloud_sketch(self, scrubbed_prompt: str, abstracted_trace: Dict[str, Any], pol: Dict[str, Any]) -> Dict[str, Any]:
        """向外部雲端大模型請求「無敏感語義草圖」；未填 API Key 時使用內建結構化草圖合成器供端到端驗證"""
        api_base = (pol.get("cloud_api_base") or "").strip().rstrip("/")
        api_key = pol.get("cloud_api_key") or ""
        model = pol.get("cloud_model") or "gpt-4o-mini"

        if api_base and api_key:
            t0 = time.time()
            sys_msg = (
                "你是雲端語義草圖規劃器。輸入已透過雙層差分隱私脫敏（含佔位符如 [INTERNAL_NODE_A_1]）。"
                "請僅輸出結構化繁體中文推理骨架（3~5 點步驟與結論框架），保留原佔位符，不要猜測真實個資。"
            )
            user_msg = f"問題：{scrubbed_prompt}\n抽象工具背景：{abstracted_trace}"
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(
                    f"{api_base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
                        "max_tokens": 360,
                    },
                )
                r.raise_for_status()
                content = r.json()["choices"][0]["message"]["content"]
                return {"sketch": content, "source": f"cloud:{model}", "cloud_latency_ms": round((time.time() - t0) * 1000, 1)}

        # 未設定外部金鑰時，以本地結構化語義草圖合成器模擬雲端草圖回傳（零外洩、可離線驗證流程）
        sketch = (
            "【雲端抽象語義草圖 Semantic Sketch】\n"
            f"1. 意圖解析：針對脫敏問題「{scrubbed_prompt[:60]}」建立多步診斷／分析框架。\n"
            "2. 邊界保護：所有實體代稱保留佔位符，交由本地邊緣節點融合真實資料。\n"
            "3. 執行建議：先檢核即時資源與風險門檻，再輸出精準台灣繁體中文結論。"
        )
        return {"sketch": sketch, "source": "simulated_cloud_sketch_engine", "cloud_latency_ms": 42.0}

    async def _call_local_ollama(self, ollama_url: str, model: str, prompt: str, timeout: float = 45.0) -> Dict[str, Any]:
        t0 = time.time()
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(
                f"{ollama_url.rstrip('/')}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False, "options": {"num_predict": 220}},
            )
            r.raise_for_status()
            d = r.json()
            dt = time.time() - t0
            ev_dur = max(1e-6, float(d.get("eval_duration") or 1e9) / 1e9)
            ev_cnt = max(1, int(d.get("eval_count") or 1))
            in_cnt = max(1, int(d.get("prompt_eval_count") or 1))
            load_secs = round(float(d.get("load_duration") or 0) / 1e9, 3)
            ttft_ms = round(float(d.get("prompt_eval_duration") or 0) / 1e6, 1)
            tpot_ms = round((ev_dur / ev_cnt) * 1000.0, 1)
            return {
                "response": (d.get("response") or "").strip(),
                "elapsed_secs": round(dt, 3),
                "load_secs": load_secs,
                "ttft_ms": ttft_ms,
                "tpot_ms": tpot_ms,
                "input_tokens": in_cnt,
                "tokens": ev_cnt,
            }

    async def execute(
        self,
        prompt: str,
        capabilities: List[Dict[str, Any]],
        requested_model: str = "qwen2.5:14b",
        deadline_secs: float = 12.0,
        history: Optional[List[Dict[str, str]]] = None,
        tool_trace: Optional[Dict[str, Any]] = None,
        dry_run: bool = False,
        use_hybrid_ner: bool = False,
    ) -> Dict[str, Any]:
        t_start = time.time()
        pol = self.consent.get_policy(include_secret=True)

        local_has_14b = any(
            c.get("online") and c.get("compute_active") and ("qwen2.5:14b" in (c.get("models_hot", []) + c.get("models_cold", [])))
            for c in capabilities
        )
        local_q = sum(int(c.get("queue_depth", 0)) for c in capabilities if c.get("online") and c.get("compute_active"))

        gate = self.soft_gate.evaluate(
            prompt=prompt,
            deadline_secs=deadline_secs,
            local_has_14b=local_has_14b,
            local_queue_depth=local_q,
            history=history,
        )
        mode = gate["selected_mode"]

        # 執行 Dueling DDQN + SLA Action-Masking 節點調度
        sched = self.scheduler.select_node(
            capabilities=capabilities,
            requested_model=requested_model,
            est_input_tokens=gate["features"]["est_input_tokens"],
            deadline_secs=deadline_secs,
            privacy_level=gate["features"]["privacy_level"],
            allow_cloud=(mode != "edge_only"),
        )

        ldp_res = None
        sketch_res = None
        final_answer = ""
        metrics = {"ttft_ms": 0.0, "tpot_ms": 0.0, "elapsed_secs": 0.0, "load_secs": 0.0, "input_tokens": 0, "tokens": 0}

        if mode == "cloud_edge_hybrid":
            extra_ner = []
            if use_hybrid_ner and not dry_run:
                xav_node = next((c for c in capabilities if c.get("online") and c.get("ollama_url") and "xavier" in (c.get("id", "") + c.get("name", "")).lower()), None)
                if xav_node:
                    extra_ner = await self.ldp.extract_local_ner_entities(prompt, ollama_url=xav_node["ollama_url"])
            ldp_res = self.ldp.protect_request(
                prompt=prompt,
                history=history,
                tool_trace=tool_trace,
                epsilon_l1=pol["epsilon_l1"],
                epsilon_l2=pol["epsilon_l2"],
                extra_ner_entities=extra_ner,
            )
            sketch_res = await self._call_cloud_sketch(ldp_res["scrubbed_prompt"], ldp_res["abstracted_tool_trace"], pol)
            reconstructed_sketch = self.ldp.reconstruct_locally(sketch_res["sketch"], ldp_res["vault_id"])
            if dry_run:
                final_answer = reconstructed_sketch["reconstructed_text"]
            else:
                sel = sched.get("selected_node") or {}
                if sel.get("ollama_url"):
                    recon_prompt = (
                        f"請根據以下語義草圖與使用者原始問題，用台灣繁體中文輸出精準完整的最終回覆：\n"
                        f"【語義草圖】\n{reconstructed_sketch['reconstructed_text']}\n"
                        f"【原始問題】\n{prompt}"
                    )
                    m_use = sched.get("effective_model") or requested_model
                    res_loc = await self._call_local_ollama(sel["ollama_url"], m_use, recon_prompt)
                    final_answer = res_loc["response"]
                    metrics = {k: res_loc[k] for k in ("ttft_ms", "tpot_ms", "elapsed_secs", "load_secs", "input_tokens", "tokens")}
                else:
                    final_answer = reconstructed_sketch["reconstructed_text"]
        else:
            # edge_only 或 cloud_direct (無外部金鑰時自動於本地執行)
            if dry_run:
                final_answer = f"[Dry-Run {mode}] 已由 Dueling DDQN 排程至節點 {sched.get('selected_node_id')}"
            else:
                sel = sched.get("selected_node") or {}
                if sel.get("ollama_url"):
                    m_use = sched.get("effective_model") or requested_model
                    res_loc = await self._call_local_ollama(sel["ollama_url"], m_use, prompt)
                    final_answer = res_loc["response"]
                    metrics = {k: res_loc[k] for k in ("ttft_ms", "tpot_ms", "elapsed_secs", "load_secs", "input_tokens", "tokens")}
                else:
                    final_answer = "目前無可用本地算力節點，請確認 RTX 4070 或 Jetson Xavier 狀態。"

        total_dt = round(time.time() - t_start, 3)
        metrics["elapsed_secs"] = metrics["elapsed_secs"] or total_dt

        # 回饋實測冷載入、Token 數與延遲至 RLS 自校準器；僅於取得 Training Plane Consent 時微調 DDQN
        if not dry_run and sched.get("selected_node_id"):
            self.scheduler.record_feedback(
                decision_id=sched["decision_id"],
                actual_elapsed_secs=total_dt,
                deadline_secs=deadline_secs,
                actual_tpot_ms=metrics.get("tpot_ms") or None,
                actual_load_secs=metrics.get("load_secs") or None,
                actual_input_tokens=metrics.get("input_tokens") or None,
                actual_output_tokens=metrics.get("tokens") or None,
                consent_allowed=self.consent.authorize_training_sample(),
            )

        return {
            "mode": mode,
            "soft_gate": gate,
            "schedule": sched,
            "two_layer_ldp": ldp_res,
            "semantic_sketch": sketch_res,
            "response": final_answer,
            "metrics": metrics,
            "total_elapsed_secs": total_dt,
        }
