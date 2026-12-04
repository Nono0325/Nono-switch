<template>
  <div class="space-y-6">
    <!-- 頂部簡潔標題與狀態列 -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Privacy-Aware DRL AI Console · v6.0</p>
        <h1 class="text-2xl font-semibold tracking-tight rm-text">{{ $t('隱私智慧 AI 實戰台') }}</h1>
        <p class="text-xs rm-text-muted">{{ $t('直接發送真實對話或機櫃任務，即時透視軟體閘門、雙層 LDP 實體遮蔽與 Dueling DDQN 節點選點') }}</p>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <span class="px-2.5 py-1 rounded-md border font-mono"
          :class="policy.simulate_wan_outage ? 'border-amber-500/50 text-amber-400 bg-amber-500/10' : 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10'">
          {{ policy.simulate_wan_outage ? $t('斷網 Fail-Closed') : $t('零外洩守護中') }}
        </span>
        <span class="px-2.5 py-1 rounded-md border border-rack-border font-mono rm-text-secondary">
          {{ primaryPc?.compute_pool_active ? $t('RTX 4070 已併入') : $t('Xavier 24/7 常駐') }}
        </span>
        <button @click="clearChat" class="px-3 py-1 rounded-lg rm-btn-ghost transition">{{ $t('清空對話') }}</button>
      </div>
    </div>

    <!-- 主體雙欄：左欄實際對話與任務執行 / 右欄即時隱私閘道、算力切換與 DDQN 決策透視 -->
    <div class="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
      <!-- 左欄 (8/12)：實戰對話區 -->
      <div class="lg:col-span-8 rm-card flex flex-col min-h-[620px]">
        <!-- 快速場景範例列 -->
        <div class="p-4 border-b border-rack-border flex flex-wrap items-center gap-2 text-xs">
          <span class="rm-text-muted shrink-0">{{ $t('快速實測範例：') }}</span>
          <button v-for="(ex, i) in samplePrompts" :key="i" @click="useSample(ex)"
            class="px-2.5 py-1 rounded-md rm-btn-ghost text-[11px] transition">
            {{ ex.label }}
          </button>
        </div>

        <!-- 對話內容滾動區 -->
        <div ref="chatBox" class="flex-1 p-5 space-y-4 overflow-y-auto max-h-[520px]">
          <div v-if="!messages.length" class="h-full min-h-[320px] flex flex-col items-center justify-center text-center space-y-2 rm-text-muted">
            <div class="text-sm font-medium rm-text">{{ $t('開始使用去中心化隱私 AI 實戰台') }}</div>
            <p class="text-xs max-w-md leading-relaxed">
              {{ $t('點選上方任一範例或直接輸入問題（可包含內網 IP、密碼或金額），系統將自動以 Dueling DDQN 選擇最符合 SLA 的節點並驗證零外洩。') }}
            </p>
          </div>

          <div v-for="(m, idx) in messages" :key="idx" class="space-y-2">
            <div v-if="m.role === 'user'" class="flex justify-end">
              <div class="max-w-[85%] rounded-2xl rounded-tr-sm px-4 py-2.5 bg-sky-600 text-white text-sm leading-relaxed whitespace-pre-wrap">
                {{ m.content }}
              </div>
            </div>

            <div v-else class="flex justify-start">
              <div class="w-full max-w-[95%] rm-inset p-4 space-y-3">
                <div class="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                  <span class="px-2 py-0.5 rounded bg-sky-500/15 text-sky-400 border border-sky-500/30">{{ m.meta?.mode || 'edge_only' }}</span>
                  <span class="px-2 py-0.5 rounded bg-indigo-500/15 text-indigo-400 border border-indigo-500/30">{{ m.meta?.node || '--' }}</span>
                  <span class="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                    {{ $t('外洩 {pct}%', { pct: m.meta?.leakage_pct ?? 0 }) }}
                  </span>
                  <span class="rm-text-muted ml-auto">
                    {{ m.meta?.elapsed_secs }}s · TTFT {{ m.meta?.ttft_ms }}ms · TPOT {{ m.meta?.tpot_ms }}ms
                  </span>
                </div>

                <div class="text-sm rm-text leading-relaxed whitespace-pre-wrap">{{ m.content }}</div>

                <!-- 可展開檢視該則對話背後的雙層 LDP 脫敏與 DDQN 四因子表 -->
                <div v-if="m.trace" class="pt-2 border-t border-rack-border/60">
                  <button @click="m.showTrace = !m.showTrace" class="text-[11px] text-sky-400 hover:underline font-mono">
                    {{ m.showTrace ? $t('收合演算法決策明細 ▲') : $t('展開雙層 LDP 脫敏與 Dueling DDQN 決策明細 ▼') }}
                  </button>
                  <div v-if="m.showTrace" class="mt-2.5 space-y-2 text-[11px] font-mono">
                    <div v-if="m.trace.two_layer_ldp?.scrubbed_prompt" class="p-2.5 rounded bg-rack-panel border border-rack-border">
                      <div class="rm-text-muted mb-1">{{ $t('雙層 LDP 脫敏後文本 (ε={eps})：', { eps: m.trace.two_layer_ldp.epsilon_total }) }}</div>
                      <div class="text-emerald-400 break-all">{{ m.trace.two_layer_ldp.scrubbed_prompt }}</div>
                    </div>
                    <div class="overflow-x-auto border border-rack-border rounded">
                      <table class="w-full text-left">
                        <thead class="bg-rack-panel rm-text-muted border-b border-rack-border">
                          <tr>
                            <th class="py-1 px-2">{{ $t('候選節點') }}</th>
                            <th class="py-1 px-2">Q</th>
                            <th class="py-1 px-2">L</th>
                            <th class="py-1 px-2">E</th>
                            <th class="py-1 px-2">T(r,n)</th>
                            <th class="py-1 px-2">{{ $t('狀態') }}</th>
                          </tr>
                        </thead>
                        <tbody class="divide-y divide-rack-border/50">
                          <tr v-for="c in m.trace.schedule?.candidates || []" :key="c.node_id" :class="c.selected ? 'bg-emerald-500/10' : ''">
                            <td class="py-1 px-2 rm-text">{{ c.node_name }}</td>
                            <td class="py-1 px-2">{{ c.Q_secs }}s</td>
                            <td class="py-1 px-2">{{ c.L_secs }}s</td>
                            <td class="py-1 px-2">{{ c.E_secs }}s</td>
                            <td class="py-1 px-2 font-semibold">{{ c.T_pred_secs }}s</td>
                            <td class="py-1 px-2">
                              <span v-if="c.selected" class="text-emerald-400">{{ $t('已選中') }}</span>
                              <span v-else-if="c.privacy_masked_out" class="text-rose-400">{{ $t('隱私排除') }}</span>
                              <span v-else-if="c.sla_masked_out" class="text-amber-400">{{ $t('SLA遮罩') }}</span>
                              <span v-else class="rm-text-muted">{{ $t('候選') }}</span>
                            </td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>

                <!-- v6.1 Adaptive Soft Gating 滿意度回饋 -->
                <div v-if="m.trace && !m.feedbackSent" class="flex items-center gap-2 pt-1.5 border-t border-rack-border/50 text-[11px]">
                  <span class="rm-text-muted">{{ $t('回饋 Soft Gating：') }}</span>
                  <button @click="submitFeedback(m, 'good')" class="px-2 py-0.5 rounded rm-btn-ghost border border-rack-border hover:text-emerald-400 transition">👍 {{ $t('滿意') }}</button>
                  <button @click="submitFeedback(m, 'too_slow')" class="px-2 py-0.5 rounded rm-btn-ghost border border-rack-border hover:text-amber-400 transition">🐢 {{ $t('太慢') }}</button>
                  <button @click="submitFeedback(m, 'bad_quality')" class="px-2 py-0.5 rounded rm-btn-ghost border border-rack-border hover:text-rose-400 transition">👎 {{ $t('品質不足') }}</button>
                </div>
                <div v-else-if="m.feedbackSent" class="text-[11px] font-mono text-emerald-400 pt-1">
                  {{ $t('已回傳學習回饋 ({rating})', { rating: m.feedbackSent }) }}
                </div>
              </div>
            </div>
          </div>

          <div v-if="sending" class="flex items-center gap-2 text-xs rm-text-muted font-mono">
            <span class="w-3 h-3 rounded-full border-2 border-sky-400 border-t-transparent animate-spin"></span>
            <span>{{ $t('正在執行軟閘門判定、雙層 LDP 與邊緣 GPU 推論...') }}</span>
          </div>
        </div>

        <!-- 底部輸入與參數列 -->
        <div class="p-4 border-t border-rack-border space-y-3">
          <div class="flex flex-wrap items-center gap-3 text-xs">
            <div class="flex items-center gap-1.5">
              <span class="rm-text-muted">{{ $t('目標模型') }}</span>
              <select v-model="selectedModel" class="rm-inset px-2 py-1 font-mono text-xs rm-text outline-none">
                <option value="qwen2.5:14b">qwen2.5:14b (RTX 4070)</option>
                <option value="qwen2.5:7b">qwen2.5:7b (Xavier / PC)</option>
                <option value="qwen2.5:1.5b">qwen2.5:1.5b ({{ $t('極速') }})</option>
              </select>
            </div>
            <div class="flex items-center gap-1.5">
              <span class="rm-text-muted">SLA</span>
              <select v-model.number="deadlineSecs" class="rm-inset px-2 py-1 font-mono text-xs rm-text outline-none">
                <option :value="4">4s ({{ $t('極嚴格') }})</option>
                <option :value="10">10s ({{ $t('標準') }})</option>
                <option :value="20">20s ({{ $t('深度推理') }})</option>
              </select>
            </div>
            <label class="inline-flex items-center gap-1.5 cursor-pointer rm-text-secondary ml-auto">
              <input type="checkbox" v-model="dryRunOnly" />
              <span>{{ $t('僅演算法預演（不呼叫大模型）') }}</span>
            </label>
          </div>

          <div class="flex gap-2">
            <input v-model="inputText" @keyup.enter="sendMessage" :disabled="sending"
              class="flex-1 rm-inset px-3.5 py-2.5 text-sm rm-text outline-none"
              :placeholder="$t('輸入問題或機櫃分析指令，按 Enter 送出...')" />
            <button @click="sendMessage" :disabled="sending || !inputText.trim()"
              class="px-5 py-2.5 rounded-xl rm-btn-primary text-xs font-semibold disabled:opacity-50 transition">
              {{ sending ? $t('推論中...') : $t('發送執行') }}
            </button>
          </div>
        </div>
      </div>

      <!-- 右欄 (4/12)：即時算力控制＋隱私閘道＋最新決策透視 -->
      <div class="lg:col-span-4 space-y-4">
        <!-- RTX 4070 / Xavier 即時算力卡 -->
        <div class="rm-card p-4 space-y-3 text-xs">
          <div class="flex items-center justify-between">
            <span class="font-semibold rm-text">{{ $t('即時異質算力池') }}</span>
            <button @click="refreshSidePanel" class="text-[11px] rm-text-muted hover:rm-text">{{ $t('重新整理') }}</button>
          </div>

          <div v-if="primaryPc" class="rm-inset p-3 space-y-2">
            <div class="flex items-center justify-between gap-2">
              <span class="font-medium rm-text truncate">{{ primaryPc.name }}</span>
              <span class="font-mono text-[10px]" :class="primaryPc.compute_pool_active ? 'text-emerald-400' : 'rm-text-muted'">
                {{ $td(primaryPc.status_label) }}
              </span>
            </div>
            <div v-if="primaryPc.gpu" class="font-mono text-[11px] rm-text-secondary">
              {{ primaryPc.gpu.name }} · {{ primaryPc.gpu.temp_c }}°C · VRAM {{ primaryPc.gpu.vram_used_mb }}/{{ primaryPc.gpu.vram_total_mb }}MB
            </div>
            <button v-if="primaryPc.online" @click="togglePcPool" :disabled="sideBusy"
              class="w-full py-1.5 rounded-lg font-semibold transition"
              :class="primaryPc.compute_pool_enabled ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'rm-btn-ghost border border-rack-border'">
              {{ primaryPc.compute_pool_enabled ? $t('併入運算節點：開啟（點此釋放顯卡）') : $t('併入運算節點：關閉（點此開啟加速）') }}
            </button>
            <button v-else @click="wakePc" :disabled="sideBusy"
              class="w-full py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
              {{ $t('WoL 遠端喚醒電腦') }}
            </button>
          </div>

          <div class="rm-inset p-3 flex items-center justify-between">
            <div>
              <div class="font-medium rm-text">Jetson AGX Xavier</div>
              <div class="font-mono text-[10px] rm-text-muted">{{ $t('24/7 常駐底座 · 16GB 統一記憶體') }}</div>
            </div>
            <span class="text-[10px] font-mono text-emerald-400">{{ $t('常駐在線') }}</span>
          </div>

          <!-- v6.1-C /api/ollama-pool A/B 調度切換與實測 CSV 匯出 -->
          <div class="pt-2 border-t border-rack-border/60 space-y-2">
            <div class="flex items-center justify-between">
              <span class="font-medium rm-text">{{ $t('算力池 A/B 調度模式') }}</span>
              <a :href="csvExportUrl" class="text-[11px] text-sky-400 hover:underline">{{ $t('匯出實測 CSV') }}</a>
            </div>
            <div class="grid grid-cols-2 gap-1.5">
              <button @click="switchRoutingMode('dueling_ddqn')" :disabled="sideBusy"
                class="py-1.5 rounded-lg font-mono text-[11px] border transition"
                :class="routingMode === 'dueling_ddqn' ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
                Dueling DDQN
              </button>
              <button @click="switchRoutingMode('static_priority')" :disabled="sideBusy"
                class="py-1.5 rounded-lg font-mono text-[11px] border transition"
                :class="routingMode === 'static_priority' ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
                Static Priority
              </button>
            </div>
            <div class="text-[10px] font-mono rm-text-muted">
              {{ $t('累計實機流量樣本：{n} 筆 · RLS 校準：{rls} 組', { n: abSummary.total_samples || 0, rls: rlsCalibratedPairs }) }}
            </div>
          </div>
        </div>

        <!-- 兩平面隱私授權即時開關與自訂機密詞庫 -->
        <div class="rm-card p-4 space-y-3 text-xs">
          <div class="font-semibold rm-text">{{ $t('兩平面隱私閘道與 ε 預算') }}</div>
          <div class="space-y-2 rm-text-secondary">
            <label class="flex items-center justify-between cursor-pointer">
              <span>{{ $t('雲邊語義草圖協同 (Hybrid)') }}</span>
              <input type="checkbox" v-model="policy.allow_cloud_hybrid_sketch" @change="saveConsent" />
            </label>
            <label class="flex items-center justify-between cursor-pointer">
              <span>{{ $t('收集去識別化樣本訓練 DDQN') }}</span>
              <input type="checkbox" v-model="policy.allow_training_telemetry" @change="saveConsent" />
            </label>
            <label class="flex items-center justify-between cursor-pointer text-amber-400">
              <span>{{ $t('模擬 WAN 斷網 (Fail-Closed)') }}</span>
              <input type="checkbox" v-model="policy.simulate_wan_outage" @change="saveConsent" />
            </label>
          </div>
          <div class="grid grid-cols-2 gap-2 pt-2 border-t border-rack-border/60">
            <div>
              <div class="flex justify-between text-[10px] rm-text-muted"><span>ε1</span><span class="font-mono rm-text">{{ policy.epsilon_l1 }}</span></div>
              <input type="range" min="0.5" max="5" step="0.5" v-model.number="policy.epsilon_l1" @change="saveConsent" class="w-full" />
            </div>
            <div>
              <div class="flex justify-between text-[10px] rm-text-muted"><span>ε2</span><span class="font-mono rm-text">{{ policy.epsilon_l2 }}</span></div>
              <input type="range" min="0.5" max="5" step="0.5" v-model.number="policy.epsilon_l2" @change="saveConsent" class="w-full" />
            </div>
          </div>

          <!-- v6.1-B 自訂機密詞庫 (ε1=0 硬保護) -->
          <div class="pt-2 border-t border-rack-border/60 space-y-2">
            <div class="font-medium rm-text">{{ $t('自訂機密詞庫 (ε1=0 硬保護)') }}</div>
            <div class="flex gap-1.5">
              <input v-model="newGlossaryTerm" @keyup.enter="addGlossary"
                class="flex-1 rm-inset px-2.5 py-1 text-[11px] rm-text outline-none"
                :placeholder="$t('輸入人名、公司或機密專案代號...')" />
              <button @click="addGlossary" :disabled="!newGlossaryTerm.trim()" class="px-2.5 py-1 rounded rm-btn-primary text-[11px]">{{ $t('新增') }}</button>
            </div>
            <div v-if="glossary.length" class="flex flex-wrap gap-1.5">
              <span v-for="g in glossary" :key="g.term"
                class="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-500/15 border border-rose-500/30 text-rose-300 font-mono text-[10px]">
                <span>{{ g.term }}</span>
                <button @click="removeGlossary(g.term)" class="hover:text-white">×</button>
              </span>
            </div>
          </div>
        </div>

        <!-- 最新一次推演摘要 -->
        <div v-if="lastTrace" class="rm-card p-4 space-y-2 text-xs font-mono">
          <div class="font-sans font-semibold rm-text">{{ $t('最新一次 DDQN 決策摘要') }}</div>
          <div class="flex justify-between rm-text-secondary"><span>{{ $t('選定路徑') }}</span><span class="text-sky-400">{{ lastTrace.mode }}</span></div>
          <div class="flex justify-between rm-text-secondary"><span>{{ $t('目標節點') }}</span><span class="text-emerald-400">{{ lastTrace.schedule?.selected_node_name }}</span></div>
          <div class="flex justify-between rm-text-secondary"><span>{{ $t('預測 / 實際') }}</span><span>{{ lastTrace.schedule?.predicted_T_secs }}s / {{ lastTrace.total_elapsed_secs }}s</span></div>
          <div class="flex justify-between rm-text-secondary"><span>{{ $t('決策開銷') }}</span><span>{{ lastTrace.schedule?.decision_latency_ms }} ms</span></div>
          <div class="flex justify-between rm-text-secondary"><span>{{ $t('實體外洩率') }}</span><span class="text-emerald-400">{{ lastTrace.two_layer_ldp?.entity_leakage_rate_pct ?? 0 }}%</span></div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted } from 'vue'
