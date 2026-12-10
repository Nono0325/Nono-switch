<template>
  <div class="min-h-screen flex flex-col bg-rack-dark rm-text transition-colors duration-200">
    <!-- 載入中畫面 -->
    <div v-if="bootState === 'loading'" class="min-h-screen flex flex-col items-center justify-center gap-3">
      <div class="w-5 h-5 rounded-full border-2 border-zinc-500 border-t-transparent animate-spin"></div>
      <div class="text-xs tracking-wide rm-text-muted">{{ $t('正在載入 Rack Master v6.1...') }}</div>
    </div>

    <!-- 首次開機設定精靈 -->
    <OnboardingWizard v-else-if="bootState === 'onboarding'" @completed="handleAuthReady" @open-legal="legalModalOpen = true" />

    <!-- 管理員安全登入頁 -->
    <LoginView v-else-if="bootState === 'login'" :setup-info="setupInfo" @logged-in="handleAuthReady" @open-legal="legalModalOpen = true" />

    <!-- 極簡主義主控介面 (5 大清晰領域 + 髮絲次導航 + 黑白主題切換) -->
    <template v-else>
      <header class="sticky top-0 z-40 bg-rack-dark/90 backdrop-blur-md border-b border-rack-border">
        <div class="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
          <!-- 左側：極簡品牌識別 -->
          <div class="flex items-center gap-2 min-w-0 overflow-hidden shrink">
            <button @click="selectDomain('overview')" class="flex items-center gap-2 text-left group shrink-0">
              <span class="w-2.5 h-2.5 rounded-sm bg-current opacity-90 transition group-hover:scale-110"></span>
              <span class="text-sm font-semibold tracking-tight rm-text whitespace-nowrap">RACK MASTER</span>
            </button>
            <span class="hidden 2xl:inline-block text-xs rm-text-muted shrink-0">/</span>
            <span class="hidden 2xl:inline-block text-xs rm-text-secondary truncate max-w-[130px]">{{ rackName }}</span>
            <span class="hidden xl:inline-block text-[10px] font-mono px-1.5 py-0.5 rounded border border-rack-border rm-text-muted shrink-0">
              v{{ appVersion }}
            </span>
            <span v-if="currentUser?.role && currentUser.role !== 'admin'"
              class="hidden xl:inline-block text-[10px] font-mono px-1.5 py-0.5 rounded border border-amber-500/40 text-amber-400 shrink-0 uppercase">
              {{ currentUser.role }}
            </span>
          </div>

          <!-- 中央：精簡 5 大領域導航 (零溢出、零雜訊、懸停即預載入按需區塊) -->
          <nav class="hidden lg:flex items-center gap-0.5 shrink-0">
            <button v-for="d in domains" :key="d.id" @click="selectDomain(d.id)" @mouseenter="prefetchDomain(d.id)"
              class="relative px-2.5 py-1.5 rounded-lg text-xs font-medium transition flex items-center gap-1.5 whitespace-nowrap"
              :class="activeDomain === d.id
                ? 'bg-rack-elevated rm-text'
                : 'rm-text-secondary hover:rm-text'">
              <span>{{ d.label }}</span>
              <span v-if="d.dot" class="w-1.5 h-1.5 rounded-full" :class="d.dot"></span>
              <span v-if="d.badge" class="text-[10px] font-mono tabular-nums px-1.5 py-0.2 rounded border border-rack-border rm-text-secondary">
                {{ d.badge }}
              </span>
            </button>
          </nav>

          <!-- 右側：精煉系統工具列 (⌘K 快捷指令 / 夜間狀態 / 語言 / 主題 / 即時連線 / 登出) -->
          <div class="flex items-center gap-1.5 shrink-0">
            <button @click="cmdPaletteOpen = true"
              class="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-rack-border text-[11px] font-mono rm-btn-ghost transition whitespace-nowrap"
              :title="$t('開啟全域快捷指令列 (Ctrl+K)')">
              <span>{{ $t('搜尋') }}</span>
              <span class="text-[10px] opacity-70">⌘K</span>
            </button>

            <button @click="snapshot.night_mode?.active ? handleNightWake() : handleNightSleep()"
              :disabled="nightLoading"
              class="px-2.5 py-1.5 rounded-lg border border-rack-border text-[11px] font-medium transition whitespace-nowrap flex items-center gap-1.5 rm-btn-ghost">
              <span class="w-1.5 h-1.5 rounded-full" :class="snapshot.night_mode?.active ? 'bg-indigo-400' : 'bg-emerald-500'"></span>
              <span>{{ snapshot.night_mode?.active ? $t('喚醒機櫃') : $t('夜間模式') }}</span>
            </button>

            <LanguageSwitcher />

            <button @click="toggleTheme"
              class="px-2.5 py-1.5 rounded-lg border border-rack-border text-[11px] font-medium transition rm-btn-ghost whitespace-nowrap"
              :title="theme === 'dark' ? $t('切換至瑞士極簡白') : $t('切換至極簡曜石黑')">
              {{ theme === 'dark' ? $t('亮色') : $t('暗色') }}
            </button>

            <span class="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-rack-border text-[11px] rm-text-secondary tabular-nums">
              <span class="w-1.5 h-1.5 rounded-full" :class="wsConnected ? 'bg-emerald-500 led-pulse' : 'bg-amber-500'"></span>
              <span>{{ wsConnected ? $t('即時') : $t('輪詢') }}</span>
            </span>

            <!-- 全域自動刷新控制列（預設每 15 秒智慧刷新，切換分頁或輸入表單時自動暫停） -->
            <div class="hidden md:inline-flex items-center rounded-lg border border-rack-border bg-rack-panel/70 text-[11px] font-mono overflow-hidden">
              <button @click="triggerAutoRefresh(true)"
                class="px-2 py-1.5 rm-btn-ghost transition flex items-center gap-1"
                :title="$t('立即刷新') + (lastRefreshLabel ? ' · ' + lastRefreshLabel : '')">
                <span class="inline-block" :class="refreshSpinning ? 'animate-spin' : ''">↻</span>
              </button>
              <select v-model.number="autoRefreshSec"
                :title="$t('自動刷新頻率')"
                class="bg-transparent border-l border-rack-border pl-1.5 pr-1 py-1.5 text-[11px] rm-text-secondary outline-none cursor-pointer">
                <option :value="10">10s</option>
                <option :value="15">15s</option>
                <option :value="30">30s</option>
                <option :value="60">60s</option>
                <option :value="0">{{ $t('關閉') }}</option>
              </select>
            </div>

            <button @click="logout"
              class="px-2.5 py-1.5 rounded-lg border border-rack-border text-[11px] rm-btn-ghost transition whitespace-nowrap">
              {{ $t('登出') }}
            </button>
          </div>
        </div>

        <!-- 行動與平板端：精簡 5 大領域橫向列 -->
        <div class="lg:hidden border-t border-rack-border px-4 py-2 flex items-center gap-1 overflow-x-auto no-scrollbar">
          <button v-for="d in domains" :key="d.id" @click="selectDomain(d.id)"
            class="px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap transition flex items-center gap-1.5"
            :class="activeDomain === d.id ? 'bg-rack-elevated rm-text' : 'rm-text-secondary'">
            <span>{{ d.label }}</span>
            <span v-if="d.dot" class="w-1.5 h-1.5 rounded-full" :class="d.dot"></span>
          </button>
        </div>

        <!-- 次級髮絲導航 (僅在擁有多個子視圖的領域顯示：工作台 / 安全與設施) -->
        <div v-if="currentSubTabs.length > 1" class="border-t border-rack-border bg-rack-panel/60">
          <div class="max-w-7xl mx-auto px-4 sm:px-8 flex items-center gap-6 overflow-x-auto no-scrollbar">
            <button v-for="sub in currentSubTabs" :key="sub.id" @click="currentTab = sub.id" @mouseenter="prefetchTab(sub.id)"
              class="py-2.5 text-xs font-medium whitespace-nowrap border-b-2 transition -mb-px flex items-center gap-1.5"
              :class="currentTab === sub.id
                ? 'border-current rm-text'
                : 'border-transparent rm-text-muted hover:rm-text'">
              <span>{{ sub.label }}</span>
              <span v-if="sub.badge" class="text-[10px] font-mono tabular-nums px-1.5 py-0.2 rounded bg-rose-500/15 text-rose-500">
                {{ sub.badge }}
              </span>
            </button>
          </div>
        </div>
      </header>

      <!-- 主內容容器：加大留白與呼吸感 -->
      <main class="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-8 py-8">
        <!-- 首次法律與免責聲明確認橫幅（已同意後自動隱藏） -->
        <div v-if="legalStatus && legalStatus.accepted === false"
          class="mb-6 rm-card px-5 py-3.5 border-amber-500/40 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div class="text-xs rm-text-secondary leading-relaxed">
            <strong class="rm-text">{{ $t('使用者聲明與風險告知：') }}</strong>
            {{ $t('本平台僅供自建機櫃管理、研究與模擬盤演練（不構成投資建議）；首次使用請檢閱並同意《免責聲明與 MIT 授權條款》。') }}
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button @click="legalModalOpen = true" class="px-3 py-1.5 rounded-lg text-xs rm-btn-ghost transition">{{ $t('檢閱完整條款') }}</button>
            <button @click="acceptLegalNotice" :disabled="legalAccepting" class="px-3.5 py-1.5 rounded-lg text-xs font-medium rm-btn-primary transition">
              {{ legalAccepting ? $t('記錄中...') : $t('我已閱讀並同意') }}
            </button>
          </div>
        </div>

        <RackOverviewView v-if="currentTab === 'rack'"
          :nodes="snapshot.nodes"
          :racks="snapshot.racks"
          :pending-devices="snapshot.pending_devices"
          :night-mode="snapshot.night_mode"
          :night-loading="nightLoading"
          :energy-live="snapshot.energy_live"
          :license="license"
          :workloads="snapshot.workloads"
          :compute-queue="snapshot.compute_queue"
          :quant-summary="snapshot.quant_summary"
          :active-alerts-count="snapshot.active_alerts_count"
          @control="handleControl"
          @open-ssh="sshTarget = $event"
          @night-sleep="handleNightSleep"
          @night-wake="handleNightWake"
          @night-settings="handleNightSettings"
          @approve-node="approveNode"
          @reject-node="rejectNode"
          @navigate="navigateToTab"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <PrivacyAIConsoleView v-else-if="currentTab === 'privacy_ai'"
          @toast="showToast"
        />

        <AIMarketplaceView v-else-if="currentTab === 'ai'"
          :nodes="snapshot.nodes"
          @navigate="navigateToTab"
          @toast="showToast"
        />

        <QuantTradingView v-else-if="currentTab === 'quant'"
          @navigate="navigateToTab"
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

        <DockerFleetView v-else-if="currentTab === 'docker'"
          @toast="showToast"
        />

        <NewsCenterView v-else-if="currentTab === 'news'"
          @navigate="navigateToTab"
          @toast="showToast"
        />

        <CourseHubView v-else-if="currentTab === 'courses'"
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
          :current-user="currentUser"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <!-- 工作台同源內嵌 Open WebUI / OpenClaw（保活 v-show，切換分頁不中斷 AI 對話與連線） -->
        <EmbeddedWorkspaceView
          v-if="mountedEmbeds.openwebui"
          v-show="currentTab === 'openwebui'"
          app-id="openwebui"
          :embed-config="embedConfig"
        />
        <EmbeddedWorkspaceView
          v-if="mountedEmbeds.openclaw"
          v-show="currentTab === 'openclaw'"
          app-id="openclaw"
          :embed-config="embedConfig"
        />
      </main>

      <!-- 極簡法律與免責頁尾 -->
      <footer class="border-t border-rack-border bg-rack-dark/80 mt-6">
        <div class="max-w-7xl mx-auto px-4 sm:px-8 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-[11px] rm-text-muted">
          <span>{{ $t('Rack Master v6.1 · MIT License · 僅供研究、模擬演練與自有合法設備管理，不構成任何投資建議') }}</span>
          <div class="flex items-center gap-3">
            <span v-if="legalStatus?.accepted" class="font-mono">{{ $t('已同意條款 v{version}', { version: legalStatus.version }) }}</span>
            <button @click="legalModalOpen = true" class="underline underline-offset-4 hover:rm-text transition">
              {{ $t('免責聲明與使用者同意書') }}
            </button>
          </div>
        </div>
      </footer>

      <WebSshModal v-if="sshTarget" :device="sshTarget" @close="sshTarget = null" />
      <CommandPalette
        :open="cmdPaletteOpen"
        :nodes="snapshot.nodes"
        :ha="snapshot.homeassistant"
        :night-active="Boolean(snapshot.night_mode?.active)"
        :theme="theme"
        @close="cmdPaletteOpen = false"
        @navigate="navigateToTab"
        @open-ssh="sshTarget = $event"
        @night-sleep="handleNightSleep"
        @night-wake="handleNightWake"
        @toggle-theme="toggleTheme"
        @ha-toggle="handleHaToggleFromPalette"
      />
    </template>

    <!-- 全站法律免責與同意書視窗 (登入前後皆可查閱) -->
    <LegalNoticeModal
      :open="legalModalOpen"
      :legal-status="legalStatus"
      :can-accept="bootState === 'ready'"
      :accepting="legalAccepting"
      @close="legalModalOpen = false"
      @accept="acceptLegalNotice"
    />

    <!-- 極簡右下角通知 Toast -->
    <div v-if="toast.msg"
      class="fixed bottom-6 right-6 z-50 px-4 py-2.5 rounded-xl border shadow-xl text-xs font-medium transition backdrop-blur-md"
      :class="toast.type === 'error'
        ? 'bg-rose-950/90 border-rose-500/50 text-rose-200'
        : 'bg-rack-panel/95 border-rack-border rm-text'">
      {{ toast.msg }}
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, defineAsyncComponent, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch, setAuthToken, getAuthToken, onUnauthorized } from './api'
import { useI18n } from './i18n'
import LanguageSwitcher from './components/LanguageSwitcher.vue'
import LoginView from './components/LoginView.vue'
import CommandPalette from './components/CommandPalette.vue'
import LegalNoticeModal from './components/LegalNoticeModal.vue'
import RackOverviewView from './views/RackOverviewView.vue'

