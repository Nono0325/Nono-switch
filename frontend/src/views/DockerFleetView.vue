<template>
  <div class="space-y-6">
    <section class="rm-card p-6 flex flex-wrap items-center justify-between gap-4">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Container Fleet · Portainer-Lite</p>
        <h2 class="text-lg font-semibold rm-text">{{ $t('跨機 Docker 容器控制中心') }}</h2>
        <p class="text-xs rm-text-muted">{{ $t('免開 SSH 即可統一管理 Jetson Nano 與 Pi 4 HA 等節點上的所有 Docker 容器、即時日誌與一鍵重啟') }}</p>
      </div>
      <div class="flex items-center gap-2.5">
        <span class="text-xs font-mono tabular-nums px-3 py-1.5 rounded-lg border border-rack-border rm-text-secondary">
          {{ $t('運行中 {run} / {total}', { run: fleet.running_containers ?? 0, total: fleet.total_containers ?? 0 }) }}
        </span>
        <button @click="loadFleet(true)" :disabled="loading"
          class="px-3.5 py-1.5 rounded-lg text-xs font-medium rm-btn-primary disabled:opacity-50 transition">
          {{ loading ? $t('掃描中...') : $t('重新整理') }}
        </button>
      </div>
    </section>

    <V80OpsWidgetsCard mode="apps" @toast="(m, tp) => $emit('toast', m, tp)" />

    <div v-if="loading && !(fleet.containers || []).length" class="rm-card p-12 text-center text-xs rm-text-muted">
      {{ $t('正在透過加密 SSH 掃描各節點 Docker 容器...') }}
    </div>

    <div v-else-if="!(fleet.containers || []).length" class="rm-card p-12 text-center text-xs rm-text-muted">
      {{ $t('尚未偵測到運行中的跨機 Docker 容器。') }}
    </div>

    <div v-else class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div v-for="c in fleet.containers" :key="c.device_id + '_' + c.name"
        class="rm-card p-5 flex flex-col justify-between gap-4">
        <div class="space-y-2.5">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="w-2 h-2 rounded-full shrink-0" :class="c.state === 'running' ? 'bg-emerald-500' : 'bg-zinc-500'"></span>
                <h3 class="text-sm font-semibold font-mono rm-text truncate">{{ c.name }}</h3>
              </div>
              <div class="text-[11px] font-mono rm-text-muted mt-1 truncate">{{ c.image }}</div>
            </div>
            <span class="text-[11px] font-mono px-2 py-0.5 rounded border border-rack-border shrink-0"
              :class="c.state === 'running' ? 'text-emerald-500' : 'rm-text-muted'">
              {{ c.state }}
            </span>
          </div>

          <div class="grid grid-cols-3 gap-2 text-[11px]">
            <div class="rm-inset px-3 py-2">
              <div class="rm-text-muted">{{ $t('宿主節點') }}</div>
              <div class="font-mono rm-text mt-0.5 truncate">{{ c.device_name }} ({{ c.ip }})</div>
            </div>
            <div class="rm-inset px-3 py-2">
              <div class="rm-text-muted">{{ $t('運行狀態') }}</div>
              <div class="font-mono rm-text mt-0.5 truncate">{{ c.status || '--' }}</div>
            </div>
            <div class="rm-inset px-3 py-2">
              <div class="rm-text-muted">{{ $t('CPU / 記憶體') }}</div>
              <div class="font-mono rm-text mt-0.5 truncate">{{ c.cpu_pct || '--' }} · {{ c.mem_usage || '--' }}</div>
            </div>
          </div>
        </div>

        <div class="pt-3 border-t border-rack-border flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-1.5">
            <button @click="openLogs(c)" class="px-2.5 py-1.5 rounded-lg text-xs font-medium rm-btn-ghost transition">
              {{ $t('檢視日誌 (tail 80)') }}
            </button>
            <button @click="safeUpgrade(c)" :disabled="busyKey === c.device_id + c.name"
              class="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-sky-600/20 hover:bg-sky-600/35 text-sky-300 border border-sky-500/35 disabled:opacity-50 transition"
              :title="$t('先打回滾標籤，拉取新版重建並驗證存活；失敗自動還原原版')">
              {{ busyKey === c.device_id + c.name ? $t('處理中...') : $t('🛡️ 安全升級') }}
            </button>
            <button @click="rollbackContainer(c)" :disabled="busyKey === c.device_id + c.name"
              class="px-2.5 py-1.5 rounded-lg text-xs font-medium border border-amber-500/35 text-amber-300 hover:bg-amber-500/15 disabled:opacity-50 transition">
              {{ $t('↩️ 回滾舊版') }}
            </button>
          </div>
          <div class="flex items-center gap-1.5">
            <button v-if="c.state !== 'running'" @click="doAction(c, 'start')" :disabled="busyKey === c.device_id + c.name"
              class="px-3 py-1.5 rounded-lg text-xs font-medium rm-btn-primary disabled:opacity-50 transition">
              {{ $t('啟動') }}
            </button>
            <button @click="doAction(c, 'restart')" :disabled="busyKey === c.device_id + c.name"
              class="px-3 py-1.5 rounded-lg text-xs font-medium rm-btn-ghost disabled:opacity-50 transition">
              {{ $t('重啟') }}
            </button>
            <button v-if="c.state === 'running'" @click="doAction(c, 'stop')" :disabled="busyKey === c.device_id + c.name"
              class="px-3 py-1.5 rounded-lg text-xs font-medium border border-rose-500/30 text-rose-500 hover:bg-rose-500/10 disabled:opacity-50 transition">
              {{ $t('停止') }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <section v-if="logTarget" class="rm-card p-5 space-y-3">
      <div class="flex items-center justify-between gap-3">
        <div class="text-xs font-mono rm-text">
          {{ $t('日誌輸出：') }} <strong>{{ logTarget.name }}</strong> @ {{ logTarget.device_name }} ({{ logTarget.ip }})
        </div>
        <div class="flex items-center gap-2">
          <button @click="openLogs(logTarget)" :disabled="logsLoading" class="px-2.5 py-1 rounded-md text-xs rm-btn-ghost">{{ $t('重新讀取') }}</button>
          <button @click="logTarget = null" class="px-2.5 py-1 rounded-md text-xs rm-btn-ghost">{{ $t('關閉') }}</button>
        </div>
      </div>
      <pre class="rm-inset p-4 text-[11px] font-mono rm-text-secondary overflow-auto max-h-80 whitespace-pre-wrap leading-relaxed">{{ logsLoading ? $t('正在讀取容器日誌...') : (logsText || $t('(尚無輸出日誌)')) }}</pre>
    </section>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import V80OpsWidgetsCard from '../components/V80OpsWidgetsCard.vue'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const fleet = ref({ total_containers: 0, running_containers: 0, nodes: [], containers: [] })
const loading = ref(false)
const busyKey = ref('')
const logTarget = ref(null)
const logsText = ref('')
const logsLoading = ref(false)

async function loadFleet(force = false) {
  loading.value = true
  try {
    fleet.value = await apiFetch(`/api/docker/fleet?refresh=${force ? 'true' : 'false'}`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loading.value = false
  }
}

async function doAction(c, action) {
  busyKey.value = c.device_id + c.name
  try {
    const res = await apiFetch(`/api/docker/${encodeURIComponent(c.device_id)}/${encodeURIComponent(c.name)}/${action}`, { method: 'POST' })
    emit('toast', res.message || t('已執行 {action}', { action }))
    await loadFleet(true)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busyKey.value = ''
  }
}

async function safeUpgrade(c) {
  if (!window.confirm(t('確定為 {name} 執行安全升級？（系統會先建立回滾快照，若新版啟動失敗將自動還原）', { name: c.name }))) return
  busyKey.value = c.device_id + c.name
  try {
    const res = await apiFetch(`/api/docker/${encodeURIComponent(c.device_id)}/${encodeURIComponent(c.name)}/safe-upgrade`, { method: 'POST' })
    emit('toast', res.message || t('安全升級流程完成'), res.rolled_back ? 'error' : 'info')
    await loadFleet(true)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busyKey.value = ''
  }
}

async function rollbackContainer(c) {
  if (!window.confirm(t('確定將容器 {name} 回滾至上次升級前的快照版本？', { name: c.name }))) return
  busyKey.value = c.device_id + c.name
  try {
    const res = await apiFetch(`/api/docker/${encodeURIComponent(c.device_id)}/${encodeURIComponent(c.name)}/rollback`, { method: 'POST' })
    emit('toast', res.message || t('已回滾至舊版容器'))
    await loadFleet(true)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busyKey.value = ''
  }
}

async function pullImage(c) {
  busyKey.value = c.device_id + c.name
  try {
    const res = await apiFetch(`/api/docker/${encodeURIComponent(c.device_id)}/${encodeURIComponent(c.name)}/pull`, { method: 'POST' })
    emit('toast', res.message || t('已完成拉取最新映像檔'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busyKey.value = ''
  }
}

async function openLogs(c) {
  logTarget.value = c
  logsLoading.value = true
  try {
    const res = await apiFetch(`/api/docker/${encodeURIComponent(c.device_id)}/${encodeURIComponent(c.name)}/logs?tail=80`)
    logsText.value = res.logs || ''
  } catch (e) {
    logsText.value = t('讀取失敗：{msg}', { msg: e.message })
  } finally {
    logsLoading.value = false
  }
}

function onAutoRefresh() {
  loadFleet(false)
}

onMounted(() => {
  loadFleet(false)
  window.addEventListener('rm:auto-refresh', onAutoRefresh)
})

onBeforeUnmount(() => {
  window.removeEventListener('rm:auto-refresh', onAutoRefresh)
})
</script>
