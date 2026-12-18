<template>
  <div class="rm-card p-5 space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <div class="flex items-center gap-2">
          <span class="text-lg">🚀</span>
          <h3 class="text-sm font-bold rm-text">{{ $t('v12.0 縱深資安態勢、時序降採樣與全叢集日誌中樞') }}</h3>
        </div>
        <p class="text-xs rm-text-muted mt-0.5">
          {{ $t('集中檢視 Fail-Closed 認證、SQLite 1m→1h 降採樣省 SD 卡、每週備份還原性演練與跨節點即時日誌。') }}
        </p>
      </div>
      <button type="button" @click="fetchOverview" :disabled="loading"
        class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs">
        🔄 {{ $t('重新整理態勢') }}
      </button>
    </div>

    <!-- Track A + B1/B3 態勢卡片 -->
    <div class="grid grid-cols-2 lg:grid-cols-5 gap-2.5 text-xs">
      <div class="rm-inset p-3 rounded-xl">
        <div class="text-[10px] rm-text-muted">{{ $t('RBAC 權限模型') }}</div>
        <div class="font-bold text-emerald-400 mt-0.5 font-mono">{{ $t('嚴格白名單') }}</div>
      </div>
      <div class="rm-inset p-3 rounded-xl">
        <div class="text-[10px] rm-text-muted">{{ $t('Agent Fail-Closed 配對') }}</div>
        <div class="font-bold text-sky-400 mt-0.5 font-mono">{{ posture.agent_tokens_bound || '0/0' }}</div>
      </div>
      <div class="rm-inset p-3 rounded-xl">
        <div class="text-[10px] rm-text-muted">{{ $t('敏感目錄 0700 權限') }}</div>
        <div class="font-bold mt-0.5 font-mono" :class="posture.data_dirs_0700 ? 'text-emerald-400' : 'text-amber-400'">
          {{ posture.data_dirs_0700 ? $t('✅ 已收緊') : $t('⚠️ 待收緊') }}
        </div>
      </div>
      <div class="rm-inset p-3 rounded-xl">
        <div class="text-[10px] rm-text-muted">{{ $t('SQLite 主檔 / WAL') }}</div>
        <div class="font-bold rm-text mt-0.5 font-mono">
          {{ dbMetrics.db_size_mb ?? 0 }}MB / {{ dbMetrics.wal_size_kb ?? 0 }}KB
        </div>
      </div>
      <div class="rm-inset p-3 rounded-xl">
        <div class="text-[10px] rm-text-muted">{{ $t('Rust 輕量 Agent 套件') }}</div>
        <div class="font-bold text-indigo-300 mt-0.5 font-mono">
          {{ posture.rust_agent_crate_present ? 'rack-agent-rs ✓' : '--' }}
        </div>
      </div>
    </div>

    <!-- B6 SSD / SD 雙碟高可用容災（HA Failover） -->
    <div class="rm-inset p-4 rounded-xl space-y-3 border"
      :class="storageHa.boot_media === 'sd_failover' ? 'border-rose-500/60 bg-rose-950/20' : 'border-emerald-500/20'">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <span class="text-sm">{{ storageHa.boot_media === 'sd_failover' ? '🚨' : '💾' }}</span>
          <div>
            <div class="text-xs font-bold rm-text">
              {{ $t('SSD / SD 雙碟高可用容災 (RAM 看門狗 + 冷鏡像自動備援)') }}
            </div>
            <div class="text-[11px] rm-text-muted">
              {{ storageHa.schedule || $t('每日 04:00 快速同步 / 週日 04:15 完整 OS 同步') }}
            </div>
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-1.5">
          <button v-if="storageHa.can_failback_ssd" type="button" @click="triggerSsdFailback(true)" :disabled="busyFailback"
            class="px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-semibold disabled:opacity-45">
            {{ busyFailback ? $t('正在檢查並切回 SSD...') : $t('🚀 一鍵安全切回主 NVMe SSD') }}
          </button>
          <button type="button" @click="triggerSdSync('fast')" :disabled="busySdSync || !storageHa.can_sync_sd"
            class="px-2.5 py-1 rounded-lg rm-btn-primary text-[11px] font-semibold disabled:opacity-45">
            {{ busySdSync ? $t('冷同步中...') : $t('⚡ 立即冷同步 SD (快速)') }}
          </button>
          <button type="button" @click="triggerSdSync('full')" :disabled="busySdSync || !storageHa.can_sync_sd"
            class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px] font-semibold disabled:opacity-45">
            {{ $t('💿 完整 OS 同步') }}
          </button>
        </div>
      </div>

      <div class="grid grid-cols-2 lg:grid-cols-4 gap-2 text-[11px] font-mono">
        <div class="bg-rack-dark/60 p-2.5 rounded-lg">
          <div class="text-[10px] rm-text-muted">{{ $t('目前開機媒介') }}</div>
          <div class="font-bold mt-0.5"
            :class="storageHa.boot_media === 'ssd_primary' ? 'text-emerald-400' : (storageHa.boot_media === 'sd_failover' ? 'text-rose-400' : 'text-sky-300')">
            {{ storageHa.boot_media === 'ssd_primary'
              ? $t('🟢 NVMe SSD 主碟')
              : (storageHa.boot_media === 'sd_failover' ? $t('🚨 備援 SD 容災模式') : (storageHa.root_device || '--')) }}
          </div>
        </div>
        <div class="bg-rack-dark/60 p-2.5 rounded-lg">
          <div class="text-[10px] rm-text-muted">{{ $t('RAM 看門狗 / 硬體保護') }}</div>
          <div class="font-bold mt-0.5" :class="storageHa.ssd_guard_active ? 'text-emerald-400' : 'text-amber-400'">
            {{ storageHa.ssd_guard_active ? '✅ Guard + BCM2835' : (storageHa.boot_media === 'sd_failover' ? $t('🛡️ SD 保護待命') : $t('⚠️ 未啟用')) }}
          </div>
        </div>
        <div class="bg-rack-dark/60 p-2.5 rounded-lg">
          <div class="text-[10px] rm-text-muted">{{ $t('備援 SD 卡槽 / 排程') }}</div>
          <div class="font-bold mt-0.5" :class="storageHa.standby_sd_present ? 'text-sky-400' : 'text-amber-400'">
            {{ storageHa.standby_sd_present ? (storageHa.mirror_timer_active ? $t('✅ 就緒 · 每日排程') : $t('✅ 卡槽已插入')) : $t('⚠️ 未偵測 SD') }}
          </div>
        </div>
        <div class="bg-rack-dark/60 p-2.5 rounded-lg">
          <div class="text-[10px] rm-text-muted">{{ $t('最近冷同步快照') }}</div>
          <div class="rm-text mt-0.5 truncate" :title="storageHa.last_sync_iso || ''">
            {{ storageHa.last_sync_ok
              ? `${storageHa.last_sync_mode} · ${storageHa.last_sync_duration_sec ?? 0}s (${storageHa.sync_age_hours ?? 0}h)`
              : $t('尚未執行') }}
          </div>
        </div>
      </div>
      <div v-if="lastSdSyncMsg" class="text-[11px] text-emerald-300 font-mono">{{ lastSdSyncMsg }}</div>
    </div>

    <!-- B2 降採樣 + B4 備份演練 -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-3">
      <!-- B2 -->
      <div class="rm-inset p-4 rounded-xl space-y-2.5">
        <div class="flex items-center justify-between gap-2">
          <div class="text-xs font-bold rm-text">📉 {{ $t('SQLite 指標時序降採樣 (1m → 1h)') }}</div>
          <button type="button" @click="runDownsample" :disabled="busyDownsample"
            class="px-2.5 py-1 rounded-lg rm-btn-primary text-[11px] font-semibold">
            {{ busyDownsample ? $t('降採樣執行中...') : $t('⚡ 立即降採樣與截斷 WAL') }}
          </button>
        </div>
        <div class="grid grid-cols-2 gap-2 text-[11px] font-mono">
          <div class="bg-rack-dark/60 p-2 rounded-lg">
            <div class="text-[10px] rm-text-muted">{{ $t('節點指標 (原始 / 小時)') }}</div>
            <div class="rm-text">{{ rowCounts.node_metrics_ts || 0 }} / <span class="text-emerald-400">{{ rowCounts.node_metrics_hourly || 0 }}</span></div>
          </div>
          <div class="bg-rack-dark/60 p-2 rounded-lg">
            <div class="text-[10px] rm-text-muted">{{ $t('Uptime 紀錄 (原始 / 小時)') }}</div>
            <div class="rm-text">{{ rowCounts.service_uptime_checks || 0 }} / <span class="text-emerald-400">{{ rowCounts.service_uptime_hourly || 0 }}</span></div>
          </div>
        </div>
        <div v-if="lastDownsampleMsg" class="text-[11px] text-emerald-300 font-mono">{{ lastDownsampleMsg }}</div>
      </div>

      <!-- B4 -->
      <div class="rm-inset p-4 rounded-xl space-y-2.5">
        <div class="flex items-center justify-between gap-2">
          <div class="text-xs font-bold rm-text">🧪 {{ $t('每週自動化備份可還原性演練') }}</div>
          <button type="button" @click="runBackupDrill" :disabled="busyDrill"
            class="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-semibold">
            {{ busyDrill ? $t('演練驗證中...') : $t('▶️ 立即執行還原性演練') }}
          </button>
        </div>
        <div v-if="drills.length" class="space-y-1.5 text-[11px]">
          <div v-for="dr in drills.slice(0, 2)" :key="dr.id"
            class="bg-rack-dark/60 px-2.5 py-1.5 rounded-lg flex items-center justify-between gap-2">
            <span class="truncate rm-text font-mono">{{ dr.summary }}</span>
            <span class="shrink-0 font-bold" :class="dr.passed ? 'text-emerald-400' : 'text-rose-400'">
              {{ dr.passed ? 'PASS' : 'WARN' }}
            </span>
          </div>
        </div>
        <div v-else class="text-[11px] rm-text-muted">{{ $t('尚無演練紀錄，請點擊右側按鈕執行首次災難備份驗證。') }}</div>
      </div>
    </div>

    <!-- B5 全機櫃集中化日誌檢視器 -->
    <div class="rm-inset p-4 rounded-xl space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="text-xs font-bold rm-text">📜 {{ $t('全機櫃集中化日誌檢視器 (Cluster Log Explorer · SSH TOFU)') }}</div>
        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <select v-model="logNode" @change="onNodeChange"
            class="bg-rack-dark border border-rack-border rounded-lg px-2 py-1 text-xs rm-text">
            <option v-for="n in logNodes" :key="n.id" :value="n.id">{{ n.name }}</option>
          </select>
          <input v-model="logUnit" type="text" :placeholder="$t('服務 unit (如 rack-master)')"
            class="bg-rack-dark border border-rack-border rounded-lg px-2 py-1 text-xs rm-text font-mono w-32" />
          <select v-model="logLevel"
            class="bg-rack-dark border border-rack-border rounded-lg px-2 py-1 text-xs rm-text">
            <option value="all">{{ $t('全部層級') }}</option>
            <option value="warning">{{ $t('僅警告以上') }}</option>
            <option value="err">{{ $t('僅錯誤') }}</option>
          </select>
          <input v-model="logQuery" type="text" :placeholder="$t('關鍵字過濾...')"
            class="bg-rack-dark border border-rack-border rounded-lg px-2 py-1 text-xs rm-text w-32" />
          <button type="button" @click="fetchClusterLogs" :disabled="loadingLogs"
            class="px-3 py-1 rounded-lg rm-btn-primary text-xs font-semibold">
            {{ loadingLogs ? $t('查詢中...') : $t('🔍 查詢日誌') }}
          </button>
        </div>
      </div>
      <div v-if="logLines.length"
        class="bg-black/80 border border-rack-border rounded-lg p-3 max-h-64 overflow-y-auto font-mono text-[11px] text-slate-200 space-y-0.5">
        <div v-for="(ln, idx) in logLines" :key="idx" class="break-all"
          :class="ln.toLowerCase().includes('error') || ln.toLowerCase().includes('traceback') ? 'text-rose-300' : (ln.toLowerCase().includes('warn') ? 'text-amber-300' : '')">
          {{ ln }}
        </div>
      </div>
      <div v-else class="text-[11px] rm-text-muted text-center py-2">
        {{ $t('選擇任一機櫃節點與系統服務並點擊「查詢日誌」，即可透過 SSH TOFU 安全即時檢視 journalctl 紀錄。') }}
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const emit = defineEmits(['toast'])
const { t } = useI18n()

