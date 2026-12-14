<template>
  <section class="rm-card p-6 space-y-6">
    <div v-if="section === 'all' || section === 'tft_ops'" class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Rack Master v6.1 · 2.8" TFT · Maintenance</p>
        <h3 class="text-base font-semibold rm-text">{{ $t('2.8 吋實體螢幕控制台與系統維運快捷') }}</h3>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <button @click="runMorningBriefing" :disabled="busy" class="px-3 py-1.5 rounded-lg rm-btn-ghost transition">
          {{ $t('發送每日綜合晨報') }}
        </button>
        <button @click="runDbPrune" :disabled="busy" class="px-3 py-1.5 rounded-lg rm-btn-ghost transition">
          {{ $t('SQLite SD 卡瘦身清理') }}
        </button>
        <button @click="logoutAllDevices" :disabled="busy" class="px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-400 hover:bg-rose-500/10 transition">
          {{ $t('登出全部裝置') }}
        </button>
      </div>
    </div>

    <!-- 2.8 吋 ILI9341 方案 D 雙態觸控螢幕即時預覽與實體遠端控制台 (320×240) -->
    <div v-if="section === 'all' || section === 'tft_ops'" class="rm-inset p-4 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 flex-wrap">
          <div class="text-xs font-semibold rm-text">{{ $t('2.8 吋 320×240 SPI 觸控螢幕即時預覽（方案 D 雙態旗艦版）') }}</div>
          <span class="text-[10px] px-2 py-0.5 rounded-full font-mono border"
            :class="tftService.active ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35' : 'bg-zinc-500/15 rm-text-muted border-rack-border'">
            {{ tftService.active ? $t('● 實體螢幕服務運行中') : ('○ ' + (tftService.state || 'standby')) }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
          <button @click="wakeTftNow" :disabled="tftBusy"
            class="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold transition">
            {{ $t('💡 喚醒亮屏') }}
          </button>
          <button @click="restartTftDriver" :disabled="tftBusy"
            class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border font-semibold transition">
            {{ $t('🔄 重啟螢幕驅動') }}
          </button>
        </div>
      </div>

      <!-- 畫面即時切換（點擊同步預覽並推送到實體 2.8 吋螢幕） -->
      <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
        <span class="rm-text-muted mr-1">{{ $t('切換畫面：') }}</span>
        <button v-for="s in tftScreens" :key="s.id" @click="selectTftScreen(s.id, true)"
          class="px-2.5 py-1 rounded-md border transition"
          :class="tftScreen === s.id ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
          {{ s.label }}
        </button>
      </div>

      <div class="flex flex-col lg:flex-row items-start gap-5">
        <div class="space-y-2 shrink-0">
          <img :src="tftPreviewUrl" alt="TFT 320x240 Preview"
            class="w-[320px] h-[240px] rounded-xl border-2 border-rack-border bg-black object-contain" />
          <div class="flex items-center justify-between gap-2 text-[11px]">
            <span class="font-mono rm-text-muted">ILI9341 SPI0 + XPT2046 SPI1</span>
            <button @click="refreshTft" class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border">{{ $t('刷新螢幕預覽') }}</button>
          </div>
        </div>

        <!-- 實體 2.8 吋螢幕硬體控制選項（亮度 / 待機風格 / 主題 / 自動息屏） -->
        <div class="flex-1 w-full space-y-3 text-xs">
          <!-- 背光亮度 -->
          <div class="space-y-1.5">
            <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('🔆 背光亮度控制') }}</div>
            <div class="flex flex-wrap gap-1.5">
              <button v-for="b in brightnessOpts" :key="String(b.val)" @click="applyTftControl({ brightness: b.val })" :disabled="tftBusy"
                class="px-2.5 py-1 rounded-lg border text-[11px] font-medium transition"
                :class="tftCtrl.brightness === b.val ? 'bg-amber-500/20 text-amber-300 border-amber-400/50' : 'rm-btn-ghost border-rack-border'">
                {{ b.label }}
              </button>
            </div>
          </div>

          <!-- 待機看板風格 -->
          <div class="space-y-1.5">
            <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('🎨 待機畫面風格') }}</div>
            <div class="flex flex-wrap gap-1.5">
              <button v-for="st in standbyStyleOpts" :key="st.val" @click="applyTftControl({ standby_style: st.val, screen: 'standby' })" :disabled="tftBusy"
                class="px-2.5 py-1 rounded-lg border text-[11px] font-medium transition"
                :class="tftCtrl.standby_style === st.val ? 'bg-sky-500/20 text-sky-400 border-sky-400/50' : 'rm-btn-ghost border-rack-border'">
                {{ st.label }}
              </button>
            </div>
          </div>

          <!-- 主題與自動息屏 -->
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
            <div class="space-y-1.5">
              <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('🌓 螢幕顯示主題') }}</div>
              <div class="flex gap-1.5">
                <button @click="applyTftControl({ theme: 'dark' })" :disabled="tftBusy"
                  class="flex-1 px-2.5 py-1.5 rounded-lg border text-[11px] font-medium transition"
                  :class="tftCtrl.theme === 'dark' ? 'bg-sky-500/20 text-sky-400 border-sky-400/50' : 'rm-btn-ghost border-rack-border'">
                  {{ $t('🌙 極簡曜石黑') }}
                </button>
                <button @click="applyTftControl({ theme: 'light' })" :disabled="tftBusy"
                  class="flex-1 px-2.5 py-1.5 rounded-lg border text-[11px] font-medium transition"
                  :class="tftCtrl.theme === 'light' ? 'bg-sky-500/20 text-sky-400 border-sky-400/50' : 'rm-btn-ghost border-rack-border'">
                  {{ $t('☀️ 瑞士極簡白') }}
                </button>
              </div>
            </div>

            <div class="space-y-1.5">
              <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('⏱️ 閒置自動息屏時間') }}</div>
              <select :value="tftCtrl.idle_sleep_secs" @change="applyTftControl({ idle_sleep_secs: Number($event.target.value) })" :disabled="tftBusy"
                class="w-full px-2.5 py-1.5 rounded-lg bg-rack-dark border border-rack-border text-xs rm-text outline-none">
                <option :value="0">{{ $t('永不息屏 (保持常亮)') }}</option>
                <option :value="60">{{ $t('閒置 1 分鐘息屏') }}</option>
                <option :value="300">{{ $t('閒置 5 分鐘息屏 (預設)') }}</option>
                <option :value="900">{{ $t('閒置 15 分鐘息屏') }}</option>
              </select>
            </div>
          </div>

          <div class="text-[11px] rm-text-muted font-mono pt-1 border-t border-rack-border/60">
            LCD(SPI0): CS=8 SDI=10 SDO=9 SCK=11 DC=24 RST=25 LED=12 · Touch(SPI1): T_CS=18 T_DO=19 T_DIN=20 T_CLK=21 T_IRQ=23
          </div>
        </div>
      </div>
    </div>

    <div v-if="section !== 'tft_ops'" class="grid grid-cols-1 gap-4 text-xs" :class="section === 'all' ? 'lg:grid-cols-2' : ''">
      <!-- v4.3 區網裝置盤點與陌生裝置偵測 -->
      <div v-if="section === 'all' || section === 'lan'" class="rm-inset p-4 space-y-3">
        <div class="flex items-center justify-between gap-2">
          <div>
            <div class="font-semibold rm-text">{{ $t('區網裝置盤點與陌生裝置偵測') }}</div>
            <div class="text-[11px] rm-text-muted">
              {{ $t('總裝置 {total} 台 · 陌生未登記 {unk} 台', { total: lan.total || 0, unk: lan.unknown_count || 0 }) }}
            </div>
          </div>
          <button @click="loadLan(true)" class="px-2.5 py-1 rounded-md rm-btn-ghost text-[11px]">{{ $t('立即掃描') }}</button>
        </div>
        <div class="space-y-1.5 max-h-48 overflow-y-auto">
          <div v-for="d in (lan.devices || []).slice(0, 12)" :key="d.mac + d.ip"
            class="px-3 py-2 rounded-lg bg-rack-panel border border-rack-border flex items-center justify-between gap-2">
            <div class="min-w-0">
              <div class="font-mono rm-text truncate">{{ d.ip }} · {{ d.label }}</div>
              <div class="text-[10px] font-mono rm-text-muted">{{ d.mac }} · {{ d.vendor }}</div>
            </div>
            <button v-if="!d.trusted" @click="trustDevice(d.mac)"
              class="px-2 py-0.5 rounded border border-amber-500/40 text-amber-400 text-[10px] shrink-0">
              {{ $t('設為信任') }}
            </button>
            <span v-else class="text-[10px] text-emerald-400 font-mono shrink-0">{{ $t('已信任') }}</span>
          </div>
          <div v-if="!(lan.devices || []).length" class="text-center py-4 rm-text-muted">{{ $t('尚無區網裝置紀錄') }}</div>
        </div>
      </div>

      <!-- v4.3 UPS 不斷電監控與停電安全關機 -->
      <div v-if="section === 'all' || section === 'ups' || section === 'nas_files'" class="rm-inset p-4 space-y-3">
        <template v-if="section === 'all' || section === 'ups'">
        <div class="flex items-center justify-between gap-2">
          <div>
            <div class="font-semibold rm-text">{{ $t('UPS 不斷電系統與停電安全關機') }}</div>
            <div class="text-[11px] rm-text-muted">{{ ups.note || '--' }}</div>
          </div>
          <button @click="testUpsPlan" class="px-2.5 py-1 rounded-md rm-btn-ghost text-[11px]">{{ $t('乾跑關機演練') }}</button>
        </div>
        <div class="grid grid-cols-3 gap-2">
          <div class="p-2.5 rounded-lg bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('電量') }}</div>
            <div class="text-sm font-semibold font-mono rm-text mt-0.5">{{ ups.battery_pct ?? 100 }}%</div>
          </div>
          <div class="p-2.5 rounded-lg bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('負載 / 電壓') }}</div>
            <div class="text-sm font-semibold font-mono rm-text mt-0.5">{{ ups.load_pct ?? 0 }}% · {{ ups.input_voltage ?? 110 }}V</div>
          </div>
          <div class="p-2.5 rounded-lg bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('自動關機門檻') }}</div>
            <div class="text-sm font-semibold font-mono text-amber-400 mt-0.5">{{ ups.config?.shutdown_battery_pct ?? 25 }}%</div>
          </div>
        </div>
        </template>
        <!-- v5.0 沙盒 NAS 網頁檔案總管（v8.5 支援拖曳資料夾／多檔上傳與預估時間） -->
        <div v-if="section === 'all' || section === 'nas_files'"
          :class="[section === 'all' ? 'pt-2 border-t border-rack-border' : '', nasDragging ? 'ring-2 ring-sky-400 rounded-xl p-2 bg-sky-500/10' : '']"
          class="space-y-2.5 transition"
          @dragenter.prevent="nasDragging = true"
          @dragover.prevent="nasDragging = true"
          @dragleave.prevent="nasDragging = false"
          @drop.prevent="onNasDrop">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <span class="font-semibold rm-text">{{ $t('NAS 共享檔案總管') }} ({{ nasFiles.current_path || '/' }})</span>
              <button v-if="nasFiles.current_path" @click="goNasParent"
                class="px-2 py-0.5 rounded border border-rack-border rm-btn-ghost text-[11px]">
                {{ $t('⬆ 上一層') }}
              </button>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <input ref="nasFileInput" type="file" multiple @change="onNasFilesPicked" class="hidden" />
              <input ref="nasFolderInput" type="file" webkitdirectory directory multiple @change="onNasFolderPicked" class="hidden" />
              <button @click="nasFileInput?.click()" :disabled="nasUploading" class="px-2.5 py-1 rounded border border-rack-border rm-btn-ghost text-[11px]">
                {{ $t('📄 上傳檔案') }}
              </button>
              <button @click="nasFolderInput?.click()" :disabled="nasUploading" class="px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-semibold">
                {{ $t('📂 上傳資料夾') }}
              </button>
              <input v-model="newFolderName" type="text" :placeholder="$t('新資料夾名稱')"
                class="w-28 rounded border border-rack-border bg-rack-panel px-2 py-1 text-[11px]" />
              <button @click="mkdirNas" :disabled="!newFolderName" class="px-2.5 py-1 rounded rm-btn-primary text-[11px]">{{ $t('建立') }}</button>
            </div>
          </div>

          <!-- 拖曳提示區 -->
          <div class="px-3 py-2 rounded-lg border border-dashed text-[11px] flex items-center justify-between gap-2 transition"
            :class="nasDragging ? 'border-sky-400 bg-sky-500/15 text-sky-300' : 'border-rack-border rm-text-muted'">
            <span>{{ nasDragging ? $t('放開滑鼠立即上傳至目前目錄！') : $t('💡 可直接將電腦上的檔案或整個資料夾拖曳至此區上傳（自動建立子資料夾）') }}</span>
          </div>

          <!-- NAS 上傳進度與 ETA -->
          <div v-if="nasUploading" class="p-2.5 rounded-lg bg-rack-panel border border-sky-500/40 space-y-1.5 text-[11px]">
            <div class="flex items-center justify-between gap-2 font-mono">
              <span class="truncate rm-text">{{ $t('上傳中 ({cur}/{tot})：{name}', { cur: nasUpProg.cur, tot: nasUpProg.tot, name: nasUpProg.name }) }}</span>
              <div class="flex items-center gap-2 shrink-0">
                <span class="text-sky-400">{{ nasUpProg.pct }}%</span>
                <span class="text-amber-400">{{ $t('剩餘 {eta}', { eta: nasUpProg.eta }) }}</span>
                <button @click="nasUploadCancelled = true" class="text-rose-400 hover:underline">{{ $t('取消') }}</button>
              </div>
            </div>
            <div class="w-full h-1.5 rounded-full bg-slate-800 overflow-hidden">
              <div class="h-full bg-sky-500 transition-all" :style="{ width: nasUpProg.pct + '%' }"></div>
            </div>
          </div>

          <div class="space-y-1 max-h-56 overflow-y-auto">
            <div v-for="f in (nasFiles.entries || [])" :key="f.path"
              class="px-2.5 py-1.5 rounded bg-rack-panel border border-rack-border flex items-center justify-between gap-2 text-[11px]">
              <button @click="f.is_dir ? loadNasFiles(f.path) : null" class="font-mono rm-text truncate text-left">
                {{ f.is_dir ? '📁' : '📄' }} {{ f.name }}
              </button>
              <div class="flex items-center gap-1.5 shrink-0">
                <a v-if="!f.is_dir" :href="nasDownloadUrl(f.path)" class="text-sky-400">{{ $t('下載') }}</a>
                <button @click="deleteNasItem(f.path)" class="text-rose-400">{{ $t('刪除') }}</button>
              </div>
            </div>
            <div v-if="!(nasFiles.entries || []).length" class="text-center py-2 rm-text-muted text-[11px]">{{ $t('共享目錄目前為空') }}</div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import { collectDroppedEntries, collectInputEntries, formatDuration } from '../utils/dropUpload'

