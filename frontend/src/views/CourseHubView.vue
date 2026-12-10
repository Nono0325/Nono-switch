<template>
  <div class="space-y-5">
    <!-- 頂部：課程講義庫統計 + 一鍵掃描 + 上傳 -->
    <div class="bg-gradient-to-r from-indigo-950/60 via-rack-panel to-sky-950/50 border border-indigo-500/35 rounded-2xl p-5 space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div class="space-y-1">
          <div class="flex items-center gap-2 flex-wrap">
            <h2 class="text-lg font-bold text-white">{{ $t('🎓 課程 PPT / PDF / 講義智慧整理與 AI 秒查中樞') }}</h2>
            <span class="text-[11px] font-mono px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/40">
              NAS: Courses (AGX SSD)
            </span>
          </div>
          <p class="text-xs text-slate-300">
            {{ $t('自動逐頁解析 .pptx（含講者備忘錄）、.pdf、.docx、.md 與 .ipynb；支援毫秒級全文秒查、AI 三分鐘考前重點與跨講義 RAG 問答。') }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button @click="syncCourses" :disabled="syncing"
            class="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
            {{ syncing ? $t('掃描解析中...') : $t('🔄 掃描 AGX 課程資料夾') }}
          </button>
          <button @click="showUpload = !showUpload"
            class="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow transition">
            {{ $t('📤 上傳課程 PPT / PDF') }}
          </button>
        </div>
      </div>

      <!-- 3 大統計指標 -->
      <div class="grid grid-cols-3 gap-3">
        <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
          <div class="text-[11px] text-slate-400">{{ $t('已整理科目數') }}</div>
          <div class="text-xl font-bold font-mono text-indigo-300">{{ overview.total_courses || 0 }}</div>
        </div>
        <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
          <div class="text-[11px] text-slate-400">{{ $t('已索引講義檔案') }}</div>
          <div class="text-xl font-bold font-mono text-sky-300">{{ overview.total_docs || 0 }}</div>
        </div>
        <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
          <div class="text-[11px] text-slate-400">{{ $t('可秒查投影片 / 總頁數') }}</div>
          <div class="text-xl font-bold font-mono text-emerald-300">{{ overview.total_pages || 0 }}</div>
        </div>
      </div>

      <!-- 展開上傳面板 -->
      <div v-if="showUpload" class="p-4 rounded-xl bg-slate-950/80 border border-indigo-500/40 space-y-3">
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('科目資料夾名稱（可輸入新科目）') }}</span>
            <input v-model="uploadCourse" list="course-name-list" :placeholder="$t('例如：作業系統、機器學習、線性代數')"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white" />
            <datalist id="course-name-list">
              <option v-for="c in (overview.courses || [])" :key="c.name" :value="c.name" />
            </datalist>
          </label>
          <label class="space-y-1 sm:col-span-2">
            <span class="text-slate-400">{{ $t('選擇講義檔案（可複選 .pptx / .pdf / .docx / .md / .txt / .ipynb）') }}</span>
            <input ref="fileInput" type="file" multiple accept=".pptx,.pdf,.docx,.md,.txt,.csv,.py,.ipynb" @change="onFilesPicked"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-slate-200 file:mr-3 file:px-3 file:py-1 file:rounded file:border-0 file:bg-indigo-600 file:text-white file:text-xs" />
          </label>
        </div>
        <div class="flex items-center justify-between text-xs">
          <span class="text-slate-400">
            {{ pendingFiles.length ? $t('已選 {n} 個檔案準備上傳並自動建立全文索引', { n: pendingFiles.length }) : $t('也支援直接從 nas.nono.me.uk 將整包課程資料夾拖進 Courses 共享資料夾！') }}
          </span>
          <button @click="doUpload" :disabled="uploading || !pendingFiles.length"
            class="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white font-bold">
            {{ uploading ? $t('上傳解析中 ({cur}/{tot})...', { cur: uploadProgress.cur, tot: uploadProgress.tot }) : $t('開始上傳並秒建索引') }}
          </button>
        </div>
      </div>
    </div>

    <!-- 核心搜尋列：毫秒級頁級全文秒查 -->
    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-3.5">
      <div class="flex flex-col sm:flex-row gap-2.5">
        <input v-model="searchQuery" @keyup.enter="runSearch"
          :placeholder="$t('輸入任何關鍵字秒查講義頁碼（例如：Deadlock、梯度下降、期中考、TCP 擁塞控制）...')"
          class="flex-1 bg-slate-950 border border-slate-700 focus:border-indigo-400 rounded-xl px-4 py-2.5 text-sm text-white outline-none" />
        <select v-model="filterCourse" @change="searchQuery && runSearch()"
          class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200">
          <option value="">{{ $t('全部科目') }}</option>
          <option v-for="c in (overview.courses || [])" :key="c.name" :value="c.name">{{ c.name }} ({{ c.doc_count }})</option>
        </select>
        <select v-model="filterExt" @change="searchQuery && runSearch()"
          class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200">
          <option value="">{{ $t('全部格式') }}</option>
          <option value=".pptx">PPTX</option>
          <option value=".pdf">PDF</option>
          <option value=".docx">DOCX</option>
          <option value=".md">Markdown</option>
          <option value=".ipynb">Jupyter</option>
        </select>
        <button @click="runSearch" :disabled="searching"
          class="px-5 py-2.5 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold shrink-0">
          {{ searching ? $t('搜尋中...') : $t('🔍 全文秒查') }}
        </button>
      </div>

      <!-- 搜尋命中結果 -->
      <div v-if="searchResult" class="space-y-2.5 pt-2 border-t border-slate-800">
        <div class="flex items-center justify-between text-xs text-slate-400">
          <span>{{ $t('命中 {n} 筆相關頁面（耗時 {ms} ms）', { n: searchResult.total, ms: searchResult.took_ms }) }}</span>
          <button @click="searchResult = null; searchQuery = ''" class="text-slate-400 hover:text-white">{{ $t('清除搜尋結果') }}</button>
        </div>
        <div v-if="!searchResult.hits.length" class="text-xs text-slate-500 py-4 text-center">
          {{ $t('找不到符合條件的頁面，請嘗試縮短關鍵字或切換「全部科目」。') }}
        </div>
        <div v-else class="space-y-2 max-h-96 overflow-y-auto">
          <div v-for="(h, idx) in searchResult.hits" :key="h.doc_id + '-' + h.page_num + '-' + idx"
            class="p-3.5 rounded-xl bg-slate-900/90 border border-slate-800 hover:border-indigo-500/50 transition space-y-1.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2 flex-wrap text-xs">
                <span class="px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-semibold">{{ h.course_name }}</span>
                <span class="font-bold text-white">{{ h.filename }}</span>
                <span class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 font-mono font-bold">{{ $t('第 {p} 頁', { p: h.page_num }) }}</span>
              </div>
              <div class="flex items-center gap-1.5 text-[11px]">
                <button @click="openDoc(h.doc_id, h.page_num)"
                  class="px-2.5 py-1 rounded-lg bg-sky-600/25 hover:bg-sky-600/40 text-sky-300 border border-sky-500/30">
                  {{ $t('📖 查看該頁') }}
                </button>
                <a :href="`/api/v80/courses/docs/${encodeURIComponent(h.doc_id)}/download`"
                  class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700">
                  {{ $t('⬇ 下載原檔') }}
                </a>
              </div>
            </div>
            <p class="text-xs text-slate-300 leading-relaxed">{{ h.snippet }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- 主分頁：課程講義庫 vs 跨講義 AI 考前問答 -->
    <div class="flex items-center gap-2">
      <button @click="mode = 'library'" class="px-4 py-2 rounded-xl text-xs font-bold border transition"
        :class="mode === 'library' ? 'bg-indigo-600 text-white border-indigo-400' : 'bg-rack-panel text-slate-300 border-rack-border'">
        {{ $t('📚 課程檔案庫與 AI 重點筆記') }}
      </button>
      <button @click="mode = 'rag'" class="px-4 py-2 rounded-xl text-xs font-bold border transition"
        :class="mode === 'rag' ? 'bg-indigo-600 text-white border-indigo-400' : 'bg-rack-panel text-slate-300 border-rack-border'">
        {{ $t('🤖 跨講義 AI 考前問答 (Course RAG)') }}
      </button>
    </div>

    <!-- 分頁 A：課程檔案庫 + 投影片閱讀器 + AI 重點筆記 -->
    <div v-if="mode === 'library'" class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div class="lg:col-span-5 bg-rack-panel border border-rack-border rounded-2xl p-4 space-y-3">
        <div class="flex flex-wrap gap-1.5">
          <button @click="selectedCourse = ''" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border"
            :class="selectedCourse === '' ? 'bg-sky-600 text-white border-sky-400' : 'bg-slate-900 text-slate-300 border-slate-700'">
            {{ $t('全部科目') }} ({{ overview.total_docs || 0 }})
          </button>
          <button v-for="c in (overview.courses || [])" :key="c.name" @click="selectedCourse = c.name"
            class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border"
            :class="selectedCourse === c.name ? 'bg-sky-600 text-white border-sky-400' : 'bg-slate-900 text-slate-300 border-slate-700'">
            {{ c.name }} ({{ c.doc_count }})
          </button>
        </div>

        <div v-if="!filteredDocs.length" class="text-xs text-slate-400 py-10 text-center space-y-2">
          <div>{{ $t('尚未有任何課程講義檔案。') }}</div>
          <div>{{ $t('點擊上方「📤 上傳課程 PPT / PDF」或從 nas.nono.me.uk 上傳至 Courses 共享資料夾後點「掃描」即可！') }}</div>
        </div>

        <div v-else class="space-y-2 max-h-[540px] overflow-y-auto pr-1">
          <div v-for="d in filteredDocs" :key="d.id" @click="openDoc(d.id, 1)"
            class="p-3 rounded-xl border cursor-pointer transition space-y-1.5"
            :class="activeDoc?.id === d.id ? 'bg-indigo-950/50 border-indigo-400' : 'bg-slate-900/70 border-slate-800 hover:border-slate-600'">
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="text-xs font-bold text-white truncate">{{ d.filename }}</div>
                <div class="text-[11px] text-slate-400 font-mono">
                  {{ d.course_name }} · {{ d.ext.toUpperCase().replace('.', '') }} · {{ $t('{n} 頁', { n: d.page_count }) }} · {{ fmtSize(d.size_bytes) }}
                </div>
              </div>
              <span v-if="d.has_ai_summary" class="shrink-0 text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                ✨ AI
              </span>
            </div>
            <div v-if="(d.tags || []).length" class="flex flex-wrap gap-1">
              <span v-for="tg in d.tags" :key="tg" class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-sky-300">#{{ tg }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- 右側：講義詳情 / 逐頁內容 / AI 重點筆記 -->
      <div class="lg:col-span-7 bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
        <div v-if="!activeDoc" class="py-16 text-center text-xs text-slate-400">
          {{ $t('請從左側點選一份課程 PPT 或 PDF，即可檢視逐頁解析文字或一鍵生成 AI 考前重點與模擬考題。') }}
        </div>

        <template v-else>
          <div class="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-3">
            <div class="space-y-1 min-w-0">
              <div class="text-sm font-bold text-white break-all">{{ activeDoc.filename }}</div>
              <div class="text-[11px] text-slate-400 font-mono">
                {{ activeDoc.course_name }} · {{ $t('共 {n} 頁', { n: activeDoc.page_count }) }} · {{ fmtSize(activeDoc.size_bytes) }}
              </div>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <button @click="generateAiNotes" :disabled="aiBusy"
                class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold">
                {{ aiBusy ? $t('AI 整理中...') : $t('✨ 一鍵生成 AI 重點與考題') }}
              </button>
              <a :href="`/api/v80/courses/docs/${encodeURIComponent(activeDoc.id)}/download`"
                class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs">
                {{ $t('⬇ 下載原檔') }}
              </a>
              <button @click="removeDoc(activeDoc.id)" class="px-2.5 py-1.5 rounded-lg bg-rose-600/20 hover:bg-rose-600/40 text-rose-300 text-xs">
                {{ $t('移除索引') }}
              </button>
            </div>
          </div>

          <!-- 切換：AI 考前筆記 vs 逐頁原文 -->
          <div class="flex items-center gap-2 text-xs">
            <button @click="docSubTab = 'pages'" class="px-3 py-1 rounded-lg font-semibold"
              :class="docSubTab === 'pages' ? 'bg-sky-600 text-white' : 'bg-slate-900 text-slate-400'">
              {{ $t('📄 逐頁投影片 / 原文 ({n})', { n: (activeDoc.pages || []).length }) }}
            </button>
            <button @click="docSubTab = 'ai'" class="px-3 py-1 rounded-lg font-semibold"
              :class="docSubTab === 'ai' ? 'bg-emerald-600 text-white' : 'bg-slate-900 text-slate-400'">
              {{ $t('✨ AI 考前重點與模擬題') }}
            </button>
          </div>

          <div v-if="docSubTab === 'ai'" class="p-4 rounded-xl bg-slate-950/80 border border-slate-800 max-h-[460px] overflow-y-auto">
            <pre v-if="activeDoc.ai_summary_md" class="whitespace-pre-wrap text-xs text-slate-200 font-sans leading-relaxed">{{ activeDoc.ai_summary_md }}</pre>
            <div v-else class="text-xs text-slate-400 py-8 text-center">
              {{ $t('尚未生成 AI 重點筆記，請點擊右上角「✨ 一鍵生成 AI 重點與考題」，系統將由機櫃本地 Ollama 模型為您製作重點大綱、公式表與 5 題模擬考。') }}
            </div>
          </div>

          <div v-else class="space-y-2.5 max-h-[460px] overflow-y-auto pr-1">
            <div v-for="p in (activeDoc.pages || [])" :key="p.page_num"
              :id="'course-page-' + p.page_num"
              class="p-3.5 rounded-xl border space-y-1.5"
              :class="focusPage === p.page_num ? 'bg-amber-950/35 border-amber-400/60' : 'bg-slate-950/70 border-slate-800'">
              <div class="flex items-center justify-between text-xs">
                <span class="font-bold text-amber-300 font-mono">{{ $t('第 {p} 頁', { p: p.page_num }) }}</span>
                <span class="text-slate-300 font-semibold truncate max-w-[75%]">{{ p.page_title }}</span>
              </div>
              <p class="text-xs text-slate-300 whitespace-pre-wrap leading-relaxed">{{ p.content || $t('（本頁無可擷取文字）') }}</p>
              <div v-if="p.notes" class="p-2 rounded bg-indigo-950/40 border border-indigo-500/30 text-[11px] text-indigo-200">
                <strong>{{ $t('講者備忘錄：') }}</strong>{{ p.notes }}
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- 分頁 B：跨講義 AI 考前問答 (Course RAG) -->
    <div v-else class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="space-y-1">
        <h3 class="text-sm font-bold text-white">{{ $t('🤖 跨講義 AI 考前問答（嚴格標註來源頁碼，絕不胡謅）') }}</h3>
        <p class="text-xs text-slate-400">{{ $t('自動從您上傳的課程 PPT/PDF 中檢索最相關頁面，交由本地 AGX / RTX 4070 Ollama 統整回答並附頁碼出處。') }}</p>
      </div>
      <div class="flex flex-col sm:flex-row gap-2.5">
        <select v-model="ragCourse" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200">
          <option value="">{{ $t('全部課程講義') }}</option>
          <option v-for="c in (overview.courses || [])" :key="c.name" :value="c.name">{{ c.name }}</option>
        </select>
        <input v-model="ragQuestion" @keyup.enter="askRag"
          :placeholder="$t('輸入想複習的問題，例如：請比較 Deadlock 的四個必要條件與銀行家演算法，並標註講義頁碼...')"
          class="flex-1 bg-slate-950 border border-slate-700 focus:border-indigo-400 rounded-xl px-4 py-2.5 text-sm text-white outline-none" />
        <button @click="askRag" :disabled="ragBusy || !ragQuestion.trim()"
          class="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white text-xs font-bold shrink-0">
          {{ ragBusy ? $t('AI 檢索推論中...') : $t('🚀 提問') }}
        </button>
      </div>

      <div v-if="ragResult" class="space-y-3 pt-2 border-t border-slate-800">
        <div class="p-4 rounded-xl bg-slate-950/80 border border-indigo-500/40 space-y-2">
          <div class="flex items-center justify-between text-[11px] font-mono text-indigo-300">
            <span>{{ $t('AI 講義助教回答') }} ({{ ragResult.course_name }})</span>
            <span>Model: {{ ragResult.model }}</span>
          </div>
          <pre class="whitespace-pre-wrap text-xs text-slate-100 font-sans leading-relaxed">{{ ragResult.answer }}</pre>
        </div>

        <div class="space-y-1.5">
          <div class="text-xs font-semibold text-slate-400">{{ $t('📎 引用之講義原文頁碼（點擊直接跳轉原文）') }}</div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2">
            <div v-for="cit in (ragResult.citations || [])" :key="cit.index"
              @click="mode = 'library'; openDoc(cit.doc_id, cit.page_num)"
              class="p-3 rounded-xl bg-slate-900 border border-slate-800 hover:border-amber-400/50 cursor-pointer space-y-1 text-xs">
              <div class="flex items-center justify-between gap-2">
                <span class="font-bold text-amber-300 truncate">[{{ cit.index }}] {{ cit.filename }}</span>
                <span class="font-mono text-[11px] text-sky-300 shrink-0">{{ $t('第 {p} 頁', { p: cit.page_num }) }}</span>
              </div>
              <p class="text-[11px] text-slate-400 line-clamp-2">{{ cit.excerpt }}</p>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, nextTick } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const overview = ref({ courses: [], docs: [] })
