<template>
  <div class="inline-flex items-center gap-1.5 min-w-0" :class="block ? 'w-full' : ''">
    <select
      :value="modelValue"
      @change="onChange"
      :disabled="disabled || scanning"
      class="bg-rack-dark border border-rack-border rounded-lg text-xs rm-text font-mono outline-none focus:border-sky-500/60 transition truncate"
      :class="[compact ? 'px-2 py-1 text-[11px]' : 'px-2.5 py-1.5', block ? 'flex-1 min-w-0' : 'max-w-[260px]']">
      <option v-if="allowAuto" value="">
        {{ $t('⚡ 自動最佳 (優先 RTX 4070 → AGX)') }}
      </option>
      <option v-if="allowAuto" value="auto:fast">
        {{ $t('🚀 自動極速 (優先輕量熱載入 · 3秒秒回)') }}
      </option>
      <option v-if="allowAuto" value="auto:deep">
        {{ $t('🧠 自動深度 (優先 RTX 4070 14B · 離線自動喚醒)') }}
      </option>
      <optgroup v-for="grp in groupedModels" :key="grp.node_id"
        :label="`${grp.role === 'elastic_pc' ? '🖥️' : '🚀'} ${grp.node_name} (${grp.models.length})`">
        <option v-for="m in grp.models" :key="m.value" :value="valueMode === 'name' ? m.name : m.value">
          {{ m.loaded ? '● ' : '' }}{{ m.name }}{{ m.size_gb ? ` (${m.size_gb}GB)` : '' }}
        </option>
      </optgroup>
      <option v-if="!groupedModels.length && !allowAuto" value="">
        {{ scanning ? $t('搜尋本地模型中...') : $t('未偵測到在線本地模型') }}
      </option>
      <option v-if="modelValue && !hasCurrentValue" :value="modelValue">
        {{ modelValue }} ({{ $t('自訂/離線') }})
      </option>
    </select>
    <button
      type="button"
      @click="refresh(true)"
      :disabled="scanning || disabled"
      class="shrink-0 rounded-lg border border-rack-border rm-btn-ghost inline-flex items-center justify-center transition"
      :class="compact ? 'w-6 h-6 text-[11px]' : 'w-7 h-7 text-xs'"
      :title="$t('重新自動搜尋全機櫃本地模型 ({n} 個可用)', { n: totalModels })">
      <span :class="scanning ? 'animate-spin inline-block' : ''">🔄</span>
    </button>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { apiFetch } from '../api'

// 跨元件共享 12 秒短期快取，避免同頁多個選單重複請求
let _sharedCache = null
let _sharedTs = 0
let _inflight = null

async function fetchDiscovered(force = false) {
  const now = Date.now()
  if (!force && _sharedCache && (now - _sharedTs) < 12000) {
    return _sharedCache
  }
  if (!force && _inflight) {
    return _inflight
  }
  _inflight = apiFetch(`/api/local-models/discover?force=${force ? 'true' : 'false'}`)
    .then((res) => {
      _sharedCache = res
      _sharedTs = Date.now()
      return res
    })
    .finally(() => {
      _inflight = null
    })
  return _inflight
}

const props = defineProps({
  modelValue: { type: String, default: '' },
  allowAuto: { type: Boolean, default: true },
  valueMode: { type: String, default: 'qualified' }, // 'qualified' ('node::model') or 'name' ('model')
  compact: { type: Boolean, default: false },
  block: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'loaded'])

const scanning = ref(false)
const discovered = ref(_sharedCache || { nodes: [], models: [], default_best: '' })

const groupedModels = computed(() => {
  const models = discovered.value?.models || []
  const byNode = new Map()
  for (const m of models) {
    if (!byNode.has(m.node_id)) {
      byNode.set(m.node_id, {
        node_id: m.node_id,
        node_name: m.node_name,
        role: m.role,
        priority: m.priority,
        models: [],
      })
    }
    byNode.get(m.node_id).models.push(m)
  }
  return Array.from(byNode.values()).sort((a, b) => b.priority - a.priority)
})

const totalModels = computed(() => (discovered.value?.models || []).length)

const hasCurrentValue = computed(() => {
  if (!props.modelValue || ['auto', 'auto:fast', 'auto:deep'].includes(props.modelValue)) return true
  const models = discovered.value?.models || []
  return models.some(m => (props.valueMode === 'name' ? m.name : m.value) === props.modelValue)
})

function onChange(e) {
  emit('update:modelValue', e.target.value)
}

async function refresh(force = false) {
  scanning.value = true
  try {
    const res = await fetchDiscovered(force)
    discovered.value = res || { nodes: [], models: [], default_best: '' }
    emit('loaded', discovered.value)
    if (!props.allowAuto && !props.modelValue && (discovered.value.models || []).length) {
      const first = discovered.value.models[0]
      emit('update:modelValue', props.valueMode === 'name' ? first.name : first.value)
    }
  } catch {
    // 靜默維持現有清單
  } finally {
    scanning.value = false
  }
}

onMounted(() => {
  refresh(false)
})
</script>
