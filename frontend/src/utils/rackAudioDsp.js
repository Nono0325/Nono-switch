// ============================================================================
//  Rack Audio DSP Engine (MIT Clean-Room Implementation inspired by FxSound)
//  100% local Web Audio API · Zero telemetry · Zero external dependencies
//  Chain: Source -> 9-Band ISO EQ -> Bass Boost -> Clarity -> Surround ->
//         Ambience (Procedural Reverb) -> Dynamic Boost (Compressor) -> Analyser -> Out
// ============================================================================

export const EQ_FREQS = [115, 250, 450, 630, 1300, 2700, 5300, 7500, 13000]
export const EQ_LABELS = ['115', '250', '450', '630', '1.3k', '2.7k', '5.3k', '7.5k', '13k']

export const DSP_PRESETS = {
  general: {
    name: '一般均衡',
    effects: { clarity: 4, ambience: 2, surround: 3, dynamic: 4, bass: 4 },
    bands: [2, 1, 0, 0, 1, 2, 2, 2, 1],
  },
  music: {
    name: '音樂 Hi-Fi',
    effects: { clarity: 6, ambience: 3, surround: 5, dynamic: 5, bass: 5 },
    bands: [3, 2, 1, 0, 1, 2, 3, 3, 2],
  },
  bass: {
    name: '重低音強化',
    effects: { clarity: 4, ambience: 2, surround: 4, dynamic: 6, bass: 9 },
    bands: [7, 5, 2, 0, 0, 1, 2, 2, 1],
  },
  voice: {
    name: '人聲清晰',
    effects: { clarity: 8, ambience: 1, surround: 2, dynamic: 6, bass: 1 },
    bands: [-2, -1, 1, 3, 4, 4, 3, 1, 0],
  },
  movies: {
    name: '電影劇院',
    effects: { clarity: 5, ambience: 6, surround: 8, dynamic: 7, bass: 6 },
    bands: [4, 2, 0, 1, 2, 2, 2, 1, 1],
  },
  gaming: {
    name: '遊戲定位',
    effects: { clarity: 7, ambience: 3, surround: 9, dynamic: 7, bass: 5 },
    bands: [3, 1, 0, 1, 2, 4, 5, 4, 3],
  },
  latenight: {
    name: '深夜護耳',
    effects: { clarity: 5, ambience: 1, surround: 2, dynamic: 8, bass: 2 },
    bands: [-1, 0, 1, 2, 2, 1, 0, -1, -2],
  },
  flat: {
    name: '原音直通',
    effects: { clarity: 0, ambience: 0, surround: 0, dynamic: 0, bass: 0 },
    bands: [0, 0, 0, 0, 0, 0, 0, 0, 0],
  },
}

function buildImpulseResponse(ctx, duration = 1.15, decay = 2.6) {
  const rate = ctx.sampleRate
  const length = Math.floor(rate * duration)
  const buf = ctx.createBuffer(2, length, rate)
  for (let ch = 0; ch < 2; ch++) {
    const data = buf.getChannelData(ch)
    for (let i = 0; i < length; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / length, decay)
    }
  }
  return buf
}

export class RackAudioDsp {
  constructor() {
    this.ctx = null
    this.source = null
    this.attachedEl = null
    this.enabled = true
    this.eqNodes = []
    this.bassNode = null
    this.clarityNode = null
    this.splitter = null
    this.merger = null
    this.delayR = null
    this.surroundWet = null
    this.surroundDry = null
    this.convolver = null
    this.reverbWet = null
    this.reverbDry = null
    this.compressor = null
    this.makeupGain = null
    this.analyser = null
    this.state = {
      effects: { ...DSP_PRESETS.music.effects },
      bands: [...DSP_PRESETS.music.bands],
    }
  }

