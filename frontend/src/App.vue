<template>
  <div class="min-h-screen flex flex-col bg-rack-dark text-slate-100">
    <!-- 載入中畫面 -->
    <div v-if="bootState === 'loading'" class="min-h-screen flex items-center justify-center text-sm text-slate-400">
      正在載入 Rack Master v2.0 安全核心...
    </div>

    <!-- 首次開機設定精靈 (Onboarding Wizard) -->
    <OnboardingWizard v-else-if="bootState === 'onboarding'" @completed="handleAuthReady" />

    <!-- 管理員安全登入頁 -->
    <LoginView v-else-if="bootState === 'login'" :setup-info="setupInfo" @logged-in="handleAuthReady" />

    <!-- 主控中心介面 -->
    <template v-else>
      <header class="bg-rack-panel/95 backdrop-blur-md border-b border-rack-border px-3 sm:px-6 py-2.5 sm:py-3 sticky top-0 z-40 shadow-xl">
        <div class="max-w-7xl mx-auto flex flex-col 2xl:flex-row 2xl:items-center justify-between gap-2.5">
          <!-- 左側品牌與行動端狀態區 -->
          <div class="flex items-center justify-between gap-2 min-w-0">
            <div class="flex items-center gap-2.5 min-w-0">
              <div class="w-3 h-8 bg-sky-500 rounded-sm shrink-0"></div>
              <div class="min-w-0">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="text-sm sm:text-lg font-bold tracking-wider text-sky-400">RACK MASTER</span>
                  <span class="text-[10px] px-2 py-0.5 rounded border font-semibold whitespace-nowrap"
                    :class="license?.is_pro ? 'bg-amber-500/15 text-amber-300 border-amber-500/40' : 'bg-sky-500/10 text-sky-300 border-sky-500/30'">
                    {{ license?.edition_label || 'v2.0' }}
                  </span>
                </div>
                <p class="hidden sm:block text-[11px] text-slate-400 truncate">
                  {{ rackName }} · 100% 離線加密架構 · GPIO IPMI · 邊緣 AI · 省電精算
                </p>
              </div>
            </div>

            <!-- 快捷狀態列 -->
            <div class="flex items-center gap-1.5 shrink-0">
              <button @click="snapshot.night_mode?.active ? handleNightWake() : handleNightSleep()"
                :disabled="nightLoading"
                class="px-2.5 py-1 rounded-full border text-[11px] font-semibold transition whitespace-nowrap"
                :class="snapshot.night_mode?.active ? 'bg-indigo-600/30 border-indigo-400/50 text-indigo-200' : 'bg-slate-900 border-rack-border text-amber-300'">
                {{ snapshot.night_mode?.active ? '☀️ 喚醒' : '🌙 晚上模式' }}
              </button>
              <span class="flex items-center gap-1 px-2.5 py-1 rounded-full bg-slate-900 border border-rack-border text-[11px]">
                <span class="w-2 h-2 rounded-full" :class="wsConnected ? 'bg-emerald-400 led-pulse' : 'bg-amber-400'"></span>
                <span>{{ wsConnected ? '即時' : '輪詢' }}</span>
              </span>
              <button @click="logout" class="px-2.5 py-1 rounded-full bg-slate-900 hover:bg-rose-600/40 border border-rack-border text-[11px] text-slate-300" title="安全登出">
                登出
              </button>
            </div>
          </div>

          <!-- 導航分頁列 -->
          <nav class="flex items-center gap-1 bg-slate-900/90 p-1 rounded-xl border border-rack-border overflow-x-auto no-scrollbar">
            <button v-for="t in tabs" :key="t.id" @click="currentTab = t.id"
              :class="currentTab === t.id ? 'bg-sky-600 text-white font-semibold' : 'text-slate-400 hover:text-white'"
              class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-lg text-xs transition flex items-center gap-1.5">
              <span>{{ t.label }}</span>
              <span v-if="t.badge" class="text-[10px] px-1.5 py-0.2 rounded-full font-mono" :class="t.badgeClass || 'bg-slate-800 text-sky-300'">
                {{ t.badge }}
              </span>
            </button>
          </nav>
        </div>
      </header>

      <!-- 主內容容器 -->
      <main class="flex-1 max-w-7xl w-full mx-auto px-3 sm:px-6 py-5">
        <RackOverviewView v-if="currentTab === 'rack'"
          :nodes="snapshot.nodes"
          :racks="snapshot.racks"
          :pending-devices="snapshot.pending_devices"
          :night-mode="snapshot.night_mode"
          :night-loading="nightLoading"
          :energy-live="snapshot.energy_live"
          :license="license"
          @control="handleControl"
          @open-ssh="sshTarget = $event"
          @night-sleep="handleNightSleep"
          @night-wake="handleNightWake"
          @night-settings="handleNightSettings"
          @approve-node="approveNode"
          @reject-node="rejectNode"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <AIMarketplaceView v-else-if="currentTab === 'ai'"
          :nodes="snapshot.nodes"
          @toast="showToast"
        />

        <QuantTradingView v-else-if="currentTab === 'quant'"
          @toast="showToast"
        />

        <DevStudioView v-else-if="currentTab === 'devstudio'"
          @toast="showToast"
        />

        <EnergyAlertsView v-else-if="currentTab === 'energy'"
          @toast="showToast"
        />

        <FirewallView v-else-if="currentTab === 'netsec'"
          :tailscale="snapshot.tailscale"
          :pihole="snapshot.pihole"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <NewsCenterView v-else-if="currentTab === 'news'"
          @toast="showToast"
        />

        <IntegrationsView v-else-if="['nas', 'ha'].includes(currentTab)"
          :mode="currentTab"
          :nas-overview="snapshot.nas_overview"
          :ha="snapshot.homeassistant"
          :tailscale="snapshot.tailscale"
          :pihole="snapshot.pihole"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <SettingsOtaView v-else-if="currentTab === 'settings'"
          :license="license"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />
      </main>

      <WebSshModal :device="sshTarget" @close="sshTarget = null" />
    </template>

    <!-- 右下角通知 Toast -->
    <div v-if="toast.msg"
      class="fixed bottom-4 right-4 z-50 px-4 py-2.5 rounded-xl border shadow-2xl text-xs font-semibold transition"
      :class="toast.type === 'error' ? 'bg-rose-950/95 border-rose-500 text-rose-200' : 'bg-slate-900/95 border-sky-500/50 text-sky-200'">
      {{ toast.msg }}
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch, setAuthToken, getAuthToken, onUnauthorized } from './api'
import OnboardingWizard from './components/OnboardingWizard.vue'
import LoginView from './components/LoginView.vue'
import WebSshModal from './components/WebSshModal.vue'
import RackOverviewView from './views/RackOverviewView.vue'
import AIMarketplaceView from './views/AIMarketplaceView.vue'
import QuantTradingView from './views/QuantTradingView.vue'
import DevStudioView from './views/DevStudioView.vue'
import EnergyAlertsView from './views/EnergyAlertsView.vue'
import FirewallView from './views/FirewallView.vue'
import NewsCenterView from './views/NewsCenterView.vue'
import IntegrationsView from './views/IntegrationsView.vue'
import SettingsOtaView from './views/SettingsOtaView.vue'

