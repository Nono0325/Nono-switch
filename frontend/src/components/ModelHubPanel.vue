<template>
  <section class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
    <!-- 頂部標題與每日自動掃描提醒 -->
    <div class="flex flex-wrap items-start justify-between gap-3 border-b border-rack-border pb-4">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Live AI Model Radar · v7.9</p>
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="text-base sm:text-lg font-semibold rm-text">{{ $t('即時最新 AI 模型抓取與跨節點算力中心') }}</h3>
          <span class="text-[11px] font-mono px-2 py-0.5 rounded-full border border-[#E5E7EB] bg-[#F8F9FA] text-[#374151]">
            {{ fromLive ? $t('官方即時同步') : $t('精選快取模式') }}
          </span>
          <span v-if="dailyScan.new_count > 0"
            class="text-[11px] font-mono px-2 py-0.5 rounded-full border border-[#E5E7EB] bg-[#F3F4F6] text-[#111827]">
            {{ $t('發現 {count} 個新發佈模型', { count: dailyScan.new_count }) }}
          </span>
        </div>
        <p class="text-xs rm-text-muted">
          {{ $t('即時連線 Ollama 官方庫與 HuggingFace 趨勢榜，支援跨節點一鍵拉取至 Jetson AGX、RTX 4070 與學校電腦（外網通道）。') }}
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button v-if="dailyScan.new_count > 0" @click="ackNewReleases"
          class="px-3 py-1.5 rounded-md border border-[#E5E7EB] text-[#374151] hover:bg-[#F3F4F6] text-xs transition duration-150">
          {{ $t('標記已讀') }}
        </button>
        <button @click="syncNow" :disabled="scanning"
          class="px-3.5 py-1.5 rounded-md bg-[#111827] hover:bg-[#1F2937] disabled:opacity-50 text-white text-xs font-medium transition duration-150">
          {{ scanning ? $t('同步中...') : $t('立即同步最新模型') }}
        </button>
      </div>
    </div>

    <!-- 進行中的串流下載進度列 -->
    <div v-if="pullJobs.length" class="space-y-2">
      <div v-for="j in pullJobs" :key="j.node_id + ':' + j.model"
        class="rm-inset p-3.5 rounded-xl border border-sky-500/30 space-y-2 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 font-mono">
            <span class="w-2 h-2 rounded-full"
              :class="j.active ? 'bg-sky-400 animate-pulse' : (j.status === 'success' ? 'bg-emerald-400' : 'bg-rose-400')"></span>
            <span class="font-semibold rm-text">{{ j.node_name }}</span>
            <span class="text-sky-300">{{ j.model }}</span>
            <span class="rm-text-muted">({{ j.status }})</span>
          </div>
          <div class="flex items-center gap-3 font-mono">
            <span v-if="j.total_bytes > 0" class="rm-text-secondary">
              {{ fmtGb(j.completed_bytes) }} / {{ fmtGb(j.total_bytes) }}
            </span>
            <span v-if="j.speed_mbps > 0" class="text-emerald-400">{{ j.speed_mbps }} MB/s</span>
            <span v-if="j.eta_secs != null && j.active" class="rm-text-muted">ETA {{ fmtEta(j.eta_secs) }}</span>
            <span class="font-bold rm-text">{{ j.percent || 0 }}%</span>
            <button v-if="j.active && j.node_id === 'jetson_agx'" @click="cancelPull(j.node_id)"
              class="px-2 py-0.5 rounded border border-rose-500/40 text-rose-400 hover:bg-rose-500/10">
              {{ $t('取消') }}
            </button>
          </div>
        </div>
        <div class="w-full h-1.5 rounded-full bg-slate-800 overflow-hidden">
          <div class="h-full transition-all duration-300"
            :class="j.status === 'error' ? 'bg-rose-500' : (j.status === 'success' ? 'bg-emerald-500' : 'bg-sky-400')"
            :style="{ width: (j.percent || 0) + '%' }"></div>
        </div>
        <div v-if="j.error" class="text-rose-400 text-[11px]">{{ j.error }}</div>
      </div>
    </div>

    <!-- 主分頁切換：Ollama LLM vs HuggingFace 文生圖 -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex flex-wrap gap-2">
        <button @click="hubTab = 'ollama'"
          class="px-3.5 py-2 rounded-md text-xs font-medium border transition duration-150"
          :class="hubTab === 'ollama' ? 'rm-btn-primary border-transparent' : 'rm-inset border-rack-border rm-text-secondary'">
          {{ $t('Ollama 最新／熱門大模型') }}
        </button>
        <button @click="switchToHf"
          class="px-3.5 py-2 rounded-md text-xs font-medium border transition duration-150"
          :class="hubTab === 'hf_t2i' ? 'rm-btn-primary border-transparent' : 'rm-inset border-rack-border rm-text-secondary'">
          {{ $t('HuggingFace 最新生圖模型趨勢') }}
        </button>
      </div>

      <!-- 目標拉取節點選擇（動態含 Jetson AGX、RTX 4070 與學校電腦外網通道） -->
      <div v-if="hubTab === 'ollama'" class="flex items-center gap-2 text-xs">
        <span class="rm-text-muted">{{ $t('目標節點') }}</span>
        <select v-model="pullTarget" class="bg-white border border-[#E5E7EB] rounded-md px-2.5 py-1.5 text-xs text-[#111827] outline-none">
          <option value="jetson_agx">{{ $t('Jetson AGX Xavier（24/7 常駐）') }}</option>
          <option v-for="pc in poolNodes" :key="pc.id" :value="pc.id">
            {{ pc.name }}（{{ pc.online ? '在線' : '離線' }}{{ pc.ip === '127.0.0.1' ? ' · 外網通道' : '' }}）
          </option>
          <option value="all">{{ $t('全節點同步（所有在線算力節點含學校電腦）') }}</option>
        </select>
      </div>
    </div>

    <!-- ==================== TAB 1: OLLAMA 模型雷達 ==================== -->
    <div v-if="hubTab === 'ollama'" class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2.5">
        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <button v-for="s in sortOptions" :key="s.id" @click="setSort(s.id)"
            class="px-3 py-1.5 rounded-lg border transition"
            :class="sortMode === s.id ? 'bg-sky-600/20 border-sky-400 text-sky-200 font-semibold' : 'border-rack-border rm-text-secondary'">
            {{ s.label }}
          </button>
          <span class="mx-1 rm-text-muted">|</span>
          <button v-for="c in capOptions" :key="c.id" @click="setCap(c.id)"
            class="px-2.5 py-1 rounded-lg border text-[11px] transition"
            :class="capFilter === c.id ? 'bg-emerald-600/20 border-emerald-400 text-emerald-200' : 'border-rack-border rm-text-muted'">
            {{ c.label }}
          </button>
        </div>

        <div class="flex items-center gap-2">
          <input v-model="searchQ" @keyup.enter="loadOllama(false)"
            class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs font-mono rm-text outline-none w-52"
            :placeholder="$t('搜尋最新模型 (如 qwen / deepseek)')" />
          <button @click="loadOllama(false)" :disabled="loading"
            class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs rm-text">
            {{ $t('搜尋') }}
          </button>
        </div>
      </div>

      <div v-if="loading" class="py-10 text-center text-xs rm-text-muted">{{ $t('正在從 Ollama 官方即時抓取最新模型清單...') }}</div>

      <div v-else-if="!ollamaModels.length" class="py-8 text-center text-xs rm-text-muted">
        {{ $t('找不到符合條件的模型，請嘗試其他關鍵字或切換排序。') }}
      </div>

      <div v-else class="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
        <div v-for="m in ollamaModels" :key="m.name"
          class="rm-inset rounded-xl p-4 border border-rack-border flex flex-col justify-between gap-3">
          <div class="space-y-2">
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="flex items-center gap-2 flex-wrap">
                  <a :href="m.source_url" target="_blank" class="text-sm font-bold font-mono text-white hover:text-sky-300 truncate">
                    {{ m.name }}
                  </a>
                  <span v-if="m.updated" class="text-[10px] font-mono rm-text-muted">{{ m.updated }}</span>
                  <span v-if="m.installed_on && m.installed_on.length"
                    class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/40 text-emerald-300">
                    {{ $t('已安裝') }}
                  </span>
                </div>
                <div class="flex flex-wrap items-center gap-1.5 mt-1.5">
                  <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border" :class="fitBadgeClass(m.fit?.tier)">
                    {{ fitLabel(m.fit?.tier) }}
                  </span>
                  <span v-for="cap in (m.capabilities || [])" :key="cap"
                    class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-indigo-500/15 border border-indigo-500/30 text-indigo-300">
                    {{ cap }}
                  </span>
                </div>
              </div>
              <button @click="pullSpecific(m.recommended_tag || m.name)"
                :disabled="m.fit?.tier === 'too_large'"
                class="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-40 text-white text-xs font-semibold shrink-0 transition">
                {{ $t('⬇️ 拉取') }}
              </button>
            </div>

            <p v-if="m.description" class="text-xs rm-text-secondary line-clamp-2 leading-relaxed">{{ m.description }}</p>

            <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div class="flex flex-wrap gap-1">
                <span v-for="sz in (m.sizes || []).slice(0, 6)" :key="sz"
                  class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300">
                  {{ sz }}
                </span>
              </div>
              <button @click="toggleTags(m.name)" class="text-[11px] font-mono text-sky-400 hover:text-sky-300">
                {{ expandedModel === m.name ? $t('收合標籤 ▲') : $t('展開精確版本與容量 ▼') }}
              </button>
            </div>
          </div>

          <!-- 精確版本標籤抽屜 -->
          <div v-if="expandedModel === m.name" class="pt-2.5 border-t border-rack-border/80 space-y-1.5">
            <div v-if="tagsLoading === m.name" class="text-[11px] rm-text-muted py-2">{{ $t('正在讀取官方標籤與實際 GB 檔案大小...') }}</div>
            <div v-else class="max-h-52 overflow-y-auto space-y-1 pr-1">
              <div v-for="tg in (tagsMap[m.name] || [])" :key="tg.tag"
                class="flex items-center justify-between gap-2 bg-slate-950/70 border border-slate-800 rounded-lg px-2.5 py-1.5 text-[11px]">
                <div class="flex items-center gap-2 min-w-0 flex-wrap font-mono">
                  <span class="text-slate-100 font-semibold truncate">{{ tg.tag }}</span>
                  <span class="text-amber-300">{{ tg.size_label }}</span>
                  <span v-if="tg.context" class="rm-text-muted">{{ tg.context }}</span>
                  <span class="px-1.5 py-0.2 rounded-full border text-[10px]" :class="fitBadgeClass(tg.fit?.tier)">
                    {{ fitLabel(tg.fit?.tier) }}
                  </span>
                  <span v-if="schoolNode" class="px-1.5 py-0.2 rounded-full border text-[10px]" :class="schoolFitInfo(tg.size_gb, tg.size_label).cls">
                    {{ schoolFitInfo(tg.size_gb, tg.size_label).label }}
                  </span>
                </div>
                <button @click="pullSpecific(tg.tag)" :disabled="tg.is_cloud"
                  class="px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 disabled:opacity-40 text-white font-semibold shrink-0">
                  {{ tg.is_cloud ? $t('雲端版') : $t('拉取') }}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== TAB 2: HUGGINGFACE 最新生圖趨勢 ==================== -->
    <div v-else class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="text-xs rm-text-muted">
          {{ $t('即時追蹤 HuggingFace 趨勢文生圖模型，自動標註 RTX 4070 (12GB) 與 AGX Xavier (2GB 安全模式) 相容性') }}
        </div>
        <div class="flex items-center gap-2">
          <input v-model="hfSearchQ" @keyup.enter="loadHf(false)"
            class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs font-mono rm-text outline-none w-52"
            :placeholder="$t('搜尋生圖模型 (如 flux / sdxl)')" />
          <button @click="loadHf(false)" class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs rm-text">
            {{ $t('搜尋') }}
          </button>
        </div>
      </div>

      <div v-if="hfLoading" class="py-8 text-center text-xs rm-text-muted">{{ $t('正在連線 HuggingFace 抓取最新文生圖趨勢...') }}</div>
      <div v-else class="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
        <div v-for="hm in hfModels" :key="hm.id"
          class="rm-inset rounded-xl p-4 border border-rack-border flex flex-col justify-between gap-2.5 text-xs">
          <div class="space-y-1.5">
            <div class="flex items-start justify-between gap-2">
              <a :href="hm.url" target="_blank" class="font-mono font-bold text-white hover:text-sky-300 break-all">
                {{ hm.id }} ↗
              </a>
              <span class="px-2 py-0.5 rounded bg-violet-500/20 border border-violet-500/40 text-violet-300 font-mono text-[10px] shrink-0">
                {{ hm.arch }}
              </span>
            </div>
            <div class="flex flex-wrap items-center gap-2 font-mono text-[11px] rm-text-muted">
              <span>❤️ {{ hm.likes }}</span>
              <span>⬇️ {{ hm.downloads }}</span>
              <span class="px-1.5 py-0.5 rounded border text-[10px]"
                :class="hm.fit_4070 === 'optimal' ? 'border-emerald-500/40 text-emerald-300' : 'border-amber-500/40 text-amber-300'">
                RTX 4070: {{ hm.fit_4070 === 'optimal' ? $t('滿速支援') : $t('建議量化') }}
              </span>
              <span class="px-1.5 py-0.5 rounded border text-[10px]"
                :class="hm.fit_agx === 'optimal' ? 'border-emerald-500/40 text-emerald-300' : 'border-slate-600 text-slate-400'">
                AGX 2GB: {{ hm.fit_agx === 'optimal' ? $t('可直跑') : $t('不建議') }}
              </span>
              <span v-if="schoolNode" class="px-1.5 py-0.5 rounded border text-[10px]" :class="schoolHfFit(hm.arch).cls">
                {{ schoolHfFit(hm.arch).label }}
              </span>
            </div>
            <p class="rm-text-secondary">{{ hm.note }}</p>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast', 'pulled'])