// P0-2: 路由與重量級元件非同步按需載入 (Vite Code-Splitting + 懸停預載入)
const TAB_LOADERS = {
  privacy_ai: () => import('./views/PrivacyAIConsoleView.vue'),
  ai: () => import('./views/AIMarketplaceView.vue'),
  quant: () => import('./views/QuantTradingView.vue'),
  devstudio: () => import('./views/DevStudioView.vue'),
  energy: () => import('./views/EnergyAlertsView.vue'),
  netsec: () => import('./views/FirewallView.vue'),
  docker: () => import('./views/DockerFleetView.vue'),
  news: () => import('./views/NewsCenterView.vue'),
  courses: () => import('./views/CourseHubView.vue'),
  nas: () => import('./views/IntegrationsView.vue'),
  ha: () => import('./views/IntegrationsView.vue'),
  settings: () => import('./views/SettingsOtaView.vue'),
  openwebui: () => import('./views/EmbeddedWorkspaceView.vue'),
  openclaw: () => import('./views/EmbeddedWorkspaceView.vue')
}
const _prefetched = new Set()
function prefetchTab(tabId) {
  if (!tabId || _prefetched.has(tabId) || !TAB_LOADERS[tabId]) return
  _prefetched.add(tabId)
  TAB_LOADERS[tabId]().catch(() => {})
}
function prefetchDomain(domainId) {
  const subs = DOMAIN_SUBTABS[domainId] || []
  if (subs[0]) prefetchTab(subs[0].id)
}

