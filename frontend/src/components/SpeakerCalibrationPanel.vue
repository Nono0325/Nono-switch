<template>
  <div class="bg-[#F8F9FA] border border-[#E5E7EB] rounded-lg p-4 space-y-4 text-[#111827]">
    <div class="flex flex-wrap items-start justify-between gap-3 pb-3 border-b border-[#E5E7EB]">
      <div class="space-y-0.5">
        <div class="flex items-center gap-2">
          <span class="w-2 h-2 rounded-full" :class="measuring ? 'bg-[#2563EB]' : (result ? 'bg-[#10B981]' : 'bg-[#9CA3AF]')"></span>
          <h4 class="text-xs font-semibold tracking-tight text-[#111827]">麥克風喇叭聲學校準（Auto-EQ）</h4>
          <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-white border border-[#E5E7EB] text-[#6B7280]">
            {{ deviceLabel }}
          </span>
        </div>
        <p class="text-[11px] text-[#6B7280] leading-relaxed">
          用電腦或手機麥克風在座位收錄喇叭實際發聲，自動消除房間悶糊共振並補償高／低頻凹陷；手機量測完可直接同步回 4070 套用。
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          @click="toggleNoiseOnly"
          :disabled="measuring"
          class="px-2.5 py-1.5 text-[11px] font-medium rounded border transition duration-150 disabled:opacity-40"
          :class="noiseOnlyPlaying ? 'border-[#111827] bg-[#111827] text-white' : 'border-[#E5E7EB] bg-white text-[#111827] hover:bg-[#F3F4F6]'"
        >
          {{ noiseOnlyPlaying ? '停止粉紅噪音' : '僅播粉紅噪音（供手機收音）' }}
        </button>
        <button
          type="button"
          @click="loadRemoteCalibration"
          :disabled="measuring"
          class="px-2.5 py-1.5 text-[11px] font-medium rounded border border-[#E5E7EB] bg-white text-[#111827] hover:bg-[#F3F4F6] disabled:opacity-40 transition duration-150"
        >
          讀取手機最新量測
        </button>
        <button
          v-if="!measuring"
          type="button"
          @click="startCalibration"
          class="px-3.5 py-1.5 text-[11px] font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150"
        >
          開始麥克風校準
        </button>
        <button
          v-else
          type="button"
          @click="stopCalibration"
          class="px-3.5 py-1.5 text-[11px] font-medium rounded border border-[#DC2626] bg-white text-[#DC2626] hover:bg-[#FEF2F2] transition duration-150"
        >
          停止量測 ({{ progressPct }}%)
        </button>
      </div>
    </div>

    <!-- 校準參數設定列 -->
    <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
      <label class="bg-white border border-[#E5E7EB] rounded p-2.5 space-y-1.5 block">
        <span class="text-[11px] font-medium text-[#6B7280]">1. 測試聲源模式</span>
        <select
          v-model="mode"
          :disabled="measuring"
          class="w-full px-2 py-1 text-xs bg-[#F8F9FA] border border-[#E5E7EB] rounded text-[#111827]"
        >
          <option value="pink_noise">內建粉紅噪音（精準校準，6 秒）</option>
          <option value="music_live">邊播音樂邊校準（比對播放曲目，8 秒）</option>
          <option value="phone_listen">手機遠端收音（4070 播噪音／音樂，手機放座位）</option>
        </select>
      </label>

      <label class="bg-white border border-[#E5E7EB] rounded p-2.5 space-y-1.5 block">
        <span class="text-[11px] font-medium text-[#6B7280]">2. 目標聽感曲線</span>
        <select
          v-model="targetCurve"
          @change="recomputeFromMeasured"
          class="w-full px-2 py-1 text-xs bg-[#F8F9FA] border border-[#E5E7EB] rounded text-[#111827]"
        >
          <option value="harman">哈曼 Hi-Fi（推薦 · 低頻微暖耐聽）</option>
          <option value="flat">平直監聽（Studio Flat · 還原原音）</option>
          <option value="clear">清晰解析（收斂 250Hz 悶糊）</option>
        </select>
      </label>

      <div class="bg-white border border-[#E5E7EB] rounded p-2.5 space-y-1.5">
        <div class="flex items-center justify-between text-[11px]">
          <span class="font-medium text-[#6B7280]">3. 補償強度</span>
          <span class="font-mono tabular-nums text-[#111827]">{{ Math.round(strength * 100) }}%</span>
        </div>
        <input
          type="range"
          min="0.3"
          max="1.0"
          step="0.05"
          v-model.number="strength"
          @input="recomputeFromMeasured"
          class="w-full accent-[#111827] cursor-pointer"
        />
        <div class="text-[10px] text-[#6B7280]">建議 70%–85%，避免過度補償</div>
      </div>
    </div>

    <!-- 狀態與進度提示 -->
    <div v-if="statusMsg" class="px-3 py-2 rounded border text-xs flex items-center justify-between gap-2"
      :class="errorState ? 'bg-[#FEF2F2] border-[#FECACA] text-[#991B1B]' : 'bg-white border-[#E5E7EB] text-[#374151]'">
      <span>{{ statusMsg }}</span>
      <span v-if="measuring" class="font-mono tabular-nums text-[11px] font-medium">{{ progressPct }}%</span>
    </div>

    <!-- 進度條 -->
    <div v-if="measuring" class="h-1.5 w-full bg-[#E5E7EB] rounded overflow-hidden">
      <div class="h-full bg-[#111827] transition-all duration-150" :style="{ width: progressPct + '%' }"></div>
    </div>

    <!-- 量測結果與 9 段補償預覽表 -->
    <div v-if="result" class="bg-white border border-[#E5E7EB] rounded p-3.5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="text-xs font-medium text-[#111827]">
          9 段喇叭實測偏差與自動補償曲線
          <span class="ml-2 text-[11px] font-normal text-[#6B7280] font-mono tabular-nums">
            來源：{{ result.source_device }} · {{ formatTime(result.updated_at) }}
          </span>
        </div>
        <button
          type="button"
          @click="applyCalibration"
          class="px-3.5 py-1.5 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150"
        >
          套用校正 EQ（並同步至 4070）
        </button>
      </div>

      <div class="grid grid-cols-3 sm:grid-cols-9 gap-2">
        <div
          v-for="(lbl, i) in eqLabels"
          :key="lbl"
          class="border border-[#E5E7EB] rounded p-2 text-center space-y-1 bg-[#F8F9FA]"
        >
          <div class="text-[10px] font-mono tabular-nums text-[#6B7280]">{{ lbl }} Hz</div>
          <div class="text-[11px] font-mono tabular-nums text-[#6B7280]">
            實測 {{ fmtDb(result.measured_db[i]) }}
          </div>
          <div class="h-10 flex items-end justify-center gap-1 py-1">
            <div
              class="w-2 rounded-t-sm bg-[#9CA3AF]"
              :style="{ height: barHeight(result.measured_db[i]) + '%' }"
              title="喇叭實測偏差"
            ></div>
            <div
              class="w-2 rounded-t-sm bg-[#111827]"
              :style="{ height: barHeight(result.correction_db[i]) + '%' }"
              title="自動補償 EQ"
            ></div>
          </div>
          <div class="text-[11px] font-mono tabular-nums font-semibold text-[#111827]">
            補 {{ fmtDb(result.correction_db[i]) }}
          </div>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#6B7280] pt-1 border-t border-[#E5E7EB]">
        <span>灰條：喇叭實測偏差（正值代表該頻段過多／共振，負值代表凹陷） · 黑條：反向補償 EQ</span>
        <span>手機量測請透過 HTTPS 網址開啟機櫃頁面以啟用麥克風權限</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { apiFetch } from '../api'
import { EQ_FREQS, EQ_LABELS } from '../utils/rackAudioDsp'

const props = defineProps({
  dsp: { type: Object, required: true },
})

const emit = defineEmits(['apply-calibration'])

const eqLabels = EQ_LABELS
const isMobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent || '')
const deviceLabel = isMobile ? '手機麥克風' : '電腦麥克風'

const TARGET_CURVES = {
  harman: [2.5, 1.5, 0.5, 0.0, 0.0, 0.5, 0.5, 0.0, -0.5],
  flat: [0, 0, 0, 0, 0, 0, 0, 0, 0],
  clear: [1.0, -1.0, -0.5, 0.5, 1.5, 2.0, 2.0, 1.0, 0.5],
}

const mode = ref(isMobile ? 'phone_listen' : 'pink_noise')
const targetCurve = ref('harman')
const strength = ref(0.75)
const measuring = ref(false)
const noiseOnlyPlaying = ref(false)
const progressPct = ref(0)
const statusMsg = ref('')
const errorState = ref(false)
const result = ref(null)

let micStream = null
let micCtx = null
let sampleTimer = null
let prevDspEnabled = true

function fmtDb(v) {
  const n = Number(v) || 0
  const s = n > 0 ? '+' : ''
  return `${s}${n.toFixed(1)}`
}

function barHeight(db) {
  const clamped = Math.max(-12, Math.min(12, Number(db) || 0))
  return Math.round(((clamped + 12) / 24) * 100)
}

function formatTime(ts) {
  if (!ts) return '剛剛'
  try {
    return new Date(ts * 1000).toLocaleTimeString('zh-TW', { hour12: false })
  } catch {
    return '剛剛'
  }
}

function computeCorrection(measuredDb) {
  const target = TARGET_CURVES[targetCurve.value] || TARGET_CURVES.harman
  return measuredDb.map((m, i) => {
    const raw = (target[i] - m) * strength.value
    return Math.max(-9, Math.min(9, Math.round(raw)))
  })
}

function recomputeFromMeasured() {
  if (!result.value || !Array.isArray(result.value.measured_db)) return
  result.value = {
    ...result.value,
    target_curve: targetCurve.value,
    correction_db: computeCorrection(result.value.measured_db),
  }
}

function cleanupMic() {
  if (sampleTimer) {
    clearInterval(sampleTimer)
    sampleTimer = null
  }
  props.dsp.stopPinkNoise()
  noiseOnlyPlaying.value = false
  if (micStream) {
    micStream.getTracks().forEach((t) => t.stop())
    micStream = null
  }
  if (micCtx) {
    micCtx.close().catch(() => {})
    micCtx = null
  }
}

function toggleNoiseOnly() {
  errorState.value = false
  if (noiseOnlyPlaying.value) {
    props.dsp.stopPinkNoise()
    props.dsp.setEnabled(prevDspEnabled)
    noiseOnlyPlaying.value = false
    statusMsg.value = '已停止粉紅噪音。若手機已量測完成，請點「讀取手機最新量測」。'
  } else {
    prevDspEnabled = props.dsp.enabled
    props.dsp.setEnabled(false)
    props.dsp.startPinkNoise(0.16)
    noiseOnlyPlaying.value = true
    statusMsg.value = '正在由本機喇叭播放平直粉紅噪音（未開啟本機麥克風）——現在請用手機開啟機櫃頁面並點「開始麥克風校準」！'
  }
}

function stopCalibration() {
  cleanupMic()
  props.dsp.setEnabled(prevDspEnabled)
  measuring.value = false
  progressPct.value = 0
  statusMsg.value = '已取消校準。'
  errorState.value = false
}

async function startCalibration() {
  errorState.value = false
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    errorState.value = true
    statusMsg.value = '目前瀏覽器無法啟用麥克風（若在手機上使用，請透過 HTTPS 網址開啟機櫃頁面）。'
    return
  }

  try {
    statusMsg.value = '正在請求麥克風權限（請在瀏覽器彈出的視窗點選「允許」）...'
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      })
    } catch (innerErr) {
      if (innerErr?.name === 'OverconstrainedError' || innerErr?.name === 'TypeError') {
        micStream = await navigator.mediaDevices.getUserMedia({ audio: true })
      } else {
        throw innerErr
      }
    }
  } catch (e) {
    errorState.value = true
    statusMsg.value = `無法開啟麥克風（${e?.message || '權限被拒絕'}）：請點網址列左側圖示將「麥克風」改為允許；若要用手機收音，電腦請改點「僅播粉紅噪音（供手機收音）」。`
    return
  }

  const AudioCtx = window.AudioContext || window.webkitAudioContext
  micCtx = new AudioCtx()
  const micSrc = micCtx.createMediaStreamSource(micStream)
  const analyser = micCtx.createAnalyser()
  analyser.fftSize = 4096
  analyser.smoothingTimeConstant = 0.65
  micSrc.connect(analyser)

  prevDspEnabled = props.dsp.enabled
  if (mode.value === 'pink_noise') {
    props.dsp.setEnabled(false)
    props.dsp.startPinkNoise(0.16)
    statusMsg.value = '正在播放粉紅噪音並收錄喇叭聲學響應，請保持環境安靜...'
  } else if (mode.value === 'music_live') {
    statusMsg.value = '正在即時比對播放中的音樂與喇叭收音差異，請維持正常音量...'
  } else {
    statusMsg.value = '手機收音中：請將手機放在平常聆聽位置，並由 4070 喇叭播放粉紅噪音或音樂...'
  }

  measuring.value = true
  progressPct.value = 0

  const totalSteps = mode.value === 'pink_noise' ? 40 : 52 // ~6s or ~8s at 150ms
  let step = 0
  const accum = new Array(EQ_FREQS.length).fill(0)
  let validFrames = 0
  const freqBuf = new Float32Array(analyser.frequencyBinCount)
  const binHz = micCtx.sampleRate / analyser.fftSize

  sampleTimer = setInterval(async () => {
    step++
    progressPct.value = Math.min(100, Math.round((step / totalSteps) * 100))

    // Discard first 4 warm-up frames
    if (step > 4) {
      analyser.getFloatFrequencyData(freqBuf)
      const micBands = EQ_FREQS.map((freq) => {
        const lo = Math.max(1, Math.floor((freq * 0.78) / binHz))
        const hi = Math.min(freqBuf.length - 1, Math.ceil((freq * 1.28) / binHz))
        let s = 0
        let c = 0
        for (let i = lo; i <= hi; i++) {
          if (Number.isFinite(freqBuf[i]) && freqBuf[i] > -120) {
            s += freqBuf[i]
            c++
          }
        }
        return c > 0 ? s / c : -90
      })

      // In music_live mode, subtract source spectrum so we isolate speaker + room coloration
      let refBands = null
      if (mode.value === 'music_live') {
        refBands = props.dsp.getSourceBandDb()
      }

      const avgMic = micBands.reduce((a, b) => a + b, 0) / micBands.length
      if (avgMic > -82) {
        for (let i = 0; i < EQ_FREQS.length; i++) {
          const val = refBands ? (micBands[i] - refBands[i]) : micBands[i]
          accum[i] += val
        }
        validFrames++
      }
    }

    if (step >= totalSteps) {
      cleanupMic()
      props.dsp.setEnabled(prevDspEnabled)
      measuring.value = false
      progressPct.value = 100

      if (validFrames < 5) {
        errorState.value = true
        statusMsg.value = '收音音量過低，請調高喇叭音量或將麥克風靠近聆聽位置後重試。'
        return
      }

      const rawAvg = accum.map((v) => v / validFrames)
      // Normalize against midrange (450Hz, 630Hz, 1.3k, 2.7k -> indices 2..5)
      const midAvg = (rawAvg[2] + rawAvg[3] + rawAvg[4] + rawAvg[5]) / 4
      const measuredDb = rawAvg.map((v) => Number(Math.max(-12, Math.min(12, v - midAvg)).toFixed(1)))
      const correctionDb = computeCorrection(measuredDb)

      const rec = {
        has_data: true,
        source_device: deviceLabel,
        mode: mode.value,
        target_curve: targetCurve.value,
        measured_db: measuredDb,
        correction_db: correctionDb,
        updated_at: Math.floor(Date.now() / 1000),
      }
      result.value = rec
      statusMsg.value = `校準完成（有效取樣 ${validFrames} 幀），已自動上傳至機櫃。點右側按鈕即可立即套用！`
      apiFetch('/api/audio-dsp/calibration', { method: 'POST', body: rec }).catch(() => {})
    }
  }, 150)
}

