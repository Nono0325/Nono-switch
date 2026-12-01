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
          <a :href="downloadUrl(b.filename)" class="px-3 py-1 rounded-md text-xs rm-btn-ghost shrink-0 transition">
            {{ $t('下載') }}
          </a>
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
const busy = ref(false)

const cfg = computed(() => overview.value.config || {})
const latestRecord = computed(() => (overview.value.history || [])[0] || null)

function formatTime(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString(locale.value || 'zh-TW', { hour12: false })
}

function downloadUrl(fn) {
  const tok = encodeURIComponent(getAuthToken() || '')
  return `/api/backups/download/${encodeURIComponent(fn)}?token=${tok}`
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

onMounted(load)
</script>