const bootState = ref('loading') // loading | onboarding | login | ready
const setupInfo = ref({})
const currentUser = ref(null)
const license = ref({})
const rackName = ref('Rack Master 智慧機櫃')
const currentTab = ref('rack')
const wsConnected = ref(false)
const nightLoading = ref(false)
const sshTarget = ref(null)
const toast = reactive({ msg: '', type: 'info' })

const snapshot = ref({
  nodes: {},
  racks: [],
  pending_devices: [],
  nas_overview: {},
  night_mode: {},
  energy_live: {},
  homeassistant: {},
  tailscale: {},
  pihole: {},
  active_alerts_count: 0
})

let ws = null
let reconnectTimer = null
let toastTimer = null

const tabs = computed(() => {
  const nodesArr = Object.values(snapshot.value.nodes || {})
  const onlineCnt = nodesArr.filter(n => n.online).length
  const pendingCnt = (snapshot.value.pending_devices || []).length
  const alertCnt = snapshot.value.active_alerts_count || 0
  return [
    {
      id: 'rack',
      label: '機架總覽',
      badge: pendingCnt > 0 ? `+${pendingCnt} 待配對` : `${onlineCnt}/${nodesArr.length}`,
      badgeClass: pendingCnt > 0 ? 'bg-emerald-500 text-slate-950 font-bold' : 'bg-slate-800 text-sky-300'
    },
    { id: 'ai', label: '🤖 AI 應用市集' },
    {
      id: 'quant',
      label: '📈 OKX 量化模擬',
      badge: snapshot.value.quant_summary?.kill_switch_active ? '急停' : '模擬',
      badgeClass: snapshot.value.quant_summary?.kill_switch_active ? 'bg-rose-600 text-white font-bold' : 'bg-emerald-500/20 text-emerald-300'
    },
    { id: 'devstudio', label: '🛠️ AI 開發工廠' },
    { id: 'news', label: '🌍 國際新聞' },
    {
      id: 'energy',
      label: '⚡ 省電與告警',
      badge: alertCnt > 0 ? String(alertCnt) : '',
      badgeClass: 'bg-rose-600 text-white'
    },
    { id: 'netsec', label: '🛡️ 防火牆與網安' },
    { id: 'nas', label: 'PCIe NAS' },
    { id: 'ha', label: 'Home Assistant' },
    { id: 'settings', label: '⚙️ 設定與 OTA' }
  ]
})