import { apiFetch, getAuthToken } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const chatBox = ref(null)
const inputText = ref('')
const selectedModel = ref('qwen2.5:14b')
const deadlineSecs = ref(10)
const dryRunOnly = ref(false)
const sending = ref(false)
const sideBusy = ref(false)
const messages = ref([])
const lastTrace = ref(null)
const pool = ref({ elastic_pc_nodes: [] })
const routingMode = ref('dueling_ddqn')
const abSummary = ref({ total_samples: 0 })
const rlsCalibratedPairs = ref(0)
const glossary = ref([])
const newGlossaryTerm = ref('')
const csvExportUrl = computed(() => `/api/compute-pool/telemetry/export.csv?token=${encodeURIComponent(getAuthToken() || '')}`)
const policy = ref({
  allow_cloud_hybrid_sketch: false,
  allow_training_telemetry: false,
  simulate_wan_outage: false,
  epsilon_l1: 1.5,
  epsilon_l2: 1.5,
})

const primaryPc = computed(() => (pool.value.elastic_pc_nodes || [])[0] || null)

const samplePrompts = computed(() => [
  {
    label: t('含機密 IP/密碼診斷'),
    model: 'qwen2.5:14b',
    deadline: 10,
    text: t('請分析 192.168.50.105 機櫃異常，管理員 Nono 密碼 password=50915133，帳戶餘額 9982 USDT，提出三點安全改進建議。'),
  },
  {
    label: t('14B 深度架構分析'),
    model: 'qwen2.5:14b',
    deadline: 20,
    text: t('請針對 RTX 4070 與 Jetson Xavier 異質算力池，設計防止模型冷載入造成尾延遲的排程策略。'),
  },
  {
    label: t('4s 嚴格 SLA 快問'),
    model: 'qwen2.5:14b',
    deadline: 4,
    text: t('用一句繁體中文說明為什麼邊緣 AI 需要本地差分隱私保護？'),
  },
])

