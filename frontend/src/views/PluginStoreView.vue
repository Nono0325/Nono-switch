<template>
  <div class="space-y-5">
    <!-- 頂部橫幅 -->
    <div class="rounded-2xl border border-sky-500/35 bg-gradient-to-r from-sky-950/50 via-rack-panel to-slate-900 p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
      <div class="space-y-1">
        <div class="flex items-center gap-2 flex-wrap">
          <h1 class="text-base sm:text-lg font-bold text-white">{{ $t('🧩 Rack Store · 機櫃插件應用商店') }}</h1>
          <span class="text-[10px] font-mono px-2 py-0.5 rounded-full bg-sky-500/20 text-sky-300 border border-sky-400/40">
            Manifest v2 · {{ $t('已啟用 {en}/{tot}', { en: counts.enabled ?? 0, tot: counts.installed ?? 0 }) }}
          </span>
        </div>
        <p class="text-xs text-slate-300">
          {{ $t('增刪改任一插件皆即時跨裝置同步（電腦、手機底部快捷列、首頁 Widget 與全域搜尋同步生效）') }}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button @click="exportProfile" :disabled="busy"
          class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
          {{ $t('📤 匯出插件設定檔') }}
        </button>
        <label class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-300 text-xs font-semibold transition cursor-pointer">
          <span>{{ $t('📥 匯入還原') }}</span>
          <input type="file" accept="application/json,.json" class="hidden" @change="onImportFile" />
        </label>
        <button @click="loadStore" :disabled="loading"
          class="px-3 py-1.5 rounded-xl bg-sky-600/80 hover:bg-sky-500 text-white text-xs font-semibold transition">
          {{ loading ? $t('⏳ 載入中...') : $t('🔄 重新整理') }}
        </button>
      </div>
    </div>

    <!-- 4 大分頁導覽 -->
    <div class="flex flex-wrap items-center gap-2 border-b border-rack-border pb-3">
      <button v-for="tb in storeTabs" :key="tb.id" @click="activeTab = tb.id"
        class="px-3.5 py-2 rounded-xl text-xs font-semibold transition border flex items-center gap-1.5"
        :class="activeTab === tb.id
          ? 'bg-sky-600/20 text-sky-200 border-sky-400/50 shadow-sm'
          : 'bg-rack-panel text-slate-400 border-rack-border hover:text-slate-200'">
        <span>{{ $t(tb.label) }}</span>
        <span v-if="tb.badge" class="text-[10px] font-mono px-1.5 py-0.2 rounded-full bg-slate-800 text-slate-300">{{ tb.badge }}</span>
      </button>
    </div>

    <!-- ================================================================ -->
    <!-- TAB 1: 📦 已安裝插件管理                                            -->
    <!-- ================================================================ -->
    <template v-if="activeTab === 'installed'">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <div class="flex flex-wrap items-center gap-1.5">
          <button v-for="cat in categories" :key="cat.id" @click="selectedCat = cat.id"
            class="px-2.5 py-1 rounded-lg text-[11px] font-medium border transition"
            :class="selectedCat === cat.id
              ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
              : 'bg-rack-panel text-slate-400 border-rack-border hover:text-slate-200'">
            {{ $t(cat.label) }}
          </button>
        </div>
        <input v-model="searchQuery" type="text" :placeholder="$t('搜尋已安裝插件...')"
          class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-slate-200 outline-none w-full sm:w-56" />
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
        <div v-for="p in filteredInstalled" :key="p.id"
          class="bg-rack-panel border rounded-2xl p-4 flex flex-col justify-between gap-3 transition"
          :class="p.enabled ? 'border-rack-border hover:border-sky-500/40' : 'border-slate-800 opacity-65'">
          <div class="space-y-2">
            <div class="flex items-start justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <span class="text-xl leading-none shrink-0">{{ p.icon || '🧩' }}</span>
                <div class="min-w-0">
                  <div class="text-sm font-bold text-white truncate">{{ $td(p.name) }}</div>
                  <div class="text-[10px] font-mono text-slate-400">v{{ p.version || '1.0.0' }} · {{ p.source === 'core' ? $t('系統核心') : (p.source === 'custom' ? $t('自訂外掛') : $t('官方原生')) }}</div>
                </div>
              </div>
              <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border shrink-0"
                :class="p.core ? 'bg-indigo-500/15 text-indigo-300 border-indigo-500/35' : (p.enabled ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' : 'bg-slate-800 text-slate-400 border-slate-700')">
                {{ p.core ? $t('核心保護') : (p.enabled ? $t('運行中') : $t('已停用')) }}
              </span>
            </div>
            <p class="text-xs text-slate-400 leading-relaxed line-clamp-2">{{ $td(p.description) }}</p>
          </div>

          <div class="flex items-center justify-between gap-2 pt-2 border-t border-slate-800/80 text-xs">
            <button v-if="p.enabled && p.tab_id && p.tab_id !== 'store'" @click="$emit('navigate', p.tab_id)"
              class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-sky-300 font-medium transition">
              {{ $t('開啟 →') }}
            </button>
            <span v-else class="text-[11px] text-slate-500">{{ p.core ? $t('常駐核心') : $t('已從側欄隱藏') }}</span>

            <div v-if="!p.core" class="flex items-center gap-1.5">
              <button @click="togglePlugin(p)" :disabled="busy"
                class="px-2.5 py-1 rounded-lg border text-[11px] font-medium transition"
                :class="p.enabled ? 'bg-amber-500/15 border-amber-500/40 text-amber-300 hover:bg-amber-500/25' : 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25'">
                {{ p.enabled ? $t('停用') : $t('啟用') }}
              </button>
              <button v-if="p.removable !== false" @click="removePlugin(p)" :disabled="busy"
                class="px-2.5 py-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/35 text-rose-300 text-[11px] font-medium transition">
                {{ $t('移除') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- ================================================================ -->
    <!-- TAB 2: 🛍️ 探索商店（官方原生可重裝 + Docker 一鍵容器套件 P5–P12）     -->
    <!-- ================================================================ -->
    <template v-else-if="activeTab === 'explore'">
      <div v-if="availableOfficial.length" class="space-y-3">
        <div>
          <h2 class="text-sm font-bold text-white">{{ $t('✨ 官方原生可安裝插件') }}</h2>
          <p class="text-xs text-slate-400">{{ $t('先前移除的官方輕量模組可隨時一鍵裝回，零資源浪費') }}</p>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
          <div v-for="c in availableOfficial" :key="c.id"
            class="bg-rack-panel border border-rack-border hover:border-sky-500/40 rounded-2xl p-4 flex flex-col justify-between gap-3">
            <div class="space-y-1.5">
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="text-xl">{{ c.icon || '🧩' }}</span>
                  <span class="text-sm font-bold text-white">{{ $td(c.name) }}</span>
                </div>
                <span class="text-[10px] font-mono text-slate-400">v{{ c.version }}</span>
              </div>
              <p class="text-xs text-slate-400 leading-relaxed">{{ $td(c.description) }}</p>
            </div>
            <button @click="installOfficial(c)" :disabled="busy"
              class="w-full py-1.5 rounded-xl bg-sky-600/85 hover:bg-sky-500 text-white text-xs font-semibold transition">
              {{ $t('+ 一鍵安裝') }}
            </button>
          </div>
        </div>
      </div>

      <div class="space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-sm font-bold text-white">{{ $t('🐳 一鍵容器化開源插件庫 (Docker SDK v2)') }}</h2>
            <p class="text-xs text-slate-400">{{ $t('自動檢查目標節點記憶體防 OOM、開放區網埠口並自動加入側邊欄') }}</p>
          </div>
          <label class="inline-flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
            <input type="checkbox" v-model="purgeDockerData" class="accent-rose-500" />
            <span>{{ $t('卸載容器時一併清除資料目錄') }}</span>
          </label>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
          <div v-for="dk in dockerCatalog" :key="dk.id"
            class="bg-rack-panel border border-rack-border hover:border-sky-500/40 rounded-2xl p-4 flex flex-col justify-between gap-3">
            <div class="space-y-2">
              <div class="flex items-start justify-between gap-2">
                <div class="flex items-center gap-2 min-w-0">
                  <span class="text-xl">{{ dk.icon }}</span>
                  <div class="min-w-0">
                    <div class="text-sm font-bold text-white truncate">{{ $td(dk.name) }}</div>
                    <div class="text-[10px] font-mono text-slate-400 truncate">{{ dk.code }} · {{ dk.target_node_name }} · ≥{{ dk.min_ram_mb }}MB RAM</div>
                  </div>
                </div>
                <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border shrink-0"
                  :class="dk.running ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' : (dk.installed ? 'bg-sky-500/15 text-sky-300 border-sky-500/35' : 'bg-slate-900 text-slate-400 border-slate-700')">
                  {{ dk.running ? $t('運行中') : (dk.installed ? $t('已安裝') : $t('未安裝')) }}
                </span>
              </div>
              <p class="text-xs text-slate-400 leading-relaxed">{{ $td(dk.description) }}</p>
            </div>
            <div class="flex items-center gap-2 pt-1">
              <a v-if="dk.installed && dk.service_url" :href="dk.service_url" target="_blank" rel="noopener"
                class="flex-1 text-center py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-sky-300 text-xs font-semibold transition">
                {{ $t('開啟服務 ↗') }}
              </a>
              <button v-if="!dk.installed" @click="installDocker(dk)" :disabled="dockerBusyId === dk.id"
                class="flex-1 py-1.5 rounded-xl bg-sky-600/85 hover:bg-sky-500 disabled:opacity-50 text-white text-xs font-semibold transition">
                {{ dockerBusyId === dk.id ? $t('⏳ 部署容器中...') : $t('🐳 一鍵部署') }}
              </button>
              <button v-else @click="uninstallDocker(dk)" :disabled="dockerBusyId === dk.id"
                class="px-3 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/35 text-rose-300 text-xs font-semibold transition">
                {{ dockerBusyId === dk.id ? '...' : $t('卸載') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- ================================================================ -->
    <!-- TAB 3: 🎯 場景套件包 & 備份還原                                      -->
    <!-- ================================================================ -->
    <template v-else-if="activeTab === 'bundles'">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="text-sm font-bold text-white">{{ $t('🎯 場景一鍵套件包 (Starter Bundles)') }}</h2>
          <p class="text-xs text-slate-400">{{ $t('依使用情境快速啟用整組常用插件，或勾選「獨佔套用」一鍵隱藏其他非核心模組') }}</p>
        </div>
        <label class="inline-flex items-center gap-2 text-xs text-amber-300 cursor-pointer">
          <input type="checkbox" v-model="bundleExclusive" class="accent-amber-400" />
          <span>{{ $t('獨佔套用（自動停用套件包以外的非核心官方插件）') }}</span>
        </label>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div v-for="b in bundles" :key="b.id"
          class="bg-rack-panel border rounded-2xl p-4 sm:p-5 flex flex-col justify-between gap-3.5"
          :class="b.active ? 'border-emerald-500/45' : 'border-rack-border'">
          <div class="space-y-2">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2">
                <span class="text-2xl">{{ b.icon }}</span>
                <span class="text-sm font-bold text-white">{{ $td(b.name) }}</span>
              </div>
              <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border"
                :class="b.active ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' : 'bg-slate-900 text-slate-400 border-slate-700'">
                {{ b.installed_count }} / {{ b.total_count }}
              </span>
            </div>
            <p class="text-xs text-slate-400">{{ $td(b.description) }}</p>
            <div class="flex flex-wrap gap-1.5 pt-1">
              <span v-for="nm in b.plugin_names" :key="nm"
                class="text-[10px] px-2 py-0.5 rounded-md bg-slate-900 border border-slate-800 text-slate-300">
                {{ $td(nm) }}
              </span>
            </div>
          </div>
          <button @click="applyBundle(b)" :disabled="busy"
            class="w-full py-2 rounded-xl bg-sky-600/85 hover:bg-sky-500 text-white text-xs font-semibold transition">
            {{ bundleExclusive ? $t('⚡ 獨佔套用此套件包') : $t('✨ 啟用並補齊此套件包') }}
          </button>
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div>
          <div class="font-bold text-white">{{ $t('🔄 還原原廠預設插件配置') }}</div>
          <div class="text-slate-400 mt-0.5">{{ $t('將所有官方預設模組重新裝回並啟用（會保留您自己建立的自訂外掛）') }}</div>
        </div>
        <button @click="resetDefaults" :disabled="busy"
          class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-amber-300 font-semibold transition">
          {{ $t('還原全部官方預設') }}
        </button>
      </div>
    </template>

    <!-- ================================================================ -->
    <!-- TAB 4: 🌐 GitHub Manifest v2 & 自訂插件                             -->
    <!-- ================================================================ -->
    <template v-else-if="activeTab === 'manifest'">
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <!-- GitHub Repo / Manifest JSON 一鍵安裝 -->
        <div class="bg-rack-panel border border-sky-500/35 rounded-2xl p-4 sm:p-5 space-y-3.5">
          <div>
            <h3 class="text-sm font-bold text-white">{{ $t('🌐 從 GitHub / Manifest v2 網址一鍵安裝') }}</h3>
            <p class="text-xs text-slate-400 mt-0.5">{{ $t('貼上 GitHub 倉庫網址或 rack-plugin.json 連結，安裝前先審查權限與規格（內建 SSRF 防護）') }}</p>
          </div>
          <div class="flex flex-col sm:flex-row gap-2">
            <input v-model="manifestUrl" type="text"
              :placeholder="$t('https://github.com/owner/rack-plugin-demo 或 .../rack-plugin.json')"
              class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200 font-mono outline-none" />
            <button @click="previewManifest" :disabled="manifestBusy || !manifestUrl.trim()"
              class="px-3.5 py-2 rounded-xl bg-indigo-600/85 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-semibold transition shrink-0">
              {{ manifestBusy ? $t('⏳ 讀取中...') : $t('🔍 預覽審查') }}
            </button>
          </div>

          <div v-if="manifestPreview" class="bg-slate-950/85 border border-emerald-500/40 rounded-xl p-3.5 space-y-2.5 text-xs">
            <div class="flex items-center justify-between gap-2">
              <span class="font-bold text-emerald-300">{{ manifestPreview.icon }} {{ manifestPreview.name }} (v{{ manifestPreview.version }})</span>
              <span class="text-[10px] font-mono text-slate-400">{{ manifestPreview.author }} · {{ manifestPreview.type }}</span>
            </div>
            <p class="text-slate-300">{{ manifestPreview.description }}</p>
            <div v-if="manifestPreview.permissions?.length" class="flex flex-wrap gap-1.5">
              <span class="text-[10px] text-slate-400">{{ $t('宣告權限：') }}</span>
              <span v-for="pm in manifestPreview.permissions" :key="pm"
                class="text-[10px] font-mono px-1.5 py-0.2 rounded bg-amber-500/15 text-amber-300 border border-amber-500/35">{{ pm }}</span>
            </div>
            <div class="flex items-center gap-2 pt-1">
              <button @click="confirmManifestInstall" :disabled="manifestBusy"
                class="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold transition">
                {{ $t('✅ 確認安裝此插件') }}
              </button>
              <button @click="manifestPreview = null"
                class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition">
                {{ $t('取消') }}
              </button>
            </div>
          </div>
        </div>

        <!-- 手動建立 Web / Iframe 自訂插件 -->
        <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
          <div>
            <h3 class="text-sm font-bold text-white">{{ $t('🛠️ 手動建立 Web / Iframe 自訂插件') }}</h3>
            <p class="text-xs text-slate-400 mt-0.5">{{ $t('把任何區網服務（如 Grafana、Proxmox、Portainer）整合成機櫃側欄與首頁卡片') }}</p>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
            <input v-model="customForm.name" type="text" :placeholder="$t('顯示名稱（例如：Grafana 監控）')"
              class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
            <div class="flex gap-2">
              <input v-model="customForm.icon" type="text" :placeholder="$t('圖示 Emoji')"
                class="w-20 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 text-center outline-none" />
              <select v-model="customForm.group" class="flex-1 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none">
                <option value="ai">{{ $t('AI 與學習') }}</option>
                <option value="infra">{{ $t('儲存與雲端') }}</option>
                <option value="ops">{{ $t('網路與能源') }}</option>
                <option value="extras">{{ $t('金融與資訊') }}</option>
                <option value="system">{{ $t('系統與研究') }}</option>
              </select>
            </div>
            <input v-model="customForm.embed_url" type="text" :placeholder="$t('服務網址 (http://... 或 https://...)')"
              class="sm:col-span-2 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 font-mono outline-none" />
            <input v-model="customForm.description" type="text" :placeholder="$t('簡短功能說明')"
              class="sm:col-span-2 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
          </div>
          <div class="flex items-center justify-between gap-2 pt-1 text-xs">
            <select v-model="customForm.open_mode" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none">
              <option value="iframe">{{ $t('頁內 Iframe 嵌入') }}</option>
              <option value="new_tab">{{ $t('開新分頁開啟') }}</option>
            </select>
            <button @click="createCustomPlugin" :disabled="busy || !customForm.name.trim()"
              class="px-4 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white font-semibold transition">
              {{ $t('+ 新增自訂插件') }}
            </button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t, td } = useI18n()
const emit = defineEmits(['toast', 'navigate', 'refresh'])

const activeTab = ref('installed')
const loading = ref(false)
const busy = ref(false)
const dockerBusyId = ref('')
const purgeDockerData = ref(false)
const bundleExclusive = ref(false)
const selectedCat = ref('all')
const searchQuery = ref('')

const installed = ref([])
const availableOfficial = ref([])
const dockerCatalog = ref([])
const bundles = ref([])
const counts = ref({ installed: 0, enabled: 0 })

const manifestUrl = ref('')
const manifestBusy = ref(false)
const manifestPreview = ref(null)

const customForm = reactive({
  name: '',
  icon: '🧩',
  group: 'extras',
  embed_url: '',
  open_mode: 'iframe',
  description: ''
})

const storeTabs = computed(() => [
  { id: 'installed', label: '📦 已安裝插件', badge: String(installed.value.length) },
  { id: 'explore', label: '🛍️ 探索商店 & Docker', badge: String(availableOfficial.value.length + dockerCatalog.value.length) },
  { id: 'bundles', label: '🎯 場景套件包', badge: String(bundles.value.length) },
  { id: 'manifest', label: '🌐 Manifest v2 / 自訂', badge: '' },
])

const categories = [
  { id: 'all', label: '全部' },
  { id: 'core', label: '核心系統' },
  { id: 'ai', label: 'AI 與機器人' },
  { id: 'infra', label: '儲存與影音' },
  { id: 'ops', label: '網路與安全' },
  { id: 'extras', label: '金融與資訊' },
  { id: 'custom', label: '自訂外掛' },
]

const filteredInstalled = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return installed.value.filter(p => {
    if (selectedCat.value === 'core' && !p.core) return false
    if (selectedCat.value === 'custom' && p.source !== 'custom') return false
    if (!['all', 'core', 'custom'].includes(selectedCat.value) && p.group !== selectedCat.value) return false
    if (q) {
      const hay = `${p.name || ''} ${p.description || ''} ${p.id || ''}`.toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

function applyRegistryData(data) {
  if (!data) return
  installed.value = data.plugins || []
  availableOfficial.value = data.available_catalog || []
  if (Array.isArray(data.docker_catalog)) dockerCatalog.value = data.docker_catalog
  if (Array.isArray(data.bundles)) bundles.value = data.bundles
  counts.value = data.counts || { installed: installed.value.length, enabled: installed.value.filter(x => x.enabled).length }
}

async function loadStore() {
  loading.value = true
  try {
    const data = await apiFetch('/api/plugins')
    applyRegistryData(data)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loading.value = false
  }
}

async function togglePlugin(p) {
  busy.value = true
  try {
    const res = await apiFetch(`/api/plugins/${p.id}/toggle`, { method: 'POST', body: {} })
    applyRegistryData(res.registry)
    emit('refresh')
    emit('toast', t('✓ 已更新插件狀態：{name}', { name: td(p.name) }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function removePlugin(p) {
  if (!window.confirm(t('確定要移除插件「{name}」？移除後會立即從所有裝置的側欄與快捷列隱藏（官方模組可隨時重裝）。', { name: td(p.name) }))) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/plugins/${p.id}`, { method: 'DELETE' })
    applyRegistryData(res.registry)
    emit('refresh')
    emit('toast', t('✓ 已移除插件：{name}', { name: td(p.name) }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function installOfficial(c) {
  busy.value = true
  try {
    const res = await apiFetch('/api/plugins', { method: 'POST', body: { id: c.id } })
    applyRegistryData(res.registry)
    emit('refresh')
    emit('toast', t('✓ 已重新安裝：{name}', { name: td(c.name) }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function installDocker(dk) {
  dockerBusyId.value = dk.id
  try {
    const res = await apiFetch(`/api/plugins/docker-install/${dk.id}`, { method: 'POST', body: {} })
    applyRegistryData(res.registry)
    if (Array.isArray(res.docker_catalog)) dockerCatalog.value = res.docker_catalog
    emit('refresh')
    emit('toast', t('✓ 已成功部署容器插件：{name}', { name: td(dk.name) }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    dockerBusyId.value = ''
  }
}

async function uninstallDocker(dk) {
  if (!window.confirm(t('確定要卸載容器插件「{name}」？', { name: td(dk.name) }))) return
  dockerBusyId.value = dk.id
  try {
    const res = await apiFetch(`/api/plugins/docker-uninstall/${dk.id}?purge_data=${purgeDockerData.value ? 'true' : 'false'}`, { method: 'DELETE' })
    applyRegistryData(res.registry)
    if (Array.isArray(res.docker_catalog)) dockerCatalog.value = res.docker_catalog
    emit('refresh')
    emit('toast', t('✓ 已卸載容器插件：{name}', { name: td(dk.name) }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    dockerBusyId.value = ''
  }
}

async function applyBundle(b) {
  busy.value = true
  try {
    const res = await apiFetch(`/api/plugins/bundles/${b.id}/apply`, {
      method: 'POST',
      body: { exclusive: bundleExclusive.value }
    })
    applyRegistryData(res.registry)
    if (Array.isArray(res.bundles)) bundles.value = res.bundles
    emit('refresh')
    emit('toast', t('✓ 已套用場景套件包：{name}', { name: td(b.name) }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function resetDefaults() {
  if (!window.confirm(t('確定要還原所有官方預設插件？'))) return
  busy.value = true
  try {
    const res = await apiFetch('/api/plugins/reset-defaults', { method: 'POST', body: {} })
    applyRegistryData(res.registry)
    await loadStore()
    emit('refresh')
    emit('toast', t('✓ 已還原全部官方預設插件'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function previewManifest() {
  manifestBusy.value = true
  manifestPreview.value = null
  try {
    const res = await apiFetch('/api/plugins/manifest/install', {
      method: 'POST',
      body: { url: manifestUrl.value.trim(), preview_only: true }
    })
    manifestPreview.value = res.manifest
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    manifestBusy.value = false
  }
}

async function confirmManifestInstall() {
  if (!manifestPreview.value) return
  manifestBusy.value = true
  try {
    const res = await apiFetch('/api/plugins/manifest/install', {
      method: 'POST',
      body: { url: manifestPreview.value.manifest_url || manifestUrl.value.trim(), manifest: manifestPreview.value, preview_only: false }
    })
    applyRegistryData(res.registry)
    manifestPreview.value = null
    manifestUrl.value = ''
    emit('refresh')
    emit('toast', t('✓ 已從 Manifest v2 安裝：{name}', { name: res.plugin?.name || '' }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    manifestBusy.value = false
  }
}

async function createCustomPlugin() {
  busy.value = true
  try {
    const res = await apiFetch('/api/plugins', { method: 'POST', body: { ...customForm } })
    applyRegistryData(res.registry)
    customForm.name = ''
    customForm.embed_url = ''
    customForm.description = ''
    emit('refresh')
    emit('toast', t('✓ 已新增自訂插件：{name}', { name: res.plugin?.name || '' }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function exportProfile() {
  busy.value = true
  try {
    const data = await apiFetch('/api/plugins/profile/export')
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'rack-master-plugins-profile.json'
    a.click()
    URL.revokeObjectURL(url)
    emit('toast', t('✓ 已下載插件配置檔 rack-master-plugins-profile.json'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function onImportFile(ev) {
  const f = ev.target?.files?.[0]
  if (!f) return
  busy.value = true
  try {
    const txt = await f.text()
    const parsed = JSON.parse(txt)
    const res = await apiFetch('/api/plugins/profile/import', { method: 'POST', body: parsed })
    applyRegistryData(res.registry)
    if (Array.isArray(res.bundles)) bundles.value = res.bundles
    emit('refresh')
    emit('toast', t('✓ 已成功匯入並同步插件配置！'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
    if (ev.target) ev.target.value = ''
  }
}

onMounted(() => loadStore())
</script>