const OnboardingWizard = defineAsyncComponent(() => import('./components/OnboardingWizard.vue'))
const WebSshModal = defineAsyncComponent(() => import('./components/WebSshModal.vue'))
const PrivacyAIConsoleView = defineAsyncComponent(TAB_LOADERS.privacy_ai)
const AIMarketplaceView = defineAsyncComponent(TAB_LOADERS.ai)
const QuantTradingView = defineAsyncComponent(TAB_LOADERS.quant)
const DevStudioView = defineAsyncComponent(TAB_LOADERS.devstudio)
const EnergyAlertsView = defineAsyncComponent(TAB_LOADERS.energy)
const FirewallView = defineAsyncComponent(TAB_LOADERS.netsec)
const DockerFleetView = defineAsyncComponent(TAB_LOADERS.docker)
const NewsCenterView = defineAsyncComponent(TAB_LOADERS.news)
const CourseHubView = defineAsyncComponent(TAB_LOADERS.courses)
const IntegrationsView = defineAsyncComponent(TAB_LOADERS.nas)
const SettingsOtaView = defineAsyncComponent(TAB_LOADERS.settings)
const EmbeddedWorkspaceView = defineAsyncComponent(TAB_LOADERS.openwebui)

const { t, td } = useI18n()
const bootState = ref('loading')
const setupInfo = ref({})
const currentUser = ref(null)
const license = ref({})
const rackName = ref('Rack Master 智慧機櫃')
const appVersion = ref('6.1')
const currentTab = ref('rack')
const wsConnected = ref(false)
const nightLoading = ref(false)
const sshTarget = ref(null)
const cmdPaletteOpen = ref(false)
const legalModalOpen = ref(false)
const legalAccepting = ref(false)
const legalStatus = ref({ version: '1.0', accepted: true, accepted_at: '' })
const embedConfig = ref({})
const mountedEmbeds = reactive({ openwebui: false, openclaw: false })
const toast = reactive({ msg: '', type: 'info' })

