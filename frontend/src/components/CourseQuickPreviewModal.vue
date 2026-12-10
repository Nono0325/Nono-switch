<template>
  <div v-if="open && doc" @click.self="$emit('close')"
    class="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-3 sm:p-6">
    <div class="w-full max-w-5xl h-[88vh] bg-rack-panel border border-rack-border rounded-2xl shadow-2xl flex flex-col overflow-hidden">
      <!-- 頂部控制列 -->
      <div class="px-4 sm:px-5 py-3 border-b border-rack-border flex flex-wrap items-center justify-between gap-2 bg-rack-dark/60">
        <div class="min-w-0 flex items-center gap-2">
          <span class="text-xs px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-semibold shrink-0">{{ doc.course_name }}</span>
          <h3 class="text-sm font-bold rm-text truncate">{{ doc.filename }}</h3>
          <span class="text-[11px] font-mono rm-text-muted shrink-0">
            {{ $t('第 {p} / {tot} 頁', { p: currentPage, tot: totalPages }) }}
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <!-- PDF 可一鍵切換原檔內嵌檢視 vs 文字翻頁 -->
          <template v-if="isPdf">
            <button @click="viewMode = 'pdf'" class="px-2.5 py-1 rounded-lg font-semibold border transition"
              :class="viewMode === 'pdf' ? 'bg-sky-600 text-white border-sky-400' : 'rm-inset border-rack-border rm-text-secondary'">
              {{ $t('📄 PDF 原檔預覽') }}
            </button>
            <button @click="viewMode = 'slides'" class="px-2.5 py-1 rounded-lg font-semibold border transition"
              :class="viewMode === 'slides' ? 'bg-sky-600 text-white border-sky-400' : 'rm-inset border-rack-border rm-text-secondary'">
              {{ $t('📝 文字逐頁模式') }}
            </button>
          </template>
          <a :href="`/api/v80/courses/docs/${encodeURIComponent(doc.id)}/preview`" target="_blank"
            class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px]">
            {{ $t('新分頁開啟 ↗') }}
          </a>
          <a :href="`/api/v80/courses/docs/${encodeURIComponent(doc.id)}/download`"
            class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px]">
            {{ $t('⬇ 下載原檔') }}
          </a>
          <button @click="$emit('close')" class="px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/35 text-rose-300 font-bold">
            ✕
          </button>
        </div>
      </div>

      <!-- 主瀏覽內容 -->
      <div class="flex-1 min-h-0 overflow-hidden flex flex-col">
        <!-- 模式 1：PDF 原檔直看（支援自動跳轉 #page=X） -->
        <iframe v-if="isPdf && viewMode === 'pdf'"
          :key="doc.id + '-' + currentPage"
          :src="`/api/v80/courses/docs/${encodeURIComponent(doc.id)}/preview#page=${currentPage}`"
          class="w-full h-full border-0 bg-slate-950"
          title="PDF Quick Preview"></iframe>

        <!-- 模式 2：PPTX / DOCX / MD / IPYNB 投影片簡報快速翻頁 -->
        <div v-else class="flex-1 overflow-y-auto p-4 sm:p-8 flex flex-col items-center justify-start bg-slate-950/60">
          <div class="w-full max-w-3xl rounded-2xl bg-rack-panel border border-indigo-500/35 shadow-xl p-6 sm:p-8 space-y-4">
            <div class="flex items-center justify-between gap-2 border-b border-rack-border pb-3">
              <span class="text-xs font-mono px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-300 font-bold">
                {{ $t('第 {p} 頁', { p: activePageObj?.page_num || currentPage }) }}
              </span>
              <span class="text-[11px] font-mono rm-text-muted">{{ $t('可用鍵盤 ← / → 快速翻頁 · Esc 關閉') }}</span>
            </div>

            <h2 class="text-lg sm:text-xl font-bold rm-text leading-snug">
              {{ activePageObj?.page_title || $t('第 {p} 頁', { p: currentPage }) }}
            </h2>

            <div class="text-sm rm-text-secondary whitespace-pre-wrap leading-7 font-sans min-h-[220px]">
              {{ activePageObj?.content || $t('（本頁無可擷取文字）') }}
            </div>

            <div v-if="activePageObj?.notes" class="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/35 text-xs text-amber-200 space-y-1">
              <div class="font-bold">{{ $t('講者備忘錄：') }}</div>
              <div class="whitespace-pre-wrap leading-relaxed">{{ activePageObj.notes }}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- 底部快速翻頁導覽列 -->
      <div class="px-4 py-2.5 border-t border-rack-border bg-rack-dark/70 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex items-center gap-2">
          <button @click="prevPage" :disabled="currentPage <= 1"
            class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border disabled:opacity-35 font-semibold">
            {{ $t('◀ 上一頁') }}
          </button>
          <button @click="nextPage" :disabled="currentPage >= totalPages"
            class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border disabled:opacity-35 font-semibold">
            {{ $t('下一頁 ▶') }}
          </button>
        </div>

        <!-- 快速頁碼膠囊列 -->
        <div class="flex items-center gap-1 overflow-x-auto max-w-md no-scrollbar py-0.5">
          <button v-for="p in pageButtons" :key="p" @click="currentPage = p"
            class="min-w-[28px] px-2 py-1 rounded-md text-[11px] font-mono transition"
            :class="currentPage === p ? 'bg-indigo-600 text-white font-bold' : 'rm-inset rm-text-secondary hover:rm-text'">
            {{ p }}
          </button>
        </div>

        <div class="flex items-center gap-2">
          <input v-model.number="jumpInput" @keyup.enter="jumpToPage" type="number" :min="1" :max="totalPages"
            class="w-16 rm-inset px-2 py-1 rounded-lg text-xs font-mono text-center rm-text" />
          <button @click="jumpToPage" class="px-2.5 py-1 rounded-lg rm-btn-primary text-[11px]">{{ $t('跳頁') }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  doc: { type: Object, default: null },
  initialPage: { type: Number, default: 1 }
})
const emit = defineEmits(['close'])