const hubTab = ref('ollama')
const sortMode = ref('newest')
const capFilter = ref('')
const searchQ = ref('')
const pullTarget = ref('jetson_agx')
const loading = ref(false)
const scanning = ref(false)
const fromLive = ref(true)
const ollamaModels = ref([])
const dailyScan = ref({ enabled: true, last_scan_at: 0, new_releases: [], new_count: 0 })

const expandedModel = ref('')
const tagsLoading = ref('')
const tagsMap = ref({})

const hfSearchQ = ref('')
const hfLoading = ref(false)
const hfModels = ref([])

const pullJobs = ref([])
let pullPollTimer = null

const sortOptions = computed(() => [
  { id: 'newest', label: t('🆕 最新發佈') },
  { id: 'popular', label: t('🔥 熱門趨勢') },
  { id: 'curated', label: t('⭐ 機櫃精選') },
])

const capOptions = computed(() => [
  { id: '', label: t('全部') },
  { id: 'thinking', label: t('推理') },
  { id: 'code', label: t('程式') },
  { id: 'vision', label: t('視覺') },
  { id: 'tools', label: t('工具') },
  { id: 'embedding', label: t('向量') },
])

function fitBadgeClass(tier) {
  if (tier === 'dual_fast') return 'border-emerald-500/40 text-emerald-300 bg-emerald-500/10'
  if (tier === 'rtx4070_main') return 'border-sky-500/40 text-sky-300 bg-sky-500/10'
  if (tier === 'hybrid_slow') return 'border-amber-500/40 text-amber-300 bg-amber-500/10'
  if (tier === 'too_large') return 'border-rose-500/40 text-rose-300 bg-rose-500/10'
  return 'border-slate-600 text-slate-300 bg-slate-800/40'
}

