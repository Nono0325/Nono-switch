<template>
  <div class="space-y-4">
    <!-- 頂部：3-2-1 跨碟加密快照總覽 -->
    <div class="p-4 rounded-xl border border-indigo-500/35 bg-indigo-500/10 flex flex-wrap items-center justify-between gap-3">
      <div class="space-y-1">
        <div class="flex items-center gap-2 flex-wrap">
          <span class="text-sm font-bold rm-text">{{ $t('🕰️ 3-2-1 跨碟 Restic 加密快照時光機（防勒索還原）') }}</span>
          <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border"
            :class="overview.timer_active ? 'border-emerald-500/40 text-emerald-300 bg-emerald-500/15' : 'border-amber-500/40 text-amber-300 bg-amber-500/15'">
            {{ overview.timer_active ? $t('每日 03:30 排程運作中') : $t('排程待啟動') }}
          </span>
        </div>
        <div class="text-xs rm-text-secondary font-mono">
          {{ overview.source_disk }} → {{ overview.target_disk }} · {{ $t('快照數：{n} · 倉庫佔用：{mb} MB', { n: overview.snapshot_count || 0, mb: overview.repo_size_mb || 0 }) }}
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button @click="loadOverview(true)" :disabled="loading" class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs">
          {{ loading ? $t('讀取中...') : $t('重新整理快照') }}
        </button>
        <button @click="runSnapshot('fast')" :disabled="overview.running || busy"
          class="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold">
          {{ $t('⚡ 快速快照 (共享+DB)') }}
        </button>
        <button @click="runSnapshot('all')" :disabled="overview.running || busy"
          class="px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold">
          {{ overview.running ? $t('快照執行中...') : $t('📸 立即執行完整 3-2-1 快照') }}
        </button>
      </div>
    </div>

    <div v-if="overview.last_job?.message" class="p-3 rounded-xl rm-inset border border-rack-border text-xs flex items-center justify-between gap-2">
      <span class="rm-text-secondary">{{ $t('最近任務：') }}<strong class="rm-text">{{ overview.last_job.message }}</strong></span>
      <span class="font-mono text-[11px]" :class="overview.last_job.status === 'error' ? 'text-rose-400' : 'text-emerald-400'">
        {{ (overview.last_job.status || '').toUpperCase() }}
      </span>
    </div>

    <!-- 快照時間軸列表 -->
    <div class="rm-inset p-4 space-y-3">
      <div class="flex items-center justify-between">
        <h3 class="text-xs font-bold uppercase tracking-wider rm-text-muted">{{ $t('歷史加密快照時間點（AES-256 增量去重）') }}</h3>
        <span class="text-[11px] rm-text-muted">{{ $t('還原將輸出至共享資料夾 Public/_restored，絕不覆寫現有資料') }}</span>
      </div>

      <div v-if="!(overview.snapshots || []).length" class="text-xs rm-text-muted py-6 text-center">
        {{ overview.error || $t('尚無快照紀錄，請點擊上方「立即執行完整 3-2-1 快照」建立第一份加密還原點。') }}
      </div>

      <div v-else class="space-y-2 max-h-64 overflow-y-auto">
        <div v-for="s in overview.snapshots" :key="s.id"
          class="p-3 rounded-xl bg-rack-panel border border-rack-border flex flex-wrap items-center justify-between gap-2 text-xs">
          <div class="space-y-0.5">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="font-mono font-bold text-indigo-300">#{{ s.id }}</span>
              <span class="font-mono rm-text">{{ formatTime(s.time) }}</span>
              <span v-for="tg in (s.tags || [])" :key="tg" class="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 font-mono">{{ tg }}</span>
            </div>
            <div class="text-[11px] rm-text-muted font-mono">{{ (s.paths || []).join(' , ') }}</div>
          </div>
          <div class="flex items-center gap-1.5">
            <button @click="browseSnap(s.id)" :disabled="busy"
              class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-[11px]">
              {{ $t('📂 瀏覽內容') }}
            </button>
            <button @click="restorePath(s.id, (s.paths || [])[0] || '/mnt/Xavier/nas_shares')" :disabled="busy"
              class="px-2.5 py-1 rounded-lg bg-emerald-600/25 hover:bg-emerald-600/40 text-emerald-300 border border-emerald-500/40 text-[11px] font-semibold">
              {{ $t('♻️ 還原此時間點') }}
            </button>
          </div>
        </div>
      </div>

      <!-- 快照內檔案瀏覽器 -->
      <div v-if="browsingSnap" class="mt-3 p-3 rounded-xl bg-slate-950/80 border border-indigo-500/40 space-y-2">
        <div class="flex items-center justify-between text-xs">
          <span class="font-mono text-indigo-300">{{ $t('瀏覽快照 #{id} ({count} 項目)', { id: browsingSnap, count: snapFiles.length }) }}</span>
          <button @click="browsingSnap = ''" class="text-slate-400 hover:text-white text-[11px]">{{ $t('關閉瀏覽') }}</button>
        </div>
        <div class="max-h-48 overflow-y-auto divide-y divide-slate-800/70 text-[11px] font-mono">
          <div v-for="f in snapFiles" :key="f.path" class="py-1.5 flex items-center justify-between gap-2">
            <span class="truncate text-slate-300">{{ f.type === 'dir' ? '📁' : '📄' }} {{ f.path }}</span>
            <button v-if="f.path.startsWith('/mnt/Xavier/')" @click="restorePath(browsingSnap, f.path)" :disabled="busy"
              class="shrink-0 px-2 py-0.5 rounded bg-emerald-600/20 hover:bg-emerald-600/40 text-emerald-300">
              {{ $t('還原') }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Cloudflare R2 免費 10 GB 異地加密冷備設定 -->
    <div class="rm-inset p-4 space-y-3 border border-sky-500/30">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-bold rm-text">{{ $t('☁️ Cloudflare R2 免費 10 GB 異地加密冷備（核心資料庫災備）') }}</h3>
          <p class="text-[11px] rm-text-muted">
            {{ $t('Pi 4 資料庫於本機以 AES-256 加密後再上傳至 R2（雲端零明文）；同時自動雙備至 AGX SSD 與 Kali Pi 4。') }}
          </p>
        </div>
        <button @click="uploadR2Now" :disabled="busy || !r2Form.access_key_id"
          class="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-40 text-white text-xs font-semibold">
          {{ $t('⬆️ 立即加密上傳 R2') }}
        </button>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
        <label class="space-y-1">
          <span class="text-[11px] rm-text-muted">Cloudflare Account ID</span>
          <input v-model="r2Form.account_id" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono text-xs" />
        </label>
        <label class="space-y-1">
          <span class="text-[11px] rm-text-muted">{{ $t('R2 Bucket 名稱') }}</span>
          <input v-model="r2Form.bucket" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono text-xs" />
        </label>
        <label class="space-y-1">
          <span class="text-[11px] rm-text-muted">R2 Access Key ID</span>
          <input v-model="r2Form.access_key_id" autocomplete="off" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono text-xs" />
        </label>
        <label class="space-y-1">
          <span class="text-[11px] rm-text-muted">{{ r2Form.has_secret ? $t('Secret Key（已加密保存，留空不變）') : 'R2 Secret Access Key' }}</span>
          <input v-model="r2Form.secret_access_key" type="password" autocomplete="new-password" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono text-xs" />
        </label>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
        <label class="flex items-center gap-2 text-xs rm-text-secondary cursor-pointer">
          <input type="checkbox" v-model="r2Form.enabled" class="accent-sky-500 w-4 h-4" />
          <span>{{ $t('每次執行時光機快照時自動同步加密資料庫至 Cloudflare R2') }}</span>
        </label>
        <div class="flex items-center gap-3">
          <span v-if="r2Form.last_upload_key" class="text-[11px] font-mono text-emerald-400">
            {{ $t('最近上傳：') }}{{ r2Form.last_upload_key }} ({{ Math.round((r2Form.last_upload_size || 0) / 1024) }} KB)
          </span>
          <span v-else-if="r2Form.last_error" class="text-[11px] text-rose-400">{{ r2Form.last_error }}</span>
          <button @click="saveR2" :disabled="busy" class="px-3.5 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold">
            {{ $t('儲存 R2 設定') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])
const overview = ref({ snapshots: [] })
const loading = ref(false)
const busy = ref(false)
const browsingSnap = ref('')
const snapFiles = ref([])

const r2Form = reactive({
  enabled: false,
  account_id: '5ec320e3df0f3626ba4ecc111e02ca4f',
  bucket: 'rack-master-cold-backup',
  access_key_id: '',
  secret_access_key: '',
  has_secret: false,
  last_upload_key: '',
  last_upload_size: 0,
  last_error: ''
})

function formatTime(iso) {
  if (!iso) return '--'
  try {
    return new Date(iso).toLocaleString('zh-TW')
  } catch {
    return iso
  }
}

async function loadOverview(force = false) {
  loading.value = true
  try {
    const res = await apiFetch(`/api/v80/snapshots/overview${force ? '?force=true' : ''}`)
    overview.value = res || { snapshots: [] }
    if (res?.r2) {
      Object.assign(r2Form, res.r2, { secret_access_key: '' })
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loading.value = false
  }
}

async function runSnapshot(scope) {
  busy.value = true
  try {
    const res = await apiFetch('/api/v80/snapshots/run', { method: 'POST', body: { scope } })
    emit('toast', res.status === 'already_running' ? t('快照任務已在背景執行中') : t('已開始背景建立 3-2-1 加密快照'))
    setTimeout(() => loadOverview(true), 4000)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function browseSnap(snapId) {
  busy.value = true
  try {
    const res = await apiFetch(`/api/v80/snapshots/${encodeURIComponent(snapId)}/files`)
    browsingSnap.value = snapId
    snapFiles.value = res.items || []
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function restorePath(snapId, targetPath) {
  if (!confirm(t('確定要從快照 #{id} 還原「{path}」至 Public/_restored 隔離區？', { id: snapId, path: targetPath }))) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/v80/snapshots/${encodeURIComponent(snapId)}/restore`, {
      method: 'POST',
      body: { path: targetPath }
    })
    emit('toast', res.message || t('已安全還原至 Public/_restored'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function saveR2() {
  busy.value = true
  try {
    const res = await apiFetch('/api/v80/r2/config', { method: 'POST', body: { ...r2Form } })
    Object.assign(r2Form, res, { secret_access_key: '' })
    emit('toast', t('Cloudflare R2 異地冷備設定已加密儲存'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function uploadR2Now() {
  busy.value = true
  try {
    const res = await apiFetch('/api/v80/r2/upload-now', { method: 'POST' })
    emit('toast', t('資料庫已加密上傳至 R2：{key}', { key: res.object_key }))
    loadOverview(true)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => loadOverview(false))
</script>