const loading = ref(false)
const posture = ref({})
const dbMetrics = ref({})
const drills = ref([])
const storageHa = ref({})
const logNodes = ref([{ id: 'master_pi', name: 'Raspberry Pi 4 Master', default_unit: 'rack-master' }])

const busyDownsample = ref(false)
const lastDownsampleMsg = ref('')
const busyDrill = ref(false)
const busySdSync = ref(false)
const busyFailback = ref(false)
const lastSdSyncMsg = ref('')

const logNode = ref('master_pi')
const logUnit = ref('rack-master')
const logLevel = ref('all')
const logQuery = ref('')
const loadingLogs = ref(false)
const logLines = ref([])

const rowCounts = computed(() => dbMetrics.value.row_counts || {})

async function fetchOverview() {
  loading.value = true
  try {
    const res = await apiFetch('/api/v12/overview')
    posture.value = res.posture || {}
    dbMetrics.value = res.db_metrics || {}
    drills.value = res.drills || []
    storageHa.value = res.storage_ha || {}
    if (res.log_nodes && res.log_nodes.length) {
      logNodes.value = res.log_nodes
    }
  } catch (e) {
    emit('toast', e.message || t('載入 v12 態勢失敗'), 'error')
  } finally {
    loading.value = false
  }
}

async function runDownsample() {
  busyDownsample.value = true
  try {
    const res = await apiFetch('/api/v12/telemetry/downsample', {
      method: 'POST',
      body: { raw_keep_hours: 24, hourly_keep_days: 90 },
    })
    const r = res.rollup || {}
    lastDownsampleMsg.value = `Pruned raw: metrics=${r.metrics_raw_pruned || 0}, uptime=${r.uptime_raw_pruned || 0} | WAL=${res.after?.wal_size_kb ?? 0}KB`
    await fetchOverview()
    emit('toast', t('時序降採樣與 WAL 截斷完成'), 'success')
  } catch (e) {
    emit('toast', e.message || t('降採樣失敗'), 'error')
  } finally {
    busyDownsample.value = false
  }
}