function fitLabel(tier) {
  if (tier === 'dual_fast') return t('雙機流暢 (AGX + 4070)')
  if (tier === 'rtx4070_main') return t('RTX 4070 滿血主力')
  if (tier === 'hybrid_slow') return t('混算可跑 (較慢)')
  if (tier === 'too_large') return t('超出機櫃顯存上限')
  return t('展開標籤查看容量')
}

function fmtGb(bytes) {
  const b = Number(bytes || 0)
  if (b < 1024 ** 3) return `${(b / (1024 ** 2)).toFixed(0)} MB`
  return `${(b / (1024 ** 3)).toFixed(2)} GB`
}

function fmtEta(secs) {
  const s = Math.max(0, Math.round(Number(secs || 0)))
  if (s < 60) return `${s}s`
  return `${Math.floor(s / 60)}m ${s % 60}s`
}

async function loadOllama(forceRefresh = false) {
  loading.value = true
  try {
    const qs = new URLSearchParams({
      sort: sortMode.value,
      q: searchQ.value.trim(),
      capability: capFilter.value,
      refresh: forceRefresh ? 'true' : 'false',
    })
    const res = await apiFetch(`/api/ai/hub/discover?${qs.toString()}`)
    ollamaModels.value = res.models || []
    fromLive.value = Boolean(res.from_live)
    if (res.daily_scan) dailyScan.value = res.daily_scan
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loading.value = false
  }
}