watch(currentTab, (tab) => {
  if (tab === 'openwebui') mountedEmbeds.openwebui = true
  if (tab === 'openclaw') mountedEmbeds.openclaw = true
})

// 主題切換：預設 Obsidian Minimal Dark，支援一鍵切換 Swiss Minimal Light
const theme = ref(localStorage.getItem('rm_theme') === 'light' ? 'light' : 'dark')
function applyTheme(t) {
  theme.value = t
  document.documentElement.setAttribute('data-theme', t)
  if (t === 'dark') {
    document.documentElement.classList.add('dark')
  } else {
    document.documentElement.classList.remove('dark')
  }
  try { localStorage.setItem('rm_theme', t) } catch {}
}
function toggleTheme() {
  applyTheme(theme.value === 'dark' ? 'light' : 'dark')
}
applyTheme(theme.value)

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
  workloads: { total_projects: 0, running_projects: 0, active_tasks: [], by_node: {} },
  compute_queue: { busy: false, queued_count: 0 },
  quant_summary: {},
  active_alerts_count: 0
})

let ws = null
let reconnectTimer = null
let toastTimer = null
let autoRefreshTimer = null
let lastAlertCount = -1

const savedRefresh = Number(localStorage.getItem('rm_auto_refresh_sec'))
const autoRefreshSec = ref([0, 10, 15, 30, 60].includes(savedRefresh) && localStorage.getItem('rm_auto_refresh_sec') !== null ? savedRefresh : 15)
const refreshSpinning = ref(false)
const lastRefreshLabel = ref('')