async function loadRemoteCalibration() {
  errorState.value = false
  try {
    const data = await apiFetch('/api/audio-dsp/calibration')
    if (data && data.has_data && Array.isArray(data.measured_db) && data.measured_db.length === 9) {
      targetCurve.value = data.target_curve || 'harman'
      result.value = {
        ...data,
        correction_db: computeCorrection(data.measured_db),
      }
      statusMsg.value = `已載入來自「${data.source_device}」的最新喇叭量測結果。`
    } else {
      statusMsg.value = '機櫃尚無已儲存的喇叭量測紀錄，請先點擊「開始麥克風校準」。'
    }
  } catch (e) {
    errorState.value = true
    statusMsg.value = `讀取失敗：${e?.message || '無法連線機櫃'}`
  }
}

function applyCalibration() {
  if (!result.value) return
  emit('apply-calibration', [...result.value.correction_db])
  statusMsg.value = '已套用喇叭聲學補償 EQ，並自動同步至機櫃（4070 桌面版點「從機櫃同步」即可套用）。'
}

onMounted(() => {
  apiFetch('/api/audio-dsp/calibration')
    .then((data) => {
      if (data && data.has_data && Array.isArray(data.measured_db) && data.measured_db.length === 9) {
        result.value = data
      }
    })
    .catch(() => {})
})

onUnmounted(() => {
  cleanupMic()
})
</script>
