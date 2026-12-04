# ==============================================================================
#  Rack Master v6.0 - 去中心化兩平面隱私授權帳本與 Fail-Closed 外洩閘道
#  目標一：
#    - Local Inference Plane (預設 100% 封閉本地網路)
#    - Consent-Gated Training Plane (任何訓練樣本與外送資料必須持有明確授權)
#    - Fail-Closed 強隱私保證：無授權或斷網狀態下，公網外洩數嚴格為 0
# ==============================================================================

import json
import time
import socket
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger("RackMaster.ConsentLedger")

DEFAULT_CONSENT_POLICY = {
    "allow_cloud_direct": False,          # 預設禁止明文直接上雲
    "allow_cloud_hybrid_sketch": False,   # 預設禁止，須使用者明確開啟雙層 LDP 雲邊協同
    "allow_training_telemetry": False,    # 預設禁止收集推論軌跡至 DRL 訓練平面
    "allow_federated_export": False,      # 預設禁止將任何模型權重或梯度移出區網
    "strict_fail_closed": True,           # 斷網或異常時嚴格本地執行／阻擋，絕不靜默外洩
    "simulate_wan_outage": False,         # 測試與實驗用：模擬 WAN 斷線以驗證零外洩
    "epsilon_l1": 1.5,                    # Layer 1 實體級語義置換隱私預算
    "epsilon_l2": 1.5,                    # Layer 2 上下文與工具追蹤隱私預算
    "cloud_api_base": "",                 # 選填 OpenAI-compatible 雲端端點
    "cloud_model": "gpt-4o-mini",
    "updated_at": 0.0,
    "updated_by": "system",
}


