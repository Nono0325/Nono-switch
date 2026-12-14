<template>
  <section class="rm-card p-5 space-y-4">
    <!-- 標題與一鍵全機櫃 AI 健檢 -->
    <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
      <div class="min-w-0">
        <div class="flex items-center gap-2 flex-wrap">
          <h3 class="text-sm sm:text-base font-bold rm-text">{{ $t('🤖 本地 AI 離線守護與安全自動修復 (AI Watchdog)') }}</h3>
          <span class="text-[10px] px-2 py-0.5 rounded-full font-mono font-semibold border"
            :class="form.enabled
              ? (form.auto_heal_enabled ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35' : 'bg-sky-500/15 text-sky-400 border-sky-500/35')
              : 'bg-zinc-500/15 rm-text-muted border-rack-border'">
            {{ !form.enabled ? $t('已暫停') : (form.auto_heal_enabled ? $t('安全自動修復 + 告警') : $t('僅 AI 診斷告警')) }}
          </span>
          <span v-if="overview.open_count > 0"
            class="text-[10px] px-2 py-0.5 rounded-full bg-rose-500/20 text-rose-300 border border-rose-500/40 font-mono font-bold">
            {{ $t('{n} 件未解決異常', { n: overview.open_count }) }}
          </span>
        </div>
        <p class="text-xs rm-text-secondary mt-1">
          {{ $t('服務或節點異常離線時自動採集唯讀日誌、由機櫃本地 Ollama 分析根因；僅執行預先核准的白名單修復並內建熔斷防呆') }}
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <button @click="runAudit" :disabled="auditBusy"
          class="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold shadow transition">
          {{ auditBusy ? $t('⏳ AI 全機櫃健檢中...') : $t('🩺 立即全機櫃 AI 健檢') }}
        </button>
        <button @click="loadOverview" :disabled="loading"
          class="px-3 py-2 rounded-xl rm-btn-ghost border border-rack-border text-xs font-semibold">
          {{ $t('🔄 刷新事件') }}
        </button>
      </div>
    </div>

    <!-- 策略設定區 -->
    <div class="rm-inset border border-rack-border rounded-xl p-4 space-y-3 text-xs">
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 items-end">
        <label class="flex items-center gap-2 cursor-pointer py-1.5">
          <input v-model="form.enabled" type="checkbox" class="accent-emerald-500" />
          <span class="font-semibold rm-text">{{ $t('啟用離線 AI 守護') }}</span>
        </label>

        <label class="flex items-center gap-2 cursor-pointer py-1.5">
          <input v-model="form.auto_heal_enabled" type="checkbox" class="accent-amber-400" :disabled="!form.enabled" />
          <span class="font-semibold rm-text">{{ $t('允許白名單安全自動修復') }}</span>
        </label>

        <div class="space-y-1">
          <div class="text-[11px] rm-text-muted">{{ $t('診斷用本地模型') }}</div>
          <LocalModelSelect v-model="form.ai_model" :block="true" />
        </div>

        <div class="flex items-center justify-end gap-2">
          <button @click="saveSettings" :disabled="saving"
            class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold">
            {{ saving ? $t('儲存中...') : $t('💾 套用守護策略') }}
          </button>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-4 pt-2 border-t border-rack-border/60 text-[11px] rm-text-muted">
        <label class="inline-flex items-center gap-1.5">
          <span>{{ $t('熔斷視窗 (分):') }}</span>
          <input v-model.number="form.cooldown_minutes" type="number" min="5" max="180"
            class="w-16 px-2 py-0.5 rounded bg-rack-dark border border-rack-border rm-text font-mono" />
        </label>
        <label class="inline-flex items-center gap-1.5">
          <span>{{ $t('視窗內上限次數:') }}</span>
          <input v-model.number="form.max_heals_per_window" type="number" min="1" max="5"
            class="w-14 px-2 py-0.5 rounded bg-rack-dark border border-rack-border rm-text font-mono" />
        </label>
        <label class="inline-flex items-center gap-1.5 cursor-pointer">
          <input v-model="form.notify_channels" type="checkbox" class="accent-sky-400" />
          <span>{{ $t('同步推播至告警通道') }}</span>
        </label>
        <span class="font-mono">
          🛡️ {{ $t('白名單容器 {c} 個 · 白名單服務 {s} 個', { c: (overview.whitelist_containers || []).length, s: (overview.whitelist_services || []).length }) }}
        </span>
      </div>
    </div>

    <!-- 手動 AI 全機櫃健檢報告 -->
    <div v-if="auditReport" class="rm-inset border border-indigo-500/35 rounded-xl p-4 space-y-2">
      <div class="flex items-center justify-between gap-2">
        <span class="text-xs font-bold text-indigo-300">🩺 {{ $t('全機櫃 AI 健檢報告') }}</span>
        <div class="flex items-center gap-2 text-[10px] font-mono rm-text-muted">
          <span>{{ auditReport.model }}</span>
          <button @click="auditReport = null" class="hover:rm-text">✕</button>
        </div>
      </div>
      <pre class="text-xs rm-text whitespace-pre-wrap font-sans leading-relaxed max-h-64 overflow-y-auto">{{ auditReport.report_md }}</pre>
    </div>

    <!-- 異常診斷與自動修復歷史紀錄 -->
    <div class="space-y-2.5">
      <div class="flex items-center justify-between text-xs">
        <span class="font-semibold rm-text">{{ $t('📋 AI 離線診斷與自動修復戰報') }}</span>
        <span class="text-[11px] font-mono rm-text-muted">
          {{ $t('已自動修復 {h} 次 · 待處理 {o} 件', { h: overview.healed_count || 0, o: overview.open_count || 0 }) }}
        </span>
      </div>

      <div v-if="!(overview.incidents || []).length"
        class="py-8 text-center text-xs rm-text-muted rm-inset border border-rack-border rounded-xl">
        {{ $t('🟢 目前全機櫃運作穩定，尚無離線異常事件紀錄。') }}
      </div>

      <div v-else class="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
        <div v-for="inc in overview.incidents" :key="inc.id"
          class="rm-inset border rounded-xl p-3.5 space-y-2 text-xs"
          :class="inc.status === 'open' ? 'border-rose-500/45' : 'border-rack-border'">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold border"
                :class="statusClass(inc.status)">
                {{ statusLabel(inc.status) }}
              </span>
              <span class="font-bold rm-text">{{ inc.target_name }}</span>
              <span class="text-[11px] font-mono rm-text-muted">{{ inc.error_detail }}</span>
            </div>
            <div class="flex items-center gap-1.5">
              <span class="text-[10px] font-mono rm-text-muted">{{ fmtTs(inc.created_ts) }}</span>
              <button v-if="inc.status === 'open'" @click="healNow(inc.id)" :disabled="busyId === inc.id"
                class="px-2.5 py-1 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 text-[11px] font-semibold">
                {{ busyId === inc.id ? $t('修復中...') : $t('🔧 執行白名單修復') }}
              </button>
              <button v-if="inc.status === 'open'" @click="resolveNow(inc.id)"
                class="px-2 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px]">
                {{ $t('✓ 標記已處理') }}
              </button>
            </div>
          </div>

          <div v-if="inc.action_result" class="text-[11px] font-mono text-sky-400">
            ⚡ {{ inc.recommended_action }} → {{ inc.action_result }}
          </div>

          <pre v-if="inc.ai_diagnosis_md"
            class="text-[11px] rm-text-secondary whitespace-pre-wrap font-sans leading-relaxed bg-rack-dark/60 rounded-lg p-2.5 border border-rack-border/60">{{ inc.ai_diagnosis_md }}</pre>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import LocalModelSelect from './LocalModelSelect.vue'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const loading = ref(false)
const saving = ref(false)
const auditBusy = ref(false)
const busyId = ref('')
const auditReport = ref(null)

const overview = ref({
  settings: {},
  open_count: 0,
  healed_count: 0,
  whitelist_containers: [],
  whitelist_services: [],
  incidents: [],
})

const form = reactive({
  enabled: true,
  auto_heal_enabled: true,
  ai_model: '',
  cooldown_minutes: 30,
  max_heals_per_window: 2,
  notify_channels: true,
})

function syncForm(st) {
  if (!st) return
  form.enabled = Boolean(st.enabled)
  form.auto_heal_enabled = Boolean(st.auto_heal_enabled)
  form.ai_model = st.ai_model || ''
  form.cooldown_minutes = Number(st.cooldown_minutes || 30)
  form.max_heals_per_window = Number(st.max_heals_per_window || 2)
  form.notify_channels = Boolean(st.notify_channels)
}

function statusLabel(st) {
  if (st === 'healed') return t('✅ 已自動修復')
  if (st === 'resolved') return t('✓ 已確認')
  return t('🚨 異常待處理')
}

function statusClass(st) {
  if (st === 'healed') return 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35'
  if (st === 'resolved') return 'bg-zinc-500/15 rm-text-muted border-rack-border'
  return 'bg-rose-500/15 text-rose-300 border-rose-500/40'
}

function fmtTs(ts) {
  if (!ts) return ''
  try {
    return new Date(ts * 1000).toLocaleString('zh-TW', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
  } catch {
    return ''
  }
}

async function loadOverview() {
  loading.value = true
  try {
    const res = await apiFetch('/api/ai-watchdog/overview')
    overview.value = res
    syncForm(res.settings)
  } catch (e) {
    emit('toast', e.message || t('讀取 AI 守護狀態失敗'), 'error')
  } finally {
    loading.value = false
  }
}

async function saveSettings() {
  saving.value = true
  try {
    const res = await apiFetch('/api/ai-watchdog/settings', {
      method: 'PUT',
      body: JSON.stringify({ ...form }),
    })
    syncForm(res)
    emit('toast', t('已更新 AI 離線守護與自動修復策略'))
  } catch (e) {
    emit('toast', e.message || t('儲存失敗'), 'error')
  } finally {
    saving.value = false
  }
}

async function runAudit() {
  auditBusy.value = true
  try {
    auditReport.value = await apiFetch('/api/ai-watchdog/audit', { method: 'POST', body: '{}' })
    emit('toast', t('全機櫃 AI 健檢完成！'))
  } catch (e) {
    emit('toast', e.message || t('AI 健檢失敗'), 'error')
  } finally {
    auditBusy.value = false
  }
}

async function healNow(id) {
  busyId.value = id
  try {
    const res = await apiFetch(`/api/ai-watchdog/incidents/${encodeURIComponent(id)}/heal`, { method: 'POST', body: '{}' })
    if (res.overview) overview.value = res.overview
    emit('toast', res.message || t('已執行白名單修復'), res.ok ? 'info' : 'error')
  } catch (e) {
    emit('toast', e.message || t('修復執行失敗'), 'error')
  } finally {
    busyId.value = ''
  }
}

async function resolveNow(id) {
  try {
    const res = await apiFetch(`/api/ai-watchdog/incidents/${encodeURIComponent(id)}/resolve`, { method: 'POST', body: '{}' })
    if (res.overview) overview.value = res.overview
    emit('toast', t('已標記事件為已處理'))
  } catch (e) {
    emit('toast', e.message || t('操作失敗'), 'error')
  }
}

onMounted(() => {
  loadOverview()
})
</script>
