<template>
  <div v-if="device" class="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-2 sm:p-6">
    <div class="w-full max-w-5xl h-[82vh] bg-slate-950 border border-slate-700 rounded-2xl shadow-2xl flex flex-col overflow-hidden">
      <div class="px-4 py-3 bg-slate-900 border-b border-slate-800 flex items-center justify-between">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="w-2.5 h-2.5 rounded-full bg-emerald-400 led-pulse"></span>
          <span class="text-sm font-bold text-white truncate">{{ $t('Web SSH 加密終端 — {name}', { name: device.name }) }}</span>
          <span class="text-xs font-mono text-sky-400 hidden sm:inline">({{ device.ip }})</span>
        </div>
        <button @click="closeModal" class="px-3 py-1 rounded-lg bg-slate-800 hover:bg-rose-600 text-xs text-slate-200 transition">{{ $t('關閉 ✕') }}</button>
      </div>
      <div ref="termEl" class="terminal-container flex-1 bg-black overflow-hidden"></div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch, onBeforeUnmount, nextTick } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { getAuthToken } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()

const props = defineProps({
  device: { type: Object, default: null }
})
const emit = defineEmits(['close'])

const termEl = ref(null)
let term = null
let fitAddon = null
let ws = null

function cleanup() {
  if (ws) {
    try { ws.close() } catch {}
    ws = null
  }
  if (term) {
    try { term.dispose() } catch {}
    term = null
  }
  window.removeEventListener('resize', handleResize)
}

function handleResize() {
  if (fitAddon) {
    try { fitAddon.fit() } catch {}
  }
}

function closeModal() {
  cleanup()
  emit('close')
}

watch(() => props.device, async (dev) => {
  cleanup()
  if (!dev) return
  await nextTick()
  if (!termEl.value) return

  term = new Terminal({
    cursorBlink: true,
    fontSize: 13,
    fontFamily: 'Consolas, "Liberation Mono", Menlo, monospace',
    theme: { background: '#050811', foreground: '#e2e8f0' }
  })
  fitAddon = new FitAddon()
  term.loadAddon(fitAddon)
  term.open(termEl.value)
  fitAddon.fit()
  window.addEventListener('resize', handleResize)

  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const tok = encodeURIComponent(getAuthToken() || '')
  const url = `${proto}://${location.host}/ws/ssh/${encodeURIComponent(dev.id)}?cols=${term.cols}&rows=${term.rows}&token=${tok}`
  ws = new WebSocket(url)
  ws.onmessage = (ev) => term && term.write(ev.data)
  ws.onclose = () => term && term.writeln(`\r\n\x1b[33m${t('[連線已結束]')}\x1b[0m`)
  term.onData((data) => {
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(data)
  })
}, { immediate: true })

onBeforeUnmount(cleanup)
</script>
