<template>
  <section class="bg-white border border-[#E5E7EB] rounded-lg p-4 sm:p-5 space-y-4 text-[#111827]">
    <header class="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[#E5E7EB]">
      <div class="space-y-0.5">
        <div class="flex items-center gap-2">
          <span class="w-2 h-2 rounded-full" :class="enabled ? 'bg-[#10B981]' : 'bg-[#9CA3AF]'"></span>
          <h3 class="text-sm font-semibold tracking-tight text-[#111827]">Rack Audio DSP 音效引擎</h3>
          <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#F8F9FA] border border-[#E5E7EB] text-[#6B7280]">
            Web Audio · 本機零遙測
          </span>
        </div>
        <p class="text-xs text-[#6B7280]">
          對標 FxSound 五段即時音效增強與 9 段等化器，直接作用於機櫃音樂串流（支援即時頻譜與一鍵原音直通）。
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          @click="calibrationOpen = !calibrationOpen"
          class="px-3 py-1.5 text-xs font-medium rounded border transition duration-150"
          :class="calibrationOpen ? 'bg-[#111827] text-white border-[#111827]' : 'bg-white text-[#111827] border-[#E5E7EB] hover:bg-[#F3F4F6]'"
        >
          麥克風喇叭校準
        </button>
        <button
          type="button"
          @click="downloadDesktopApp"
          :disabled="downloading"
          class="px-3 py-1.5 text-xs font-medium rounded border border-[#E5E7EB] bg-white text-[#111827] hover:bg-[#F3F4F6] transition duration-150"
        >
          {{ downloading ? '下載中...' : '下載 Windows 版 (.exe)' }}
        </button>
        <select
          v-model="activePreset"
          @change="selectPreset(activePreset)"
          class="px-2.5 py-1.5 text-xs bg-[#F8F9FA] border border-[#E5E7EB] rounded text-[#111827]"
        >
          <option v-for="(p, key) in presets" :key="key" :value="key">{{ p.name }}</option>
          <option value="custom">自訂參數</option>
        </select>
        <button
          type="button"
          @click="toggleEnabled"
          class="px-3.5 py-1.5 text-xs font-medium rounded border transition duration-150"
          :class="enabled ? 'bg-[#111827] text-white border-[#111827]' : 'bg-white text-[#374151] border-[#E5E7EB] hover:bg-[#F3F4F6]'"
        >
          {{ enabled ? 'DSP 已啟用' : '原音直通 (Bypass)' }}
        </button>
      </div>
    </header>

    <!-- 麥克風喇叭聲學校準面板 -->
    <SpeakerCalibrationPanel
      v-if="calibrationOpen"
      :dsp="dsp"
      @apply-calibration="onApplyCalibration"
    />

    <!-- 即時單色極簡頻譜條 -->
    <div class="h-12 px-3 py-2 bg-[#F8F9FA] border border-[#E5E7EB] rounded flex items-end gap-1">
      <div
        v-for="(val, i) in spectrum"
        :key="i"
        class="flex-1 rounded-t-sm transition-all duration-75"
        :style="{ height: val + '%', backgroundColor: enabled ? 'var(--rm-text)' : 'var(--rm-border-strong)' }"
      ></div>
    </div>

    <!-- 5 大 FxSound 核心效果滑桿 -->
    <div class="grid grid-cols-1 sm:grid-cols-5 gap-3">
      <div v-for="fx in effectDefs" :key="fx.key" class="bg-[#F8F9FA] border border-[#E5E7EB] rounded p-3 space-y-2">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-[#111827]">{{ fx.label }}</span>
          <span class="font-mono tabular-nums text-[#6B7280]">{{ effects[fx.key] }}</span>
        </div>
        <input
          type="range"
          min="0"
          max="10"
          step="1"
          :value="effects[fx.key]"
          @input="onEffectChange(fx.key, $event.target.value)"
          class="w-full accent-[#111827] cursor-pointer"
        />
        <div class="text-[10px] text-[#6B7280]">{{ fx.sub }}</div>
      </div>
    </div>

    <!-- 9 段 ISO 圖形等化器 -->
    <div class="bg-[#F8F9FA] border border-[#E5E7EB] rounded p-3.5 space-y-2.5">
      <div class="flex items-center justify-between">
        <span class="text-xs font-medium text-[#111827]">9 段圖形等化器 (Hz / dB)</span>
        <button
          type="button"
          @click="resetFlat"
          class="text-[11px] text-[#6B7280] hover:text-[#111827] underline underline-offset-2"
        >
          重設歸零
        </button>
      </div>
      <div class="grid grid-cols-3 sm:grid-cols-9 gap-2">
        <div v-for="(lbl, idx) in eqLabels" :key="lbl" class="bg-white border border-[#E5E7EB] rounded p-2 text-center space-y-1">
          <div class="text-[10px] font-mono tabular-nums text-[#6B7280]">{{ lbl }}</div>
          <input
            type="range"
            min="-12"
            max="12"
            step="1"
            :value="bands[idx]"
            @input="onBandChange(idx, $event.target.value)"
            class="w-full accent-[#111827] cursor-pointer"
          />
          <div class="text-[10px] font-mono tabular-nums font-medium text-[#111827]">
            {{ bands[idx] > 0 ? '+' + bands[idx] : bands[idx] }} dB
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, reactive, onMounted, onUnmounted } from 'vue'
import { apiFetch, getAuthToken } from '../api'
import { DSP_PRESETS, EQ_LABELS } from '../utils/rackAudioDsp'
import SpeakerCalibrationPanel from './SpeakerCalibrationPanel.vue'