const { t } = useI18n()
const props = defineProps({
  section: { type: String, default: 'all' } // 'all' | 'tft_ops' | 'lan' | 'ups' | 'nas_files'
})
const emit = defineEmits(['toast'])

const busy = ref(false)
const lan = ref({ devices: [], total: 0, unknown_count: 0 })
const ups = ref({ battery_pct: 100, load_pct: 0, input_voltage: 110, config: {} })
const nasFiles = ref({ current_path: '', entries: [] })
const newFolderName = ref('')
const nasDragging = ref(false)
const nasUploading = ref(false)
const nasUploadCancelled = ref(false)
const nasFileInput = ref(null)
const nasFolderInput = ref(null)
const nasUpProg = reactive({ cur: 0, tot: 0, pct: 0, name: '', eta: '--' })
const tftScreen = ref('standby')
const tftNonce = ref(Date.now())
const tftBusy = ref(false)
const tftService = ref({ active: false, state: '' })
const tftCtrl = reactive({
  screen: 'standby',
  theme: 'dark',
  standby_style: 0,
  brightness: null,
  idle_standby_secs: 30,
  idle_sleep_secs: 300,
})

const tftScreens = computed(() => [
  { id: 'standby', label: t('待機看板') },
  { id: 'overview', label: t('總覽') },
  { id: 'nodes', label: t('節點') },
  { id: 'quant', label: t('量化') },
  { id: 'quick', label: t('巨型快控') },
  { id: 'quick2', label: t('快控第 2 頁') },
  { id: 'qr', label: t('掃碼直連') },
  { id: 'settings', label: t('螢幕設定') }
])

