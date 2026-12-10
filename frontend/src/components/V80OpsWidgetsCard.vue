<template>
  <div class="space-y-4">
    <!-- #14 ISP 寬頻定時測速與品質追蹤 + #15 Canary 內網蜜罐偵測 -->
    <div v-if="mode === 'netsec'" class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <!-- #14 ISP 寬頻測速 -->
      <div class="lg:col-span-7 bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-bold text-white">{{ $t('📶 ISP 寬頻定時測速與延遲品質追蹤') }}</h3>
            <p class="text-[11px] text-slate-400">{{ $t('每小時自動實測 Cloudflare Edge 下載／上傳／Ping／抖動') }}</p>
          </div>
          <div class="flex items-center gap-1.5">
            <button @click="setDays(7)" class="px-2 py-1 rounded text-[11px] font-mono border"
              :class="speedDays === 7 ? 'bg-sky-600 text-white border-sky-400' : 'bg-slate-900 text-slate-400 border-slate-700'">7D</button>
            <button @click="setDays(30)" class="px-2 py-1 rounded text-[11px] font-mono border"
              :class="speedDays === 30 ? 'bg-sky-600 text-white border-sky-400' : 'bg-slate-900 text-slate-400 border-slate-700'">30D</button>
            <button @click="runSpeedtest" :disabled="speedBusy || speed.running"
              class="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white text-xs font-bold">
              {{ (speedBusy || speed.running) ? $t('測速中...') : $t('⚡ 立即測速') }}
            </button>
          </div>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
            <div class="text-[10px] text-slate-400">{{ $t('最新下載速度') }}</div>
            <div class="text-lg font-bold font-mono text-emerald-300">{{ speed.latest?.download_mbps ?? '--' }} <span class="text-[10px]">Mbps</span></div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
            <div class="text-[10px] text-slate-400">{{ $t('最新上傳速度') }}</div>
            <div class="text-lg font-bold font-mono text-sky-300">{{ speed.latest?.upload_mbps ?? '--' }} <span class="text-[10px]">Mbps</span></div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
            <div class="text-[10px] text-slate-400">{{ $t('延遲 / 抖動') }}</div>
            <div class="text-lg font-bold font-mono text-amber-300">{{ speed.latest?.ping_ms ?? '--' }} <span class="text-[10px]">ms</span></div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
            <div class="text-[10px] text-slate-400">{{ $t('區間平均下載') }}</div>
            <div class="text-lg font-bold font-mono text-indigo-300">{{ speed.avg_download_mbps || '--' }} <span class="text-[10px]">Mbps</span></div>
          </div>
        </div>

        <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
          <svg viewBox="0 0 600 90" class="w-full h-24 overflow-visible">
            <polyline fill="none" stroke="#34d399" stroke-width="2.2" stroke-linecap="round" :points="speedLine('download_mbps')" />
            <polyline fill="none" stroke="#38bdf8" stroke-width="1.8" stroke-dasharray="4 3" :points="speedLine('upload_mbps')" />
          </svg>
          <div class="flex items-center justify-between text-[10px] text-slate-400 mt-1">
            <span>{{ speed.series?.[0]?.label || $t('尚無歷史測速') }}</span>
            <span class="flex items-center gap-3">
              <span class="text-emerald-400">{{ $t('● 下載 Mbps') }}</span>
              <span class="text-sky-400">{{ $t('--- 上傳 Mbps') }}</span>
            </span>
            <span>{{ speed.series?.[speed.series.length - 1]?.label || '' }}</span>
          </div>
        </div>
      </div>

      <!-- #15 Canary 內網蜜罐偵測 -->
      <div class="lg:col-span-5 bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-bold text-white">{{ $t('🍯 Canary 內網蜜罐入侵偵測') }}</h3>
            <p class="text-[11px] text-slate-400 font-mono">Kali Sensor: 192.168.50.239 (:2323 / :2222 / :8088)</p>
          </div>
          <label class="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
            <input type="checkbox" :checked="honeypot.settings?.auto_block" @change="toggleAutoBlock($event.target.checked)" class="accent-rose-500 w-4 h-4" />
            <span>{{ $t('觸發自動封鎖') }}</span>
          </label>
        </div>

        <div class="grid grid-cols-2 gap-2.5">
          <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
            <div class="text-[10px] text-slate-400">{{ $t('24 小時誘餌觸發') }}</div>
            <div class="text-lg font-bold font-mono" :class="(honeypot.hits_24h || 0) > 0 ? 'text-rose-400' : 'text-emerald-300'">
              {{ honeypot.hits_24h || 0 }}
            </div>
          </div>
          <div class="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
            <div class="text-[10px] text-slate-400">{{ $t('來源掃描 IP 數') }}</div>
            <div class="text-lg font-bold font-mono text-amber-300">{{ honeypot.unique_attackers_24h || 0 }}</div>
          </div>
        </div>

        <div v-if="!(honeypot.events || []).length" class="text-[11px] text-emerald-300/80 bg-emerald-500/10 border border-emerald-500/25 rounded-xl p-3 text-center">
          {{ $t('目前內網安全，無任何可疑掃描裝置觸碰誘餌埠。') }}
        </div>
        <div v-else class="space-y-1.5 max-h-40 overflow-y-auto text-[11px] font-mono">
          <div v-for="ev in honeypot.events" :key="ev.id" class="p-2 rounded-lg bg-rose-950/30 border border-rose-500/30 flex items-center justify-between gap-2">
            <div class="min-w-0">
              <div class="text-rose-300 font-bold truncate">{{ ev.source_ip }} → :{{ ev.decoy_port }} ({{ ev.decoy_name }})</div>
              <div class="text-[10px] text-slate-400">{{ new Date(ev.ts * 1000).toLocaleString('zh-TW') }}</div>
            </div>
            <span v-if="ev.auto_blocked" class="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-200">{{ $t('已封鎖') }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- #13 / #23 / #26 / #29 Kali Pi 4 私有雲應用套件中樞（僅於容器與私有雲頁顯示，避免與網安頁重複） -->
    <div v-if="mode === 'apps'" class="rm-card p-4 sm:p-5 space-y-3.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-bold text-white">{{ $t('🧩 Kali Pi 4 (8GB) 私有雲端服務與監控入口（Cloudflare Access 保護）') }}</h3>
          <p class="text-[11px] text-slate-400">{{ $t('Uptime Kuma 狀態頁 · Memos 雲端筆記 · n8n 自動化流程 · RustDesk 私有高速中繼') }}</p>
        </div>
        <button @click="loadKaliApps(true)" class="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200">
          {{ $t('重新檢測服務') }}
        </button>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
        <div v-for="a in (kaliApps.apps || [])" :key="a.id"
          class="p-3.5 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2 flex flex-col justify-between">
          <div class="space-y-1">
            <div class="flex items-center justify-between gap-2">
              <span class="text-xs font-bold text-white">{{ a.name }} <span class="text-indigo-300 font-mono">{{ a.tag }}</span></span>
              <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border"
                :class="a.online ? 'bg-emerald-500/15 text-emerald-300 border-emerald-400/40' : 'bg-rose-500/15 text-rose-300 border-rose-400/40'">
                {{ a.online ? $t('運行中') : $t('未連線') }}
              </span>
            </div>
            <p class="text-[11px] text-slate-400">{{ a.desc }}</p>
          </div>

          <!-- RustDesk 專屬連線資訊與公鑰複製 -->
          <div v-if="a.id === 'rustdesk'" class="space-y-1.5 text-[11px] font-mono">
            <div class="p-2 rounded bg-slate-950 border border-slate-800 text-slate-300 break-all">
              ID / Relay: <strong class="text-sky-300">{{ a.rustdesk_id_server }}</strong><br />
              Key: <strong class="text-emerald-300">{{ a.rustdesk_pubkey || $t('初始化中...') }}</strong>
            </div>
            <button v-if="a.rustdesk_pubkey" @click="copyKey(a.rustdesk_pubkey)"
              class="w-full py-1 rounded-lg bg-indigo-600/30 hover:bg-indigo-600/50 text-indigo-200 font-semibold">
              {{ $t('📋 複製 RustDesk 專屬公鑰') }}
            </button>
          </div>

          <div v-else class="flex flex-wrap items-center gap-2 text-[11px] pt-1">
            <a v-if="a.public_url" :href="a.public_url" target="_blank"
              class="px-2.5 py-1 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold">
              {{ $t('外網 Access 開啟 ↗') }}
            </a>
            <a :href="a.lan_url" target="_blank"
              class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 font-mono">
              LAN ↗
            </a>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const props = defineProps({ mode: { type: String, default: 'netsec' } })
const emit = defineEmits(['toast'])
const { t } = useI18n()

const speed = ref({ series: [] })
const speedDays = ref(7)
const speedBusy = ref(false)
const honeypot = ref({ settings: {}, events: [] })
const kaliApps = ref({ apps: [] })

async function loadSpeed() {
  try {
    speed.value = await apiFetch(`/api/v80/speedtest/overview?days=${speedDays.value}`)
  } catch {}
}

async function setDays(d) {
  speedDays.value = d
  await loadSpeed()
}

async function runSpeedtest() {
  speedBusy.value = true
  try {
    const res = await apiFetch('/api/v80/speedtest/run', { method: 'POST' })
    emit('toast', t('ISP 測速完成：下載 {dl} Mbps / 上傳 {ul} Mbps / Ping {ping} ms', {
      dl: res.download_mbps, ul: res.upload_mbps, ping: res.ping_ms
    }))
    await loadSpeed()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    speedBusy.value = false
  }
}

function speedLine(field) {
  const s = speed.value?.series || []
  if (s.length < 2) return '0,70 600,70'
  const maxV = Math.max(...s.map(x => Math.max(x.download_mbps || 0, x.upload_mbps || 0)), 50)
  const step = 600 / (s.length - 1)
  return s.map((pt, i) => `${(i * step).toFixed(1)},${(82 - ((pt[field] || 0) / maxV) * 72).toFixed(1)}`).join(' ')
}

async function loadHoneypot() {
  try {
    honeypot.value = await apiFetch('/api/v80/honeypot/overview')
  } catch {}
}

async function toggleAutoBlock(val) {
  try {
    await apiFetch('/api/v80/honeypot/settings', { method: 'POST', body: { auto_block: val } })
    emit('toast', val ? t('已啟用蜜罐觸發自動封鎖') : t('已關閉蜜罐自動封鎖（僅記錄與告警）'))
    await loadHoneypot()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function loadKaliApps(force = false) {
  try {
    kaliApps.value = await apiFetch(`/api/v80/kali-apps/overview${force ? '?force=true' : ''}`)
  } catch {}
}

async function copyKey(key) {
  try {
    await navigator.clipboard.writeText(key)
    emit('toast', t('已複製 RustDesk 公鑰至剪貼簿'))
  } catch {
    emit('toast', key)
  }
}

onMounted(() => {
  if (props.mode === 'netsec') {
    loadSpeed()
    loadHoneypot()
  }
  loadKaliApps(false)
})
</script>