function showToast(msg, type = 'info') {
  toast.msg = msg
  toast.type = type
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.msg = '' }, 3500)
}

async function checkBootState() {
  try {
    const st = await apiFetch('/api/setup/status')
    setupInfo.value = st
    rackName.value = st.rack_name || rackName.value
    if (!st.setup_completed) {
      bootState.value = 'onboarding'
      return
    }
    const me = await apiFetch('/api/auth/me')
    currentUser.value = me.user
    license.value = me.license || {}
    rackName.value = me.rack_name || rackName.value
    bootState.value = 'ready'
    await fetchSnapshot()
    connectWebSocket()
  } catch {
    bootState.value = 'login'
  }
}

async function handleAuthReady(res) {
  currentUser.value = res.user
  license.value = res.license || {}
  rackName.value = res.rack_name || rackName.value
  bootState.value = 'ready'
  await fetchSnapshot()
  connectWebSocket()
}

async function fetchSnapshot() {
  try {
    const data = await apiFetch('/api/status')
    snapshot.value = data
    if (data.license) license.value = data.license
    if (data.rack_name) rackName.value = data.rack_name
  } catch {}
}

function connectWebSocket() {
  if (ws) {
    try { ws.close() } catch {}
  }
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const tok = encodeURIComponent(getAuthToken() || '')
  ws = new WebSocket(`${proto}://${location.host}/ws/rack?token=${tok}`)
  ws.onopen = () => { wsConnected.value = true }
  ws.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data)
      snapshot.value = data
      if (data.license) license.value = data.license
    } catch {}
  }
  ws.onclose = () => {
    wsConnected.value = false
    if (bootState.value === 'ready') {
      clearTimeout(reconnectTimer)
      reconnectTimer = setTimeout(connectWebSocket, 3000)
    }
  }
}

async function logout() {
  await apiFetch('/api/auth/logout', { method: 'POST' }).catch(() => {})
  setAuthToken('')
  if (ws) {
    try { ws.close() } catch {}
  }
  bootState.value = 'login'
}

async function handleControl(devId, action, payload = {}) {
  try {
    await apiFetch(`/api/control/${devId}/${action}`, { method: 'POST', body: payload })
    showToast(`已對 ${devId} 執行 ${action}`)
    setTimeout(fetchSnapshot, 1000)
  } catch (e) {
    showToast(e.message, 'error')
  }
}

async function handleNightSleep() {
  nightLoading.value = true
  try {
    await apiFetch('/api/night-mode/sleep', { method: 'POST', body: {} })
    showToast('🌙 晚上模式已啟動，受控節點進入省電休眠')
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  } finally {
    nightLoading.value = false
  }
}

async function handleNightWake() {
  nightLoading.value = true
  try {
    await apiFetch('/api/night-mode/wake', { method: 'POST', body: {} })
    showToast('☀️ 已發送智慧喚醒指令 (WoL / 功耗恢復)')
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  } finally {
    nightLoading.value = false
  }
}

async function handleNightSettings(payload) {
  await apiFetch('/api/night-mode/settings', { method: 'POST', body: payload })
  showToast('已更新晚上模式休眠策略')
  await fetchSnapshot()
}

async function approveNode(devId) {
  try {
    await apiFetch(`/api/pairing/approve/${devId}`, { method: 'POST', body: {} })
    showToast(`✓ 已核准節點 ${devId} 並綁定安全金鑰`)
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  }
}

async function rejectNode(devId) {
  await apiFetch(`/api/pairing/reject/${devId}`, { method: 'POST' })
  await fetchSnapshot()
}

onUnauthorized(() => {
  if (bootState.value === 'ready') bootState.value = 'login'
})

onMounted(checkBootState)
onBeforeUnmount(() => {
  clearTimeout(reconnectTimer)
  if (ws) try { ws.close() } catch {}
})
</script>
