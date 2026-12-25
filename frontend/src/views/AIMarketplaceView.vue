<template>
  <div class="space-y-6">
    <div class="bg-white border border-[#E5E7EB] rounded-lg p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
      <div>
        <h2 class="text-base sm:text-lg font-semibold text-[#111827]">{{ $t('邊緣 AI 算力中樞與應用市集') }}</h2>
        <p class="text-xs text-[#6B7280] mt-1 leading-relaxed">{{ $t('統一調度 Jetson AGX、RTX 4070 與學校電腦（外網加密通道）之 Ollama 算力池、批次佇列與模型雷達。') }}</p>
      </div>
      <button @click="loadMarketplace" class="px-3.5 py-2 rounded-md bg-white border border-[#E5E7EB] hover:bg-[#F3F4F6] text-xs font-medium text-[#111827] transition duration-150 self-start md:self-auto">
        {{ $t('重新整理狀態') }}
      </button>
    </div>

    <!-- v8.5 邊緣 AI 市集 3 大分頁（常用模型雷達優先呈現） -->
    <div class="flex flex-wrap items-center gap-2">
      <button v-for="tb in aiTabs" :key="tb.id" @click="aiTab = tb.id"
        class="px-3.5 py-2 rounded-xl text-xs font-semibold border transition"
        :class="aiTab === tb.id ? 'rm-btn-primary border-transparent' : 'rm-inset border-rack-border rm-text-secondary hover:border-sky-400/50'">
        {{ tb.label }}
      </button>
    </div>

    <div v-if="aiTab === 'models'" class="space-y-5">
      <ElasticComputePoolCard @toast="(m, t) => $emit('toast', m, t)" />
      <ClusterBatchCard @toast="(m, t) => $emit('toast', m, t)" />
      <ModelHubPanel @toast="(m, t) => $emit('toast', m, t)" @pulled="loadMarketplace" />
    </div>

    <div v-else-if="aiTab === 'lab'" class="space-y-5">
      <PrivacySchedulerCard @toast="(m, t) => $emit('toast', m, t)" />
    </div>

    <div v-else class="space-y-5">
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div v-for="app in aiData.catalog || []" :key="app.app_id"
        class="bg-rack-panel border border-rack-border rounded-2xl p-5 flex flex-col justify-between space-y-4">
        <div class="space-y-3">
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex items-center gap-2">
                <span class="text-[11px] px-2 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">{{ $td(app.category) }}</span>
                <span v-if="app.tier === 'pro'" class="text-[10px] px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40 font-bold">PRO</span>
              </div>
              <h3 class="text-base sm:text-lg font-bold text-white mt-1.5">{{ app.name }}</h3>
              <p class="text-xs text-slate-400">{{ $td(app.subtitle) }}</p>
            </div>
            <span class="px-2.5 py-1 rounded-full text-xs font-semibold border shrink-0"
              :class="app.online ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' : 'bg-slate-800 text-slate-400 border-slate-700'">
              {{ app.online ? $t('運行中') : $t('未啟動') }}
            </span>
          </div>

          <ul class="space-y-1 text-xs text-slate-300">
            <li v-for="f in app.features" :key="f" class="flex items-center gap-1.5">
              <span class="text-emerald-400">✓</span> {{ $td(f) }}
            </li>
          </ul>

          <div v-if="app.logs_text" class="bg-slate-950 border border-slate-800 rounded-xl p-2.5 text-[11px] font-mono text-slate-300 max-h-28 overflow-y-auto whitespace-pre-wrap">{{ app.logs_text }}</div>
        </div>

        <div class="pt-3 border-t border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <select v-model="selectedTarget[app.app_id]" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-slate-200">
              <option v-for="n in deployableNodes" :key="n.id" :value="n.id">{{ n.name }} ({{ n.ip }})</option>
            </select>
            <button @click="deployApp(app)" :disabled="deployingId === app.app_id"
              class="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold transition">
              {{ deployingId === app.app_id ? $t('部署中...') : (app.online ? $t('⚡ 重新部署/修復') : $t('🚀 一鍵安裝')) }}
            </button>
          </div>
          <button v-if="app.online && ['open_webui', 'openclaw'].includes(app.app_id)"
            @click="$emit('navigate', app.app_id === 'open_webui' ? 'openwebui' : 'openclaw')"
            class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold transition">
            {{ $t('在工作台開啟介面') }}
          </button>
          <a v-else-if="app.online && app.url && app.app_id !== 'ollama'" :href="app.url" target="_blank"
            class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold transition">
            {{ $t('開啟服務介面 ↗') }}
          </a>
        </div>
      </div>
    </div>

    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-bold text-white">{{ $t('🧠 已掛載大模型清單 & 線上即時對話測試 ({host})', { host: aiData.ollama?.host || '--' }) }}</h3>
          <p class="text-xs text-slate-400">{{ $t('直接驗證 Jetson AGX Xavier GPU 推論速度與回應品質') }}</p>
        </div>
        <div class="flex items-center gap-2">
          <input v-model="pullModelName" class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs font-mono" :placeholder="$t('例如 qwen2.5:3b')" />
          <button @click="pullModel" class="px-3.5 py-1.5 bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold rounded-lg">{{ $t('⬇️ 拉取模型') }}</button>
        </div>
      </div>

      <div class="flex flex-wrap gap-2">
        <div v-for="m in (aiData.ollama?.models || [])" :key="m.name"
          class="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border text-xs font-mono transition"
          :class="chatModel === m.name ? 'bg-emerald-600/25 border-emerald-400 text-emerald-200' : 'bg-slate-900 border-slate-800 text-slate-300'">
          <button @click="chatModel = m.name" class="text-left">
            {{ m.name }} ({{ ((m.size || 0) / 1e9).toFixed(1) }} GB)
          </button>
          <button @click="deleteXavierModel(m.name)" :title="$t('移除模型')"
            class="text-rose-400 hover:text-rose-300 pl-1 border-l border-slate-700/80">✕</button>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 text-xs pb-1">
        <label class="inline-flex items-center gap-2 cursor-pointer text-slate-300">
          <input type="checkbox" v-model="autoWolOnDeep" @change="saveModelPolicy" class="accent-sky-400" />
          <span>{{ $t('🧠 S5 智慧分流：選「自動深度」且 RTX 4070 休眠時自動發送 WoL 喚醒（同時由 AGX 無縫墊檔）') }}</span>
        </label>
      </div>

      <div class="flex flex-col sm:flex-row gap-2">
        <LocalModelSelect v-model="chatModel" />
        <input v-model="chatPrompt" @keyup.enter="runQuickChat" class="flex-1 bg-slate-900 border border-slate-700 rounded-xl px-3.5 py-2 text-sm outline-none focus:border-sky-500" :placeholder="$t('輸入問題直接測試邊緣大模型推論...')" />
        <button @click="runQuickChat" :disabled="chatLoading" class="px-5 py-2 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-bold rounded-xl shrink-0">
          {{ chatLoading ? $t('推論中...') : $t('發送測試') }}
        </button>
      </div>
      <div v-if="chatReply" class="p-3.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-200 whitespace-pre-wrap leading-relaxed">{{ chatReply }}</div>
    </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import ElasticComputePoolCard from '../components/ElasticComputePoolCard.vue'