async function loadHf(forceRefresh = false) {
  hfLoading.value = true
  try {
    const qs = new URLSearchParams({
      q: hfSearchQ.value.trim(),
      refresh: forceRefresh ? 'true' : 'false',
    })
    const res = await apiFetch(`/api/ai/hub/hf-image-trending?${qs.toString()}`)
    hfModels.value = res.models || []
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    hfLoading.value = false
  }
}

function switchToHf() {
  hubTab.value = 'hf_t2i'
  if (!hfModels.value.length) loadHf(false)
}

function setSort(s) {
  sortMode.value = s
  loadOllama(false)
}

function setCap(c) {
  capFilter.value = c
  loadOllama(false)
}

async function toggleTags(modelName) {
  if (expandedModel.value === modelName) {
    expandedModel.value = ''
    return
  }
  expandedModel.value = modelName
  if (tagsMap.value[modelName]) return
  tagsLoading.value = modelName
  try {
    const res = await apiFetch(`/api/ai/hub/tags/${encodeURIComponent(modelName)}`)
    tagsMap.value = { ...tagsMap.value, [modelName]: res.tags || [] }
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    tagsLoading.value = ''
  }
}

async function pollPullStatus() {
  try {
    const res = await apiFetch('/api/ai/hub/pull-status')
    const jobs = res.jobs || []
    const hadActive = pullJobs.value.some(j => j.active)
    const nowActive = jobs.some(j => j.active)
    pullJobs.value = jobs
    if (hadActive && !nowActive) {
      emit('pulled')
      loadOllama(false)
    }
    if (!nowActive && pullPollTimer) {
      clearInterval(pullPollTimer)
      pullPollTimer = null
    }
  } catch {}
}

