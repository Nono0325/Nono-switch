<template>
  <section class="space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-rack-border">
      <div class="flex items-center gap-2.5">
        <h2 class="text-sm font-semibold tracking-tight rm-text">{{ $t('全機櫃服務快速啟動') }}</h2>
        <span class="text-[11px] font-mono tabular-nums rm-text-muted">{{ tiles.length }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
        <button v-if="rustdeskKey" @click="copyRustdesk"
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md rm-btn-ghost font-mono">
          <EditorialIcon name="key" :size="13" />
          <span>{{ $t('複製 RustDesk 公鑰') }}</span>
        </button>
        <button @click="$emit('navigate', 'nas')"
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md rm-btn-ghost">
          <EditorialIcon name="clock" :size="13" />
          <span>{{ $t('時光機快照') }}</span>
        </button>
        <button @click="$emit('navigate', 'energy')"
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md rm-btn-ghost">
          <EditorialIcon name="zap" :size="13" />
          <span>{{ $t('電費月報') }}</span>
        </button>
        <button @click="toggleDock"
          class="inline-flex items-center gap-1 px-2.5 py-1 rounded-md rm-btn-ghost">
          <span>{{ dockCollapsed ? $t('展開') : $t('收合') }}</span>
          <EditorialIcon :name="dockCollapsed ? 'chevron-down' : 'chevron-up'" :size="13" />
        </button>
      </div>
    </div>

    <div v-if="!dockCollapsed" class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
      <template v-for="tile in tiles" :key="tile.id">
        <a v-if="tile.href" :href="tile.href" target="_blank" rel="noopener noreferrer"
          class="group bg-rack-panel border border-rack-border rounded-md p-3 hover:bg-rack-elevated transition-colors duration-150 flex flex-col justify-between gap-2.5 min-h-[84px]">
          <div class="flex items-start justify-between gap-1">
            <EditorialIcon :name="tile.iconName" :size="16" class="rm-text-secondary group-hover:rm-text transition-colors duration-150" />
            <span v-if="tile.online !== undefined" class="w-1.5 h-1.5 rounded-full mt-1"
              :class="tile.online ? 'bg-emerald-600' : 'bg-zinc-400'"></span>
            <EditorialIcon v-else name="arrow-up-right" :size="12" class="rm-text-muted" />
          </div>
          <div class="min-w-0">
            <div class="text-xs font-medium rm-text truncate">{{ tile.title }}</div>
            <div class="text-[11px] rm-text-muted truncate mt-0.5">{{ tile.sub }}</div>
          </div>
        </a>

        <button v-else @click="$emit('navigate', tile.tab)"
          class="group text-left bg-rack-panel border border-rack-border rounded-md p-3 hover:bg-rack-elevated transition-colors duration-150 flex flex-col justify-between gap-2.5 min-h-[84px]">
          <div class="flex items-start justify-between gap-1 w-full">
            <EditorialIcon :name="tile.iconName" :size="16" class="rm-text-secondary group-hover:rm-text transition-colors duration-150" />
            <span v-if="tile.badge" class="text-[10px] font-mono tabular-nums px-1.5 py-0.5 rounded border border-rack-border rm-text-secondary">
              {{ tile.badge }}
            </span>
          </div>
          <div class="min-w-0 w-full">
            <div class="text-xs font-medium rm-text truncate">{{ tile.title }}</div>
            <div class="text-[11px] rm-text-muted truncate mt-0.5">{{ tile.sub }}</div>
          </div>
        </button>
      </template>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import EditorialIcon from './EditorialIcon.vue'

const { t } = useI18n()
const props = defineProps({
  embedConfig: { type: Object, default: () => ({}) },
  enabledTabs: { type: Array, default: null }
})
const emit = defineEmits(['navigate', 'toast'])

function isTabEnabled(tabId) {
  if (!tabId) return true
  if (!Array.isArray(props.enabledTabs)) return true
  return props.enabledTabs.includes(tabId)
}

const agBlockRate = ref(null)
const courseDocs = ref(0)
const appStatus = ref({})
const appUrls = ref({})
const rustdeskKey = ref('')
const dockCollapsed = ref(localStorage.getItem('rm_quick_dock_collapsed') === '1')

function toggleDock() {
  dockCollapsed.value = !dockCollapsed.value
  try { localStorage.setItem('rm_quick_dock_collapsed', dockCollapsed.value ? '1' : '0') } catch {}
}

function resolveBaseDomain() {
  const cfgDom = props.embedConfig?.public_domain || ''
  if (cfgDom) return cfgDom.replace(/^https?:\/\//, '').replace(/\/.*$/, '')
  try {
    const h = window.location.hostname || ''
    if (!h || h === 'localhost' || /^\d+\.\d+\.\d+\.\d+$/.test(h) || h.includes(':')) return ''
    const parts = h.split('.')
    return parts.length >= 3 ? parts.slice(1).join('.') : h
  } catch {
    return ''
  }
}

const tiles = computed(() => {
  const dom = resolveBaseDomain()
  const subUrl = (sub, fallbackUrl) => {
    if (fallbackUrl) return fallbackUrl
    return dom ? `https://${sub}.${dom}` : ''
  }
  const nasHref = subUrl('nas', appUrls.value.nas)
  const memosHref = subUrl('notes', appUrls.value.memos)
  const n8nHref = subUrl('n8n', appUrls.value.n8n)
  const statusHref = subUrl('status', appUrls.value.uptime_kuma)
  const all = [
    nasHref
      ? { id: 'nas_web', iconName: 'folder', title: 'Cloud NAS', sub: nasHref.replace(/^https?:\/\//, ''), href: nasHref, tabReq: 'nas' }
      : { id: 'nas_web', iconName: 'folder', title: 'Cloud NAS', sub: t('NAS 與時光機'), tab: 'nas', tabReq: 'nas' },
    { id: 'courses', iconName: 'courses', title: t('課程講義秒查'), sub: t('PPT / PDF 秒搜'), tab: 'courses', tabReq: 'courses', badge: courseDocs.value > 0 ? String(courseDocs.value) : '' },
    { id: 'openwebui', iconName: 'openwebui', title: 'Open WebUI', sub: t('本地 AI 對話台'), tab: 'openwebui', tabReq: 'openwebui' },
    { id: 'models', iconName: 'ai', title: t('模型雷達'), sub: t('一鍵拉取新模型'), tab: 'ai', tabReq: 'ai' },
    memosHref
      ? { id: 'memos', iconName: 'file-text', title: t('Memos 筆記'), sub: memosHref.replace(/^https?:\/\//, ''), href: memosHref, tabReq: 'docker', online: appStatus.value.memos }
      : { id: 'memos', iconName: 'file-text', title: t('Memos 筆記'), sub: t('私有雲筆記'), tab: 'docker', tabReq: 'docker', online: appStatus.value.memos },
    n8nHref
      ? { id: 'n8n', iconName: 'zap', title: t('n8n 自動化'), sub: n8nHref.replace(/^https?:\/\//, ''), href: n8nHref, tabReq: 'docker', online: appStatus.value.n8n }
      : { id: 'n8n', iconName: 'zap', title: t('n8n 自動化'), sub: t('工作流引擎'), tab: 'docker', tabReq: 'docker', online: appStatus.value.n8n },
    statusHref
      ? { id: 'status', iconName: 'bar-chart', title: t('狀態看板'), sub: statusHref.replace(/^https?:\/\//, ''), href: statusHref, tabReq: 'docker', online: appStatus.value.uptime_kuma }
      : { id: 'status', iconName: 'bar-chart', title: t('狀態看板'), sub: t('服務監控'), tab: 'docker', tabReq: 'docker', online: appStatus.value.uptime_kuma },
    { id: 'adguard', iconName: 'netsec', title: 'AdGuard DNS', sub: t('全屋去廣告防護'), tab: 'netsec', tabReq: 'netsec', badge: agBlockRate.value !== null ? `${agBlockRate.value}%` : '' },
  ]
  return all.filter(item => isTabEnabled(item.tabReq || item.tab))
})

async function loadMeta() {
  try {
    const reqs = [
      apiFetch('/api/v80/adguard/overview').catch(() => null),
      isTabEnabled('docker') ? apiFetch('/api/v80/kali-apps/overview').catch(() => null) : Promise.resolve(null),
      isTabEnabled('courses') ? apiFetch('/api/v80/courses/overview').catch(() => null) : Promise.resolve(null),
    ]
    const [ag, ka, cs] = await Promise.all(reqs)
    if (ag && ag.online) agBlockRate.value = ag.block_rate_pct ?? 0
    if (cs) courseDocs.value = cs.total_docs || 0
    if (ka && Array.isArray(ka.apps)) {
      const m = {}
      const u = {}
      for (const a of ka.apps) {
        m[a.id] = Boolean(a.online)
        if (a.url) u[a.id] = a.url
        if (a.id === 'rustdesk' && a.rustdesk_pubkey) {
          rustdeskKey.value = a.rustdesk_pubkey
        }
      }
      appStatus.value = m
      appUrls.value = u
    }
  } catch {}
}

async function copyRustdesk() {
  try {
    await navigator.clipboard.writeText(rustdeskKey.value)
    emit('toast', t('已複製 RustDesk 公鑰至剪貼簿'))
  } catch {
    emit('toast', rustdeskKey.value)
  }
}

onMounted(() => loadMeta())
</script>
