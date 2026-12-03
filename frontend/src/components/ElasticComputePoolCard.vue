<template>
  <section class="rm-card p-6 space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Elastic GPU Pool · Auto Failover</p>
        <h3 class="text-base font-semibold rm-text">{{ $t('彈性電腦算力池與節點端模型管理') }}</h3>
        <p class="text-xs rm-text-muted">{{ $t('電腦開機並開啟「併入運算節點」後自動提供 GPU 加速；關機或關閉時零告警並無縫回退 Jetson Xavier') }}</p>
      </div>
      <div class="flex items-center gap-2 text-xs">
        <span class="px-2.5 py-1 rounded-md border border-rack-border font-mono"
          :class="pool.primary_backend?.role === 'elastic_pc' ? 'text-emerald-400 border-emerald-500/40 bg-emerald-500/10' : 'rm-text-secondary'">
          {{ pool.primary_backend ? $t('目前主算力：{name}', { name: pool.primary_backend.name }) : $t('算力偵測中') }}
        </span>
        <button @click="loadPool" class="px-3 py-1.5 rounded-lg rm-btn-ghost transition">{{ $t('重新整理') }}</button>
      </div>
    </div>

    <div v-if="!(pool.elastic_pc_nodes || []).length" class="rm-inset p-4 text-xs rm-text-muted">
      {{ $t('尚未登錄彈性電腦節點。請至「系統 → 叢集節點」新增電腦節點並勾選「彈性電腦節點（下線不告警）」。') }}
    </div>

    <div v-for="pc in pool.elastic_pc_nodes || []" :key="pc.id" class="rm-inset p-4 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="space-y-1">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="w-2.5 h-2.5 rounded-full"
              :class="pc.compute_pool_active ? 'bg-emerald-500' : (pc.online ? 'bg-sky-500' : 'bg-zinc-500')"></span>
            <span class="text-sm font-semibold rm-text">{{ pc.name }}</span>
            <span class="text-[11px] font-mono rm-text-muted">{{ pc.ip }}</span>
            <span class="text-[11px] px-2 py-0.5 rounded border border-rack-border rm-text-secondary">{{ $td(pc.status_label) }}</span>
          </div>
          <div v-if="pc.gpu" class="text-xs font-mono rm-text-secondary flex flex-wrap gap-3">
            <span>{{ pc.gpu.name }}</span>
            <span>GPU {{ pc.gpu.util_pct }}%</span>
            <span>VRAM {{ pc.gpu.vram_used_mb }} / {{ pc.gpu.vram_total_mb }} MB</span>
            <span>{{ pc.gpu.temp_c }}°C · {{ pc.gpu.power_w }}W</span>
          </div>
          <div v-else-if="!pc.online" class="text-xs rm-text-muted">
            {{ $t('個人電腦已關機或休眠（已自動略過離線告警，目前由 Jetson AGX Xavier 接手運算）') }}
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2 text-xs">
          <button v-if="!pc.online" @click="wakePc(pc)" :disabled="busy"
            class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
            {{ $t('WoL 遠端開機') }}
          </button>
          <template v-else>
            <button v-if="!pc.ollama_installed" @click="installOllama(pc)" :disabled="busy || pc.install_job?.active"
              class="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-semibold transition">
              {{ pc.install_job?.active ? $t('Ollama 安裝中...') : $t('一鍵安裝本機 Ollama') }}
            </button>
            <button @click="togglePool(pc)" :disabled="busy"
              class="px-4 py-1.5 rounded-lg font-semibold transition"
              :class="pc.compute_pool_enabled ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'rm-btn-ghost border border-rack-border'">
              {{ pc.compute_pool_enabled ? $t('併入運算節點：開啟') : $t('併入運算節點：關閉') }}
            </button>
          </template>
        </div>
      </div>

      <div v-if="pc.online" class="flex flex-wrap items-center gap-5 text-xs rm-text-secondary border-t border-rack-border/60 pt-3">
        <label class="inline-flex items-center gap-1.5 cursor-pointer">
          <input type="checkbox" :checked="pc.auto_join_on_boot" @change="updatePrefs(pc, 'auto_join_on_boot', $event.target.checked)" />
          <span>{{ $t('開機後自動併入算力池') }}</span>
        </label>
        <label class="inline-flex items-center gap-1.5 cursor-pointer">
          <input type="checkbox" :checked="pc.auto_yield_for_games" @change="updatePrefs(pc, 'auto_yield_for_games', $event.target.checked)" />
          <span>{{ $t('玩遊戲／高顯卡負載時自動禮讓釋放') }}</span>
        </label>
        <span class="font-mono text-[11px] rm-text-muted ml-auto">{{ $t('統一算力入口') }}: {{ pool.pool_proxy_url }}</span>
      </div>

      <!-- 進行中的模型下載進度條 -->
      <div v-if="pc.pull_job?.active" class="space-y-1.5 pt-2">
        <div class="flex items-center justify-between text-xs font-mono">
          <span class="text-sky-400">{{ $t('正在下載模型：{model}', { model: pc.pull_job.model }) }} ({{ pc.pull_job.status }})</span>
          <span class="rm-text">{{ pc.pull_job.percent }}%</span>
        </div>
        <div class="h-2 rounded-full bg-rack-panel overflow-hidden">
          <div class="h-full bg-sky-500 transition-all duration-300" :style="{ width: Math.max(3, pc.pull_job.percent || 0) + '%' }"></div>
        </div>
      </div>

      <!-- 電腦節點端已安裝模型與一鍵安裝模型清單 -->
      <div v-if="pc.online && pc.ollama_installed" class="space-y-3 pt-2 border-t border-rack-border/60">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-semibold rm-text">{{ $t('電腦節點已安裝模型 ({count})', { count: (pc.models || []).length }) }}</span>
          <div class="flex items-center gap-2">
            <input v-model="customModel[pc.id]" class="rm-inset px-2.5 py-1 text-xs font-mono rm-text outline-none w-44"
              :placeholder="$t('輸入模型如 qwen2.5:14b')" />
            <button @click="pullModel(pc, customModel[pc.id])" :disabled="busy || !customModel[pc.id]"
              class="px-3 py-1 rounded-lg text-xs rm-btn-primary disabled:opacity-50">
              {{ $t('安裝模型') }}
            </button>
          </div>
        </div>

        <div class="flex flex-wrap gap-2">
          <div v-for="m in pc.models || []" :key="m.name"
            class="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-xs font-mono">
            <span class="rm-text">{{ m.name }}</span>
            <span class="rm-text-muted">{{ m.size_gb }} GB</span>
            <button @click="deleteModel(pc, m.name)" class="text-rose-400 hover:underline text-[11px]">{{ $t('移除') }}</button>
          </div>
          <span v-if="!(pc.models || []).length" class="text-xs rm-text-muted">{{ $t('尚未在電腦端下載任何模型，請點擊下方推薦模型一鍵安裝') }}</span>
        </div>

        <div class="space-y-1.5">
          <div class="text-[11px] rm-text-muted">{{ $t('推薦一鍵安裝（專為 12GB GPU 最佳化）') }}</div>
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
            <div v-for="rec in pool.recommended_models || []" :key="rec.name"
              class="p-2.5 rounded-lg border border-rack-border bg-rack-panel flex items-center justify-between gap-2 text-xs">
              <div class="min-w-0">
                <div class="font-mono font-semibold rm-text truncate">{{ rec.name }}</div>
                <div class="text-[10px] rm-text-muted truncate">{{ rec.size_label }} · {{ $td(rec.desc) }}</div>
              </div>
              <button v-if="!hasModel(pc, rec.name)" @click="pullModel(pc, rec.name)" :disabled="busy || pc.pull_job?.active"
                class="px-2.5 py-1 rounded-md rm-btn-ghost text-[11px] shrink-0">
                {{ $t('下載') }}
              </button>
              <span v-else class="text-[11px] text-emerald-400 shrink-0">{{ $t('已安裝') }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const pool = ref({ elastic_pc_nodes: [], recommended_models: [], active_backends: [], primary_backend: null, pool_proxy_url: '' })
const customModel = ref({})
const busy = ref(false)
let pollTimer = null

function hasModel(pc, name) {
  return (pc.models || []).some(m => m.name === name || m.name === `${name}:latest`)
}

async function loadPool() {
  try {
    pool.value = await apiFetch('/api/compute-pool/overview')
  } catch {}
}

async function togglePool(pc) {
  busy.value = true
  try {
    const nextVal = !pc.compute_pool_enabled
    await apiFetch(`/api/compute-pool/${pc.id}/toggle`, {
      method: 'POST',
      body: { enabled: nextVal, auto_join_on_boot: pc.auto_join_on_boot, auto_yield_for_games: pc.auto_yield_for_games },
    })
    emit('toast', nextVal ? t('已將 {name} 併入機櫃算力池', { name: pc.name }) : t('已釋放 {name} 顯卡回本機獨佔', { name: pc.name }))
    await loadPool()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function updatePrefs(pc, field, val) {
  try {
    const body = {
      enabled: pc.compute_pool_enabled,
      auto_join_on_boot: field === 'auto_join_on_boot' ? val : pc.auto_join_on_boot,
      auto_yield_for_games: field === 'auto_yield_for_games' ? val : pc.auto_yield_for_games,
    }
    await apiFetch(`/api/compute-pool/${pc.id}/toggle`, { method: 'POST', body })
    await loadPool()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function pullModel(pc, modelName) {
  const m = (modelName || '').trim()
  if (!m) return
  busy.value = true
  try {
    await apiFetch(`/api/compute-pool/${pc.id}/models/pull`, { method: 'POST', body: { model: m } })
    customModel.value[pc.id] = ''
    emit('toast', t('已開始在電腦節點下載模型 {model}', { model: m }))
    await loadPool()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function deleteModel(pc, modelName) {
  busy.value = true
  try {
    await apiFetch(`/api/compute-pool/${pc.id}/models/delete`, { method: 'POST', body: { model: modelName } })
    emit('toast', t('已移除電腦節點模型 {model}', { model: modelName }))
    await loadPool()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function installOllama(pc) {
  busy.value = true
  try {
    await apiFetch(`/api/compute-pool/${pc.id}/ollama/install`, { method: 'POST', body: {} })
    emit('toast', t('已於電腦節點啟動 Ollama 安裝程序'))
    await loadPool()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function wakePc(pc) {
  busy.value = true
  try {
    await apiFetch(`/api/compute-pool/${pc.id}/wol`, { method: 'POST', body: {} })
    emit('toast', t('已發送 Wake-on-LAN 開機封包至 {name}', { name: pc.name }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  loadPool()
  pollTimer = setInterval(loadPool, 6000)
})
onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})
</script>
