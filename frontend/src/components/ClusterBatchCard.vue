<template>
  <section class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4 text-[#111827]">
    <header class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[#E5E7EB]">
      <div class="space-y-0.5">
        <h3 class="text-sm font-semibold tracking-tight text-[#111827]">跨節點彈性算力批次佇列</h3>
        <p class="text-xs text-[#6B7280] leading-relaxed">
          自動將耗時 AI 任務派發給最優在線節點（RTX 4070 → 學校遠端電腦 → Jetson AGX），背景運算完成後保留結果並可透過 Nest Mini 語音通知。
        </p>
      </div>
      <button
        type="button"
        @click="loadJobs"
        class="px-3 py-1.5 text-xs font-medium text-[#111827] bg-white border border-[#E5E7EB] rounded hover:bg-[#F3F4F6] transition duration-150 shrink-0"
      >
        重新整理
      </button>
    </header>

    <form @submit.prevent="submitJob" class="bg-[#F8F9FA] border border-[#E5E7EB] rounded-md p-4 space-y-3">
      <div class="grid grid-cols-1 md:grid-cols-4 gap-3">
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">任務類型</span>
          <select v-model="form.task_type" class="w-full px-3 py-2 text-xs bg-white border border-[#E5E7EB] rounded text-[#111827]">
            <option value="llm_summarize">論文／長文重點摘要</option>
            <option value="llm_translate">技術文件繁中翻譯</option>
            <option value="llm_code_review">程式碼資安與效能審查</option>
            <option value="custom_prompt">自訂批次提示詞</option>
          </select>
        </label>
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">執行節點</span>
          <select v-model="form.target_node" class="w-full px-3 py-2 text-xs bg-white border border-[#E5E7EB] rounded text-[#111827]">
            <option value="auto">自動選擇最優節點</option>
            <option v-for="n in poolNodes" :key="n.id" :value="n.id">
              {{ n.name }}（{{ n.online ? '在線' : '離線' }}）
            </option>
          </select>
        </label>
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">任務標題（選填）</span>
          <input
            v-model="form.title"
            type="text"
            maxlength="80"
            placeholder="例如：Transformer 論文閱讀摘要"
            class="w-full px-3 py-2 text-xs bg-white border border-[#E5E7EB] rounded text-[#111827]"
          />
        </label>
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">指定模型（留空自動選擇）</span>
          <input
            v-model="form.model"
            type="text"
            maxlength="80"
            placeholder="例如：qwen2.5:7b"
            class="w-full px-3 py-2 text-xs font-mono bg-white border border-[#E5E7EB] rounded text-[#111827]"
          />
        </label>
      </div>

      <label class="block space-y-1">
        <span class="text-[11px] font-medium text-[#374151]">輸入內容或程式碼</span>
        <textarea
          v-model="form.content"
          rows="3"
          required
          placeholder="貼上需要跨節點背景運算的文章、程式碼或自訂提示詞..."
          class="w-full px-3 py-2 text-xs bg-white border border-[#E5E7EB] rounded text-[#111827] leading-relaxed"
        ></textarea>
      </label>

      <div class="flex flex-wrap items-center justify-between gap-3">
        <label class="inline-flex items-center gap-2 text-xs text-[#374151] cursor-pointer select-none">
          <input v-model="form.announce_on_complete" type="checkbox" class="rounded border-[#D1D5DB]" />
          <span>運算完成時透過 Google Nest Mini 語音提醒</span>
        </label>
        <button
          type="submit"
          :disabled="submitting || !form.content.trim()"
          class="px-4 py-2 text-xs font-medium text-white bg-[#111827] rounded hover:bg-[#1F2937] disabled:opacity-40 transition duration-150"
        >
          {{ submitting ? '派發中...' : '送出批次任務' }}
        </button>
      </div>
    </form>

    <div v-if="!jobs.length" class="py-6 text-center text-xs text-[#6B7280] border border-dashed border-[#E5E7EB] rounded">
      目前沒有批次算力任務。送出上方表單即可交由閒置算力節點背景運算。
    </div>

    <div v-else class="divide-y divide-[#E5E7EB] border-t border-[#E5E7EB]">
      <div v-for="j in jobs" :key="j.id" class="py-3 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-2 h-2 rounded-full shrink-0"
              :class="j.status === 'done' ? 'bg-[#10B981]' : (j.status === 'failed' ? 'bg-[#EF4444]' : (j.status === 'running' ? 'bg-[#2563EB]' : 'bg-[#9CA3AF]'))"></span>
            <span class="text-xs font-semibold text-[#111827] truncate">{{ j.title }}</span>
            <span class="text-[11px] font-mono text-[#6B7280] tabular-nums">
              {{ j.executed_on || '排隊中' }}<template v-if="j.elapsed_sec"> · {{ j.elapsed_sec }}s</template>
            </span>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <button
              v-if="j.result || j.error"
              type="button"
              @click="expandedId = (expandedId === j.id ? '' : j.id)"
              class="px-2.5 py-1 text-[11px] font-medium text-[#111827] bg-white border border-[#E5E7EB] rounded hover:bg-[#F3F4F6] transition duration-150"
            >
              {{ expandedId === j.id ? '收起結果' : '檢視結果' }}
            </button>
            <button
              type="button"
              @click="removeJob(j.id)"
              class="px-2.5 py-1 text-[11px] font-medium text-[#991B1B] bg-white border border-[#E5E7EB] rounded hover:bg-[#FEF2F2] transition duration-150"
            >
              刪除
            </button>
          </div>
        </div>
        <div v-if="expandedId === j.id" class="p-3 bg-[#F8F9FA] border border-[#E5E7EB] rounded text-xs text-[#374151] whitespace-pre-wrap leading-relaxed max-h-72 overflow-y-auto">
          {{ j.error ? ('執行失敗：' + j.error) : j.result }}
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { apiFetch } from '../api'

const emit = defineEmits(['toast'])
const jobs = ref([])
const poolNodes = ref([])
const submitting = ref(false)
const expandedId = ref('')
let pollTimer = null

const form = ref({
  task_type: 'llm_summarize',
  target_node: 'auto',
  title: '',
  model: '',
  content: '',
  announce_on_complete: false,
})

async function loadPoolNodes() {
  try {
    const res = await apiFetch('/api/compute-pool/overview')
    poolNodes.value = res.elastic_pc_nodes || []
  } catch {}
}

async function loadJobs() {
  try {
    const res = await apiFetch('/api/compute-pool/jobs?limit=25', { noCache: true })
    jobs.value = res.jobs || []
  } catch {}
}

async function submitJob() {
  if (!form.value.content.trim()) return
  submitting.value = true
  try {
    const res = await apiFetch('/api/compute-pool/jobs', {
      method: 'POST',
      body: { ...form.value },
    })
    emit('toast', `已派發算力任務「${res.job?.title}」`, 'success')
    form.value.title = ''
    form.value.content = ''
    await loadJobs()
  } catch (e) {
    emit('toast', `送出任務失敗：${e.message || e}`, 'error')
  } finally {
    submitting.value = false
  }
}

async function removeJob(id) {
  try {
    await apiFetch(`/api/compute-pool/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' })
    await loadJobs()
  } catch (e) {
    emit('toast', `刪除失敗：${e.message || e}`, 'error')
  }
}

onMounted(() => {
  loadPoolNodes()
  loadJobs()
  pollTimer = setInterval(loadJobs, 6000)
})

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})
</script>
