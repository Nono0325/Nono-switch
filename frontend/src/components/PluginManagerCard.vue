<template>
  <div class="space-y-5">
    <!-- 頂部統計與操作列 -->
    <div class="rm-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-base font-bold rm-text">{{ $t('🧩 微核心插件市集與模組管理中心') }}</h3>
            <span class="text-[11px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
              {{ $t('啟用 {on}/{tot}', { on: registry.counts?.enabled || 0, tot: registry.counts?.installed || 0 }) }}
            </span>
          </div>
          <p class="text-xs rm-text-muted mt-1">
            {{ $t('核心系統受保護不可刪除；所有官方外掛與自訂插件皆可自由停用、修改名稱／分組／JSON 設定或徹底刪除卸載') }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button type="button" @click="openCreateModal" class="px-3.5 py-2 rounded-xl rm-btn-primary text-xs font-semibold">
            {{ $t('+ 新增自訂插件') }}
          </button>
          <button type="button" @click="resetDefaults" :disabled="busy" class="px-3 py-2 rounded-xl rm-btn-ghost border border-rack-border text-xs">
            {{ $t('↺ 還原官方預設') }}
          </button>
        </div>
      </div>

      <!-- 篩選列 -->
      <div class="flex flex-wrap items-center gap-1.5">
        <button v-for="f in filterTabs" :key="f.id" type="button" @click="filterMode = f.id"
          class="px-3 py-1.5 rounded-lg text-xs font-medium border transition"
          :class="filterMode === f.id ? 'bg-sky-600/20 text-sky-300 border-sky-500/40' : 'rm-btn-ghost border-rack-border'">
          {{ f.label }}
        </button>
      </div>

      <!-- 已安裝插件卡片格 -->
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div v-for="p in filteredPlugins" :key="p.id"
          class="rm-inset p-4 rounded-xl border transition space-y-2.5"
          :class="p.enabled ? 'border-rack-border' : 'border-rack-border/50 opacity-65'">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2.5 min-w-0">
              <span class="text-lg shrink-0">{{ p.icon || '🧩' }}</span>
              <div class="min-w-0">
                <div class="flex items-center gap-1.5 flex-wrap">
                  <span class="text-xs font-bold rm-text truncate">{{ $td(p.name) }}</span>
                  <span class="text-[10px] font-mono rm-text-muted">v{{ p.version }}</span>
                  <span v-if="p.core" class="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">
                    {{ $t('核心受保護') }}
                  </span>
                  <span v-else-if="p.source === 'custom'" class="text-[10px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/30">
                    {{ $t('自訂插件') }}
                  </span>
                  <span v-else class="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/25">
                    {{ $t('官方外掛') }}
                  </span>
                </div>
                <div class="text-[11px] rm-text-muted mt-0.5 line-clamp-2">{{ $td(p.description) }}</div>
              </div>
            </div>
            <label v-if="!p.core" class="inline-flex items-center cursor-pointer shrink-0" :title="$t('啟用或停用此插件')">
              <input type="checkbox" :checked="p.enabled" :disabled="busy" @change="toggleOne(p)" class="accent-emerald-500 w-4 h-4" />
            </label>
          </div>

          <div class="flex items-center justify-between gap-2 pt-2 border-t border-rack-border/60 text-[11px]">
            <span class="font-mono rm-text-muted truncate">{{ p.id }} · {{ groupLabel(p.group) }}</span>
            <div class="flex items-center gap-1.5 shrink-0">
              <button type="button" @click="openEditModal(p)" :disabled="busy"
                class="px-2.5 py-1 rounded-lg bg-sky-600/20 hover:bg-sky-600/40 text-sky-300 font-medium transition">
                {{ $t('✏️ 修改') }}
              </button>
              <button v-if="p.removable && !p.core" type="button" @click="deleteOne(p)" :disabled="busy"
                class="px-2.5 py-1 rounded-lg bg-rose-600/20 hover:bg-rose-600/40 text-rose-300 font-medium transition">
                {{ $t('🗑️ 刪除') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Plugin SDK v2：一鍵容器化插件商店 (P5–P10) -->
    <div v-if="(registry.docker_catalog || []).length" class="rm-card p-5 space-y-3">
      <div>
        <h4 class="text-sm font-bold rm-text">{{ $t('🐳 一鍵容器化插件商店 (Plugin SDK v2 · P5–P10)') }}</h4>
        <p class="text-xs rm-text-muted mt-0.5">{{ $t('部署前自動檢查目標節點可用記憶體防 OOM，透過 SSH TOFU 安全部署、開通區網 UFW 並自動註冊側邊欄') }}</p>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div v-for="d in registry.docker_catalog" :key="d.id" class="rm-inset p-4 rounded-xl border border-rack-border space-y-2.5">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="text-base">{{ d.icon }}</span>
                <span class="text-xs font-bold rm-text">{{ d.code }} · {{ $td(d.name) }}</span>
                <span class="text-[10px] font-mono px-1.5 py-0.5 rounded"
                  :class="d.running ? 'bg-emerald-500/15 text-emerald-300' : (d.installed ? 'bg-amber-500/15 text-amber-300' : 'bg-slate-800 text-slate-400')">
                  {{ d.running ? $t('運行中') : (d.installed ? $t('已安裝') : $t('未安裝')) }}
                </span>
              </div>
              <div class="text-[11px] rm-text-muted mt-1">{{ $td(d.description) }}</div>
            </div>
          </div>
          <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-rack-border/60 text-[11px]">
            <span class="font-mono rm-text-muted">{{ d.target_node_name }} :{{ d.host_port }} · ≥{{ d.min_ram_mb }}MB</span>
            <div class="flex items-center gap-1.5">
              <a v-if="d.installed && d.service_url" :href="d.service_url" target="_blank" rel="noopener"
                class="px-2.5 py-1 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/40 text-emerald-300 font-medium">
                {{ $t('↗ 開啟') }}
              </a>
              <button v-if="!d.installed" type="button" @click="installDocker(d)" :disabled="busy"
                class="px-3 py-1 rounded-lg rm-btn-primary font-semibold">
                {{ busy ? $t('部署中...') : $t('+ 一鍵安裝') }}
              </button>
              <button v-else type="button" @click="uninstallDocker(d)" :disabled="busy"
                class="px-2.5 py-1 rounded-lg bg-rose-600/20 hover:bg-rose-600/40 text-rose-300 font-medium">
                {{ $t('🗑️ 卸載容器') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 可一鍵重新安裝之官方目錄 -->
    <div v-if="(registry.available_catalog || []).length" class="rm-card p-5 space-y-3">
      <h4 class="text-sm font-bold rm-text">{{ $t('📦 可重新安裝之官方插件 ({n} 項)', { n: registry.available_catalog.length }) }}</h4>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div v-for="c in registry.available_catalog" :key="c.id" class="rm-inset p-3.5 rounded-xl flex items-center justify-between gap-3">
          <div class="min-w-0">
            <div class="text-xs font-semibold rm-text truncate">{{ c.icon }} {{ $td(c.name) }} <span class="font-mono text-[10px] rm-text-muted">v{{ c.version }}</span></div>
            <div class="text-[11px] rm-text-muted truncate mt-0.5">{{ $td(c.description) }}</div>
          </div>
          <button type="button" @click="reinstallOfficial(c)" :disabled="busy"
            class="px-3 py-1.5 rounded-lg bg-emerald-600/25 hover:bg-emerald-600 text-emerald-200 text-xs font-semibold shrink-0">
            {{ $t('+ 安裝') }}
          </button>
        </div>
      </div>
    </div>

    <!-- 新增 / 修改插件彈窗 -->
    <div v-if="editor.open" class="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div class="rm-card max-w-lg w-full p-5 space-y-4 border border-sky-500/40 shadow-2xl">
        <div class="flex items-center justify-between">
          <h4 class="text-sm font-bold rm-text">
            {{ editor.isNew ? $t('➕ 新增自訂機櫃插件') : $t('✏️ 修改插件設定：{name}', { name: editor.form.name }) }}
          </h4>
          <button type="button" @click="editor.open = false" class="text-xs rm-text-muted hover:rm-text">✕</button>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <div v-if="editor.isNew">
            <label class="block rm-text-muted mb-1">{{ $t('插件 ID (英數底線，留空自動產生)') }}</label>
            <input v-model="editor.form.id" class="w-full rm-inset px-3 py-1.5 font-mono rm-text" placeholder="custom_grafana" />
          </div>
          <div>
            <label class="block rm-text-muted mb-1">{{ $t('顯示名稱') }}</label>
            <input v-model="editor.form.name" class="w-full rm-inset px-3 py-1.5 rm-text" />
          </div>
          <div>
            <label class="block rm-text-muted mb-1">{{ $t('圖示 Emoji') }}</label>
            <input v-model="editor.form.icon" class="w-full rm-inset px-3 py-1.5 rm-text" placeholder="🧩" />
          </div>
          <div v-if="!editor.form.core">
            <label class="block rm-text-muted mb-1">{{ $t('側邊欄分組') }}</label>
            <select v-model="editor.form.group" class="w-full rm-inset px-3 py-1.5 rm-text">
              <option value="home">{{ $t('總覽') }}</option>
              <option value="ai">{{ $t('AI 與學習') }}</option>
              <option value="infra">{{ $t('儲存與雲端') }}</option>
              <option value="ops">{{ $t('網路與能源') }}</option>
              <option value="extras">{{ $t('金融與資訊') }}</option>
              <option value="system">{{ $t('系統與研究') }}</option>
            </select>
          </div>
          <div v-if="editor.isNew || editor.form.source === 'custom'" class="sm:col-span-2">
            <label class="block rm-text-muted mb-1">{{ $t('嵌入網址 (如 http://192.168.x.x:3000 或 /embed/...)') }}</label>
            <input v-model="editor.form.embed_url" class="w-full rm-inset px-3 py-1.5 font-mono rm-text" placeholder="http://192.168.x.x:3001" />
          </div>
          <div v-if="editor.isNew || editor.form.source === 'custom'">
            <label class="block rm-text-muted mb-1">{{ $t('開啟方式') }}</label>
            <select v-model="editor.form.open_mode" class="w-full rm-inset px-3 py-1.5 rm-text">
              <option value="iframe">{{ $t('內嵌工作台 (Iframe)') }}</option>
              <option value="new_tab">{{ $t('獨立卡片 + 新分頁開啟') }}</option>
            </select>
          </div>
          <div class="sm:col-span-2">
            <label class="block rm-text-muted mb-1">{{ $t('功能描述') }}</label>
            <input v-model="editor.form.description" class="w-full rm-inset px-3 py-1.5 rm-text" />
          </div>
          <div class="sm:col-span-2">
            <label class="block rm-text-muted mb-1">{{ $t('進階組態 (JSON)') }}</label>
            <textarea v-model="editor.form.configText" rows="3" class="w-full rm-inset px-3 py-2 font-mono text-[11px] rm-text"></textarea>
          </div>
        </div>

        <div class="flex justify-end gap-2 pt-2">
          <button type="button" @click="editor.open = false" class="px-3.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs">{{ $t('取消') }}</button>
          <button type="button" @click="saveEditor" :disabled="busy" class="px-4 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold">
            {{ busy ? $t('儲存中...') : $t('儲存變更') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t, td } = useI18n()
const emit = defineEmits(['refresh', 'toast'])

const registry = ref({ plugins: [], available_catalog: [], counts: {} })
const filterMode = ref('all')
const busy = ref(false)
const editor = reactive({
  open: false,
  isNew: false,
  form: {
    id: '',
    name: '',
    icon: '🧩',
    group: 'extras',
    description: '',
    embed_url: '',
    open_mode: 'iframe',
    core: false,
    source: 'custom',
    configText: '{}',
  },
})

const filterTabs = computed(() => [
  { id: 'all', label: t('全部模組') },
  { id: 'official', label: t('官方外掛') },
  { id: 'custom', label: t('自訂插件') },
  { id: 'core', label: t('核心受保護') },
])

const filteredPlugins = computed(() => {
  const list = registry.value.plugins || []
  if (filterMode.value === 'core') return list.filter(p => p.core)
  if (filterMode.value === 'official') return list.filter(p => !p.core && p.source === 'official')
  if (filterMode.value === 'custom') return list.filter(p => p.source === 'custom')
  return list
})

function groupLabel(g) {
  const map = {
    home: t('總覽'),
    ai: t('AI 與學習'),
    infra: t('儲存與雲端'),
    ops: t('網路與能源'),
    extras: t('金融與資訊'),
    system: t('系統與研究'),
  }
  return map[g] || g
}

async function loadPlugins() {
  try {
    registry.value = await apiFetch('/api/plugins')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

function openCreateModal() {
  editor.isNew = true
  editor.form = {
    id: '',
    name: '',
    icon: '🧩',
    group: 'extras',
    description: '',
    embed_url: '',
    open_mode: 'iframe',
    core: false,
    source: 'custom',
    configText: '{}',
  }
  editor.open = true
}

function openEditModal(p) {
  editor.isNew = false
  editor.form = {
    id: p.id,
    name: p.name,
    icon: p.icon || '🧩',
    group: p.group || 'extras',
    description: p.description || '',
    embed_url: p.embed_url || '',
    open_mode: p.open_mode || 'iframe',
    core: Boolean(p.core),
    source: p.source || 'official',
    configText: JSON.stringify(p.config || {}, null, 2),
  }
  editor.open = true
}

async function saveEditor() {
  busy.value = true
  try {
    const payload = {
      id: editor.form.id,
      name: editor.form.name,
      icon: editor.form.icon,
      group: editor.form.group,
      description: editor.form.description,
      embed_url: editor.form.embed_url,
      open_mode: editor.form.open_mode,
      config: editor.form.configText,
    }
    const res = editor.isNew
      ? await apiFetch('/api/plugins', { method: 'POST', body: payload })
      : await apiFetch(`/api/plugins/${editor.form.id}`, { method: 'PUT', body: payload })
    if (res.registry) registry.value = res.registry
    editor.open = false
    emit('toast', editor.isNew ? t('已安裝自訂插件') : t('已更新插件設定'))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function toggleOne(p) {
  busy.value = true
  try {
    const res = await apiFetch(`/api/plugins/${p.id}/toggle`, { method: 'POST', body: { enabled: !p.enabled } })
    if (res.registry) registry.value = res.registry
    emit('toast', !p.enabled ? t('已啟用插件：{name}', { name: td(p.name) }) : t('已停用插件：{name}', { name: td(p.name) }))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function deleteOne(p) {
  if (!confirm(t('確定刪除插件「{name}」？（官方外掛日後仍可於下方目錄一鍵重裝）', { name: td(p.name) }))) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/plugins/${p.id}`, { method: 'DELETE' })
    if (res.registry) registry.value = res.registry
    emit('toast', t('已刪除插件：{name}', { name: td(p.name) }))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function reinstallOfficial(c) {
  busy.value = true
  try {
    const res = await apiFetch('/api/plugins', { method: 'POST', body: { id: c.id } })
    if (res.registry) registry.value = res.registry
    emit('toast', t('已重新安裝插件：{name}', { name: td(c.name) }))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function resetDefaults() {
  if (!confirm(t('確定還原所有官方預設插件？（您的自訂插件會完整保留）'))) return
  busy.value = true
  try {
    const res = await apiFetch('/api/plugins/reset-defaults', { method: 'POST' })
    if (res.registry) registry.value = res.registry
    emit('toast', t('已還原所有官方預設插件'))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function installDocker(d) {
  if (!confirm(t('確定於「{node}」一鍵安裝容器插件「{name}」？（將自動檢查可用記憶體並開通區網埠口 :{port}）', { node: d.target_node_name, name: td(d.name), port: d.host_port }))) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/plugins/docker-install/${d.id}`, { method: 'POST', body: { node_id: d.target_node } })
    if (res.registry) registry.value = { ...res.registry, docker_catalog: res.docker_catalog || [] }
    emit('toast', t('已成功部署容器插件：{name}', { name: td(d.name) }))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function uninstallDocker(d) {
  if (!confirm(t('確定卸載容器插件「{name}」？（將移除容器但預設保留您的資料夾檔案）', { name: td(d.name) }))) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/plugins/docker-uninstall/${d.id}?node_id=${encodeURIComponent(d.target_node)}&purge_data=false`, { method: 'DELETE' })
    if (res.registry) registry.value = { ...res.registry, docker_catalog: res.docker_catalog || [] }
    emit('toast', t('已卸載容器插件：{name}', { name: td(d.name) }))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(loadPlugins)
</script>
