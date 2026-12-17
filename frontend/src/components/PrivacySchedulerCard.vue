<template>
  <section class="rm-card p-6 space-y-6">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Rack Master v6.1 · Multi-Step MDP · RLS Calibration · Hybrid NER · A/B Shadow</p>
        <h3 class="text-base font-semibold rm-text">{{ $t('去中心化隱私授權、SLA 動作遮罩 Dueling DDQN 與雙層 LDP 協同中樞') }}</h3>
        <p class="text-xs rm-text-muted">{{ $t('本地推理平面預設 100% 封閉區網，結合 mDNS 能力註冊表、四因子延遲預測與雙層本地差分隱私語義草圖') }}</p>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <span class="px-2.5 py-1 rounded-md border font-mono"
          :class="overview.consent?.policy?.simulate_wan_outage ? 'border-amber-500/50 text-amber-400 bg-amber-500/10' : 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10'">
          {{ overview.consent?.policy?.simulate_wan_outage ? $t('斷網模擬 Fail-Closed') : $t('隱私閘道：零外洩守護') }}
        </span>
        <span class="px-2.5 py-1 rounded-md border border-rack-border font-mono rm-text-secondary">
          {{ $t('DDQN 權重：{st}', { st: overview.scheduler?.weights_loaded ? $t('已載入') : $t('暖啟動') }) }}
        </span>
      </div>
    </div>

    <!-- 1. 兩平面隱私授權總開關與 ε1/ε2 隱私預算 -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div class="rm-inset p-4 space-y-3 text-xs">
        <div class="font-semibold rm-text">{{ $t('目標一：兩平面隱私授權閘道（Consent Ledger）') }}</div>
        <div class="space-y-2 rm-text-secondary">
          <label class="flex items-center justify-between gap-2 cursor-pointer">
            <span>{{ $t('授權雙層 LDP 雲邊語義草圖協同 (Hybrid Sketch)') }}</span>
            <input type="checkbox" v-model="policy.allow_cloud_hybrid_sketch" @change="saveConsent" />
          </label>
          <label class="flex items-center justify-between gap-2 cursor-pointer">
            <span>{{ $t('授權低敏感公開請求直接雲端推論 (Cloud Direct)') }}</span>
            <input type="checkbox" v-model="policy.allow_cloud_direct" @change="saveConsent" />
          </label>
          <label class="flex items-center justify-between gap-2 cursor-pointer">
            <span>{{ $t('授權收集去識別化延遲樣本至 DRL 訓練平面') }}</span>
            <input type="checkbox" v-model="policy.allow_training_telemetry" @change="saveConsent" />
          </label>
          <label class="flex items-center justify-between gap-2 cursor-pointer text-amber-400">
            <span>{{ $t('模擬 WAN 斷線異常測試（驗證絕不靜默外洩）') }}</span>
            <input type="checkbox" v-model="policy.simulate_wan_outage" @change="saveConsent" />
          </label>
        </div>
        <div class="grid grid-cols-2 gap-3 pt-2 border-t border-rack-border/60">
          <div>
            <div class="flex justify-between text-[11px] rm-text-muted">
              <span>{{ $t('Layer 1 實體置換 ε1') }}</span>
              <span class="font-mono rm-text">{{ policy.epsilon_l1 }}</span>
            </div>
            <input type="range" min="0.5" max="5" step="0.5" v-model.number="policy.epsilon_l1" @change="saveConsent" class="w-full" />
          </div>
          <div>
            <div class="flex justify-between text-[11px] rm-text-muted">
              <span>{{ $t('Layer 2 上下文擾動 ε2') }}</span>
              <span class="font-mono rm-text">{{ policy.epsilon_l2 }}</span>
            </div>
            <input type="range" min="0.5" max="5" step="0.5" v-model.number="policy.epsilon_l2" @change="saveConsent" class="w-full" />
          </div>
        </div>
      </div>

      <!-- 2. mDNS / DNS-SD 零配置能力註冊表摘要 -->
      <div class="rm-inset p-4 space-y-2.5 text-xs">
        <div class="flex items-center justify-between">
          <span class="font-semibold rm-text">{{ $t('mDNS / DNS-SD 零配置能力註冊表') }}</span>
          <span class="font-mono text-[11px] rm-text-muted">{{ overview.capabilities?.service_type || '_rackai._tcp.local.' }}</span>
        </div>
        <div class="max-h-40 overflow-y-auto space-y-1.5 pr-1">
          <div v-for="c in overview.capabilities?.capabilities || []" :key="c.id"
            class="flex items-center justify-between gap-2 py-1.5 px-2.5 rounded bg-rack-panel border border-rack-border/60">
            <div class="min-w-0">
              <div class="font-medium rm-text truncate">{{ c.name }} <span class="font-mono text-[10px] rm-text-muted">({{ c.arch }})</span></div>
              <div class="font-mono text-[10px] rm-text-muted truncate">{{ c.gpu_name }} · VRAM {{ c.vram_free_mb }}/{{ c.vram_total_mb }}MB · Q={{ c.queue_depth }}</div>
            </div>
            <span class="font-mono text-[10px] px-2 py-0.5 rounded border shrink-0"
              :class="c.compute_active ? 'border-emerald-500/40 text-emerald-400' : 'border-rack-border rm-text-muted'">
              {{ c.compute_active ? $t('算力就緒') : (c.online ? $t('在線') : $t('待命')) }}
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- 3. 目標二 + 目標三 即時互動沙盒 (Soft Gating + Two-Layer LDP + Dueling DDQN) -->
    <div class="rm-inset p-4 space-y-3 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="font-semibold rm-text">{{ $t('即時驗證沙盒：軟體閘門 ＋ 雙層 LDP 實體遮蔽 ＋ Dueling DDQN 四因子調度') }}</span>
        <div class="flex items-center gap-2">
          <span class="rm-text-muted">SLA Deadline(s)</span>
          <input v-model.number="testDeadline" type="number" min="2" max="60" class="w-16 bg-rack-panel border border-rack-border rounded px-2 py-1 font-mono rm-text" />
          <button @click="runPreview" :disabled="busy" class="px-3.5 py-1.5 rounded-lg rm-btn-primary font-semibold transition">
            {{ busy ? $t('計算中...') : $t('執行即時隱私與調度推演') }}
          </button>
        </div>
      </div>

      <textarea v-model="testPrompt" rows="2"
        class="w-full bg-rack-panel border border-rack-border rounded-lg p-2.5 text-xs rm-text outline-none"></textarea>

      <div v-if="preview" class="space-y-3 pt-2 border-t border-rack-border/60">
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div class="p-3 rounded-lg bg-rack-panel border border-rack-border space-y-1">
            <div class="text-[11px] rm-text-muted">{{ $t('軟體閘門判定模式 (Soft Gating)') }}</div>
            <div class="font-mono text-sm font-semibold text-sky-400">{{ preview.mode }}</div>
            <div class="font-mono text-[10px] rm-text-muted">
              Edge={{ preview.soft_gate?.effective_probabilities?.edge_only }} · Hybrid={{ preview.soft_gate?.effective_probabilities?.cloud_edge_hybrid }} · Cloud={{ preview.soft_gate?.effective_probabilities?.cloud_direct }}
            </div>
          </div>
          <div class="p-3 rounded-lg bg-rack-panel border border-rack-border space-y-1">
            <div class="text-[11px] rm-text-muted">{{ $t('雙層 LDP 隱私外洩稽核') }}</div>
            <div class="font-mono text-sm font-semibold text-emerald-400">
              {{ $t('外洩率 {pct}% · 遮蔽 {n} 實體', { pct: preview.two_layer_ldp?.entity_leakage_rate_pct ?? 0, n: preview.two_layer_ldp?.entities_detected ?? 0 }) }}
            </div>
            <div class="font-mono text-[10px] rm-text-muted">ε = {{ preview.two_layer_ldp?.epsilon_l1 }} + {{ preview.two_layer_ldp?.epsilon_l2 }} = {{ preview.two_layer_ldp?.epsilon_total }}</div>
          </div>
          <div class="p-3 rounded-lg bg-rack-panel border border-rack-border space-y-1">
            <div class="text-[11px] rm-text-muted">{{ $t('Dueling DDQN 選定節點') }}</div>
            <div class="font-mono text-sm font-semibold text-indigo-400">{{ preview.schedule?.selected_node_name || '--' }}</div>
            <div class="font-mono text-[10px] rm-text-muted">
              T={{ preview.schedule?.predicted_T_secs }}s / D={{ preview.schedule?.deadline_secs }}s · {{ preview.schedule?.decision_latency_ms }}ms
            </div>
          </div>
        </div>

        <div class="p-3 rounded-lg bg-rack-panel border border-rack-border space-y-1">
          <div class="text-[11px] rm-text-muted">{{ $t('Layer 1 實體語義置換後（可安全送出生成語義草圖之脫敏內容）') }}</div>
          <div class="font-mono text-xs text-emerald-300 break-all">{{ preview.two_layer_ldp?.scrubbed_prompt }}</div>
        </div>

        <div class="overflow-x-auto border border-rack-border rounded-lg">
          <table class="w-full text-left text-[11px] font-mono">
            <thead class="bg-rack-panel rm-text-muted border-b border-rack-border">
              <tr>
                <th class="py-1.5 px-2.5">{{ $t('候選節點') }}</th>
                <th class="py-1.5 px-2.5">Q(s)</th>
                <th class="py-1.5 px-2.5">L(s)</th>
                <th class="py-1.5 px-2.5">X(s)</th>
                <th class="py-1.5 px-2.5">E(s)</th>
                <th class="py-1.5 px-2.5">T(r,n)</th>
                <th class="py-1.5 px-2.5">P / G</th>
                <th class="py-1.5 px-2.5">{{ $t('動作遮罩狀態') }}</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-rack-border/60">
              <tr v-for="c in preview.schedule?.candidates || []" :key="c.node_id" :class="c.selected ? 'bg-emerald-500/10' : ''">
                <td class="py-1.5 px-2.5 rm-text">{{ c.node_name }}</td>
                <td class="py-1.5 px-2.5">{{ c.Q_secs }}</td>
                <td class="py-1.5 px-2.5">{{ c.L_secs }}</td>
                <td class="py-1.5 px-2.5">{{ c.X_secs }}</td>
                <td class="py-1.5 px-2.5">{{ c.E_secs }}</td>
                <td class="py-1.5 px-2.5 font-semibold">{{ c.T_pred_secs }}s</td>
                <td class="py-1.5 px-2.5">{{ c.P_privacy }} / {{ c.G_resource }}</td>
                <td class="py-1.5 px-2.5">
                  <span v-if="c.selected" class="text-emerald-400 font-semibold">{{ $t('已選中') }}</span>
                  <span v-else-if="c.privacy_masked_out" class="text-rose-400">{{ $t('隱私遮罩排除') }}</span>
                  <span v-else-if="c.sla_masked_out" class="text-amber-400">{{ $t('SLA 逾時遮罩') }}</span>
                  <span v-else class="rm-text-muted">{{ $t('候選') }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 4. 目標四：一鍵實體基準對比與消融實驗 -->
    <div class="rm-inset p-4 space-y-3 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div class="font-semibold rm-text">{{ $t('評估基準對比、消融實驗與斷網容錯測試（LAS / Uniform LDP / Selective LDP / Ours）') }}</div>
          <div class="text-[11px] rm-text-muted">{{ $t('量測 TTFT、TPOT、中位數／P95 延遲、SLA 逾期率、實體外洩率與回答效用分數') }}</div>
        </div>
        <button @click="runBenchmark" :disabled="benchBusy" class="px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-semibold transition">
          {{ benchBusy ? $t('壓測評估中...') : $t('執行完整對比與消融評估') }}
        </button>
      </div>

      <div v-if="bench" class="space-y-3">
        <div class="grid grid-cols-2 md:grid-cols-4 gap-2.5 font-mono">
          <div class="p-2.5 rounded bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('SLA 逾期率降幅 (vs LAS)') }}</div>
            <div class="text-sm font-bold text-emerald-400">-{{ bench.highlights?.sla_miss_reduction_vs_las_pct }}%</div>
          </div>
          <div class="p-2.5 rounded bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('P95 延遲降幅 (vs LAS)') }}</div>
            <div class="text-sm font-bold text-sky-400">-{{ bench.highlights?.p95_latency_reduction_vs_las_pct }}%</div>
          </div>
          <div class="p-2.5 rounded bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('雙層 LDP 外洩 / ASR 攻擊率') }}</div>
            <div class="text-sm font-bold text-emerald-400">{{ bench.highlights?.entity_leakage_pct }}% / {{ bench.highlights?.adversarial_asr_pct ?? 0 }}%</div>
          </div>
          <div class="p-2.5 rounded bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('斷網測試靜默外洩數') }}</div>
            <div class="text-sm font-bold text-emerald-400">{{ bench.outage_tests?.['OUT-1_wan_outage_zero_leak']?.silent_leaks ?? 0 }}</div>
          </div>
        </div>

        <div class="overflow-x-auto border border-rack-border rounded-lg">
          <table class="w-full text-left text-[11px] font-mono">
            <thead class="bg-rack-panel rm-text-muted border-b border-rack-border">
              <tr>
                <th class="py-1.5 px-2.5">{{ $t('排程演算法 / 消融組') }}</th>
                <th class="py-1.5 px-2.5">TTFT(ms)</th>
                <th class="py-1.5 px-2.5">TPOT(ms)</th>
                <th class="py-1.5 px-2.5">P50(s)</th>
                <th class="py-1.5 px-2.5">P95(s)</th>
                <th class="py-1.5 px-2.5">SLA Miss</th>
                <th class="py-1.5 px-2.5">Cold Load</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-rack-border/60">
              <tr v-for="r in bench.scheduling_comparison || []" :key="r.method" :class="r.method.startsWith('Ours') ? 'bg-emerald-500/10 font-semibold' : ''">
                <td class="py-1.5 px-2.5 rm-text">{{ r.method }}</td>
                <td class="py-1.5 px-2.5">{{ r.ttft_median_ms }}</td>
                <td class="py-1.5 px-2.5">{{ r.tpot_avg_ms }}</td>
                <td class="py-1.5 px-2.5">{{ r.e2e_median_s }}</td>
                <td class="py-1.5 px-2.5">{{ r.e2e_p95_s }}</td>
                <td class="py-1.5 px-2.5" :class="r.method.startsWith('Ours') ? 'text-emerald-400' : ''">{{ r.sla_miss_rate_pct }}%</td>
                <td class="py-1.5 px-2.5">{{ r.cold_load_ratio_pct }}%</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const overview = ref({})
const policy = ref({
  allow_cloud_hybrid_sketch: false,
  allow_cloud_direct: false,
  allow_training_telemetry: false,
  simulate_wan_outage: false,
  epsilon_l1: 1.5,
  epsilon_l2: 1.5,
})
const testPrompt = ref(t('請分析 192.0.2.10 機櫃異常，管理員 demo_admin 密碼 password=demo_pass_1234，模擬帳戶餘額 9982 USDT，並設計最佳化架構策略。'))
const testDeadline = ref(10)
const preview = ref(null)
const bench = ref(null)
const busy = ref(false)
const benchBusy = ref(false)

async function loadOverview() {
  try {
    const res = await apiFetch('/api/research/overview')
    overview.value = res
    if (res.consent?.policy) {
      policy.value = { ...policy.value, ...res.consent.policy }
    }
    if (res.latest_benchmark) {
      bench.value = res.latest_benchmark
    }
  } catch {}
}

async function saveConsent() {
  try {
    const res = await apiFetch('/api/research/consent', { method: 'POST', body: policy.value })
    overview.value = { ...overview.value, consent: res.consent }
    emit('toast', t('已更新兩平面隱私授權與差分隱私預算設定'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function runPreview() {
  busy.value = true
  try {
    preview.value = await apiFetch('/api/research/preview', {
      method: 'POST',
      body: {
        prompt: testPrompt.value,
        deadline_secs: testDeadline.value,
        epsilon_l1: policy.value.epsilon_l1,
        epsilon_l2: policy.value.epsilon_l2,
      },
    })
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function runBenchmark() {
  benchBusy.value = true
  try {
    bench.value = await apiFetch('/api/research/benchmark/run', {
      method: 'POST',
      body: { num_requests: 240, epsilon: policy.value.epsilon_l1 + policy.value.epsilon_l2 },
    })
    emit('toast', t('已完成異質基準對比、消融與斷網零外洩評估'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    benchBusy.value = false
  }
}

onMounted(loadOverview)
</script>
