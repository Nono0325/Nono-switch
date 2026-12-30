<template>
  <div v-if="open" class="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4" @click.self="$emit('close')">
    <div class="w-full max-w-2xl bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4 text-[#111827]">
      <div class="flex items-center justify-between pb-3 border-b border-[#E5E7EB]">
        <div>
          <h3 class="text-sm font-semibold tracking-tight">{{ $t('機櫃戰力卡片匯出') }}</h3>
          <p class="text-xs text-[#6B7280] mt-0.5">{{ $t('自動隱藏所有內網 IP 與私密憑證，可安全分享至社群或履歷。') }}</p>
        </div>
        <button type="button" @click="$emit('close')" class="px-2.5 py-1 text-xs rounded border border-[#E5E7EB] hover:bg-[#F3F4F6]">
          {{ $t('關閉') }}
        </button>
      </div>

      <div class="border border-[#E5E7EB] rounded overflow-hidden bg-[#0B0C0E]">
        <canvas ref="canvasRef" width="1200" height="630" class="w-full h-auto block"></canvas>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
        <div class="flex items-center gap-2">
          <button type="button" @click="cardDark = !cardDark; drawCard()"
            class="px-3 py-1.5 text-xs font-medium rounded border border-[#E5E7EB] bg-white text-[#111827] hover:bg-[#F3F4F6]">
            {{ cardDark ? $t('切換白底卡片') : $t('切換黑底卡片') }}
          </button>
          <button type="button" @click="drawCard()"
            class="px-3 py-1.5 text-xs font-medium rounded border border-[#E5E7EB] bg-white text-[#111827] hover:bg-[#F3F4F6]">
            {{ $t('重新繪製') }}
          </button>
        </div>
        <button type="button" @click="downloadPng"
          class="px-4 py-1.5 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937]">
          {{ $t('下載 PNG 戰力卡') }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch, nextTick } from 'vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  snapshot: { type: Object, default: () => ({}) },
  rackName: { type: String, default: 'Rack Master OS' },
  appVersion: { type: String, default: '13.0.0' },
})

defineEmits(['close'])

const canvasRef = ref(null)
const cardDark = ref(true)

function computeStats() {
  const nodesObj = props.snapshot?.nodes || {}
  const list = Object.values(nodesObj).filter(n => n && typeof n === 'object')
  const online = list.filter(n => n.status === 'online' || n.online).length
  let totalCores = 0
  let totalRamGb = 0
  let totalVramGb = 0
  for (const n of list) {
    totalCores += Number(n.cpu_cores || n.cpu_count || 0)
    totalRamGb += Number(n.ram_total_gb || n.memory_total_gb || 0)
    const vram = Number(n.gpu_vram_total_gb || (n.gpu && n.gpu.vram_total_gb) || 0)
    totalVramGb += vram
  }
  return {
    totalNodes: Math.max(list.length, 1),
    onlineNodes: online || list.length,
    totalCores: Math.round(totalCores),
    totalRamGb: Math.round(totalRamGb),
    totalVramGb: Math.round(totalVramGb),
  }
}

function drawCard() {
  const cv = canvasRef.value
  if (!cv) return
  const ctx = cv.getContext('2d')
  const W = 1200, H = 630
  const dk = cardDark.value

  const bg = dk ? '#0B0C0E' : '#F8F9FA'
  const surface = dk ? '#111316' : '#FFFFFF'
  const fg = dk ? '#F9FAFB' : '#111827'
  const muted = dk ? '#9CA3AF' : '#6B7280'
  const border = dk ? '#262930' : '#E5E7EB'

  ctx.fillStyle = bg
  ctx.fillRect(0, 0, W, H)

  // Outer editorial frame
  ctx.fillStyle = surface
  ctx.fillRect(48, 48, W - 96, H - 96)
  ctx.strokeStyle = border
  ctx.lineWidth = 2
  ctx.strokeRect(48, 48, W - 96, H - 96)

  // Header
  ctx.fillStyle = '#10B981'
  ctx.beginPath()
  ctx.arc(98, 108, 7, 0, Math.PI * 2)
  ctx.fill()

  ctx.fillStyle = muted
  ctx.font = '600 18px ui-monospace, SFMono-Regular, Menlo, monospace'
  ctx.fillText(`RACK MASTER OS v${props.appVersion}  ·  SELF-HOSTED CLUSTER SPEC`, 118, 114)

  ctx.fillStyle = fg
  ctx.font = '700 46px -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", sans-serif'
  ctx.fillText(props.rackName || 'Rack Master Cluster', 92, 186)

  ctx.fillStyle = muted
  ctx.font = '400 22px -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", sans-serif'
  ctx.fillText('Heterogeneous Edge AI Compute · Cloud NAS · Zero-Trust Reverse Tunnel', 92, 226)

  // Divider
  ctx.strokeStyle = border
  ctx.beginPath()
  ctx.moveTo(92, 266)
  ctx.lineTo(W - 92, 266)
  ctx.stroke()

  // 4 KPI Metrics (editorial flat columns)
  const st = computeStats()
  const metrics = [
    { label: 'ACTIVE NODES', val: `${st.onlineNodes} / ${st.totalNodes}`, sub: 'Heterogeneous Mesh' },
    { label: 'TOTAL CPU CORES', val: st.totalCores > 0 ? `${st.totalCores} C` : 'ARM + x64', sub: 'Cluster Compute' },
    { label: 'TOTAL MEMORY', val: st.totalRamGb > 0 ? `${st.totalRamGb} GB` : 'Unified RAM', sub: 'Distributed Pool' },
    { label: 'AI GPU VRAM', val: st.totalVramGb > 0 ? `${st.totalVramGb} GB` : 'Local GPU', sub: 'Ollama Pool Ready' },
  ]
  const colW = (W - 184) / 4
  metrics.forEach((m, idx) => {
    const x = 92 + idx * colW
    if (idx > 0) {
      ctx.strokeStyle = border
      ctx.beginPath()
      ctx.moveTo(x - 16, 300)
      ctx.lineTo(x - 16, 440)
      ctx.stroke()
    }
    ctx.fillStyle = muted
    ctx.font = '600 15px ui-monospace, SFMono-Regular, Menlo, monospace'
    ctx.fillText(m.label, x, 326)

    ctx.fillStyle = fg
    ctx.font = '700 40px ui-monospace, SFMono-Regular, Menlo, monospace'
    ctx.fillText(m.val, x, 386)

    ctx.fillStyle = muted
    ctx.font = '400 16px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
    ctx.fillText(m.sub, x, 424)
  })

  // Footer strip
  ctx.strokeStyle = border
  ctx.beginPath()
  ctx.moveTo(92, 480)
  ctx.lineTo(W - 92, 480)
  ctx.stroke()

  ctx.fillStyle = muted
  ctx.font = '500 16px ui-monospace, SFMono-Regular, Menlo, monospace'
  ctx.fillText('ZERO TELEMETRY  ·  MIT OPEN SOURCE  ·  github.com/Nono0325/Nono-switch', 92, 534)

  const today = new Date().toISOString().slice(0, 10)
  ctx.textAlign = 'right'
  ctx.fillText(today, W - 92, 534)
  ctx.textAlign = 'left'
}

function downloadPng() {
  const cv = canvasRef.value
  if (!cv) return
  const a = document.createElement('a')
  a.download = `rack-master-spec-${new Date().toISOString().slice(0, 10)}.png`
  a.href = cv.toDataURL('image/png')
  a.click()
}

watch(() => props.open, async (val) => {
  if (val) {
    await nextTick()
    drawCard()
  }
})
</script>
