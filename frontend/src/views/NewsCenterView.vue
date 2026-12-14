<template>
  <div class="space-y-5">
    <div class="bg-gradient-to-r from-indigo-950/60 via-rack-panel to-sky-950/60 border border-sky-500/35 rounded-2xl p-4 sm:p-5 shadow-lg space-y-4">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div>
          <div class="flex items-center gap-2 flex-wrap">
            <h2 class="text-base sm:text-lg font-bold text-white">{{ $t('🌍 每日國際新聞情報中心 & AI 繁中晨報') }}</h2>
            <span class="text-[10px] px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-300 border border-sky-500/30 font-semibold">
              {{ $t('BBC · NPR · CNBC · CoinDesk · HackerNews · CNA · iThome') }}
            </span>
          </div>
          <p class="text-xs text-slate-300 mt-1">
            {{ $t('100% 免費國際權威公開 RSS 即時聚合 · SQLite 30 天離線快取 · 機櫃 AI 每日定時整理繁體中文晨報並推播') }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button @click="syncNow" :disabled="syncing || busy"
            class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
            {{ syncing ? $t('⏳ 抓取國際頭條中...') : $t('🔄 立即同步國際新聞') }}
          </button>
          <button @click="generateBriefing" :disabled="briefBusy || busy"
            class="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 text-xs font-bold shadow transition">
            {{ briefBusy ? $t('⏳ AI 整理晨報中...') : $t('🤖 立即生成 AI 繁中晨報') }}
          </button>
          <button @click="showCustomNeeds = !showCustomNeeds"
            class="px-3 py-2 rounded-xl bg-indigo-950/80 hover:bg-indigo-900/70 border border-indigo-500/40 text-indigo-200 text-xs font-semibold transition">
            {{ $t('🎯 自訂新聞需求') }} {{ showCustomNeeds ? '▲' : '▼' }}
          </button>
          <button @click="showSources = !showSources"
            class="px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-slate-300 text-xs font-semibold transition">
            {{ $t('📡 來源與排程') }} {{ showSources ? '▲' : '▼' }}
          </button>
        </div>
      </div>

      <!-- 🎯 個人化新聞需求與關鍵字追蹤設定 -->
      <div v-if="showCustomNeeds" class="bg-slate-950/85 border border-indigo-500/35 rounded-xl p-4 space-y-3.5 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-800">
          <div>
            <div class="font-bold text-indigo-300">{{ $t('🎯 個人新聞需求與自訂 AI 晨報指令') }}</div>
            <div class="text-[11px] text-slate-400">{{ $t('設定您想追蹤的主題關鍵字、排除雜訊與專屬晨報撰寫要求，AI 會自動優先剖析符合需求的頭條') }}</div>
          </div>
          <button @click="saveSettings" :disabled="busy" class="px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-bold">
            {{ $t('💾 儲存我的需求') }}
          </button>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <label class="space-y-1">
            <span class="block text-[11px] text-slate-300 font-semibold">{{ $t('⭐ 特別關注關鍵字（逗號分隔，命中文章自動高亮）') }}</span>
            <input v-model="sched.focus_keywords" type="text"
              :placeholder="$t('例如：AI 晶片, 台積電, NVIDIA, 資安漏洞, Bitcoin')"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-100 outline-none focus:border-indigo-400" />
          </label>
          <label class="space-y-1">
            <span class="block text-[11px] text-slate-300 font-semibold">{{ $t('🚫 自動排除關鍵字（逗號分隔，隱藏雜訊）') }}</span>
            <input v-model="sched.exclude_keywords" type="text"
              :placeholder="$t('例如：娛樂, 八卦, 體育, 影劇')"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-100 outline-none focus:border-rose-400" />
          </label>
        </div>

        <label class="block space-y-1">
          <span class="block text-[11px] text-slate-300 font-semibold">{{ $t('🤖 自訂 AI 晨報撰寫需求（選填）') }}</span>
          <textarea v-model="sched.custom_prompt" rows="2"
            :placeholder="$t('例如：請重點分析對台灣半導體供應鏈與開源 AI 生態的影響，每點加上 1 句實務觀察，總字數 400 字以內...')"
            class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-100 outline-none focus:border-indigo-400 resize-y"></textarea>
        </label>

        <!-- 一鍵加入關鍵字專屬新聞源 (Google News 免費 RSS) -->
        <div class="pt-2 border-t border-slate-800 space-y-1.5">
          <div class="text-[11px] font-semibold text-emerald-300">{{ $t('🔍 一鍵新增關鍵字即時追蹤新聞源（免 API Key）') }}</div>
          <div class="grid grid-cols-1 sm:grid-cols-4 gap-2">
            <input v-model="kwSrc.keyword" @keyup.enter="addKeywordSource" type="text"
              :placeholder="$t('輸入想追蹤的主題（如：台積電、OpenAI）')"
              class="sm:col-span-2 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-100 outline-none" />
            <select v-model="kwSrc.lang" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none">
              <option value="zh-TW">{{ $t('🇹🇼 繁體中文新聞') }}</option>
              <option value="en">{{ $t('🌐 英文國際新聞') }}</option>
            </select>
            <button @click="addKeywordSource" :disabled="busy || !kwSrc.keyword.trim()"
              class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white font-semibold">
              {{ $t('+ 建立並同步追蹤') }}
            </button>
          </div>
        </div>
      </div>

      <div v-if="showSources" class="bg-slate-950/80 border border-slate-800 rounded-xl p-4 space-y-3.5 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-slate-800">
          <div class="flex flex-wrap items-center gap-3">
            <label class="inline-flex items-center gap-1.5 font-semibold text-slate-200 cursor-pointer">
              <input type="checkbox" v-model="sched.daily_briefing_enabled" class="accent-amber-400" />
              <span>{{ $t('⏰ 每日自動生成國際晨報並推播') }}</span>
            </label>
            <input v-model="sched.daily_briefing_time" type="time" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-slate-200 font-mono" />
            <LocalModelSelect v-model="sched.briefing_model" />
          </div>
          <button @click="saveSettings" :disabled="busy" class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold">
            {{ $t('💾 儲存晨報排程') }}
          </button>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
          <div v-for="s in (overview.sources || [])" :key="s.id"
            class="p-2.5 rounded-lg bg-slate-900 border border-slate-800 flex items-center justify-between gap-2">
            <label class="flex items-center gap-2 min-w-0 cursor-pointer">
              <input type="checkbox" :checked="s.enabled" @change="toggleSource(s.id, $event.target.checked)" class="accent-sky-500" />
              <span class="truncate text-slate-200">{{ s.name }}</span>
            </label>
            <button v-if="!s.builtin" @click="deleteSource(s.id)" class="text-rose-400 hover:text-rose-300 text-[10px]">{{ $t('刪除') }}</button>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-4 gap-2 pt-1">
          <input v-model="newSrc.name" type="text" :placeholder="$t('自訂媒體名稱 (如 Reuters)')" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none" />
          <select v-model="newSrc.category" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none">
            <option value="world">{{ $t('🌍 國際要聞') }}</option>
            <option value="finance">{{ $t('💰 財經與加密') }}</option>
            <option value="tech">{{ $t('🤖 AI 與科技') }}</option>
            <option value="security">{{ $t('🛡️ 資安快報') }}</option>
            <option value="taiwan">{{ $t('🇹🇼 台灣焦點') }}</option>
          </select>
          <input v-model="newSrc.url" type="text" placeholder="https://.../rss.xml" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none font-mono" />
          <button @click="addSource" :disabled="busy || !newSrc.name || !newSrc.url" class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold">
            {{ $t('+ 新增 RSS 來源') }}
          </button>
        </div>
      </div>

      <div v-if="activeBriefing" class="bg-slate-950/85 border border-slate-800 rounded-xl p-4 space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <span class="text-sm font-bold text-amber-300">{{ activeBriefing.title }}</span>
            <span class="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-sky-300 font-mono">
              {{ activeBriefing.engine === 'openclaw_ollama' ? 'AI ' + activeBriefing.model_name : $t('結構化精選晨報') }}
            </span>
          </div>
          <div class="flex items-center gap-2 text-[11px]">
            <button @click="copyToOpenClaw" class="px-2.5 py-1 rounded-lg bg-indigo-600/30 hover:bg-indigo-600/50 text-indigo-200 font-semibold">
              {{ $t('📋 複製去問 OpenClaw') }}
            </button>
            <button @click="openInWorkspace"
              class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-amber-200 font-semibold">
              {{ $t('🦞 在工作台開啟 OpenClaw') }}
            </button>
          </div>
        </div>
        <pre class="text-xs sm:text-sm text-slate-200 whitespace-pre-wrap font-sans leading-relaxed max-h-60 overflow-y-auto pr-1">{{ activeBriefing.briefing_md }}</pre>
        <div v-if="(overview.briefings || []).length > 1" class="flex items-center gap-1.5 pt-1.5 border-t border-slate-800/80 overflow-x-auto">
          <span class="text-[10px] text-slate-500 shrink-0">{{ $t('歷史晨報:') }}</span>
          <button v-for="(b, idx) in (overview.briefings || []).slice(0, 6)" :key="b.id" @click="selectedBriefIdx = idx"
            class="px-2 py-0.5 rounded text-[10px] font-mono shrink-0"
            :class="selectedBriefIdx === idx ? 'bg-amber-500/25 text-amber-200 border border-amber-400/40' : 'bg-slate-900 text-slate-400'">
            {{ b.date_str }}
          </button>
        </div>
      </div>
      <div v-else class="py-6 text-center text-xs text-slate-400 bg-slate-950/60 border border-slate-800 rounded-xl">
        {{ $t('尚未生成今日國際晨報，點擊右上角「🤖 立即生成 AI 繁中晨報」即可由機櫃 AI 翻譯並整理今日重點！') }}
      </div>
    </div>

    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="flex items-center gap-1.5 flex-wrap">
        <button v-for="c in catTabs" :key="c.id" @click="selectCategory(c.id)"
          class="px-3 py-1.5 rounded-xl text-xs font-semibold border transition"
          :class="activeCat === c.id ? 'bg-sky-600 text-white border-sky-400' : 'bg-rack-panel text-slate-300 border-rack-border hover:border-slate-600'">
          {{ c.label }}
        </button>
      </div>
      <div class="flex items-center gap-2">
        <input v-model="searchQuery" @keyup.enter="fetchOverview()" type="text" :placeholder="$t('搜尋國際新聞關鍵字 (如 AI, Fed, Bitcoin)...')"
          class="w-full sm:w-64 bg-rack-panel border border-rack-border focus:border-sky-400 rounded-xl px-3 py-1.5 text-xs text-slate-200 outline-none" />
        <button @click="fetchOverview()" class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 shrink-0">{{ $t('搜尋') }}</button>
      </div>
    </div>

    <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
      <div v-for="a in (overview.articles || [])" :key="a.id"
        class="bg-rack-panel border border-rack-border hover:border-sky-500/40 rounded-2xl p-4 flex flex-col justify-between gap-3 transition">
        <div class="space-y-2">
          <div class="flex items-center justify-between gap-2 text-[11px]">
            <div class="flex items-center gap-1.5 min-w-0 flex-wrap">
              <span class="px-2 py-0.5 rounded font-semibold shrink-0" :class="catBadgeClass(a.category)">
                {{ catLabel(a.category) }}
              </span>
              <span v-if="a.matched_focus && a.matched_focus.length"
                class="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-400/40 font-semibold shrink-0">
                🎯 {{ a.matched_focus[0] }}
              </span>
              <span class="text-slate-400 truncate font-mono">{{ a.source_name }}</span>
            </div>
            <button @click="toggleBookmark(a)" class="text-sm shrink-0 transition" :title="a.bookmarked ? $t('取消收藏') : $t('加入收藏')">
              {{ a.bookmarked ? '⭐' : '☆' }}
            </button>
          </div>

          <a :href="a.link" target="_blank" class="block text-sm font-bold text-white hover:text-sky-300 leading-snug transition">
            {{ a.title }}
          </a>
          <p v-if="a.summary" class="text-xs text-slate-400 line-clamp-3 leading-relaxed">
            {{ a.summary }}
          </p>
          <div v-if="a.title_zh" class="rm-inset p-2.5 space-y-1 text-xs">
            <div class="text-[10px] font-semibold text-sky-400">{{ $t('繁體中文 AI 快譯') }}</div>
            <div class="font-semibold rm-text leading-snug">{{ a.title_zh }}</div>
            <p v-if="a.summary_zh" class="rm-text-secondary leading-relaxed">{{ a.summary_zh }}</p>
          </div>
        </div>

        <div class="pt-2 border-t border-slate-800/80 flex items-center justify-between gap-2 text-[11px] text-slate-500 font-mono">
          <span>{{ formatDate(a.published_ts) }}</span>
          <div class="flex items-center gap-2 font-sans">
            <button v-if="needsTranslate(a) && !a.title_zh" @click="translateArticle(a)" :disabled="translatingId === a.id"
              class="px-2 py-0.5 rounded border border-rack-border rm-btn-ghost text-[11px] font-medium transition">
              {{ translatingId === a.id ? $t('翻譯中...') : $t('🌐 繁中快譯') }}
            </button>
            <a :href="a.link" target="_blank" class="text-sky-400 hover:text-sky-300 font-semibold">{{ $t('閱讀原文 ↗') }}</a>
          </div>
        </div>
      </div>
    </div>

    <div v-if="!(overview.articles || []).length" class="py-12 text-center text-xs text-slate-500 bg-rack-panel border border-rack-border rounded-2xl">
      {{ $t('目前尚無符合條件的新聞，請點擊上方「🔄 立即同步國際新聞」抓取全球最新頭條！') }}
    </div>

    <div class="rm-inset px-4 py-3 text-[11px] rm-text-muted leading-relaxed">
      <strong class="rm-text-secondary">{{ $t('第三方新聞版權聲明：') }}</strong>
      {{ $t('本頁面僅擷取各媒體公開提供之 RSS / Atom 標題、簡短公開摘要與原始報導連結，所有報導著作權均歸原出版機構所有。AI 晨報僅供個人內網閱讀參考，嚴禁未經授權轉載或商業再分發。') }}
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import LocalModelSelect from '../components/LocalModelSelect.vue'

const { t, locale } = useI18n()
const emit = defineEmits(['toast', 'navigate'])

const overview = ref({})
const activeCat = ref('all')
const searchQuery = ref('')
const showSources = ref(false)
const showCustomNeeds = ref(false)
const syncing = ref(false)
const briefBusy = ref(false)
const busy = ref(false)
const translatingId = ref('')
const selectedBriefIdx = ref(0)

const sched = reactive({
  daily_briefing_enabled: true,
  daily_briefing_time: '08:00',
  briefing_model: '',
  focus_keywords: '',
  exclude_keywords: '',
  custom_prompt: ''
})

const newSrc = reactive({ name: '', category: 'world', url: '' })
const kwSrc = reactive({ keyword: '', category: 'tech', lang: 'zh-TW' })

const catTabs = computed(() => [
  { id: 'all', label: t('📰 全部國際') },
  { id: 'focus', label: t('🎯 符合我的關注') },
  { id: 'world', label: t('🌍 國際要聞') },
  { id: 'finance', label: t('💰 財經與加密') },
  { id: 'tech', label: t('🤖 AI 與科技') },
  { id: 'security', label: t('🛡️ 資安快報') },
  { id: 'taiwan', label: t('🇹🇼 台灣焦點') },
  { id: 'bookmarked', label: t('⭐ 我的收藏') }
])

const activeBriefing = computed(() => {
  const list = overview.value.briefings || []
  return list[selectedBriefIdx.value] || list[0] || null
})

function catLabel(c) {
  const m = { world: t('國際'), finance: t('財經'), tech: t('科技AI'), security: t('資安'), taiwan: t('台灣') }
  return m[c] || c
}

function catBadgeClass(c) {
  if (c === 'finance') return 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
  if (c === 'tech') return 'bg-indigo-500/15 text-indigo-300 border border-indigo-500/30'
  if (c === 'security') return 'bg-rose-500/15 text-rose-300 border border-rose-500/30'
  if (c === 'taiwan') return 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
  return 'bg-sky-500/15 text-sky-300 border border-sky-500/30'
}

function formatDate(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString(locale.value || 'zh-TW', { hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

async function fetchOverview(initCfg = false) {
  try {
    const params = new URLSearchParams()
    if (activeCat.value === 'bookmarked') {
      params.set('bookmarked', 'true')
    } else if (activeCat.value === 'focus') {
      params.set('focus_only', 'true')
    } else if (activeCat.value !== 'all') {
      params.set('category', activeCat.value)
    }
    if (searchQuery.value.trim()) params.set('q', searchQuery.value.trim())
    const data = await apiFetch(`/api/news/overview?${params.toString()}`)
    overview.value = data
    if (initCfg && data.settings) {
      sched.daily_briefing_enabled = data.settings.daily_briefing_enabled !== false
      sched.daily_briefing_time = data.settings.daily_briefing_time || '08:00'
      sched.briefing_model = (data.settings.briefing_model === 'qwen2.5:1.5b' ? '' : (data.settings.briefing_model || ''))
      sched.focus_keywords = data.settings.focus_keywords || ''
      sched.exclude_keywords = data.settings.exclude_keywords || ''
      sched.custom_prompt = data.settings.custom_prompt || ''
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

function selectCategory(cat) {
  activeCat.value = cat
  fetchOverview()
}

async function syncNow() {
  syncing.value = true
  try {
    const res = await apiFetch('/api/news/sync', { method: 'POST' })
    overview.value = res.overview || overview.value
    emit('toast', t('✓ 已同步 {ok}/{total} 個國際新聞來源 ({count} 則)', { ok: res.sync?.sources_ok, total: res.sync?.sources_total, count: res.sync?.articles_processed }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    syncing.value = false
  }
}

async function generateBriefing() {
  briefBusy.value = true
  try {
    const res = await apiFetch('/api/news/briefing/generate', {
      method: 'POST',
      body: { sync_first: !(overview.value.articles || []).length, push_alert: true, model: sched.briefing_model }
    })
    overview.value = res.overview || overview.value
    selectedBriefIdx.value = 0
    const eng = res.briefing?.engine === 'openclaw_ollama' ? `AI (${res.briefing.model_name})` : t('結構化精選引擎')
    emit('toast', t('✓ 已透過 {eng} 生成今日國際繁中晨報！', { eng }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    briefBusy.value = false
  }
}

async function saveSettings() {
  busy.value = true
  try {
    overview.value = await apiFetch('/api/news/settings', { method: 'POST', body: { ...sched } })
    emit('toast', t('✓ 已儲存每日國際晨報排程設定'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function addKeywordSource() {
  if (!kwSrc.keyword.trim()) return
  busy.value = true
  try {
    const res = await apiFetch('/api/news/sources/keyword', {
      method: 'POST',
      body: { keyword: kwSrc.keyword.trim(), category: kwSrc.category, lang: kwSrc.lang, sync_now: true }
    })
    overview.value = res.overview || overview.value
    emit('toast', t('✓ 已建立關鍵字追蹤源「{kw}」並完成同步！', { kw: kwSrc.keyword.trim() }))
    kwSrc.keyword = ''
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function addSource() {
  busy.value = true
  try {
    await apiFetch('/api/news/sources', { method: 'POST', body: { ...newSrc } })
    newSrc.name = ''
    newSrc.url = ''
    emit('toast', t('✓ 已新增自訂 RSS 來源'))
    await fetchOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function toggleSource(id, enabled) {
  await apiFetch(`/api/news/sources/${id}/toggle`, { method: 'POST', body: { enabled } })
  await fetchOverview()
}

async function deleteSource(id) {
  await apiFetch(`/api/news/sources/${id}`, { method: 'DELETE' })
  await fetchOverview()
}

async function toggleBookmark(art) {
  const res = await apiFetch(`/api/news/articles/${art.id}/bookmark`, { method: 'POST' })
  art.bookmarked = res.bookmarked
}

function needsTranslate(art) {
  return !/[\u4e00-\u9fff]{3,}/.test(art.title || '')
}

async function translateArticle(art) {
  translatingId.value = art.id
  try {
    const res = await apiFetch(`/api/news/articles/${art.id}/translate`, {
      method: 'POST',
      body: { model: sched.briefing_model }
    })
    art.title_zh = res.title_zh || ''
    art.summary_zh = res.summary_zh || ''
    emit('toast', res.cached ? t('已載入快取的繁體中文譯文') : t('已完成單篇繁體中文快譯並快取'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    translatingId.value = ''
  }
}

async function copyToOpenClaw() {
  if (!activeBriefing.value) return
  try {
    await navigator.clipboard.writeText(`${activeBriefing.value.briefing_md}`)
    emit('toast', t('📋 已複製晨報，可貼入 OpenClaw 深度追問！'))
  } catch {}
}

async function openInWorkspace() {
  await copyToOpenClaw()
  emit('navigate', 'openclaw')
}

onMounted(() => {
  fetchOverview(true)
})
</script>