const props = defineProps({
  dsp: { type: Object, required: true },
})

const STORAGE_KEY = 'rm_audio_dsp_v1'
const presets = DSP_PRESETS
const eqLabels = EQ_LABELS

const effectDefs = [
  { key: 'clarity', label: '清晰度', sub: 'Clarity · 高頻細節' },
  { key: 'ambience', label: '空間感', sub: 'Ambience · 自然殘響' },
  { key: 'surround', label: '環繞音場', sub: 'Surround · 立體拓寬' },
  { key: 'dynamic', label: '動態增強', sub: 'Dynamic · 響度飽滿' },
  { key: 'bass', label: '重低音', sub: 'Bass · 65Hz 推力' },
]

const enabled = ref(true)
const downloading = ref(false)
const calibrationOpen = ref(false)
const activePreset = ref('music')
const effects = reactive({ ...DSP_PRESETS.music.effects })
const bands = reactive([...DSP_PRESETS.music.bands])
const spectrum = ref(new Array(24).fill(6))
let rafId = null
let syncTimer = null

function persist() {
  const payload = {
    enabled: enabled.value,
    preset: activePreset.value,
    effects: { ...effects },
    bands: [...bands],
  }
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(payload))
  } catch {}
  if (syncTimer) clearTimeout(syncTimer)
  syncTimer = setTimeout(() => {
    apiFetch('/api/audio-dsp/preset', { method: 'POST', body: payload }).catch(() => {})
  }, 500)
}

async function downloadDesktopApp() {
  downloading.value = true
  try {
    const tok = getAuthToken()
    const headers = tok ? { Authorization: `Bearer ${tok}` } : {}
    let resp = await fetch('/api/audio-dsp/RackAudioDSP.exe', { headers })
    let filename = 'RackAudioDSP.exe'
    if (!resp.ok) {
      resp = await fetch('/api/audio-dsp/windows-package.zip', { headers })
      filename = 'rack-audio-dsp-windows.zip'
    }
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch {} finally {
    downloading.value = false
  }
}

function syncToEngine() {
  props.dsp.setEnabled(enabled.value)
  props.dsp.applyState({ ...effects }, [...bands])
  persist()
}

function toggleEnabled() {
  enabled.value = !enabled.value
  props.dsp.resume()
  syncToEngine()
}

function selectPreset(key) {
  const p = DSP_PRESETS[key]
  if (!p) return
  activePreset.value = key
  Object.assign(effects, p.effects)
  p.bands.forEach((v, i) => { bands[i] = v })
  props.dsp.resume()
  syncToEngine()
}

function onEffectChange(key, val) {
  effects[key] = Number(val)
  activePreset.value = 'custom'
  props.dsp.resume()
  props.dsp.setEffect(key, effects[key])
  persist()
}

function onBandChange(idx, val) {
  bands[idx] = Number(val)
  activePreset.value = 'custom'
  props.dsp.resume()
  props.dsp.setBand(idx, bands[idx])
  persist()
}

function resetFlat() {
  selectPreset('flat')
}

function onApplyCalibration(correctionBands) {
  if (!Array.isArray(correctionBands) || correctionBands.length !== 9) return
  enabled.value = true
  activePreset.value = 'custom'
  correctionBands.forEach((v, i) => { bands[i] = Number(v) || 0 })
  props.dsp.resume()
  syncToEngine()
}

function tickSpectrum() {
  spectrum.value = props.dsp.getSpectrumBars(24)
  rafId = requestAnimationFrame(tickSpectrum)
}

onMounted(() => {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (saved && typeof saved === 'object') {
      enabled.value = saved.enabled !== false
      activePreset.value = saved.preset || 'music'
      if (saved.effects) Object.assign(effects, saved.effects)
      if (Array.isArray(saved.bands) && saved.bands.length === 9) {
        saved.bands.forEach((v, i) => { bands[i] = Number(v) || 0 })
      }
    }
  } catch {}
  syncToEngine()
  rafId = requestAnimationFrame(tickSpectrum)
})

onUnmounted(() => {
  if (rafId) cancelAnimationFrame(rafId)
})
</script>
