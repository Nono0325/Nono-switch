<template>
  <div v-if="open" @click.self="$emit('close')"
    class="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-start justify-center pt-[12vh] px-4">
    <div class="w-full max-w-xl rm-card shadow-2xl overflow-hidden">
      <div class="flex items-center gap-3 px-4 py-3 border-b border-rack-border">
        <span class="text-xs font-mono rm-text-muted">⌘K</span>
        <input ref="inputEl" v-model="query" @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)"
          @keydown.enter.prevent="runSelected" @keydown.esc="$emit('close')"
          :placeholder="$t('搜尋頁面、節點 Web SSH、夜間模式、Google Home 開關...')"
          class="flex-1 bg-transparent text-sm rm-text outline-none placeholder:text-zinc-500" />
        <button @click="$emit('close')" class="text-[11px] font-mono px-1.5 py-0.5 rounded border border-rack-border rm-text-muted">ESC</button>
      </div>

      <div class="max-h-[55vh] overflow-y-auto p-2 space-y-1">
        <div v-if="!filtered.length" class="py-8 text-center text-xs rm-text-muted">{{ $t('找不到相符的指令或節點') }}</div>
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
        <span>{{ $t('↑↓ 移動 · Enter 執行') }}</span>
        <span>Rack Master Command Palette</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { useI18n } from '../i18n'

const { t, setLocale } = useI18n()

