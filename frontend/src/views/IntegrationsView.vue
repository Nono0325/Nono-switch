<template>
  <div class="space-y-8">
    <!-- PCIe NAS 儲存與 SMART 檢視 -->
    <div v-if="mode === 'nas'" class="rm-card p-6 space-y-5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Storage Array</p>
          <h2 class="text-lg font-semibold rm-text mt-0.5">PCIe NVMe / SATA 儲存與 SMART 健康中心</h2>
          <p class="text-xs rm-text-muted mt-0.5">即時彙整全機櫃掛載硬碟容量、溫度與 SMART 健康狀態</p>
        </div>
        <div class="text-xs font-mono tabular-nums rm-text-secondary">
          SSD {{ nasOverview?.used_ssd_gb ?? 0 }} / {{ nasOverview?.total_ssd_gb ?? 0 }} GB ·
          HDD {{ nasOverview?.used_hdd_gb ?? 0 }} / {{ nasOverview?.total_hdd_gb ?? 0 }} GB
        </div>
      </div>

      <div v-if="!nasOverview?.disks?.length" class="py-10 text-center text-xs rm-text-muted">目前尚無外接擴充儲存磁碟。</div>
      <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div v-for="d in nasOverview.disks" :key="d.host + d.name" class="rm-inset p-4 space-y-2">
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold text-sm rm-text">{{ d.model }} <span class="text-xs font-mono rm-text-muted">(/dev/{{ d.name }})</span></span>
            <span class="text-[11px] px-2 py-0.5 rounded border border-rack-border font-medium"
              :class="d.smart_healthy !== false ? 'text-emerald-500' : 'text-rose-500'">
              {{ d.smart_healthy !== false ? 'SMART 正常' : 'SMART 異常' }}
            </span>
          </div>
          <div class="flex items-center justify-between text-xs rm-text-muted">
            <span>節點 {{ d.host }} · {{ d.drive_type }}</span>
            <span class="font-mono tabular-nums rm-text-secondary">{{ d.temp_c ? d.temp_c + '°C' : '溫度正常' }} · {{ d.used_gb }}/{{ d.total_gb }} GB</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Home Assistant + Google Home (Matter Bridge) 雙向整合中心 -->
    <div v-if="mode === 'ha'" class="space-y-6">
      <!-- 1. Google Home Matter Bridge 狀態卡片 -->
      <section class="rm-card p-6 space-y-5">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div class="space-y-1">
            <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Google Home × Matter Bridge</p>
            <h2 class="text-lg font-semibold rm-text">Google Home 本地 Matter 語音橋接</h2>
            <p class="text-xs rm-text-muted">透過臥室 Google Nest Mini 區網直連，免雲端月費即可語音控制所有 HA 與機櫃開關</p>
          </div>
          <div class="flex items-center gap-2">
            <a v-if="ha?.matter_hub?.url" :href="ha.matter_hub.url" target="_blank"
              class="px-3.5 py-1.5 rounded-lg text-xs font-medium rm-btn-primary transition">
              開啟配對 QR Code ↗
            </a>
            <a v-if="ha?.ha_url || ha?.url" :href="ha.ha_url || ha.url" target="_blank"
              class="px-3.5 py-1.5 rounded-lg text-xs font-medium rm-btn-ghost transition">
              Home Assistant ↗
            </a>
          </div>
        </div>

        <div v-if="ha?.matter_hub?.bridges?.length" class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div v-for="b in ha.matter_hub.bridges" :key="b.id" class="rm-inset p-4 space-y-3">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span class="w-2 h-2 rounded-full" :class="b.status === 'running' ? 'bg-emerald-500' : 'bg-amber-500'"></span>
                <span class="text-sm font-semibold rm-text">{{ b.name }}</span>
              </div>
              <span class="text-[11px] font-mono px-2 py-0.5 rounded border border-rack-border"
                :class="b.commissioned ? 'text-emerald-500' : 'rm-text-secondary'">
                {{ b.commissioned ? `已配對 (${b.fabrics_count} Fabric)` : '等待手機掃碼配對' }}
              </span>
            </div>

            <div class="grid grid-cols-3 gap-2.5 text-xs">
              <div class="bg-rack-panel border border-rack-border rounded-lg p-2.5">
                <div class="text-[10px] rm-text-muted">已暴露裝置</div>
                <div class="font-mono font-semibold tabular-nums rm-text mt-0.5">{{ b.device_count }} 項</div>
              </div>
              <div class="bg-rack-panel border border-rack-border rounded-lg p-2.5">
                <div class="text-[10px] rm-text-muted">Matter 埠</div>
                <div class="font-mono font-semibold tabular-nums rm-text mt-0.5">{{ b.port }}</div>
              </div>
              <div class="bg-rack-panel border border-rack-border rounded-lg p-2.5">
                <div class="text-[10px] rm-text-muted">11 碼手動配對碼</div>
                <div class="font-mono font-semibold tabular-nums rm-text mt-0.5 truncate">{{ formatPairingCode(b.manual_pairing_code) }}</div>
              </div>
            </div>

            <div class="text-[11px] rm-text-muted leading-relaxed">
              在 Pixel 9 開啟 <strong class="rm-text">Google Home App → 新增裝置 → 支援 Matter 的裝置</strong>，掃描上方 QR Code 或輸入配對碼即可完成接入。
            </div>
          </div>
        </div>
        <div v-else class="rm-inset p-4 text-xs rm-text-muted">
          尚未偵測到 Matter Hub (:8482) 服務，請確認 Pi 4 HA 上的 `matter-hub` 容器運行中。
        </div>
      </section>

      <!-- 2. Home Assistant 智慧開關與機櫃語音腳本 -->
      <section class="rm-card p-6 space-y-5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-semibold rm-text">智慧開關與語音控制腳本</h3>
            <p class="text-xs rm-text-muted mt-0.5">以下實體已同步透過 Matter 橋接至 Google Home，支援手機 App、語音與機櫃面板三端聯動</p>
          </div>
          <span class="text-xs font-mono tabular-nums rm-text-muted">
            {{ (ha?.switches?.length || 0) + (ha?.scripts?.length || 0) }} 項受控實體
          </span>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          <div v-for="sw in (ha?.switches || [])" :key="sw.entity_id" class="rm-inset p-4 flex items-center justify-between gap-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="sw.state === 'on' ? 'bg-emerald-500' : 'bg-zinc-500'"></span>
                <div class="text-xs font-semibold rm-text truncate">{{ sw.friendly_name || sw.name || sw.entity_id }}</div>
              </div>
              <div class="text-[11px] rm-text-muted font-mono mt-1 truncate">{{ sw.entity_id }} · {{ sw.state }}</div>
            </div>
            <button @click="toggleHa(sw.entity_id, 'toggle')"
              class="px-3 py-1.5 rounded-lg text-xs font-medium shrink-0 transition"
              :class="sw.state === 'on' ? 'rm-btn-primary' : 'rm-btn-ghost'">
              {{ sw.state === 'on' ? '關閉' : '開啟' }}
            </button>
          </div>

          <div v-for="sc in (ha?.scripts || [])" :key="sc.entity_id" class="rm-inset p-4 flex items-center justify-between gap-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="w-1.5 h-1.5 rounded-full shrink-0 bg-blue-500"></span>
                <div class="text-xs font-semibold rm-text truncate">{{ sc.friendly_name || sc.name || sc.entity_id }}</div>
              </div>
              <div class="text-[11px] rm-text-muted font-mono mt-1 truncate">{{ sc.entity_id }} · 腳本</div>
            </div>
            <button @click="toggleHa(sc.entity_id, 'on')"
              class="px-3 py-1.5 rounded-lg text-xs font-medium shrink-0 rm-btn-ghost transition">
              執行
            </button>
          </div>
        </div>
      </section>
    </div>

    <!-- Tailscale 與 Pi-hole 面板 -->
    <div v-if="mode === 'netsec'" class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div class="rm-card p-6 space-y-3">
        <h2 class="text-sm font-semibold rm-text">Tailscale 異地虛擬內網與子網路由</h2>
        <div class="text-xs rm-text-secondary space-y-1.5 font-mono rm-inset p-4">
          <div>狀態: {{ tailscale?.online ? '已連線' : '待機' }}</div>
          <div>虛擬 IP: {{ tailscale?.ipv4 || '--' }}</div>
          <div>宣告子網: {{ (tailscale?.advertised_routes || []).join(', ') || '192.168.50.0/24' }}</div>
        </div>
      </div>

      <div class="rm-card p-6 space-y-3">
        <div class="flex items-center justify-between">
          <h2 class="text-sm font-semibold rm-text">Pi-hole 全網 DNS 廣告與惡意域名攔截</h2>
          <button @click="togglePihole" class="px-3 py-1 rounded-lg rm-btn-ghost text-xs">
            {{ pihole?.status === 'enabled' ? '暫停 5 分鐘' : '立即啟用' }}
          </button>
        </div>
        <div class="grid grid-cols-2 gap-3 text-center">
          <div class="p-3.5 rm-inset">
            <div class="text-[11px] rm-text-muted">攔截規則總數</div>
            <div class="text-lg font-semibold rm-text font-mono tabular-nums mt-0.5">{{ pihole?.domains_being_blocked ?? 0 }}</div>
          </div>
          <div class="p-3.5 rm-inset">
            <div class="text-[11px] rm-text-muted">今日攔截率</div>
            <div class="text-lg font-semibold rm-text font-mono tabular-nums mt-0.5">{{ pihole?.ads_percentage_today ?? 0 }}%</div>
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

function formatPairingCode(code) {
  const s = String(code || '').replace(/\D/g, '')
  if (s.length === 11) return `${s.slice(0, 4)}-${s.slice(4, 7)}-${s.slice(7)}`
  return code || '--'
}

async function toggleHa(entityId, state = 'toggle') {
  try {
    await apiFetch('/api/ha/toggle', { method: 'POST', body: { entity_id: entityId, state } })
    emit('toast', `已觸發 ${entityId}`)
    setTimeout(() => emit('refresh'), 600)
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function togglePihole() {
  const act = props.pihole?.status === 'enabled' ? 'disable?duration=300' : 'enable'
  await apiFetch(`/api/pihole/${act}`, { method: 'POST' })
  emit('toast', 'Pi-hole 狀態已更新')
  emit('refresh')
}
</script>