function _isUserTyping() {
  const el = document.activeElement
  if (!el) return false
  const tag = (el.tagName || '').toUpperCase()
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

function triggerAutoRefresh(manual = false) {
  if (bootState.value !== 'ready') return
  if (!manual && (document.visibilityState !== 'visible' || _isUserTyping())) return
  refreshSpinning.value = true
  lastRefreshLabel.value = new Date().toLocaleTimeString('zh-TW', { hour12: false })
  fetchSnapshot()
  window.dispatchEvent(new CustomEvent('rm:auto-refresh', { detail: { manual, ts: Date.now() } }))
  setTimeout(() => { refreshSpinning.value = false }, 450)
}

function restartAutoRefreshTimer() {
  clearInterval(autoRefreshTimer)
  autoRefreshTimer = null
  const sec = Number(autoRefreshSec.value || 0)
  if (sec > 0 && bootState.value === 'ready') {
    autoRefreshTimer = setInterval(() => triggerAutoRefresh(false), sec * 1000)
  }
}

watch(autoRefreshSec, (val) => {
  localStorage.setItem('rm_auto_refresh_sec', String(val))
  restartAutoRefreshTimer()
})

watch(bootState, (st) => {
  if (st === 'ready') restartAutoRefreshTimer()
  else {
    clearInterval(autoRefreshTimer)
    autoRefreshTimer = null
  }
})

function onVisibilityChange() {
  if (document.visibilityState === 'visible' && bootState.value === 'ready' && Number(autoRefreshSec.value || 0) > 0) {
    triggerAutoRefresh(false)
  }
}

// 5 大精簡領域對映表
const DOMAIN_SUBTABS = {
  overview: [{ id: 'rack', label: '機架與專案總覽' }],
  workspace: [
    { id: 'privacy_ai', label: '隱私 AI 實戰' },
    { id: 'openwebui', label: 'Open WebUI 對話' },
    { id: 'openclaw', label: 'OpenClaw 代理' },
    { id: 'devstudio', label: 'AI 開發工廠' },
    { id: 'ai', label: '邊緣 AI 市集' },
    { id: 'courses', label: '🎓 課程講義秒查' },
    { id: 'news', label: '每日國際新聞' }
  ],
  finance: [{ id: 'quant', label: 'OKX 量化模擬' }],
  infrastructure: [
    { id: 'netsec', label: '防火牆與網安' },
    { id: 'docker', label: 'Docker 容器' },
    { id: 'energy', label: '省電與告警' },
    { id: 'nas', label: 'PCIe NAS' },
    { id: 'ha', label: '智慧家庭 HA' }
  ],
  system: [{ id: 'settings', label: '系統設定與 OTA' }]
}

const TAB_TO_DOMAIN = {
  rack: 'overview',
  overview: 'overview',
  privacy_ai: 'workspace',
  openwebui: 'workspace',
  openclaw: 'workspace',
  devstudio: 'workspace',
  ai: 'workspace',
  courses: 'workspace',
  news: 'workspace',
  quant: 'finance',
  netsec: 'infrastructure',
  firewall: 'infrastructure',
  docker: 'infrastructure',
  energy: 'infrastructure',
  nas: 'infrastructure',
  ha: 'infrastructure',
  settings: 'system'
}

const activeDomain = computed(() => TAB_TO_DOMAIN[currentTab.value] || 'overview')

const domains = computed(() => {
  const nodesArr = Object.values(snapshot.value.nodes || {})
  const permNodes = nodesArr.filter(n => !n.ephemeral && !n.ephemeral_hint)
  const permOnline = permNodes.filter(n => n.online).length
  const ephOnline = nodesArr.some(n => (n.ephemeral || n.ephemeral_hint) && n.online)
  const pendingCnt = (snapshot.value.pending_devices || []).length
  const alertCnt = snapshot.value.active_alerts_count || 0
  const cqBusy = Boolean(snapshot.value.compute_queue?.busy)
  const ksActive = Boolean(snapshot.value.quant_summary?.kill_switch_active)

  const nodeBadge = pendingCnt > 0
    ? `+${pendingCnt}`
    : (permNodes.length ? `${permOnline}/${permNodes.length}${ephOnline ? ' ⚡PC' : ''}` : '')

  return [
    {
      id: 'overview',
      label: t('總覽'),
      badge: nodeBadge,
      dot: pendingCnt > 0 ? 'bg-emerald-500 led-pulse' : ''
    },
    {
      id: 'workspace',
      label: t('工作台'),
      dot: cqBusy ? 'bg-blue-500 led-pulse' : ''
    },
    {
      id: 'finance',
      label: t('量化金融'),
      dot: ksActive ? 'bg-rose-500 led-pulse' : 'bg-emerald-500'
    },
    {
      id: 'infrastructure',
      label: t('安全與設施'),
      badge: alertCnt > 0 ? String(alertCnt) : '',
      dot: alertCnt > 0 ? 'bg-amber-500' : ''
    },
    {
      id: 'system',
      label: t('系統')
    }
  ]
})

const currentSubTabs = computed(() => {
  const list = DOMAIN_SUBTABS[activeDomain.value] || []
  const alertCnt = snapshot.value.active_alerts_count || 0
  return list.map(item => ({
    ...item,
    label: t(item.label),
    badge: item.id === 'energy' && alertCnt > 0 ? String(alertCnt) : ''
  }))
})

function selectDomain(domainId) {
  const subs = DOMAIN_SUBTABS[domainId] || []
  if (subs.length && !subs.some(s => s.id === currentTab.value)) {
    currentTab.value = subs[0].id
  }
}

function navigateToTab(target) {
  const mapAlias = {
    overview: 'rack',
    privacy_ai: 'privacy_ai',
    openwebui: 'openwebui',
    open_webui: 'openwebui',
    openclaw: 'openclaw',
    firewall: 'netsec',
    quant: 'quant',
    devstudio: 'devstudio',
    ai: 'ai',
    news: 'news',
    docker: 'docker',
    energy: 'energy',
    nas: 'nas',
    ha: 'ha',
    settings: 'settings'
  }
  currentTab.value = mapAlias[target] || 'rack'
}

function showToast(msg, type = 'info') {
  toast.msg = td(msg)
  toast.type = type
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.msg = '' }, 3500)
}