async function triggerSdSync(mode = 'fast') {
  busySdSync.value = true
  lastSdSyncMsg.value = ''
  try {
    const res = await apiFetch('/api/v12/storage-ha/sync-sd', {
      method: 'POST',
      body: { mode },
    })
    if (res.storage_ha) {
      storageHa.value = res.storage_ha
    } else {
      await fetchOverview()
    }
    const st = storageHa.value
    lastSdSyncMsg.value = `✅ Cold SD mirror (${mode}) 完成 · 耗時 ${st.last_sync_duration_sec ?? 0}s · DB SHA=${st.db_sha256_prefix || 'ok'}`
    emit('toast', t('備援 SD 卡冷同步完成（已自動卸載保護）'), 'success')
  } catch (e) {
    emit('toast', e.message || t('備援 SD 同步失敗'), 'error')
  } finally {
    busySdSync.value = false
  }
}

async function triggerSsdFailback(syncBack = true) {
  const model = storageHa.value.primary_ssd_model || 'NVMe SSD'
  const dev = storageHa.value.primary_ssd_device || '/dev/sda2'
  if (!window.confirm(`${t('確定要檢查主 SSD 並安全切回？')}\n(${model} · ${dev})`)) return
  busyFailback.value = true
  lastSdSyncMsg.value = ''
  try {
    const res = await apiFetch('/api/v12/storage-ha/failback-ssd', {
      method: 'POST',
      body: { sync_back: syncBack },
    })
    lastSdSyncMsg.value = `🚀 ${t('已完成 SSD 檢查與資料回補，Pi 4 將於 2 秒後重啟切回主 NVMe SSD（約 40 秒後自動恢復連線）')} (${res.target_device || dev})`
    emit('toast', t('已完成 SSD 檢查與資料回補，Pi 4 將於 2 秒後重啟切回主 NVMe SSD（約 40 秒後自動恢復連線）'), 'success')
  } catch (e) {
    emit('toast', e.message || t('切回主 SSD 失敗'), 'error')
  } finally {
    busyFailback.value = false
  }
}