const brightnessOpts = computed(() => [
  { val: null, label: t('✨ 自動調光') },
  { val: 0, label: t('🌑 息屏 0%') },
  { val: 15, label: t('🌙 微亮 15%') },
  { val: 50, label: t('🌤️ 舒適 50%') },
  { val: 100, label: t('☀️ 全亮 100%') },
])

const standbyStyleOpts = computed(() => [
  { val: 0, label: t('綜合看板') },
  { val: 1, label: t('翻頁大鐘') },
  { val: 2, label: t('量化行情') },
  { val: 3, label: t('功耗波形') },
])

const tftPreviewUrl = computed(() => {
  return `/api/tft/preview.png?screen=${tftScreen.value}&theme=${tftCtrl.theme}&style=${tftCtrl.standby_style}&_t=${tftNonce.value}`
})

async function loadTftControl() {
  try {
    const res = await apiFetch('/api/tft/control')
    if (res.service) tftService.value = res.service
    if (res.control) {
      tftCtrl.screen = res.control.screen || 'standby'
      tftCtrl.theme = res.control.theme || 'dark'
      tftCtrl.standby_style = Number(res.control.standby_style || 0)
      tftCtrl.brightness = res.control.brightness === undefined ? null : res.control.brightness
      tftCtrl.idle_standby_secs = Number(res.control.idle_standby_secs ?? 30)
      tftCtrl.idle_sleep_secs = Number(res.control.idle_sleep_secs ?? 300)
      tftScreen.value = tftCtrl.screen
    }
  } catch {}
}

