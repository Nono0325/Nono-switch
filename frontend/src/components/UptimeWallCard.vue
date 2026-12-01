<template>
  <section class="rm-card p-6 space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Service SLA · 24H Heartbeat</p>
        <h3 class="text-sm font-semibold rm-text mt-0.5">{{ $t('核心服務可用率綠條牆（Uptime Monitor）') }}</h3>
      </div>
      <div class="flex items-center gap-2">
        <span class="text-xs font-mono tabular-nums px-2.5 py-1 rounded-md border border-rack-border rm-text-secondary">
          {{ $t('{online} / {total} 在線', { online: overview.online_count ?? 0, total: overview.total_count ?? 0 }) }}
        </span>
        <button @click="probeNow" :disabled="loading"
          class="px-3 py-1.5 rounded-lg text-xs font-medium rm-btn-ghost disabled:opacity-50 transition">
          {{ loading ? $t('探測中...') : $t('立即探測') }}
        </button>
      </div>
    </div>

    <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
      <div v-for="svc in (overview.services || [])" :key="svc.id" class="rm-inset p-4 space-y-2.5">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-2 h-2 rounded-full shrink-0"
              :class="svc.up === true ? 'bg-emerald-500' : (svc.up === false ? 'bg-rose-500 led-pulse' : 'bg-zinc-500')"></span>
            <span class="text-xs font-semibold rm-text truncate">{{ $td(svc.name) }}</span>
          </div>
          <span class="text-xs font-mono tabular-nums font-medium shrink-0"
            :class="svc.uptime_pct >= 99 ? 'text-emerald-500' : (svc.uptime_pct >= 90 ? 'text-amber-500' : 'text-rose-500')">
            {{ svc.uptime_pct }}%
          </span>
        </div>

        <div class="flex items-center gap-[2px] h-5">
          <span v-for="(val, idx) in (svc.bars || [])" :key="idx"
            class="flex-1 h-full rounded-[2px] transition"
            :class="val === 1 ? 'bg-emerald-500/85' : (val === 0 ? 'bg-rose-500' : 'bg-rack-border/60')"
            :title="val === 1 ? $t('正常') : (val === 0 ? $t('異常') : $t('無紀錄'))"></span>
        </div>

        <div class="flex items-center justify-between text-[11px] font-mono tabular-nums rm-text-muted">
          <span class="truncate">{{ svc.host }}</span>
          <span class="shrink-0">{{ $t('P95 {p95} ms · 現況 {now} ms', { p95: svc.p95_ms, now: svc.latest_ms }) }}</span>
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
const overview = ref({ online_count: 0, total_count: 0, services: [] })
const loading = ref(false)

async function load() {
  try {
    overview.value = await apiFetch('/api/uptime/overview?hours=24')
  } catch {}
}

async function probeNow() {
  loading.value = true
  try {
    overview.value = await apiFetch('/api/uptime/check', { method: 'POST' })
    emit('toast', t('已完成 {count} 項核心服務可用率探測', { count: overview.value.total_count }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>
