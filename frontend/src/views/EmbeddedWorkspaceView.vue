<template>
  <section
    :class="fullscreen
      ? 'fixed inset-0 z-50 bg-rack-dark flex flex-col'
      : 'rm-card overflow-hidden flex flex-col h-[calc(100vh-11.5rem)] min-h-[620px]'"
  >
    <div class="px-4 py-2.5 border-b border-rack-border bg-rack-panel/90 flex flex-wrap items-center justify-between gap-2 shrink-0">
      <div class="flex items-center gap-2.5 min-w-0">
        <span class="w-2 h-2 rounded-full bg-emerald-500 shrink-0"></span>
        <span class="text-xs font-semibold rm-text truncate">{{ titleLabel }}</span>
        <span class="hidden sm:inline-block text-[10px] font-mono px-2 py-0.5 rounded border border-rack-border rm-text-muted">
          {{ appMeta.host || '--' }}
        </span>
        <span class="hidden md:inline-block text-[10px] font-mono px-2 py-0.5 rounded border border-rack-border text-emerald-500">
          {{ useProxy ? $t('同源加密代理') : $t('區網高速直連') }}
        </span>
      </div>

      <div class="flex items-center gap-1.5 shrink-0">
        <button
          v-if="appId === 'openwebui' && !isHttps"
          type="button"
          @click="toggleProxyMode"
          class="px-2.5 py-1 rounded-md text-[11px] rm-btn-ghost transition"
        >
          {{ useProxy ? $t('切換區網直連') : $t('切換同源代理') }}
        </button>
        <button
          type="button"
          @click="reloadFrame"
          class="px-2.5 py-1 rounded-md text-[11px] rm-btn-ghost transition"
        >
          {{ $t('重新載入') }}
        </button>
        <button
          type="button"
          @click="fullscreen = !fullscreen"
          class="px-2.5 py-1 rounded-md text-[11px] rm-btn-primary transition"
        >
          {{ fullscreen ? $t('退出全螢幕') : $t('全螢幕工作區') }}
        </button>
      </div>
    </div>

    <div class="relative flex-1 bg-black/40 flex flex-col">
      <div
        v-if="loading"
        class="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2.5 bg-rack-dark/90 backdrop-blur-sm"
      >
        <div class="w-5 h-5 rounded-full border-2 border-zinc-500 border-t-transparent animate-spin"></div>
        <div class="text-xs rm-text-muted">{{ $t('正在載入工作台內嵌介面...') }}</div>
      </div>

      <iframe
        :key="frameKey"
        :src="frameSrc"
        :title="titleLabel"
        class="w-full flex-1 border-0 bg-rack-dark"
        allow="clipboard-read; clipboard-write; microphone"
        @load="loading = false"
      ></iframe>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useI18n } from '../i18n'

const { t } = useI18n()

const props = defineProps({
  appId: { type: String, required: true },
  embedConfig: { type: Object, default: () => ({}) }
})

const isHttps = typeof window !== 'undefined' && window.location.protocol === 'https:'
const manualProxyOverride = ref(null)
const loading = ref(true)
const fullscreen = ref(false)
const frameKey = ref(0)
const cacheBust = ref(Date.now())

const appMeta = computed(() => {
  const cfg = props.embedConfig || {}
  if (props.appId === 'openclaw') {
    return cfg.openclaw || { host: '192.168.50.229:18789', direct_url: 'http://192.168.50.229:18789/', proxy_url: '/embed/openclaw/#token=50915133', prefer_proxy: true }
  }
  return cfg.openwebui || { host: '192.168.50.229:3000', direct_url: 'http://192.168.50.229:3000/', proxy_url: '/embed/openwebui/', prefer_proxy: false }
})

const useProxy = computed(() => {
  if (props.appId === 'openclaw') return true
  if (isHttps) return true
  if (manualProxyOverride.value !== null) return manualProxyOverride.value
  return Boolean(appMeta.value.prefer_proxy)
})

const frameSrc = computed(() => {
  if (!useProxy.value) return appMeta.value.direct_url
  const raw = appMeta.value.proxy_url || (props.appId === 'openclaw' ? '/embed/openclaw/#token=50915133' : '/embed/openwebui/')
  const [basePart, hashPart] = raw.split('#')
  const sep = basePart.includes('?') ? '&' : '?'
  return `${basePart}${sep}_rm_v=${cacheBust.value}${hashPart ? '#' + hashPart : ''}`
})

const titleLabel = computed(() => {
  return props.appId === 'openclaw' ? t('OpenClaw 智慧代理工作台') : t('Open WebUI 邊緣對話台')
})

function toggleProxyMode() {
  manualProxyOverride.value = !useProxy.value
  loading.value = true
  cacheBust.value = Date.now()
  frameKey.value += 1
}

function reloadFrame() {
  loading.value = true
  cacheBust.value = Date.now()
  frameKey.value += 1
}

watch(frameSrc, () => {
  loading.value = true
})
</script>