const props = defineProps({
  open: { type: Boolean, default: false },
  nodes: { type: Object, default: () => ({}) },
  ha: { type: Object, default: () => ({}) },
  nightActive: { type: Boolean, default: false },
  theme: { type: String, default: 'dark' },
  enabledTabs: { type: Array, default: null },
  embedConfig: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['close', 'navigate', 'open-ssh', 'night-sleep', 'night-wake', 'toggle-theme', 'ha-toggle'])

function isTabEnabled(tabId) {
  if (!tabId || ['rack', 'settings', 'store'].includes(tabId)) return true
  if (!Array.isArray(props.enabledTabs)) return true
  return props.enabledTabs.includes(tabId)
}

function resolveBaseDomain() {
  const cfgDom = props.embedConfig?.public_domain || ''
  if (cfgDom) return cfgDom.replace(/^https?:\/\//, '').replace(/\/.*$/, '')
  try {
    const h = window.location.hostname || ''
    if (!h || h === 'localhost' || /^\d+\.\d+\.\d+\.\d+$/.test(h) || h.includes(':')) return ''
    const parts = h.split('.')
    return parts.length >= 3 ? parts.slice(1).join('.') : h
  } catch {
    return ''
  }
}

const query = ref('')
const activeIdx = ref(0)
const inputEl = ref(null)

const allItems = computed(() => {
  const navDefs = [
    { tab: 'rack', id: 'nav_rack', group: t('頁面'), title: t('總覽與快捷啟動'), subtitle: t('Overview · 硬體負載、KPI 與全機櫃 App 啟動器') },
    { tab: 'courses', id: 'nav_courses', group: t('AI 與學習'), title: t('🎓 課程講義秒查 (PPT / PDF / AI RAG)'), subtitle: t('毫秒級搜尋投影片頁碼、AI 考前重點筆記與模擬考題') },
    { tab: 'femme_soule', id: 'nav_femme_soule', group: t('AI 與學習'), title: t('🍷 Femme Soule 陪聊機器人'), subtitle: t('Discord AI 陪聊設定、本地模型與人設管理') },
    { tab: 'openwebui', id: 'nav_openwebui', group: t('AI 與學習'), title: t('Open WebUI 邊緣對話台'), subtitle: t('內嵌於工作台免開新分頁 · 邊緣 AI 對話與 Ollama GPU 推論') },
    { tab: 'openclaw', id: 'nav_openclaw', group: t('AI 與學習'), title: t('OpenClaw 智慧代理工作台'), subtitle: t('內嵌於工作台免開新分頁 · OpenClaw 自動化代理與指令控制') },
    { tab: 'ai', id: 'nav_ai', group: t('AI 與學習'), title: t('🔥 模型雷達與彈性算力池'), subtitle: t('Ollama 官方最新模型拉取 · AGX / RTX 4070 算力調度') },
    { tab: 'devstudio', id: 'nav_devstudio', group: t('AI 與學習'), title: t('AI 開發工廠 (Dev Studio)'), subtitle: t('自然語言生成程式碼、AST 安檢、沙盒測試與 GitHub 保存') },
    { tab: 'nas', id: 'nav_nas', group: t('儲存與雲端'), title: t('💾 NAS 磁碟掛載、帳號與 3-2-1 時光機快照'), subtitle: t('AGX 雙 SSD Restic 加密快照還原與 Cloudflare R2 異地冷備') },
    { tab: 'docker', id: 'nav_docker', group: t('儲存與雲端'), title: t('🐳 容器控制與 Kali 私有雲套件'), subtitle: t('Uptime Kuma · Memos · n8n · RustDesk 公鑰與跨機 Docker 管理') },
    { tab: 'netsec', id: 'nav_netsec', group: t('網路與安全'), title: t('🛡️ AdGuard 去廣告、HA Tunnel、ISP 測速與蜜罐'), subtitle: t('全屋 DNS 廣告攔截、Canary 蜜罐入侵偵測與雙層防火牆') },
    { tab: 'energy', id: 'nav_energy', group: t('網路與能源'), title: t('⚡ 各節點電費月報、AGX 溫控曲線與 UPS'), subtitle: t('台幣電費 CSV 匯出、nvpmodel 過熱降頻自保與告警通知') },
    { tab: 'ha', id: 'nav_ha', group: t('智慧家庭'), title: t('Home Assistant × Google Home Matter'), subtitle: t('Matter Bridge 配對碼與智慧開關聯動') },
    { tab: 'quant', id: 'nav_quant', group: t('金融'), title: t('OKX 帳戶與量化'), subtitle: t('OKX 即時帳戶、每日 AI 復盤、硬風控與影子擂台') },
    { tab: 'news', id: 'nav_news', group: t('資訊'), title: t('每日國際新聞情報中心'), subtitle: t('免費國際 RSS 聚合與 08:00 繁中 AI 晨報') },
    { tab: 'github_trending', id: 'nav_github_trending', group: t('資訊'), title: t('🐙 GitHub 本週熱門專案雷達'), subtitle: t('追蹤本週／今日／本月開源爆紅專案、README 預覽與 AGX AI 繁中速讀') },
    { tab: 'privacy_ai', id: 'nav_privacy_ai', group: t('系統與研究'), title: t('🧪 隱私 AI 實驗室'), subtitle: t('去中心化隱私遮罩與雙層 LDP 推演台') },
    { tab: 'tft', id: 'nav_tft', group: t('系統與研究'), title: t('🖥️ 2.8 吋實體螢幕控制台'), subtitle: t('遠端切換畫面、背光亮度、待機風格、自動息屏與即時預覽') },
    { tab: 'store', id: 'nav_store', group: t('系統'), title: t('🧩 Rack Store 插件商店'), subtitle: t('管理原生插件、Docker 容器套件、套件包與 GitHub Manifest v2') },
    { tab: 'ytm_music', id: 'nav_ytm_music', group: t('金融與資訊'), title: t('🎵 YouTube Music 沉浸音樂'), subtitle: t('YouTube Music 個人推薦與 YTM-Immersion 動態同步歌詞') },
    { tab: 'settings', id: 'nav_settings', group: t('系統'), title: t('系統設定、加密災難備份與 OTA'), subtitle: t('Xavier NVMe 自動備份、版本管理與授權') },
  ]
  const items = navDefs
    .filter(n => isTabEnabled(n.tab))
    .map(n => ({ id: n.id, group: n.group, title: n.title, subtitle: n.subtitle, action: () => emit('navigate', n.tab) }))

  const dom = resolveBaseDomain()
  if (dom) {
    items.push(
      { id: 'ext_nas', group: t('外網服務'), title: `Cloud NAS (nas.${dom}) ↗`, subtitle: t('開啟獨立親友雲端硬碟與檔案庫'), action: () => window.open(`https://nas.${dom}`, '_blank') },
      { id: 'ext_memos', group: t('外網服務'), title: `Memos (notes.${dom}) ↗`, subtitle: t('開啟私有雲端 Markdown 筆記庫 (Access 保護)'), action: () => window.open(`https://notes.${dom}`, '_blank') },
      { id: 'ext_n8n', group: t('外網服務'), title: `n8n (n8n.${dom}) ↗`, subtitle: t('開啟低程式碼自動化流程引擎 (Access 保護)'), action: () => window.open(`https://n8n.${dom}`, '_blank') },
      { id: 'ext_status', group: t('外網服務'), title: `Uptime Kuma (status.${dom}) ↗`, subtitle: t('開啟全域服務健康與 SSL 憑證狀態頁'), action: () => window.open(`https://status.${dom}`, '_blank') },
    )
  }

  items.push(
    {
      id: 'act_night',
      group: t('快捷動作'),
      title: props.nightActive ? t('一鍵喚醒全機櫃') : t('啟動機櫃夜間省電模式'),
      subtitle: props.nightActive ? t('發送 WoL 與功耗恢復指令') : t('依各台機器自訂策略進入休眠'),
      action: () => emit(props.nightActive ? 'night-wake' : 'night-sleep')
    },
    {
      id: 'act_theme',
      group: t('外觀'),
      title: props.theme === 'dark' ? t('切換至瑞士極簡白 (Swiss Light)') : t('切換至極簡曜石黑 (Obsidian Dark)'),
      subtitle: t('即時切換極簡主義介面色票'),
      action: () => emit('toggle-theme')
    },
    { id: 'lang_zhtw', group: t('語言'), title: t('切換語言：繁體中文'), subtitle: t('即時切換全站介面語系') + ' (zh-TW)', action: () => setLocale('zh-TW') },
    { id: 'lang_en', group: t('語言'), title: t('切換語言：English'), subtitle: t('即時切換全站介面語系') + ' (en)', action: () => setLocale('en') },
    { id: 'lang_ja', group: t('語言'), title: t('切換語言：日本語'), subtitle: t('即時切換全站介面語系') + ' (ja)', action: () => setLocale('ja') }
  )

  for (const node of Object.values(props.nodes || {})) {
    if (node.type === 'switch' || node.type === 'router') continue
    items.push({
      id: `ssh_${node.id}`,
      group: 'Web SSH',
      title: t('開啟 {name} 終端機', { name: node.name }),
      subtitle: t('SSH 直連 {ip} ({status})', { ip: node.ip, status: node.online ? t('在線') : t('離線') }),
      action: () => emit('open-ssh', node)
    })
  }

  for (const sw of (props.ha?.switches || [])) {
    items.push({
      id: `ha_${sw.entity_id}`,
      group: 'Google Home',
      title: t('切換開關：{name}', { name: sw.friendly_name || sw.name || sw.entity_id }),
      subtitle: t('{id} (目前 {state})', { id: sw.entity_id, state: sw.state }),
      action: () => emit('ha-toggle', sw.entity_id, 'toggle')
    })
  }
  for (const sc of (props.ha?.scripts || [])) {
    items.push({
      id: `ha_${sc.entity_id}`,
      group: 'Google Home',
      title: t('執行腳本：{name}', { name: sc.friendly_name || sc.name || sc.entity_id }),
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