async function applyTftControl(patch) {
  tftBusy.value = true
  try {
    const res = await apiFetch('/api/tft/control', { method: 'POST', body: patch })
    if (res.service) tftService.value = res.service
    if (res.control) {
      tftCtrl.screen = res.control.screen || tftCtrl.screen
      tftCtrl.theme = res.control.theme || tftCtrl.theme
      tftCtrl.standby_style = Number(res.control.standby_style || 0)
      tftCtrl.brightness = res.control.brightness === undefined ? null : res.control.brightness
      tftCtrl.idle_sleep_secs = Number(res.control.idle_sleep_secs ?? 300)
      tftScreen.value = tftCtrl.screen
    }
    tftNonce.value = Date.now()
    emit('toast', t('✓ 已即時同步設定至 2.8 吋實體螢幕'))
  } catch (e) {
    emit('toast', e.message || t('螢幕設定失敗'), 'error')
  } finally {
    tftBusy.value = false
  }
}

function selectTftScreen(id, syncHardware = false) {
  tftScreen.value = id
  tftNonce.value = Date.now()
  if (syncHardware) {
    applyTftControl({ screen: id })
  }
}

async function wakeTftNow() {
  await applyTftControl({ brightness: tftCtrl.brightness === 0 ? 100 : tftCtrl.brightness, screen: tftScreen.value })
}