import ClusterBatchCard from '../components/ClusterBatchCard.vue'
import ModelHubPanel from '../components/ModelHubPanel.vue'
import PrivacySchedulerCard from '../components/PrivacySchedulerCard.vue'
import LocalModelSelect from '../components/LocalModelSelect.vue'

const { t } = useI18n()

const props = defineProps({
  nodes: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['toast', 'navigate'])

const aiData = ref({ ollama: { models: [] }, catalog: [] })
const aiTab = ref('models')
const aiTabs = computed(() => [
  { id: 'models', label: t('🔥 模型雷達與算力池') },
  { id: 'apps', label: t('🚀 應用部署與模型測試') },
  { id: 'lab', label: t('🧪 智慧調度實驗室') },
])
const selectedTarget = reactive({
  ollama: 'jetson_agx',
  open_webui: 'jetson_nano',
  openclaw: 'jetson_nano',
  faster_whisper: 'jetson_agx'
})
const deployingId = ref('')
const pullModelName = ref('')
const chatModel = ref('')
const chatPrompt = ref(t('請用繁體中文簡短自我介紹'))
const chatReply = ref('')
const chatLoading = ref(false)
const autoWolOnDeep = ref(true)

const deployableNodes = computed(() =>
  Object.values(props.nodes || {}).filter(n => !['switch', 'router'].includes(n.type))
)

async function loadMarketplace() {
  try {
    aiData.value = await apiFetch('/api/ai/marketplace')
    const firstModel = aiData.value?.ollama?.models?.[0]?.name
    if (firstModel && !chatModel.value) chatModel.value = firstModel
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function deployApp(app) {
  deployingId.value = app.app_id
  try {
    const target = selectedTarget[app.app_id] || deployableNodes.value[0]?.id
    await apiFetch('/api/ai/marketplace/deploy', {
      method: 'POST',
      body: { app_id: app.app_id, target_device_id: target }
    })
    emit('toast', t('已啟動背景部署 {name}', { name: app.name }))
    setTimeout(loadMarketplace, 2500)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    deployingId.value = ''
  }
}

async function pullModel() {
  if (!pullModelName.value.trim()) return
  try {
    const res = await apiFetch('/api/ai/hub/pull', { method: 'POST', body: { model: pullModelName.value.trim(), target: 'jetson_agx' } })
    emit('toast', res.message)
    pullModelName.value = ''
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function deleteXavierModel(name) {
  if (!confirm(`${t('確定移除模型')} ${name}？`)) return
  try {
    const res = await apiFetch('/api/ai/hub/delete', { method: 'POST', body: { model: name, target: 'jetson_agx' } })
    emit('toast', res.message)
    await loadMarketplace()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function runQuickChat() {
  if (!chatPrompt.value.trim()) return
  chatLoading.value = true
  chatReply.value = ''
  try {
    const res = await apiFetch('/api/local-models/chat', {
      method: 'POST',
      body: { model: chatModel.value, prompt: chatPrompt.value }
    })
    const tag = res.model ? `[${res.model} @ ${res.node_name}]\n` : ''
    chatReply.value = tag + (res.reply || JSON.stringify(res))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    chatLoading.value = false
  }
}

function onAutoRefresh() {
  loadMarketplace()
}

async function loadModelPolicy() {
  try {
    const p = await apiFetch('/api/local-models/policy')
    if (p && p.auto_wol_on_deep !== undefined) autoWolOnDeep.value = Boolean(p.auto_wol_on_deep)
  } catch {}
}

async function saveModelPolicy() {
  try {
    await apiFetch('/api/local-models/policy', { method: 'PUT', body: { auto_wol_on_deep: autoWolOnDeep.value } })
    emit('toast', t('已更新智慧 AI 雙機分流與自動喚醒策略'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

onMounted(() => {
  loadMarketplace()
  loadModelPolicy()
  window.addEventListener('rm:auto-refresh', onAutoRefresh)
})

onBeforeUnmount(() => {
  window.removeEventListener('rm:auto-refresh', onAutoRefresh)
})
</script>