const currentPage = ref(1)
const jumpInput = ref(1)
const viewMode = ref('slides')

const isPdf = computed(() => (props.doc?.ext || '').toLowerCase() === '.pdf')
const totalPages = computed(() => Math.max(1, (props.doc?.pages || []).length || props.doc?.page_count || 1))
const activePageObj = computed(() => {
  const pages = props.doc?.pages || []
  return pages.find(p => p.page_num === currentPage.value) || pages[currentPage.value - 1] || null
})

const pageButtons = computed(() => {
  const tot = totalPages.value
  const cur = currentPage.value
  const start = Math.max(1, cur - 5)
  const end = Math.min(tot, start + 11)
  const arr = []
  for (let i = start; i <= end; i += 1) arr.push(i)
  return arr
})

watch(() => [props.open, props.doc?.id, props.initialPage], () => {
  if (!props.open || !props.doc) return
  currentPage.value = Math.min(totalPages.value, Math.max(1, Number(props.initialPage || 1)))
  jumpInput.value = currentPage.value
  viewMode.value = isPdf.value ? 'pdf' : 'slides'
})

watch(currentPage, (v) => { jumpInput.value = v })

function prevPage() {
  if (currentPage.value > 1) currentPage.value -= 1
}

function nextPage() {
  if (currentPage.value < totalPages.value) currentPage.value += 1
}

function jumpToPage() {
  const n = Math.min(totalPages.value, Math.max(1, Number(jumpInput.value || 1)))
  currentPage.value = n
}

function onKeyDown(e) {
  if (!props.open) return
  if (e.key === 'Escape') emit('close')
  else if (e.key === 'ArrowLeft' && viewMode.value !== 'pdf') prevPage()
  else if (e.key === 'ArrowRight' && viewMode.value !== 'pdf') nextPage()
}

onMounted(() => window.addEventListener('keydown', onKeyDown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeyDown))
</script>