const syncing = ref(false)
const showUpload = ref(false)
const uploadCourse = ref('')
const pendingFiles = ref([])
const uploading = ref(false)
const uploadProgress = reactive({ cur: 0, tot: 0 })
const fileInput = ref(null)

const searchQuery = ref('')
const filterCourse = ref('')
const filterExt = ref('')
const searching = ref(false)
const searchResult = ref(null)

const mode = ref('library')
const selectedCourse = ref('')
const activeDoc = ref(null)
const focusPage = ref(1)
const docSubTab = ref('pages')
const aiBusy = ref(false)

const ragCourse = ref('')
const ragQuestion = ref('')
const ragBusy = ref(false)
const ragResult = ref(null)

const filteredDocs = computed(() => {
  const docs = overview.value?.docs || []
  if (!selectedCourse.value) return docs
  return docs.filter(d => d.course_name === selectedCourse.value)
})

function fmtSize(b) {
  const n = Number(b || 0)
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(2)} MB`
}

async function loadOverview() {
  try {
    overview.value = await apiFetch('/api/v80/courses/overview')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function syncCourses() {
  syncing.value = true
  try {
    const res = await apiFetch('/api/v80/courses/sync', { method: 'POST' })
    emit('toast', t('課程庫掃描完成：新增/更新 {idx} 份，跳過未變更 {skip} 份', { idx: res.indexed || 0, skip: res.skipped || 0 }))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    syncing.value = false
  }
}

function onFilesPicked(ev) {
  pendingFiles.value = Array.from(ev.target.files || [])
}

async function doUpload() {
  if (!pendingFiles.value.length) return
  uploading.value = true
  uploadProgress.cur = 0
  uploadProgress.tot = pendingFiles.value.length
  let okCount = 0
  try {
    for (const f of pendingFiles.value) {
      uploadProgress.cur += 1
      const fd = new FormData()
      fd.append('course_name', uploadCourse.value.trim() || '未分類課程')
      fd.append('file', f)
      const resp = await fetch('/api/v80/courses/upload', { method: 'POST', body: fd, credentials: 'same-origin' })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}))
        throw new Error(err.detail || `Upload failed (${resp.status})`)
      }
      okCount += 1
    }
    emit('toast', t('已成功上傳並完成 {n} 份講義全文索引！', { n: okCount }))
    pendingFiles.value = []
    if (fileInput.value) fileInput.value.value = ''
    showUpload.value = false
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    uploading.value = false
  }
}

async function runSearch() {
  if (!searchQuery.value.trim()) return
  searching.value = true
  try {
    const qs = new URLSearchParams({
      q: searchQuery.value.trim(),
      course: filterCourse.value,
      ext: filterExt.value
    })
    searchResult.value = await apiFetch(`/api/v80/courses/search?${qs.toString()}`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    searching.value = false
  }
}

async function openDoc(docId, pageNum = 1) {
  try {
    activeDoc.value = await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(docId)}`)
    focusPage.value = pageNum
    docSubTab.value = 'pages'
    await nextTick()
    const el = document.getElementById(`course-page-${pageNum}`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function generateAiNotes() {
  if (!activeDoc.value) return
  aiBusy.value = true
  try {
    const res = await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(activeDoc.value.id)}/ai-summarize`, {
      method: 'POST',
      body: {}
    })
    activeDoc.value.ai_summary_md = res.ai_summary_md
    activeDoc.value.tags = res.tags
    docSubTab.value = 'ai'
    emit('toast', t('AI 重點筆記與模擬考題生成完成！'))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    aiBusy.value = false
  }
}

async function removeDoc(docId) {
  if (!confirm(t('確定從課程索引中移除此檔案？（原檔案仍會保留在 AGX NAS 硬碟中）'))) return
  try {
    await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(docId)}`, { method: 'DELETE' })
    activeDoc.value = null
    emit('toast', t('已移除課程索引'))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function askRag() {
  if (!ragQuestion.value.trim()) return
  ragBusy.value = true
  try {
    ragResult.value = await apiFetch('/api/v80/courses/ai-ask', {
      method: 'POST',
      body: { question: ragQuestion.value.trim(), course_name: ragCourse.value }
    })
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    ragBusy.value = false
  }
}

onMounted(() => loadOverview())
</script>
