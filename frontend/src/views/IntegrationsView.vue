<template>
  <div class="space-y-6">
    <!-- PCIe NAS 儲存與 SMART 檢視 -->
    <div v-if="mode === 'nas'" class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="text-lg font-bold text-sky-300">💾 PCIe NVMe / SATA NAS 儲存陣列與 SMART 健康中心</h2>
          <p class="text-xs text-slate-400">即時彙整全機櫃掛載硬碟容量、溫度與 SMART 健康狀態</p>
        </div>
        <div class="text-xs font-mono text-slate-300">
          SSD: {{ nasOverview?.used_ssd_gb ?? 0 }} / {{ nasOverview?.total_ssd_gb ?? 0 }} GB ·
          HDD: {{ nasOverview?.used_hdd_gb ?? 0 }} / {{ nasOverview?.total_hdd_gb ?? 0 }} GB
        </div>
      </div>

      <div v-if="!nasOverview?.disks?.length" class="py-10 text-center text-xs text-slate-400">目前尚無外接擴充儲存磁碟。</div>
      <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div v-for="d in nasOverview.disks" :key="d.host + d.name" class="p-4 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2">
          <div class="flex items-center justify-between">
            <span class="font-bold text-sm text-white">{{ d.model }} <span class="text-xs font-mono text-sky-400">(/dev/{{ d.name }})</span></span>
            <span class="text-xs px-2 py-0.5 rounded font-semibold"
              :class="d.smart_healthy !== false ? 'bg-emerald-500/15 text-emerald-300' : 'bg-rose-500/20 text-rose-300'">
              {{ d.smart_healthy !== false ? 'SMART 正常' : 'SMART 異常' }}
            </span>
          </div>
          <div class="flex items-center justify-between text-xs text-slate-400">
            <span>節點: {{ d.host }} · {{ d.drive_type }}</span>
            <span class="font-mono text-amber-300">{{ d.temp_c ? d.temp_c + '°C' : '溫度正常' }} · {{ d.used_gb }}/{{ d.total_gb }} GB</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Home Assistant 智慧家庭面板 -->
    <div v-if="mode === 'ha'" class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-lg font-bold text-emerald-300">🏠 Home Assistant 機櫃環境與智慧插座聯動</h2>
          <p class="text-xs text-slate-400">直接控制智慧排插、機櫃排風扇並檢視溫濕度感測器</p>
        </div>
        <a v-if="ha?.url" :href="ha.url" target="_blank" class="px-3.5 py-1.5 rounded-lg bg-sky-600 text-white text-xs font-semibold">開啟 HA 面板 ↗</a>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <div v-for="sw in (ha?.switches || [])" :key="sw.entity_id" class="p-4 rounded-xl bg-slate-900 border border-slate-800 flex items-center justify-between">
          <div>
            <div class="text-sm font-semibold text-white">{{ sw.friendly_name || sw.entity_id }}</div>
            <div class="text-xs text-slate-400 font-mono">{{ sw.state }}</div>
          </div>
          <button @click="toggleHa(sw.entity_id)" class="px-3 py-1.5 rounded-lg text-xs font-semibold"
            :class="sw.state === 'on' ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'">
            切換
          </button>
        </div>
      </div>
    </div>

    <!-- Tailscale 與 Pi-hole 面板 -->
    <div v-if="mode === 'netsec'" class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-3">
        <h2 class="text-base font-bold text-sky-300">🌐 Tailscale 異地虛擬內網與子網路由</h2>
        <div class="text-xs text-slate-300 space-y-1.5 font-mono bg-slate-900 p-3.5 rounded-xl border border-slate-800">
          <div>狀態: {{ tailscale?.online ? '已連線' : '待機' }}</div>
          <div>虛擬 IP: {{ tailscale?.ipv4 || '--' }}</div>
          <div>宣告子網: {{ (tailscale?.advertised_routes || []).join(', ') || '192.168.50.0/24' }}</div>
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-3">
        <div class="flex items-center justify-between">
          <h2 class="text-base font-bold text-emerald-300">🛡️ Pi-hole 全網 DNS 廣告與惡意域名攔截</h2>
          <button @click="togglePihole" class="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200">
            {{ pihole?.status === 'enabled' ? '暫停 5 分鐘' : '立即啟用' }}
          </button>
        </div>
        <div class="grid grid-cols-2 gap-3 text-center">
          <div class="p-3 rounded-xl bg-slate-900 border border-slate-800">
            <div class="text-xs text-slate-400">攔截規則總數</div>
            <div class="text-lg font-bold text-emerald-400 font-mono">{{ pihole?.domains_being_blocked ?? 0 }}</div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900 border border-slate-800">
            <div class="text-xs text-slate-400">今日攔截率</div>
            <div class="text-lg font-bold text-sky-300 font-mono">{{ pihole?.ads_percentage_today ?? 0 }}%</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { apiFetch } from '../api'

const props = defineProps({
  mode: { type: String, default: 'nas' },
  nasOverview: { type: Object, default: () => ({}) },
  ha: { type: Object, default: () => ({}) },
  tailscale: { type: Object, default: () => ({}) },
  pihole: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['refresh', 'toast'])

async function toggleHa(entityId) {
  await apiFetch('/api/ha/toggle', { method: 'POST', body: { entity_id: entityId, state: 'toggle' } })
  emit('toast', `已切換 ${entityId}`)
  emit('refresh')
}

async function togglePihole() {
  const act = props.pihole?.status === 'enabled' ? 'disable?duration=300' : 'enable'
  await apiFetch(`/api/pihole/${act}`, { method: 'POST' })
  emit('toast', 'Pi-hole 狀態已更新')
  emit('refresh')
}
</script>