function useSample(ex) {
  inputText.value = ex.text
  selectedModel.value = ex.model
  deadlineSecs.value = ex.deadline
}

function clearChat() {
  messages.value = []
  lastTrace.value = null
}

async function refreshSidePanel() {
  try {
    const [ov, cp] = await Promise.all([
      apiFetch('/api/research/overview'),
      apiFetch('/api/compute-pool/overview'),
    ])
    if (ov.consent?.policy) {
      policy.value = { ...policy.value, ...ov.consent.policy }
    }
    glossary.value = ov.glossary || []
    routingMode.value = ov.routing_mode || cp.routing_mode || 'dueling_ddqn'
    abSummary.value = ov.ab_telemetry || cp.ab_summary || { total_samples: 0 }
    rlsCalibratedPairs.value = ov.scheduler?.rls_calibration?.calibrated_pairs || 0
    pool.value = cp
  } catch {}
}

async function switchRoutingMode(mode) {
  sideBusy.value = true
  try {
    await apiFetch('/api/compute-pool/routing-mode', { method: 'POST', body: { mode } })
    routingMode.value = mode
    emit('toast', t('已將 /api/ollama-pool 切換為 {mode} 調度', { mode }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    sideBusy.value = false
  }
}

async function addGlossary() {
  const term = newGlossaryTerm.value.trim()
  if (term.length < 2) return
  try {
    const res = await apiFetch('/api/research/glossary', { method: 'POST', body: { term, category: 'CUSTOM_SECRET', hard_redact: true } })
    glossary.value = res.items || []
    newGlossaryTerm.value = ''
    emit('toast', t('已將「{term}」加入自訂機密詞庫', { term }))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function removeGlossary(term) {
  try {
    const res = await apiFetch(`/api/research/glossary/${encodeURIComponent(term)}`, { method: 'DELETE' })
    glossary.value = res.items || []
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function submitFeedback(msg, rating) {
  try {
    const res = await apiFetch('/api/research/feedback', {
      method: 'POST',
      body: { mode: msg.meta?.mode || 'edge_only', rating, features: msg.trace?.soft_gate?.features || {} },
    })
    msg.feedbackSent = rating
    emit('toast', res.applied_to_weights ? t('已更新自適應 Soft Gating 權重') : t('已記錄回饋（開啟訓練授權即可自動微調權重）'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function saveConsent() {
  try {
    await apiFetch('/api/research/consent', { method: 'POST', body: policy.value })
    emit('toast', t('已更新兩平面隱私授權與差分隱私預算設定'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function togglePcPool() {
  if (!primaryPc.value) return
  sideBusy.value = true
  try {
    const nextVal = !primaryPc.value.compute_pool_enabled
    await apiFetch(`/api/compute-pool/${primaryPc.value.id}/toggle`, {
      method: 'POST',
      body: { enabled: nextVal, auto_join_on_boot: primaryPc.value.auto_join_on_boot, auto_yield_for_games: primaryPc.value.auto_yield_for_games },
    })
    emit('toast', nextVal ? t('已將 {name} 併入機櫃算力池', { name: primaryPc.value.name }) : t('已釋放 {name} 顯卡回本機獨佔', { name: primaryPc.value.name }))
    await refreshSidePanel()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    sideBusy.value = false
  }
}

async function wakePc() {
  if (!primaryPc.value) return
  sideBusy.value = true
  try {
    await apiFetch(`/api/compute-pool/${primaryPc.value.id}/wol`, { method: 'POST', body: {} })
    emit('toast', t('已發送 Wake-on-LAN 開機封包至 {name}', { name: primaryPc.value.name }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    sideBusy.value = false
  }
}

async function sendMessage() {
  const prompt = inputText.value.trim()
  if (!prompt || sending.value) return
  inputText.value = ''
  messages.value.push({ role: 'user', content: prompt })
  sending.value = true
  await nextTick()
  if (chatBox.value) chatBox.value.scrollTop = chatBox.value.scrollHeight

  try {
    const endpoint = dryRunOnly.value ? '/api/research/preview' : '/api/research/execute'
    const res = await apiFetch(endpoint, {
      method: 'POST',
      body: {
        prompt,
        model: selectedModel.value,
        deadline_secs: deadlineSecs.value,
        dry_run: dryRunOnly.value,
      },
    })
    lastTrace.value = res
    messages.value.push({
      role: 'assistant',
      content: res.response || t('已完成決策推演'),
      showTrace: true,
      trace: res,
      meta: {
        mode: res.mode,
        node: res.schedule?.selected_node_name || '--',
        leakage_pct: res.two_layer_ldp?.entity_leakage_rate_pct ?? 0,
        elapsed_secs: res.total_elapsed_secs ?? res.metrics?.elapsed_secs ?? 0,
        ttft_ms: res.metrics?.ttft_ms ?? 0,
        tpot_ms: res.metrics?.tpot_ms ?? 0,
      },
    })
  } catch (e) {
    messages.value.push({ role: 'assistant', content: `${t('執行異常')}: ${e.message}`, meta: { mode: 'error', node: '--', leakage_pct: 0, elapsed_secs: 0, ttft_ms: 0, tpot_ms: 0 } })
  } finally {
    sending.value = false
    await nextTick()
    if (chatBox.value) chatBox.value.scrollTop = chatBox.value.scrollHeight
  }
}

onMounted(refreshSidePanel)
</script>
