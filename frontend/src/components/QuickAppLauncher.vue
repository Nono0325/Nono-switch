<template>
  <section class="rm-card p-5 space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <div class="text-[11px] font-mono uppercase tracking-[0.14em] rm-text-muted">Quick App Dock</div>
        <h2 class="text-sm font-semibold rm-text mt-0.5">{{ $t('🚀 全機櫃服務一鍵啟動器') }}</h2>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-[11px]">
        <button v-if="rustdeskKey" @click="copyRustdesk"
          class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border font-mono transition">
          {{ $t('🔑 複製 RustDesk 公鑰') }}
        </button>
        <button @click="$emit('navigate', 'nas')"
          class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border transition">
          {{ $t('🕰️ 時光機快照') }}
        </button>
        <button @click="$emit('navigate', 'energy')"
          class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border transition">
          {{ $t('💡 電費月報') }}
        </button>
      </div>
    </div>

    <div class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
      <template v-for="tile in tiles" :key="tile.id">
        <a v-if="tile.href" :href="tile.href" target="_blank" rel="noopener noreferrer"
          class="group rm-inset p-3 rounded-xl border border-rack-border hover:border-sky-500/50 transition flex flex-col justify-between gap-2 min-h-[92px]">
          <div class="flex items-start justify-between gap-1">
            <span class="text-xl leading-none group-hover:scale-110 transition">{{ tile.icon }}</span>
            <span v-if="tile.online !== undefined" class="w-2 h-2 rounded-full mt-0.5"
              :class="tile.online ? 'bg-emerald-500' : 'bg-zinc-500'"></span>
            <span v-else class="text-[10px] rm-text-muted">↗</span>
          </div>
          <div class="min-w-0">
            <div class="text-xs font-semibold rm-text truncate">{{ tile.title }}</div>
            <div class="text-[10px] rm-text-muted truncate">{{ tile.sub }}</div>
          </div>
        </a>

        <button v-else @click="$emit('navigate', tile.tab)"
          class="group text-left rm-inset p-3 rounded-xl border border-rack-border hover:border-sky-500/50 transition flex flex-col justify-between gap-2 min-h-[92px]">
          <div class="flex items-start justify-between gap-1 w-full">
            <span class="text-xl leading-none group-hover:scale-110 transition">{{ tile.icon }}</span>
            <span v-if="tile.badge" class="text-[10px] font-mono px-1.5 py-0.2 rounded bg-sky-500/15 text-sky-400 border border-sky-500/30">
              {{ tile.badge }}
            </span>
          </div>
          <div class="min-w-0 w-full">
            <div class="text-xs font-semibold rm-text truncate">{{ tile.title }}</div>
            <div class="text-[10px] rm-text-muted truncate">{{ tile.sub }}</div>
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

const { t } = useI18n()
const emit = defineEmits(['navigate', 'toast'])

const agBlockRate = ref(null)
const courseDocs = ref(0)
const appStatus = ref({})
const rustdeskKey = ref('')

const tiles = computed(() => [
  { id: 'nas_web', icon: '📁', title: 'Cloud NAS', sub: 'nas.nono.me.uk', href: 'https://nas.nono.me.uk' },
  { id: 'courses', icon: '🎓', title: t('課程講義秒查'), sub: t('PPT / PDF 秒搜'), tab: 'courses', badge: courseDocs.value > 0 ? String(courseDocs.value) : '' },
  { id: 'openwebui', icon: '💬', title: 'Open WebUI', sub: t('本地 AI 對話台'), tab: 'openwebui' },
  { id: 'models', icon: '🔥', title: t('模型雷達'), sub: t('一鍵拉取新模型'), tab: 'ai' },
  { id: 'memos', icon: '📝', title: t('Memos 筆記'), sub: 'notes.nono.me.uk', href: 'https://notes.nono.me.uk', online: appStatus.value.memos },
  { id: 'n8n', icon: '⚡', title: t('n8n 自動化'), sub: 'n8n.nono.me.uk', href: 'https://n8n.nono.me.uk', online: appStatus.value.n8n },
  { id: 'status', icon: '📊', title: t('狀態看板'), sub: 'status.nono.me.uk', href: 'https://status.nono.me.uk', online: appStatus.value.uptime_kuma },
  { id: 'adguard', icon: '🛡️', title: 'AdGuard DNS', sub: t('全屋去廣告防護'), tab: 'netsec', badge: agBlockRate.value !== null ? `${agBlockRate.value}%` : '' },
])

async function loadMeta() {
  try {
    const [ag, ka, cs] = await Promise.all([
      apiFetch('/api/v80/adguard/overview').catch(() => null),
      apiFetch('/api/v80/kali-apps/overview').catch(() => null),
      apiFetch('/api/v80/courses/overview').catch(() => null),
    ])
    if (ag && ag.online) agBlockRate.value = ag.block_rate_pct ?? 0
    if (cs) courseDocs.value = cs.total_docs || 0
    if (ka && Array.isArray(ka.apps)) {
      const m = {}
      for (const a of ka.apps) {
        m[a.id] = Boolean(a.online)
        if (a.id === 'rustdesk' && a.rustdesk_pubkey) {
          rustdeskKey.value = a.rustdesk_pubkey
        }
      }
      appStatus.value = m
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