async function checkBootState() {
  try {
    apiFetch('/api/health').then(h => { if (h?.version) appVersion.value = String(h.version).replace(/\.0$/, '') }).catch(() => {})
    const st = await apiFetch('/api/setup/status')
    setupInfo.value = st
    rackName.value = st.rack_name || rackName.value
    legalStatus.value = {
      version: st.legal_version || '1.0',
      accepted: Boolean(st.legal_accepted),
      accepted_at: st.legal_accepted_at || ''
    }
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
    apiFetch('/api/workspace/embed-config').then(cfg => { embedConfig.value = cfg || {} }).catch(() => {})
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
  apiFetch('/api/workspace/embed-config').then(cfg => { embedConfig.value = cfg || {} }).catch(() => {})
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
  ws = new WebSocket(`${proto}://${location.host}/ws/rack`)
  ws.onopen = () => { wsConnected.value = true }
  ws.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data)
      const nextAlerts = Number(data.active_alerts_count || 0)
      if (
        lastAlertCount >= 0 &&
        nextAlerts > lastAlertCount &&
        typeof Notification !== 'undefined' &&
        Notification.permission === 'granted' &&
        localStorage.getItem('rm_browser_notify') !== '0'
      ) {
        try {
          new Notification('Rack Master', {
            body: t('偵測到新機櫃告警（目前未讀 {count} 則），請前往省電與告警頁檢視。', { count: nextAlerts })
          })
        } catch {}
      }
      lastAlertCount = nextAlerts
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
    showToast(t('已對 {devId} 執行 {action}', { devId, action }))
    setTimeout(fetchSnapshot, 1000)
  } catch (e) {
    showToast(e.message, 'error')
  }
}