async function runBackupDrill() {
  busyDrill.value = true
  try {
    const res = await apiFetch('/api/v12/backup-drill/run', { method: 'POST' })
    await fetchOverview()
    emit('toast', res.passed ? t('災難備份還原性演練通過') : t('災難備份演練發現異常'), res.passed ? 'success' : 'error')
  } catch (e) {
    emit('toast', e.message || t('演練失敗'), 'error')
  } finally {
    busyDrill.value = false
  }
}

function onNodeChange() {
  const found = logNodes.value.find((n) => n.id === logNode.value)
  if (found && found.default_unit) {
    logUnit.value = found.default_unit
  }
}

async function fetchClusterLogs() {
  loadingLogs.value = true
  try {
    const qs = new URLSearchParams({
      node_id: logNode.value,
      unit: logUnit.value || 'rack-master',
      level: logLevel.value,
      q: logQuery.value,
      lines: '100',
    })
    const res = await apiFetch(`/api/v12/cluster-logs?${qs.toString()}`)
    logLines.value = res.lines || []
    if (!logLines.value.length) {
      logLines.value = ['(no matching log lines)']
    }
  } catch (e) {
    emit('toast', e.message || t('查詢日誌失敗'), 'error')
  } finally {
    loadingLogs.value = false
  }
}

onMounted(fetchOverview)
</script>
