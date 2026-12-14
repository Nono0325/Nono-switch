<template>
  <section class="rm-card p-6 space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Disaster Recovery · NVMe Sync</p>
        <h3 class="text-base font-semibold rm-text">{{ $t('加密災難備份與 Xavier NVMe 異地同步') }}</h3>
        <p class="text-xs rm-text-muted">{{ $t('熱備份加密資料庫 (rackmaster.db) 與主金鑰 (master.key)，並自動同步至 Jetson Xavier 908GB NVMe 消除 SD 卡單點風險') }}</p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button @click="createBackup(true)" :disabled="busy"
          class="px-4 py-2 rounded-lg text-xs font-medium rm-btn-primary disabled:opacity-50 transition">
          {{ busy ? $t('備份同步中...') : $t('立即備份並同步 Xavier NVMe') }}
        </button>
        <button @click="toggleAutoBackup" :disabled="busy"
          class="px-3 py-2 rounded-lg text-xs font-medium rm-btn-ghost transition">
          {{ $t('每日 {time} 自動備份：{state}', { time: cfg.auto_backup_time || '04:00', state: cfg.auto_backup_enabled ? $t('已開啟') : $t('已關閉') }) }}
        </button>
        <label class="px-3 py-2 rounded-lg text-xs font-medium rm-btn-ghost transition cursor-pointer">
          {{ $t('上傳 .tar.gz 還原') }}
          <input type="file" accept=".tar.gz,.tgz,application/gzip" class="hidden" :disabled="busy" @change="uploadAndRestore" />
        </label>
      </div>
    </div>

    <div class="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
      <div class="rm-inset p-3.5">
        <div class="text-[10px] rm-text-muted">{{ $t('本機保留快照') }}</div>
        <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ $t('{count} 份（上限 {max}）', { count: (overview.local_backups || []).length, max: cfg.local_retain || 7 }) }}</div>
      </div>
      <div class="rm-inset p-3.5">
        <div class="text-[10px] rm-text-muted">{{ $t('異地同步目標') }}</div>
        <div class="text-sm font-semibold font-mono rm-text mt-0.5 truncate">{{ cfg.remote_node_id || 'jetson_agx' }} · {{ cfg.remote_dir || '/mnt/Xavier/rack-backups' }}</div>
      </div>
      <div class="rm-inset p-3.5">
        <div class="text-[10px] rm-text-muted">{{ $t('最近備份紀錄') }}</div>
        <div class="text-xs font-mono rm-text-secondary mt-1 truncate">
          {{ latestRecord ? `${latestRecord.destination} · ${$td(latestRecord.note)}` : $t('尚無備份紀錄') }}
        </div>
      </div>
    </div>

    <!-- S6: Pi 4 Master -> Kali Pi 4 中控熱備援同步 -->
    <div class="rm-inset border border-sky-500/30 rounded-xl p-4 space-y-2.5 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div class="font-semibold text-sky-400">{{ $t('🛡️ Kali Pi 4 (8GB) 中控熱備援同步 (Failover)') }}</div>
          <div class="text-[11px] rm-text-muted mt-0.5">
            {{ $t('每日熱備份主控資料庫與一鍵接管腳本至 Kali ({ip}:{dir})，Pi 4 Master 故障時 3 分鐘內接管全機櫃', { ip: failover.target_ip || '192.168.50.239', dir: failover.remote_dir || '/opt/rack-failover' }) }}
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button @click="syncFailover" :disabled="failoverBusy"
            class="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white font-semibold">
            {{ failoverBusy ? $t('熱同步中...') : $t('🔄 立即同步至 Kali 熱備援') }}
          </button>
          <button @click="copyTakeoverCmd"
            class="px-2.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border font-mono">
            {{ $t('📋 複製故障接管指令') }}
          </button>
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-3 text-[11px] font-mono rm-text-secondary">
        <span>{{ $t('狀態：') }}{{ failover.last_status === 'ok' ? $t('✅ 已同步 ({kb} KB)', { kb: failover.db_size_kb || 0 }) : (failover.last_error || $t('尚未執行首次同步')) }}</span>
        <span v-if="failover.last_sync_ts">· {{ formatTime(failover.last_sync_ts) }}</span>
      </div>
    </div>

    <div v-if="(overview.local_backups || []).length" class="space-y-2">
      <div class="text-[11px] font-medium rm-text-muted">{{ $t('可下載加密備份檔 (.tar.gz)') }}</div>
      <div class="divide-y divide-rack-border border border-rack-border rounded-lg overflow-hidden">
        <div v-for="b in overview.local_backups.slice(0, 5)" :key="b.filename"
          class="px-4 py-2.5 bg-rack-panel flex items-center justify-between gap-3 text-xs">
          <div class="min-w-0">
            <div class="font-mono rm-text truncate">{{ b.filename }}</div>
            <div class="text-[11px] rm-text-muted font-mono tabular-nums">
              {{ (b.size_bytes / 1024).toFixed(1) }} KB · {{ formatTime(b.created_at) }}
            </div>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <a :href="downloadUrl(b.filename)" class="px-3 py-1 rounded-md text-xs rm-btn-ghost transition">
              {{ $t('下載') }}
            </a>
            <button @click="restoreLocal(b.filename)" :disabled="busy"
              class="px-3 py-1 rounded-md text-xs text-amber-400 border border-amber-500/40 hover:bg-amber-500/10 disabled:opacity-40 transition">
              {{ $t('一鍵還原') }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { apiFetch, getAuthToken } from '../api'
import { useI18n } from '../i18n'

const { t, locale } = useI18n()
const emit = defineEmits(['toast'])
const overview = ref({ config: {}, local_backups: [], history: [] })
const failover = ref({})
const failoverBusy = ref(false)
const busy = ref(false)

const cfg = computed(() => overview.value.config || {})
const latestRecord = computed(() => (overview.value.history || [])[0] || null)

function formatTime(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString(locale.value || 'zh-TW', { hour12: false })
}

function downloadUrl(fn) {
  return `/api/backups/download/${encodeURIComponent(fn)}`
}

async function load() {
  try {
    overview.value = await apiFetch('/api/backups/overview')
  } catch {}
}

async function createBackup(syncRemote = true) {
  busy.value = true
  try {
    const res = await apiFetch('/api/backups/create', { method: 'POST', body: { sync_remote: syncRemote } })
    overview.value = res.overview || overview.value
    const r = res.result || {}
    emit('toast', t('備份完成：{file}（{note}）', { file: r.filename, note: r.note || r.destination }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function toggleAutoBackup() {
  busy.value = true
  try {
    const res = await apiFetch('/api/backups/settings', {
      method: 'POST',
      body: { auto_backup_enabled: !cfg.value.auto_backup_enabled }
    })
    overview.value = res.overview || overview.value
    emit('toast', cfg.value.auto_backup_enabled ? t('每日自動備份已啟用') : t('每日自動備份已暫停'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function restoreLocal(filename) {
  if (!window.confirm(t('確定從 {file} 還原資料庫？系統會先自動建立還原前安全快照。', { file: filename }))) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/backups/restore/${encodeURIComponent(filename)}`, { method: 'POST' })
    overview.value = res.overview || overview.value
    emit('toast', t('備份還原完成！已自動留存快照：{snap}', { snap: res.pre_restore_snapshot }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function uploadAndRestore(ev) {
  const file = ev.target?.files?.[0]
  if (!file) return
  ev.target.value = ''
  if (!window.confirm(t('確定上傳 {file} 進行資料庫還原？系統將先校驗完整性並建立還原前快照。', { file: file.name }))) return
  busy.value = true
  try {
    const headers = {
      'Content-Type': 'application/octet-stream',
      'X-Backup-Filename': file.name
    }
    const tok = getAuthToken()
    if (tok) headers.Authorization = `Bearer ${tok}`
    const resp = await fetch('/api/backups/restore', {
      method: 'POST',
      credentials: 'include',
      headers,
      body: file
    })
    const data = await resp.json()
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`)
    overview.value = data.overview || overview.value
    emit('toast', t('備份還原完成！已自動留存快照：{snap}', { snap: data.pre_restore_snapshot }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function loadFailover() {
  try {
    failover.value = await apiFetch('/api/failover/status')
  } catch {}
}

async function syncFailover() {
  failoverBusy.value = true
  try {
    const res = await apiFetch('/api/failover/sync', { method: 'POST', body: {} })
    failover.value = res
    emit('toast', res.message || t('已完成 Kali 熱備援同步'))
  } catch (e) {
    emit('toast', e.message || t('熱備援同步失敗'), 'error')
  } finally {
    failoverBusy.value = false
  }
}

async function copyTakeoverCmd() {
  try {
    await navigator.clipboard.writeText(failover.value.takeover_cmd || 'sudo bash /opt/rack-failover/failover-takeover.sh')
    emit('toast', t('已複製 Kali 中控故障接管指令'))
  } catch {
    emit('toast', t('複製失敗，請手動複製'), 'error')
  }
}

onMounted(() => {
  load()
  loadFailover()
})
</script>