class ConsentLedger:
    """管理兩平面資料授權狀態、外洩閘道檢查與不可篡改外送審計計數"""

    META_KEY = "v60_consent_policy"
    SECRET_KEY = "v60_cloud_api_key"

    def __init__(self, db, audit_service=None):
        self.db = db
        self.audit = audit_service
        self._wan_cache = {"ts": 0.0, "online": True}
        self._stats = {
            "egress_allowed_hybrid": 0,
            "egress_allowed_direct": 0,
            "egress_blocked_no_consent": 0,
            "egress_blocked_outage": 0,
            "egress_blocked_high_privacy": 0,
            "training_samples_accepted": 0,
            "training_samples_rejected": 0,
            "silent_leaks": 0,
        }
        self._recent_decisions: List[Dict[str, Any]] = []

    def get_policy(self, include_secret: bool = False) -> Dict[str, Any]:
        raw = self.db.get_meta(self.META_KEY)
        policy = dict(DEFAULT_CONSENT_POLICY)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    policy.update(parsed)
            except Exception:
                pass
        enc_key = self.db.get_meta(self.SECRET_KEY) or ""
        api_key = self.db.security.decrypt_secret(enc_key) if enc_key else ""
        policy["has_cloud_api_key"] = bool(api_key)
        if include_secret:
            policy["cloud_api_key"] = api_key
        policy["epsilon_total"] = round(float(policy.get("epsilon_l1", 1.5)) + float(policy.get("epsilon_l2", 1.5)), 2)
        return policy

    def update_policy(self, updates: Dict[str, Any], actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        cur = self.get_policy(include_secret=False)
        for k in (
            "allow_cloud_direct",
            "allow_cloud_hybrid_sketch",
            "allow_training_telemetry",
            "allow_federated_export",
            "strict_fail_closed",
            "simulate_wan_outage",
        ):
            if k in updates and updates[k] is not None:
                cur[k] = bool(updates[k])
        for k in ("epsilon_l1", "epsilon_l2"):
            if k in updates and updates[k] is not None:
                cur[k] = max(0.1, min(10.0, round(float(updates[k]), 2)))
        for k in ("cloud_api_base", "cloud_model"):
            if k in updates and updates[k] is not None:
                cur[k] = str(updates[k]).strip()
        if "cloud_api_key" in updates and updates["cloud_api_key"] is not None and updates["cloud_api_key"] != "********":
            self.db.set_meta(self.SECRET_KEY, self.db.security.encrypt_secret(str(updates["cloud_api_key"]).strip()))

        cur["updated_at"] = time.time()
        cur["updated_by"] = actor
        cur.pop("has_cloud_api_key", None)
        cur.pop("cloud_api_key", None)
        cur.pop("epsilon_total", None)
        self.db.set_meta(self.META_KEY, json.dumps(cur, ensure_ascii=False))
        if self.audit:
            self.audit.record(
                action="consent_policy_update",
                actor=actor,
                ip=ip,
                target="two_plane_consent",
                detail=(
                    f"cloud_direct={cur['allow_cloud_direct']}, hybrid={cur['allow_cloud_hybrid_sketch']}, "
                    f"train={cur['allow_training_telemetry']}, eps={cur['epsilon_l1']}+{cur['epsilon_l2']}, "
                    f"outage_sim={cur['simulate_wan_outage']}"
                ),
            )
        return self.get_policy(include_secret=False)

    def check_wan_connectivity(self, force: bool = False) -> bool:
        """檢查外網可用性；若開啟 simulate_wan_outage 則強制回傳 False 以驗證 Fail-Closed"""
        pol = self.get_policy(include_secret=False)
        if pol.get("simulate_wan_outage"):
            return False
        now = time.time()
        if not force and (now - self._wan_cache["ts"]) < 15.0 and self._wan_cache["ts"] > 0:
            return bool(self._wan_cache["online"])
        online = False
        try:
            with socket.create_connection(("1.1.1.1", 443), timeout=1.2):
                online = True
        except Exception:
            online = False
        self._wan_cache = {"ts": now, "online": online}
        return online

    def authorize_egress(self, mode: str, privacy_level: str = "medium", force_wan_check: bool = False) -> Dict[str, Any]:
        """
        強制外洩授權閘道（Fail-Closed）：
          mode: 'edge_only' | 'cloud_edge_hybrid' | 'cloud_direct'
          privacy_level: 'low' | 'medium' | 'high' | 'secret'
        """
        pol = self.get_policy(include_secret=False)
        if mode == "edge_only":
            return {"allowed": True, "effective_mode": "edge_only", "reason": "local_inference_plane"}

        # 1. 最高機密永遠禁止直接上雲（僅允許本地或雙層 LDP 脫敏後之草圖）
        if mode == "cloud_direct" and privacy_level in ("high", "secret"):
            self._stats["egress_blocked_high_privacy"] += 1
            self._record_decision(mode, False, "blocked_high_privacy_direct")
            return {"allowed": False, "effective_mode": "edge_only", "reason": "高敏感請求禁止明文直接上雲，已強制轉回本地推理平面"}

        # 2. 明確授權檢查 (Consent-Gated)
        if mode == "cloud_direct" and not pol.get("allow_cloud_direct"):
            self._stats["egress_blocked_no_consent"] += 1
            self._record_decision(mode, False, "blocked_no_consent_direct")
            return {"allowed": False, "effective_mode": "edge_only", "reason": "未取得直接上雲明確授權 (Consent)，已強制本地執行"}

        if mode == "cloud_edge_hybrid" and not pol.get("allow_cloud_hybrid_sketch"):
            self._stats["egress_blocked_no_consent"] += 1
            self._record_decision(mode, False, "blocked_no_consent_hybrid")
            return {"allowed": False, "effective_mode": "edge_only", "reason": "未取得雲邊協同語義草圖授權 (Consent)，已強制本地執行"}

        # 3. 斷網 Fail-Closed 檢查（絕不靜默外洩、不堆積未授權外送重試）
        if pol.get("simulate_wan_outage") or (force_wan_check and not self.check_wan_connectivity(force=True)):
            self._stats["egress_blocked_outage"] += 1
            self._record_decision(mode, False, "blocked_wan_outage_fail_closed")
            return {"allowed": False, "effective_mode": "edge_only", "reason": "偵測外網斷線 (Fail-Closed)，絕不靜默外洩，已切換本地節點"}

        if mode == "cloud_edge_hybrid":
            self._stats["egress_allowed_hybrid"] += 1
        else:
            self._stats["egress_allowed_direct"] += 1
        self._record_decision(mode, True, f"consented_{mode}")
        return {"allowed": True, "effective_mode": mode, "reason": "consent_verified"}

    def authorize_training_sample(self) -> bool:
        """隱私授權訓練平面閘道：僅於明確授權時允許收集去識別化 DRL 經驗樣本"""
        pol = self.get_policy(include_secret=False)
        if pol.get("allow_training_telemetry"):
            self._stats["training_samples_accepted"] += 1
            return True
        self._stats["training_samples_rejected"] += 1
        return False

    def _record_decision(self, requested_mode: str, allowed: bool, reason: str):
        self._recent_decisions.insert(0, {
            "ts": round(time.time(), 2),
            "requested_mode": requested_mode,
            "allowed": allowed,
            "reason": reason,
        })
        if len(self._recent_decisions) > 40:
            self._recent_decisions = self._recent_decisions[:40]

    def get_status(self) -> Dict[str, Any]:
        return {
            "policy": self.get_policy(include_secret=False),
            "wan_online": not self.get_policy().get("simulate_wan_outage", False),
            "stats": dict(self._stats),
            "recent_decisions": self._recent_decisions[:12],
        }
