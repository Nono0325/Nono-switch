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

    <!-- 2.8 吋 ILI9341 方案 D 雙態觸控螢幕即時預覽 (320×240) -->
    <div v-if="section === 'all' || section === 'tft_ops'" class="rm-inset p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div class="text-xs font-semibold rm-text">{{ $t('2.8 吋 320×240 SPI 觸控螢幕即時預覽（方案 D 雙態旗艦版）') }}</div>
          <div class="text-[11px] rm-text-muted">{{ $t('雙獨立 SPI0(顯示) + SPI1(觸控) 全腳位分開零共用，避開繼電器 BCM 17/27/22') }}</div>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
          <button v-for="s in tftScreens" :key="s.id" @click="selectTftScreen(s.id)"
            class="px-2.5 py-1 rounded-md border transition"
            :class="tftScreen === s.id ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
            {{ s.label }}
          </button>
        </div>
      </div>
      <div class="flex flex-col sm:flex-row items-start sm:items-center gap-4">
        <img :src="tftPreviewUrl" alt="TFT 320x240 Preview"
          class="w-[320px] h-[240px] rounded-xl border-2 border-rack-border bg-black object-contain shrink-0" />
        <div class="text-xs rm-text-secondary space-y-2 leading-relaxed">
          <p>{{ $t('待機 30 秒自動切回沉浸式大字鐘／天氣／功耗波形看板；輕觸任一處即可進入 4 頁籤與 3×2 防誤觸巨型快控鍵。') }}</p>
          <p class="font-mono text-[11px] rm-text-muted">LCD(SPI0): CS=8 SDI=10 SDO=9 SCK=11 DC=24 RST=25 LED=12</p>
          <p class="font-mono text-[11px] rm-text-muted">Touch(SPI1): T_CS=18 T_DO=19 T_DIN=20 T_CLK=21 T_IRQ=23</p>
          <button @click="refreshTft" class="px-3 py-1 rounded-lg rm-btn-ghost text-xs">{{ $t('刷新螢幕預覽') }}</button>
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

const tftPreviewUrl = computed(() => {
  const tok = encodeURIComponent(getAuthToken() || '')
  return `/api/tft/preview.png?screen=${tftScreen.value}&token=${tok}&_t=${tftNonce.value}`
})

function selectTftScreen(id) {
  tftScreen.value = id
  tftNonce.value = Date.now()
}
function refreshTft() {
  tftNonce.value = Date.now()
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
  loadLan(false)
  loadUps()
  loadNasFiles('')
})
</script>