function ensurePullPolling() {
  if (!pullPollTimer) {
    pullPollTimer = setInterval(pollPullStatus, 1800)
  }
}

async function pullSpecific(modelTag) {
  try {
    const res = await apiFetch('/api/ai/hub/pull', {
      method: 'POST',
      body: { model: modelTag, target: pullTarget.value },
    })
    emit('toast', res.message || `${t('已啟動拉取')} ${modelTag}`)
    if (res.warnings && res.warnings.length) {
      emit('toast', res.warnings[0])
    }
    await pollPullStatus()
    ensurePullPolling()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function cancelPull(nodeId) {
  try {
    await apiFetch('/api/ai/hub/pull-cancel', { method: 'POST', body: { node_id: nodeId } })
    emit('toast', t('已取消模型下載'))
    await pollPullStatus()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function syncNow() {
  scanning.value = true
  try {
    const res = await apiFetch('/api/ai/hub/scan-now', { method: 'POST', body: {} })
    if (res.daily_scan) dailyScan.value = res.daily_scan
    await loadOllama(true)
    if (hubTab.value === 'hf_t2i') await loadHf(true)
    emit('toast', t('已同步最新官方模型清單'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    scanning.value = false
  }
}

async function ackNewReleases() {
  try {
    const res = await apiFetch('/api/ai/hub/ack-new', { method: 'POST', body: {} })
    if (res.daily_scan) dailyScan.value = res.daily_scan
  } catch {}
}

const poolNodes = ref([])

const schoolNode = computed(() => {
  const list = poolNodes.value || []
  return list.find(n => n.id === 'school_pc' || n.ip === '127.0.0.1' || String(n.name || '').includes('學校')) || null
})

function parseSizeGb(sizeGb, sizeLabel) {
  if (typeof sizeGb === 'number' && !Number.isNaN(sizeGb) && sizeGb > 0) return sizeGb
  const m = String(sizeLabel || '').match(/([\d.]+)\s*(GB|MB)/i)
  if (!m) return null
  const val = parseFloat(m[1])
  return m[2].toUpperCase() === 'MB' ? (val / 1024) : val
}

function schoolFitInfo(sizeGb, sizeLabel) {
  const n = schoolNode.value
  const vramGb = n?.gpu?.vram_total_mb ? (Number(n.gpu.vram_total_mb) / 1024) : 0
  const gb = parseSizeGb(sizeGb, sizeLabel)
  const tagName = n?.name || '學校電腦'
  const vramTag = vramGb > 0 ? `${Math.round(vramGb)}GB` : 'CPU'
  if (gb === null) {
    return { label: `${tagName}(${vramTag}): 待評估`, cls: 'border-slate-600 text-slate-300 bg-slate-800/40' }
  }
  if (vramGb > 0) {
    if (gb <= vramGb * 0.78) {
      return { label: `${tagName}(${vramTag}): GPU 滿速`, cls: 'border-emerald-500/40 text-emerald-300 bg-emerald-500/10' }
    }
    if (gb <= vramGb * 1.35) {
      return { label: `${tagName}(${vramTag}): 混算可跑`, cls: 'border-amber-500/40 text-amber-300 bg-amber-500/10' }
    }
    return { label: `${tagName}(${vramTag}): 顯存不足`, cls: 'border-rose-500/40 text-rose-300 bg-rose-500/10' }
  }
  if (gb <= 4.5) return { label: `${tagName}(CPU): 可跑`, cls: 'border-emerald-500/40 text-emerald-300 bg-emerald-500/10' }
  if (gb <= 8.5) return { label: `${tagName}(CPU): 較慢`, cls: 'border-amber-500/40 text-amber-300 bg-amber-500/10' }
  return { label: `${tagName}(CPU): 過大`, cls: 'border-rose-500/40 text-rose-300 bg-rose-500/10' }
}

function schoolHfFit(arch) {
  const n = schoolNode.value
  const vramGb = n?.gpu?.vram_total_mb ? (Number(n.gpu.vram_total_mb) / 1024) : 0
  const tagName = `${n?.name || '學校電腦'} ${vramGb > 0 ? Math.round(vramGb) + 'GB' : ''}`.trim()
  const a = String(arch || '').toUpperCase()
  if (a.includes('1.5')) {
    return { label: `${tagName}: 可直跑`, cls: 'border-emerald-500/40 text-emerald-300' }
  }
  if (a.includes('SDXL') && vramGb >= 6) {
    return { label: `${tagName}: 省顯存可跑`, cls: 'border-amber-500/40 text-amber-300' }
  }
  return { label: `${tagName}: 顯存不足`, cls: 'border-rose-500/40 text-rose-300' }
}

async function loadPoolNodes() {
  try {
    const res = await apiFetch('/api/compute-pool/overview')
    poolNodes.value = res.elastic_pc_nodes || []
  } catch {}
}

function onAutoRefresh() {
  pollPullStatus()
  loadPoolNodes()
}

onMounted(async () => {
  loadPoolNodes()
  loadOllama(false)
  await pollPullStatus()
  if (pullJobs.value.some(j => j.active)) ensurePullPolling()
  window.addEventListener('rm:auto-refresh', onAutoRefresh)
})

onBeforeUnmount(() => {
  clearInterval(pullPollTimer)
  window.removeEventListener('rm:auto-refresh', onAutoRefresh)
})
</script>
