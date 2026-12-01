<template>
  <div v-if="open" @click.self="$emit('close')"
    class="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-start justify-center pt-[12vh] px-4">
    <div class="w-full max-w-xl rm-card shadow-2xl overflow-hidden">
      <div class="flex items-center gap-3 px-4 py-3 border-b border-rack-border">
        <span class="text-xs font-mono rm-text-muted">⌘K</span>
        <input ref="inputEl" v-model="query" @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)"
          @keydown.enter.prevent="runSelected" @keydown.esc="$emit('close')"
          placeholder="搜尋頁面、節點 Web SSH、夜間模式、Google Home 開關..."
          class="flex-1 bg-transparent text-sm rm-text outline-none placeholder:text-zinc-500" />
        <button @click="$emit('close')" class="text-[11px] font-mono px-1.5 py-0.5 rounded border border-rack-border rm-text-muted">ESC</button>
      </div>

      <div class="max-h-[55vh] overflow-y-auto p-2 space-y-1">
        <div v-if="!filtered.length" class="py-8 text-center text-xs rm-text-muted">找不到相符的指令或節點</div>
        <button v-for="(item, idx) in filtered" :key="item.id"
          @click="execute(item)" @mouseenter="activeIdx = idx"
          class="w-full px-3.5 py-2.5 rounded-lg flex items-center justify-between gap-3 text-left transition"
          :class="idx === activeIdx ? 'bg-rack-elevated rm-text' : 'rm-text-secondary hover:bg-rack-elevated/60'">
          <div class="min-w-0">
            <div class="text-xs font-medium rm-text truncate">{{ item.title }}</div>
            <div class="text-[11px] rm-text-muted truncate">{{ item.subtitle }}</div>
          </div>
          <span class="text-[10px] font-mono px-2 py-0.5 rounded border border-rack-border rm-text-muted shrink-0">
            {{ item.group }}
          </span>
        </button>
      </div>

      <div class="px-4 py-2 border-t border-rack-border flex items-center justify-between text-[10px] font-mono rm-text-muted">
        <span>↑↓ 移動 · Enter 執行</span>
        <span>Rack Master Command Palette</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  nodes: { type: Object, default: () => ({}) },
  ha: { type: Object, default: () => ({}) },
  nightActive: { type: Boolean, default: false },
  theme: { type: String, default: 'dark' }
})
const emit = defineEmits(['close', 'navigate', 'open-ssh', 'night-sleep', 'night-wake', 'toggle-theme', 'ha-toggle'])

const query = ref('')
const activeIdx = ref(0)
const inputEl = ref(null)

const allItems = computed(() => {
  const items = [
    { id: 'nav_rack', group: '頁面', title: '機架與專案總覽', subtitle: 'Overview · 硬體負載與各機專案進度', action: () => emit('navigate', 'rack') },
    { id: 'nav_devstudio', group: '工作台', title: 'AI 開發工廠 (Dev Studio)', subtitle: '自然語言生成程式碼、AST 安檢、沙盒測試與 GitHub 保存', action: () => emit('navigate', 'devstudio') },
    { id: 'nav_ai', group: '工作台', title: '邊緣 AI 應用市集', subtitle: 'Ollama GPU · OpenClaw · Open WebUI', action: () => emit('navigate', 'ai') },
    { id: 'nav_news', group: '工作台', title: '每日國際新聞情報中心', subtitle: '免費國際 RSS 聚合與 08:00 繁中 AI 晨報', action: () => emit('navigate', 'news') },
    { id: 'nav_quant', group: '金融', title: 'OKX 量化模擬與硬風控', subtitle: '模擬盤淨值、機構級 Sharpe/Sortino 指標與影子擂台', action: () => emit('navigate', 'quant') },
    { id: 'nav_netsec', group: '安全', title: '雙層智慧防火牆與 SLA 監控', subtitle: 'WAF 防爆破、UFW 規則與 24h 服務可用率綠條牆', action: () => emit('navigate', 'netsec') },
    { id: 'nav_docker', group: '設施', title: '跨機 Docker 容器控制中心', subtitle: 'OpenClaw · Open WebUI · Home Assistant · Matter Hub 日誌與重啟', action: () => emit('navigate', 'docker') },
    { id: 'nav_energy', group: '設施', title: '省電電費精算與告警', subtitle: '月度電費預估與 SMART 異常推播', action: () => emit('navigate', 'energy') },
    { id: 'nav_nas', group: '設施', title: 'PCIe NAS 儲存陣列', subtitle: '硬碟健康與空間統計', action: () => emit('navigate', 'nas') },
    { id: 'nav_ha', group: '智慧家庭', title: 'Home Assistant × Google Home Matter', subtitle: 'Matter Bridge 配對碼與智慧開關聯動', action: () => emit('navigate', 'ha') },
    { id: 'nav_settings', group: '系統', title: '系統設定、加密災難備份與 OTA', subtitle: 'Xavier NVMe 自動備份、版本管理與授權', action: () => emit('navigate', 'settings') },
    {
      id: 'act_night',
      group: '快捷動作',
      title: props.nightActive ? '一鍵喚醒全機櫃' : '啟動機櫃夜間省電模式',
      subtitle: props.nightActive ? '發送 WoL 與功耗恢復指令' : '依各台機器自訂策略進入休眠',
      action: () => emit(props.nightActive ? 'night-wake' : 'night-sleep')
    },
    {
      id: 'act_theme',
      group: '外觀',
      title: props.theme === 'dark' ? '切換至瑞士極簡白 (Swiss Light)' : '切換至極簡曜石黑 (Obsidian Dark)',
      subtitle: '即時切換極簡主義介面色票',
      action: () => emit('toggle-theme')
    }
  ]

  for (const node of Object.values(props.nodes || {})) {
    if (node.type === 'switch' || node.type === 'router') continue
    items.push({
      id: `ssh_${node.id}`,
      group: 'Web SSH',
      title: `開啟 ${node.name} 終端機`,
      subtitle: `SSH 直連 ${node.ip} (${node.online ? '在線' : '離線'})`,
      action: () => emit('open-ssh', node)
    })
  }

  for (const sw of (props.ha?.switches || [])) {
    items.push({
      id: `ha_${sw.entity_id}`,
      group: 'Google Home',
      title: `切換開關：${sw.friendly_name || sw.name || sw.entity_id}`,
      subtitle: `${sw.entity_id} (目前 ${sw.state})`,
      action: () => emit('ha-toggle', sw.entity_id, 'toggle')
    })
  }
  for (const sc of (props.ha?.scripts || [])) {
    items.push({
      id: `ha_${sc.entity_id}`,
      group: 'Google Home',
      title: `執行腳本：${sc.friendly_name || sc.name || sc.entity_id}`,
      subtitle: sc.entity_id,
      action: () => emit('ha-toggle', sc.entity_id, 'on')
    })
  }

  return items
})

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return allItems.value.slice(0, 14)
  return allItems.value.filter(i =>
    `${i.title} ${i.subtitle} ${i.group}`.toLowerCase().includes(q)
  ).slice(0, 14)
})

watch(() => props.open, async (val) => {
  if (val) {
    query.value = ''
    activeIdx.value = 0
    await nextTick()
    inputEl.value?.focus()
  }
})

watch(filtered, () => { activeIdx.value = 0 })

function move(delta) {
  const n = filtered.value.length
  if (!n) return
  activeIdx.value = (activeIdx.value + delta + n) % n
}

function execute(item) {
  emit('close')
  item.action()
}

function runSelected() {
  const item = filtered.value[activeIdx.value]
  if (item) execute(item)
}
</script>