async function handleNightSleep() {
  nightLoading.value = true
  try {
    await apiFetch('/api/night-mode/sleep', { method: 'POST', body: {} })
    showToast(t('夜間模式已啟動，受控節點進入省電休眠'))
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
    showToast(t('已發送智慧喚醒指令'))
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  } finally {
    nightLoading.value = false
  }
}

async function handleNightSettings(payload) {
  await apiFetch('/api/night-mode/settings', { method: 'POST', body: payload })
  showToast(t('已更新夜間模式休眠策略'))
  await fetchSnapshot()
}

async function approveNode(devId) {
  try {
    await apiFetch(`/api/pairing/approve/${devId}`, { method: 'POST', body: {} })
    showToast(t('已核准節點 {devId} 並綁定安全金鑰', { devId }))
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  }
}

async function rejectNode(devId) {
  await apiFetch(`/api/pairing/reject/${devId}`, { method: 'POST', body: {} })
  await fetchSnapshot()
}

async function acceptLegalNotice() {
  legalAccepting.value = true
  try {
    const res = await apiFetch('/api/legal/accept', { method: 'POST', body: {} })
    legalStatus.value = {
      version: res.version || '1.0',
      accepted: true,
      accepted_at: res.accepted_at || ''
    }
    legalModalOpen.value = false
    showToast(t('已記錄您同意《法律聲明與免責條款》'))
  } catch (e) {
    showToast(e.message, 'error')
  } finally {
    legalAccepting.value = false
  }
}

async function handleHaToggleFromPalette(entityId, state) {
  try {
    await apiFetch('/api/ha/toggle', { method: 'POST', body: { entity_id: entityId, state } })
    showToast(t('已觸發 {entityId}', { entityId }))
    setTimeout(fetchSnapshot, 600)
  } catch (e) {
    showToast(e.message, 'error')
  }
}

function onGlobalKeydown(ev) {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') {
    ev.preventDefault()
    if (bootState.value === 'ready') {
      cmdPaletteOpen.value = !cmdPaletteOpen.value
    }
  }
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKeydown)
  document.addEventListener('visibilitychange', onVisibilityChange)
  onUnauthorized(() => {
    if (bootState.value === 'ready') bootState.value = 'login'
  })
  checkBootState()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  clearTimeout(reconnectTimer)
  clearInterval(autoRefreshTimer)
  if (ws) {
    try { ws.close() } catch {}
  }
})
</script>
