<template>
  <section class="rm-card p-6 space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="space-y-0.5">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Systemd · Journalctl Live Logs</p>
        <h3 class="text-base font-semibold rm-text">{{ $t('主控系統服務即時日誌 (rack-master)') }}</h3>
      </div>
      <div class="flex items-center gap-2 text-xs">
        <select v-model.number="lineLimit" @change="loadLogs"
          class="rounded-lg border border-rack-border bg-rack-panel px-2.5 py-1.5 font-mono">
          <option :value="50">50L</option>
          <option :value="100">100L</option>
          <option :value="200">200L</option>
        </select>
        <button @click="loadLogs" :disabled="loading" class="px-3 py-1.5 rounded-lg rm-btn-ghost transition">
          {{ loading ? $t('讀取中...') : $t('重新整理日誌') }}
        </button>
      </div>
    </div>

    <div class="rm-dark-terminal rounded-xl border border-rack-border p-3.5 font-mono text-[11px] leading-relaxed max-h-64 overflow-y-auto whitespace-pre-wrap break-all">
      <template v-if="logLines.length">{{ logLines.join('\n') }}</template>
      <span v-else class="opacity-60">{{ $t('尚無系統日誌紀錄') }}</span>
    </div>
  </section>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiFetch } from '../api'

const emit = defineEmits(['toast'])
const lineLimit = ref(100)
const loading = ref(false)
const logLines = ref([])

async function loadLogs() {
  loading.value = true
  try {
    const res = await apiFetch(`/api/system/logs?lines=${lineLimit.value}`)
    logLines.value = res.lines || []
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loading.value = false
  }
}

onMounted(loadLogs)
</script>