async function restartTftDriver() {
  tftBusy.value = true
  try {
    const res = await apiFetch('/api/tft/restart', { method: 'POST', body: {} })
    if (res.service) tftService.value = res.service
    emit('toast', res.message || t('已重啟 2.8 吋實體螢幕驅動'), res.ok ? 'info' : 'error')
  } catch (e) {
    emit('toast', e.message || t('重啟失敗'), 'error')
  } finally {
    tftBusy.value = false
  }
}

function refreshTft() {
  tftNonce.value = Date.now()
  loadTftControl()
}

async function loadLan(refresh = false) {
  try {
    lan.value = await apiFetch(`/api/lan/devices?refresh=${refresh ? 'true' : 'false'}`)
  } catch {}
}

async function trustDevice(mac) {
  try {
    const res = await apiFetch('/api/lan/trust', { method: 'POST', body: { mac, label: '已信任區網裝置', trusted: true } })
    lan.value = res.overview || lan.value
    emit('toast', t('已將 {mac} 加入區網信任名單', { mac }))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function loadUps() {
  try {
    ups.value = await apiFetch('/api/ups/status')
  } catch {}
}

async function testUpsPlan() {
  try {
    const res = await apiFetch('/api/ups/test-sequence', { method: 'POST' })
    emit('toast', t('UPS 停電安全關機乾跑演練通過（共 {n} 道步驟）', { n: (res.steps || []).length }))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function loadNasFiles(path = '') {
  try {
    nasFiles.value = await apiFetch(`/api/nas/files?path=${encodeURIComponent(path)}`)
  } catch {}
}

async function mkdirNas() {
  const base = nasFiles.value.current_path ? `${nasFiles.value.current_path}/` : ''
  try {
    const res = await apiFetch('/api/nas/files/mkdir', { method: 'POST', body: { path: base + newFolderName.value } })
    nasFiles.value = res.listing || nasFiles.value
    newFolderName.value = ''
    emit('toast', t('已建立共享資料夾'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function deleteNasItem(p) {
  try {
    await apiFetch(`/api/nas/files?path=${encodeURIComponent(p)}`, { method: 'DELETE' })
    await loadNasFiles(nasFiles.value.current_path || '')
    emit('toast', t('已刪除指定項目'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

function nasDownloadUrl(p) {
  return `/api/nas/files/download?path=${encodeURIComponent(p)}`
}

function goNasParent() {
  const cur = (nasFiles.value.current_path || '').replace(/^\/+|\/+$/g, '')
  if (!cur) return
  const parts = cur.split('/')
  parts.pop()
  loadNasFiles(parts.join('/'))
}

async function onNasDrop(ev) {
  nasDragging.value = false
  if (nasUploading.value) return
  const entries = await collectDroppedEntries(ev.dataTransfer)
  await uploadNasEntries(entries)
}

async function onNasFilesPicked(ev) {
  const entries = collectInputEntries(ev.target.files)
  if (nasFileInput.value) nasFileInput.value.value = ''
  await uploadNasEntries(entries)
}

async function onNasFolderPicked(ev) {
  const entries = collectInputEntries(ev.target.files)
  if (nasFolderInput.value) nasFolderInput.value.value = ''
  await uploadNasEntries(entries)
}

async function uploadNasEntries(entries) {
  if (!entries || !entries.length) return
  nasUploading.value = true
  nasUploadCancelled.value = false
  nasUpProg.cur = 0
  nasUpProg.tot = entries.length
  nasUpProg.pct = 0
  nasUpProg.eta = '--'
  const base = (nasFiles.value.current_path || '').replace(/^\/+|\/+$/g, '')
  const totalBytes = entries.reduce((a, it) => a + (it.file?.size || 0), 0)
  let doneBytes = 0
  const startTs = performance.now()
  let okCount = 0

  try {
    for (const it of entries) {
      if (nasUploadCancelled.value) break
      nasUpProg.cur += 1
      const cleanRel = (it.relPath || it.file.name).replace(/\\/g, '/').replace(/^\/+/, '')
      const targetPath = base ? `${base}/${cleanRel}` : cleanRel
      nasUpProg.name = cleanRel
      try {
        const resp = await fetch(`/api/nas/files/upload?path=${encodeURIComponent(targetPath)}`, {
          method: 'POST',
          body: it.file,
          credentials: 'same-origin'
        })
        if (resp.ok) okCount += 1
      } catch {}
      doneBytes += it.file?.size || 0
      const elapsed = Math.max(0.2, (performance.now() - startTs) / 1000)
      const frac = totalBytes > 0 ? doneBytes / totalBytes : nasUpProg.cur / nasUpProg.tot
      nasUpProg.pct = Math.min(100, Math.round(frac * 100))
      nasUpProg.eta = (frac > 0.02 && nasUpProg.cur < nasUpProg.tot) ? formatDuration((elapsed / frac) * (1 - frac)) : '0s'
    }
    emit('toast', nasUploadCancelled.value
      ? t('已取消上傳（已完成 {n} 個檔案）', { n: okCount })
      : t('已成功上傳 {n} 個檔案至 NAS！', { n: okCount }))
    await loadNasFiles(nasFiles.value.current_path || '')
  } finally {
    nasUploading.value = false
    nasUploadCancelled.value = false
  }
}

async function runMorningBriefing() {
  busy.value = true
  try {
    const res = await apiFetch('/api/system/morning-briefing?push_alert=true', { method: 'POST' })
    emit('toast', t('綜合晨報已生成（同步推播 {n} 個通道）', { n: res.pushed_channels || 0 }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function runDbPrune() {
  busy.value = true
  try {
    const res = await apiFetch('/api/system/maintenance/prune', { method: 'POST', body: {} })
    emit('toast', t('SQLite SD 卡瘦身完成（清理 {n} 筆舊紀錄）', { n: res.total_removed || 0 }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function logoutAllDevices() {
  if (!window.confirm(t('確定撤銷此帳號所有裝置的登入狀態？本機亦須重新登入。'))) return
  busy.value = true
  try {
    await apiFetch('/api/auth/logout-all', { method: 'POST' })
    emit('toast', t('已撤銷所有裝置憑證'))
    setTimeout(() => window.location.reload(), 800)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (props.section === 'all' || props.section === 'tft_ops') loadTftControl()
  if (props.section === 'all' || props.section === 'lan') loadLan(false)
  if (props.section === 'all' || props.section === 'ups') loadUps()
  if (props.section === 'all' || props.section === 'nas_files') loadNasFiles('')
})
</script>