  attach(audioEl) {
    if (!audioEl) return false
    if (this.attachedEl === audioEl && this.ctx) {
      if (this.ctx.state === 'suspended') this.ctx.resume().catch(() => {})
      return true
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext
    if (!AudioCtx) return false
    try {
      this.ctx = new AudioCtx()
      this.source = this.ctx.createMediaElementSource(audioEl)
      this.attachedEl = audioEl

      // 1. 9-Band ISO Peaking EQ
      this.eqNodes = EQ_FREQS.map((freq, idx) => {
        const f = this.ctx.createBiquadFilter()
        f.type = idx === 0 ? 'lowshelf' : (idx === EQ_FREQS.length - 1 ? 'highshelf' : 'peaking')
        f.frequency.value = freq
        f.Q.value = 1.25
        f.gain.value = 0
        return f
      })

      // 2. Bass Boost (65Hz Low-Shelf) & Clarity (4.2kHz High-Shelf)
      this.bassNode = this.ctx.createBiquadFilter()
      this.bassNode.type = 'lowshelf'
      this.bassNode.frequency.value = 65
      this.bassNode.gain.value = 0

      this.clarityNode = this.ctx.createBiquadFilter()
      this.clarityNode.type = 'highshelf'
      this.clarityNode.frequency.value = 4200
      this.clarityNode.gain.value = 0

      // 3. Surround Sound (subtle Haas stereo widening)
      this.surroundDry = this.ctx.createGain()
      this.surroundWet = this.ctx.createGain()
      this.delayR = this.ctx.createDelay(0.05)
      this.delayR.delayTime.value = 0.011
      this.splitter = this.ctx.createChannelSplitter(2)
      this.merger = this.ctx.createChannelMerger(2)

      // 4. Ambience (Procedural Convolver Reverb)
      this.convolver = this.ctx.createConvolver()
      this.convolver.buffer = buildImpulseResponse(this.ctx)
      this.reverbDry = this.ctx.createGain()
      this.reverbWet = this.ctx.createGain()

      // 5. Dynamic Boost (Compressor + Makeup Gain)
      this.compressor = this.ctx.createDynamicsCompressor()
      this.compressor.knee.value = 18
      this.compressor.attack.value = 0.008
      this.compressor.release.value = 0.18
      this.makeupGain = this.ctx.createGain()

      // 6. Real-time Spectrum Analyser (high-res FFT for 9-band acoustic calibration)
      this.analyser = this.ctx.createAnalyser()
      this.analyser.fftSize = 2048
      this.analyser.smoothingTimeConstant = 0.78

      // Wire chain
      let head = this.source
      for (const eq of this.eqNodes) {
        head.connect(eq)
        head = eq
      }
      head.connect(this.bassNode)
      this.bassNode.connect(this.clarityNode)

      // Surround parallel branch
      const surSum = this.ctx.createGain()
      this.clarityNode.connect(this.surroundDry)
      this.surroundDry.connect(surSum)

      this.clarityNode.connect(this.splitter)
      this.splitter.connect(this.merger, 0, 0)
      this.splitter.connect(this.delayR, 1)
      this.delayR.connect(this.merger, 0, 1)
      this.merger.connect(this.surroundWet)
      this.surroundWet.connect(surSum)

      // Ambience parallel branch
      const ambSum = this.ctx.createGain()
      surSum.connect(this.reverbDry)
      this.reverbDry.connect(ambSum)
      surSum.connect(this.convolver)
      this.convolver.connect(this.reverbWet)
      this.reverbWet.connect(ambSum)

      // Dynamic Boost -> Analyser -> Speakers
      ambSum.connect(this.compressor)
      this.compressor.connect(this.makeupGain)
      this.makeupGain.connect(this.analyser)
      this.analyser.connect(this.ctx.destination)

      this._applyAll()
      return true
    } catch {
      return false
    }
  }

  resume() {
    if (this.ctx && this.ctx.state === 'suspended') {
      this.ctx.resume().catch(() => {})
    }
  }

  setEnabled(on) {
    this.enabled = !!on
    this._applyAll()
  }

  setEffect(key, value) {
    this.state.effects[key] = Math.max(0, Math.min(10, Number(value) || 0))
    this._applyAll()
  }

  setBand(idx, db) {
    if (idx >= 0 && idx < EQ_FREQS.length) {
      this.state.bands[idx] = Math.max(-12, Math.min(12, Number(db) || 0))
      this._applyAll()
    }
  }

  applyState(effects, bands) {
    if (effects) this.state.effects = { ...this.state.effects, ...effects }
    if (Array.isArray(bands) && bands.length === EQ_FREQS.length) {
      this.state.bands = bands.map(v => Math.max(-12, Math.min(12, Number(v) || 0)))
    }
    this._applyAll()
  }

  _applyAll() {
    if (!this.ctx) return
    const t = this.ctx.currentTime
    const active = this.enabled
    const fx = this.state.effects

    this.eqNodes.forEach((n, i) => {
      n.gain.setTargetAtTime(active ? (this.state.bands[i] || 0) : 0, t, 0.03)
    })

    // Bass Boost: 0..10 -> 0..+9.5 dB
    this.bassNode.gain.setTargetAtTime(active ? fx.bass * 0.95 : 0, t, 0.03)

    // Clarity: 0..10 -> 0..+8.0 dB high-shelf detail
    this.clarityNode.gain.setTargetAtTime(active ? fx.clarity * 0.8 : 0, t, 0.03)

    // Surround: 0..10 -> wet 0..0.42
    const surWet = active ? (fx.surround / 10) * 0.42 : 0
    this.surroundWet.gain.setTargetAtTime(surWet, t, 0.03)
    this.surroundDry.gain.setTargetAtTime(1.0 - surWet * 0.5, t, 0.03)

    // Ambience: 0..10 -> wet 0..0.34
    const revWet = active ? (fx.ambience / 10) * 0.34 : 0
    this.reverbWet.gain.setTargetAtTime(revWet, t, 0.03)
    this.reverbDry.gain.setTargetAtTime(1.0 - revWet * 0.35, t, 0.03)

    // Dynamic Boost: threshold -6..-26dB, ratio 1..5, makeup gain 1.0..1.45
    const dyn = active ? fx.dynamic / 10 : 0
    this.compressor.threshold.setTargetAtTime(-4 - dyn * 22, t, 0.04)
    this.compressor.ratio.setTargetAtTime(1 + dyn * 4.2, t, 0.04)
    this.makeupGain.gain.setTargetAtTime(1.0 + dyn * 0.42, t, 0.04)
  }

  getSpectrumBars(count = 24) {
    if (!this.analyser) return new Array(count).fill(4)
    const buf = new Uint8Array(this.analyser.frequencyBinCount)
    this.analyser.getByteFrequencyData(buf)
    // Focus on musical 40Hz..16kHz bins
    const usable = Math.min(buf.length, Math.floor(buf.length * 0.72))
    const step = Math.max(1, Math.floor(usable / count))
    const out = []
    for (let i = 0; i < count; i++) {
      const v = buf[Math.min(buf.length - 1, i * step)] || 0
      out.push(Math.max(4, Math.round((v / 255) * 100)))
    }
    return out
  }

  /**
   * 讀取目前播放音訊在 9 個 ISO 頻段的 dB 能量（用於「邊播音樂邊校準」比對參考）
   */
  getSourceBandDb() {
    if (!this.analyser || !this.ctx) return null
    const buf = new Float32Array(this.analyser.frequencyBinCount)
    this.analyser.getFloatFrequencyData(buf)
    const binHz = this.ctx.sampleRate / this.analyser.fftSize
    return EQ_FREQS.map((freq) => {
      const lo = Math.max(1, Math.floor((freq * 0.78) / binHz))
      const hi = Math.min(buf.length - 1, Math.ceil((freq * 1.28) / binHz))
      let sum = 0
      let cnt = 0
      for (let i = lo; i <= hi; i++) {
        if (Number.isFinite(buf[i]) && buf[i] > -120) {
          sum += buf[i]
          cnt++
        }
      }
      return cnt > 0 ? sum / cnt : -90
    })
  }

  /**
   * 播放平直頻譜粉紅噪音（供麥克風量測喇叭與房間真實頻響）
   */
  startPinkNoise(volume = 0.16) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext
    if (!this.ctx && AudioCtx) this.ctx = new AudioCtx()
    if (!this.ctx) return false
    if (this.ctx.state === 'suspended') this.ctx.resume().catch(() => {})
    this.stopPinkNoise()

    const sr = this.ctx.sampleRate
    const len = sr * 3
    const buffer = this.ctx.createBuffer(1, len, sr)
    const out = buffer.getChannelData(0)
    // Paul Kellet refined pink noise filter (-3 dB/octave = equal energy per octave)
    let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0
    for (let i = 0; i < len; i++) {
      const white = Math.random() * 2 - 1
      b0 = 0.99886 * b0 + white * 0.0555179
      b1 = 0.99332 * b1 + white * 0.0750759
      b2 = 0.96900 * b2 + white * 0.1538520
      b3 = 0.86650 * b3 + white * 0.3104856
      b4 = 0.55000 * b4 + white * 0.5329522
      b5 = -0.7616 * b5 - white * 0.0168980
      out[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.09
      b6 = white * 0.115926
    }

    const src = this.ctx.createBufferSource()
    src.buffer = buffer
    src.loop = true
    const gain = this.ctx.createGain()
    gain.gain.value = Math.max(0.02, Math.min(0.4, volume))
    src.connect(gain)
    gain.connect(this.ctx.destination)
    src.start()
    this._pinkSrc = src
    this._pinkGain = gain
    return true
  }

  stopPinkNoise() {
    try {
      if (this._pinkSrc) {
        this._pinkSrc.stop()
        this._pinkSrc.disconnect()
      }
      if (this._pinkGain) this._pinkGain.disconnect()
    } catch {}
    this._pinkSrc = null
    this._pinkGain = null
  }
}
