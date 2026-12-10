<template>
  <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
    <!-- #4 AdGuard Home 全屋去廣告 DNS -->
    <div class="lg:col-span-7 bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="space-y-0.5">
          <div class="flex items-center gap-2 flex-wrap">
            <h3 class="text-sm font-bold text-white">{{ $t('🛡️ AdGuard Home 全屋去廣告與防釣魚 DNS') }}</h3>
            <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border"
              :class="ag.online ? (ag.protection_enabled ? 'bg-emerald-500/15 text-emerald-300 border-emerald-400/40' : 'bg-amber-500/15 text-amber-300 border-amber-400/40') : 'bg-rose-500/15 text-rose-300 border-rose-400/40'">
              {{ ag.online ? (ag.protection_enabled ? $t('過濾保護中') : $t('已暫停過濾')) : $t('離線') }}
            </span>
          </div>
          <p class="text-[11px] text-slate-400 font-mono">
            DNS: {{ ag.dns_ip || '192.168.50.239' }}:{{ ag.dns_port || 53 }} · DoH (Cloudflare + Quad9)
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-1.5">
          <button v-if="ag.online && ag.protection_enabled" @click="toggleProtection(false, 5)" :disabled="busy"
            class="px-2.5 py-1.5 rounded-lg bg-amber-600/25 hover:bg-amber-600/40 text-amber-200 border border-amber-500/40 text-[11px] font-semibold">
            {{ $t('暫停 5 分鐘') }}
          </button>
          <button v-else-if="ag.online" @click="toggleProtection(true, 0)" :disabled="busy"
            class="px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-semibold">
            {{ $t('恢復去廣告保護') }}
          </button>
          <a :href="ag.admin_url || 'http://192.168.50.239:3080'" target="_blank"
            class="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-[11px] font-semibold">
            {{ $t('開啟 AdGuard 後台 ↗') }}
          </a>
        </div>
      </div>

      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
          <div class="text-[10px] text-slate-400">{{ $t('DNS 總查詢數') }}</div>
          <div class="text-lg font-bold font-mono text-sky-300 mt-0.5">{{ (ag.total_queries || 0).toLocaleString() }}</div>
        </div>
        <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
          <div class="text-[10px] text-slate-400">{{ $t('已攔截廣告/惡意') }}</div>
          <div class="text-lg font-bold font-mono text-rose-300 mt-0.5">{{ (ag.blocked_queries || 0).toLocaleString() }}</div>
        </div>
        <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
          <div class="text-[10px] text-slate-400">{{ $t('廣告攔截率') }}</div>
          <div class="text-lg font-bold font-mono text-emerald-300 mt-0.5">{{ ag.block_rate_pct ?? 0 }}%</div>
        </div>
        <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
          <div class="text-[10px] text-slate-400">{{ $t('平均解析延遲') }}</div>
          <div class="text-lg font-bold font-mono text-amber-300 mt-0.5">{{ ag.avg_processing_ms ?? 0 }} ms</div>
        </div>
      </div>

      <div v-if="(ag.top_blocked_domains || []).length" class="space-y-1">
        <div class="text-[11px] text-slate-400 font-semibold">{{ $t('最近熱門攔截網域') }}</div>
        <div class="flex flex-wrap gap-1.5">
          <span v-for="d in ag.top_blocked_domains" :key="d.name"
            class="text-[10px] font-mono px-2 py-0.5 rounded bg-rose-500/10 text-rose-200 border border-rose-500/25">
            {{ d.name }} ({{ d.count }})
          </span>
        </div>
      </div>
      <div v-else class="text-[11px] text-slate-400">
        {{ $t('提示：在路由器 DHCP 將主要 DNS 設為 192.168.50.239，全屋手機、電視與電腦即可自動免安裝去廣告。') }}
      </div>
    </div>

    <!-- #4 雙機 HA Cloudflare Tunnel 備援狀態 -->
    <div class="lg:col-span-5 bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
      <div class="flex items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-bold text-white">{{ $t('☁️ Cloudflare Tunnel 雙機高可用 (HA)') }}</h3>
          <p class="text-[11px] text-slate-400 font-mono">Tunnel: {{ tunnel.tunnel_name || 'homeassistant' }}</p>
        </div>
        <span class="text-[10px] font-mono px-2.5 py-0.5 rounded-full border font-bold"
          :class="tunnel.ha_mode === 'active-active' ? 'bg-emerald-500/15 text-emerald-300 border-emerald-400/40' : 'bg-amber-500/15 text-amber-300 border-amber-400/40'">
          {{ tunnel.ha_mode === 'active-active' ? $t('雙機熱備援 ({n}/2)', { n: tunnel.active_connectors }) : $t('單機降級 ({n}/2)', { n: tunnel.active_connectors || 0 }) }}
        </span>
      </div>

      <div class="space-y-2">
        <div v-for="c in (tunnel.connectors || [])" :key="c.ip"
          class="p-3 rounded-xl bg-slate-900/80 border border-slate-800 flex items-center justify-between gap-2 text-xs">
          <div>
            <div class="font-semibold text-white">{{ c.label }}</div>
            <div class="text-[11px] text-slate-400 font-mono">{{ c.ip }} · {{ c.version || 'cloudflared' }}</div>
          </div>
          <span class="text-[10px] font-mono px-2 py-0.5 rounded border"
            :class="c.active ? 'bg-emerald-500/15 text-emerald-300 border-emerald-400/40' : 'bg-rose-500/15 text-rose-300 border-rose-400/40'">
            {{ c.active ? $t('連線正常') : $t('未連線') }}
          </span>
        </div>
      </div>

      <div class="flex items-center justify-between text-[11px] text-slate-400 pt-1">
        <span>{{ $t('任一主機重開機時，外網自動無縫切換零斷線') }}</span>
        <button @click="loadAll(true)" :disabled="busy" class="text-sky-400 hover:text-sky-300 font-semibold">
          {{ $t('重新檢測') }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])
const ag = ref({})
const tunnel = ref({ connectors: [] })
const busy = ref(false)

async function loadAll(force = false) {
  busy.value = true
  try {
    const q = force ? '?force=true' : ''
    const [aRes, tRes] = await Promise.all([
      apiFetch(`/api/v80/adguard/overview${q}`),
      apiFetch(`/api/v80/ha-tunnel/status${q}`)
    ])
    ag.value = aRes || {}
    tunnel.value = tRes || { connectors: [] }
  } catch (e) {
    // quiet fallback
  } finally {
    busy.value = false
  }
}

async function toggleProtection(enabled, pauseMinutes) {
  busy.value = true
  try {
    ag.value = await apiFetch('/api/v80/adguard/protection', {
      method: 'POST',
      body: { enabled, pause_minutes: pauseMinutes }
    })
    emit('toast', enabled ? t('AdGuard 去廣告保護已恢復') : t('AdGuard 已暫停過濾 5 分鐘'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => loadAll(false))
</script>
