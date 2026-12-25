<template>
  <section class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-5 text-[#111827]">
    <header class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-[#E5E7EB]">
      <div class="space-y-1">
        <div class="flex items-center gap-2">
          <svg class="w-4 h-4 text-[#111827] shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            <path d="M9 12l2 2 4-4" />
          </svg>
          <h3 class="text-sm font-semibold tracking-tight text-[#111827]">外網節點反向加密通道（免 VPN 算力接入）</h3>
        </div>
        <p class="text-xs text-[#6B7280] leading-relaxed">
          為學校或異地電腦產生單一客戶端封包（.zip）。免管理員權限、免第三方 VPN，透過 HTTPS/WSS 443 埠穿透防火牆，自動併入機櫃監控、Ollama 算力池與自訂服務。
        </p>
      </div>
      <button
        type="button"
        @click="loadNodes"
        class="px-3 py-1.5 text-xs font-medium text-[#111827] bg-white border border-[#E5E7EB] rounded-md hover:bg-[#F3F4F6] transition duration-150 shrink-0"
      >
        重新整理
      </button>
    </header>

    <!-- 建立新外網節點 -->
    <form @submit.prevent="createNode" class="bg-[#F8F9FA] border border-[#E5E7EB] rounded-md p-4 space-y-3">
      <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">節點名稱</span>
          <input
            v-model="form.name"
            type="text"
            required
            maxlength="40"
            placeholder="例如：學校實驗室電腦"
            class="w-full px-3 py-2 text-xs bg-white border border-[#E5E7EB] rounded-md text-[#111827] focus:outline-none focus:border-[#111827] transition duration-150"
          />
        </label>
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">主控台外網網址</span>
          <input
            v-model="form.public_url"
            type="url"
            required
            placeholder="https://your-domain.example"
            class="w-full px-3 py-2 text-xs font-mono bg-white border border-[#E5E7EB] rounded-md text-[#111827] focus:outline-none focus:border-[#111827] transition duration-150"
          />
        </label>
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">額外轉發服務埠（選填，逗號分隔）</span>
          <input
            v-model="form.extra_ports_text"
            type="text"
            placeholder="例如：3389, 7860（預設已含 Agent 9100 與 Ollama 11434）"
            class="w-full px-3 py-2 text-xs font-mono tabular-nums bg-white border border-[#E5E7EB] rounded-md text-[#111827] focus:outline-none focus:border-[#111827] transition duration-150"
          />
        </label>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 pt-1">
        <div class="flex flex-wrap items-center gap-4">
          <label class="inline-flex items-center gap-2 text-xs text-[#374151] cursor-pointer select-none">
            <input v-model="form.auto_join_compute" type="checkbox" class="rounded border-[#D1D5DB] text-[#111827]" />
            <span>連線後自動併入 Ollama 彈性算力池</span>
          </label>
          <button
            type="button"
            @click="showCfFields = !showCfFields"
            class="text-xs text-[#6B7280] hover:text-[#111827] underline underline-offset-2 transition duration-150"
          >
            {{ showCfFields ? '收起 Cloudflare Access 金鑰設定' : '進階：設定 Cloudflare Access Service Token' }}
          </button>
        </div>

        <button
          type="submit"
          :disabled="creating"
          class="px-4 py-2 text-xs font-medium text-white bg-[#111827] rounded-md hover:bg-[#1F2937] disabled:opacity-50 transition duration-150"
        >
          {{ creating ? '建立中...' : '新增外網節點並產生封包' }}
        </button>
      </div>

      <div v-if="showCfFields" class="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2 border-t border-[#E5E7EB]">
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">CF-Access-Client-Id（若網址受 Cloudflare Access 保護）</span>
          <input
            v-model="form.cf_client_id"
            type="text"
            autocomplete="off"
            placeholder="xxxxxxxxxxxxxxxx.access"
            class="w-full px-3 py-2 text-xs font-mono bg-white border border-[#E5E7EB] rounded-md text-[#111827]"
          />
        </label>
        <label class="block space-y-1">
          <span class="text-[11px] font-medium text-[#374151]">CF-Access-Client-Secret</span>
          <input
            v-model="form.cf_client_secret"
            type="password"
            autocomplete="off"
            placeholder="以 AES-GCM 加密儲存於本機 Vault"
            class="w-full px-3 py-2 text-xs font-mono bg-white border border-[#E5E7EB] rounded-md text-[#111827]"
          />
        </label>
      </div>
    </form>

    <!-- 已建立之外網節點列表 -->
    <div v-if="nodes.length === 0" class="py-6 text-center text-xs text-[#6B7280] border border-dashed border-[#E5E7EB] rounded-md">
      尚未建立任何外網反向通道節點。填寫上方表單新增節點，即可下載對應的免 VPN 客戶端封包（.zip）。
    </div>

    <div v-else class="overflow-x-auto">
      <table class="w-full text-left border-collapse">
        <thead>
          <tr class="border-b border-[#E5E7EB] text-[11px] font-medium text-[#6B7280]">
            <th class="py-2.5 pr-3">節點名稱</th>
            <th class="py-2.5 px-3">連線狀態</th>
            <th class="py-2.5 px-3">本機映射埠位</th>
            <th class="py-2.5 px-3">最近活動</th>
            <th class="py-2.5 pl-3 text-right">操作</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-[#E5E7EB] text-xs">
          <tr v-for="n in nodes" :key="n.node_id" class="hover:bg-[#F3F4F6] transition duration-150">
            <td class="py-3 pr-3">
              <div class="font-medium text-[#111827]">{{ n.name }}</div>
              <div class="text-[11px] font-mono text-[#6B7280] tabular-nums">{{ n.node_id }}</div>
            </td>
            <td class="py-3 px-3">
              <span class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium"
                :class="n.connected ? 'bg-[#ECFDF5] text-[#065F46]' : 'bg-[#F3F4F6] text-[#4B5563]'">
                <span class="w-1.5 h-1.5 rounded-full" :class="n.connected ? 'bg-[#10B981]' : 'bg-[#9CA3AF]'"></span>
                {{ n.connected ? '已連線' : '待命離線' }}
              </span>
              <div v-if="n.remote_ip" class="text-[11px] font-mono text-[#6B7280] tabular-nums mt-0.5">{{ n.remote_ip }}</div>
            </td>
            <td class="py-3 px-3 font-mono text-[11px] text-[#374151] tabular-nums space-y-0.5">
              <div>Agent → 127.0.0.1:{{ n.agent_proxy_port }}</div>
              <div>Ollama → 127.0.0.1:{{ n.ollama_proxy_port }}</div>
              <div v-for="ep in (n.extra_ports || [])" :key="ep.local_port" class="text-[#6B7280]">
                {{ ep.name }} ({{ ep.remote_port }}) → 127.0.0.1:{{ ep.local_port }}
              </div>
            </td>
            <td class="py-3 px-3 font-mono text-[11px] text-[#6B7280] tabular-nums">
              {{ formatTime(n.last_seen_at) }}
            </td>
            <td class="py-3 pl-3 text-right whitespace-nowrap space-x-1.5">
              <button
                v-if="n.connected"
                type="button"
                @click="lockRemoteScreen(n)"
                class="px-2.5 py-1.5 text-[11px] font-medium text-[#111827] bg-white border border-[#111827] rounded hover:bg-[#F3F4F6] transition duration-150"
              >
                鎖定螢幕
              </button>
              <button
                v-if="n.connected"
                type="button"
                @click="openRemoteControl(n)"
                class="px-2.5 py-1.5 text-[11px] font-medium text-[#111827] bg-[#F8F9FA] border border-[#E5E7EB] rounded hover:bg-[#F3F4F6] transition duration-150"
              >
                遠端畫面與指令
              </button>
              <button
                type="button"
                @click="downloadPackage(n)"
                class="px-2.5 py-1.5 text-[11px] font-medium text-white bg-[#111827] rounded hover:bg-[#1F2937] transition duration-150"
              >
                下載封包 (.zip)
              </button>
              <button
                type="button"
                @click="rotateToken(n)"
                class="px-2.5 py-1.5 text-[11px] font-medium text-[#374151] bg-white border border-[#E5E7EB] rounded hover:bg-[#F3F4F6] transition duration-150"
              >
                重設金鑰
              </button>
              <button
                type="button"
                @click="deleteNode(n)"
                class="px-2.5 py-1.5 text-[11px] font-medium text-[#991B1B] bg-white border border-[#E5E7EB] rounded hover:bg-[#FEF2F2] transition duration-150"
              >
                刪除
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 瀏覽器免裝軟體遠端畫面預覽與指令控制面板 -->
    <div v-if="remoteNode" class="border border-[#111827] rounded-lg bg-[#F8F9FA] p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[#E5E7EB]">
        <div class="text-xs font-semibold text-[#111827]">
          遠端控制：{{ remoteNode.name }} <span class="font-mono text-[#6B7280]">({{ remoteNode.node_id }})</span>
        </div>
        <div class="flex items-center gap-2">
          <button type="button" @click="lockRemoteScreen(remoteNode)"
            class="px-2.5 py-1 text-[11px] font-medium text-white bg-[#111827] rounded hover:bg-[#1F2937]">
            鎖定螢幕
          </button>
          <button type="button" @click="refreshScreen" :disabled="screenBusy"
            class="px-2.5 py-1 text-[11px] font-medium text-[#111827] bg-white border border-[#E5E7EB] rounded hover:bg-[#F3F4F6]">
            {{ screenBusy ? '擷取中...' : '刷新桌面畫面' }}
          </button>
          <button type="button" @click="closeRemoteControl"
            class="px-2.5 py-1 text-[11px] font-medium text-[#6B7280] bg-white border border-[#E5E7EB] rounded hover:bg-[#F3F4F6]">
            關閉
          </button>
        </div>
      </div>

      <div class="bg-white border border-[#E5E7EB] rounded overflow-hidden min-h-[180px] flex items-center justify-center">
        <img v-if="screenBlobUrl" :src="screenBlobUrl" alt="Remote Desktop Preview" class="w-full max-h-[380px] object-contain bg-black" />
        <div v-else class="text-xs text-[#6B7280] py-10">{{ screenError || '點擊「刷新桌面畫面」即時預覽遠端螢幕（全程走 WSS 加密通道）' }}</div>
      </div>

      <form @submit.prevent="runRemoteExec" class="flex gap-2">
        <input
          v-model="remoteCmd"
          type="text"
          placeholder="輸入 PowerShell / Shell 指令（例如：nvidia-smi 或 ollama list）"
          class="flex-1 px-3 py-1.5 text-xs font-mono bg-white border border-[#E5E7EB] rounded text-[#111827]"
        />
        <button type="submit" :disabled="execBusy || !remoteCmd.trim()"
          class="px-3.5 py-1.5 text-xs font-medium text-white bg-[#111827] rounded hover:bg-[#1F2937] disabled:opacity-40">
          {{ execBusy ? '執行中...' : '執行指令' }}
        </button>
      </form>

      <pre v-if="execOutput" class="p-3 bg-white border border-[#E5E7EB] rounded text-[11px] font-mono text-[#111827] max-h-48 overflow-auto whitespace-pre-wrap">{{ execOutput }}</pre>
    </div>

    <!-- 學校電腦 Discord 音樂機器人即時動態監控 -->
    <div v-if="schoolNodeOnline" class="border border-[#E5E7EB] rounded-lg bg-[#F8F9FA] p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[#E5E7EB]">
        <div class="flex items-center gap-2">
          <span class="w-2 h-2 rounded-full" :class="dcBot.running ? 'bg-[#10B981]' : 'bg-[#9CA3AF]'"></span>
          <span class="text-xs font-semibold text-[#111827]">學校電腦 · Discord 音樂機器人即時動態</span>
          <span class="text-[11px] font-mono tabular-nums text-[#6B7280]">
            {{ dcBot.running ? `運行中 · PID ${dcBot.pid} · ${dcBot.mem_mb} MB` : '已停止' }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-1.5">
          <button type="button" @click="loadDiscordBot" :disabled="dcBotLoading"
            class="px-2.5 py-1 text-[11px] font-medium text-[#111827] bg-white border border-[#E5E7EB] rounded hover:bg-[#F3F4F6]">
            {{ dcBotLoading ? '讀取中...' : '刷新動態' }}
          </button>
          <button v-if="!dcBot.running" type="button" @click="ctrlDiscordBot('start')" :disabled="dcBotBusy"
            class="px-2.5 py-1 text-[11px] font-medium text-white bg-[#111827] rounded hover:bg-[#1F2937]">
            啟動
          </button>
          <button v-if="dcBot.running" type="button" @click="ctrlDiscordBot('restart')" :disabled="dcBotBusy"
            class="px-2.5 py-1 text-[11px] font-medium text-white bg-[#111827] rounded hover:bg-[#1F2937]">
            重新啟動
          </button>
          <button v-if="dcBot.running" type="button" @click="ctrlDiscordBot('stop')" :disabled="dcBotBusy"
            class="px-2.5 py-1 text-[11px] font-medium text-[#991B1B] bg-white border border-[#E5E7EB] rounded hover:bg-[#FEF2F2]">
            停止
          </button>
        </div>
      </div>

      <div v-if="dcBot.started_at || dcBot.dashboard" class="flex flex-wrap items-center gap-4 text-[11px] font-mono tabular-nums text-[#6B7280]">
        <span v-if="dcBot.started_at">啟動時間：{{ dcBot.started_at }}</span>
        <span v-if="dcBot.dashboard?.bot_name">機器人：{{ dcBot.dashboard.bot_name }}</span>
        <span v-if="dcBot.dashboard?.guilds != null">已連線伺服器：{{ dcBot.dashboard.guilds }}</span>
      </div>

      <pre class="p-3 bg-white border border-[#E5E7EB] rounded text-[11px] font-mono tabular-nums text-[#374151] max-h-48 overflow-auto whitespace-pre-wrap leading-relaxed">{{ (dcBot.recent_logs && dcBot.recent_logs.length) ? dcBot.recent_logs.join('\n') : '尚無最新日誌，請點「刷新動態」。' }}</pre>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { apiFetch, getAuthToken } from '../api'

const emit = defineEmits(['toast'])

const nodes = ref([])
const creating = ref(false)
const showCfFields = ref(false)
const remoteNode = ref(null)
const screenBlobUrl = ref('')
const screenBusy = ref(false)
const screenError = ref('')
const remoteCmd = ref('')
const execBusy = ref(false)
const execOutput = ref('')
const dcBotLoading = ref(false)
const dcBotBusy = ref(false)
const dcBot = ref({ running: false, pid: 0, mem_mb: 0, started_at: '', dashboard: null, recent_logs: [] })

const schoolNodeOnline = computed(() => {
  return (nodes.value || []).find(n => n.connected && (n.node_id === 'school_pc' || String(n.name || '').includes('學校'))) || null
})
const form = ref({
  name: '',
  public_url: typeof window !== 'undefined' ? window.location.origin : '',
  extra_ports_text: '',
  auto_join_compute: true,
  cf_client_id: '',
  cf_client_secret: '',
})

function formatTime(ts) {
  if (!ts) return '尚未連線'
  try {
    const d = new Date(ts * 1000)
    return d.toLocaleString('zh-TW', { hour12: false })
  } catch {
    return String(ts)
  }
}

async function loadNodes() {
  try {
    const res = await apiFetch('/api/tunnel/nodes')
    nodes.value = res.nodes || []
  } catch (e) {
    emit('toast', `讀取外網通道節點失敗：${e.message || e}`, 'error')
  }
}

function parseExtraPorts(txt) {
  const out = []
  const parts = String(txt || '').split(/[,，\s]+/).map(s => s.trim()).filter(Boolean)
  for (const p of parts) {
    const num = parseInt(p, 10)
    if (!Number.isNaN(num) && num >= 1 && num <= 65535 && num !== 9100 && num !== 11434) {
      const label = num === 3389 ? 'RDP' : num === 7860 ? 'SD Worker' : num === 22 ? 'SSH' : `Port ${num}`
      out.push({ name: label, remote_port: num })
    }
  }
  return out
}

async function createNode() {
  if (!form.value.name.trim()) return
  creating.value = true
  try {
    const payload = {
      name: form.value.name.trim(),
      public_url: form.value.public_url.trim(),
      auto_join_compute: !!form.value.auto_join_compute,
      extra_ports: parseExtraPorts(form.value.extra_ports_text),
      cf_client_id: form.value.cf_client_id.trim(),
      cf_client_secret: form.value.cf_client_secret.trim(),
    }
    const res = await apiFetch('/api/tunnel/nodes', {
      method: 'POST',
      body: payload,
    })
    emit('toast', `已建立外網節點「${res.node?.name}」，正在下載客戶端封包`, 'success')
    form.value.name = ''
    form.value.extra_ports_text = ''
    form.value.cf_client_secret = ''
    await loadNodes()
    if (res.node) {
      await downloadPackage(res.node)
    }
  } catch (e) {
    emit('toast', `建立外網節點失敗：${e.message || e}`, 'error')
  } finally {
    creating.value = false
  }
}

async function downloadPackage(node) {
  try {
    const tok = getAuthToken()
    const resp = await fetch(`/api/tunnel/nodes/${encodeURIComponent(node.node_id)}/package.zip`, {
      headers: tok ? { Authorization: `Bearer ${tok}` } : {},
    })
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`)
    }
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `rack-remote-node-${node.node_id}.zip`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch (e) {
    emit('toast', `下載客戶端封包失敗：${e.message || e}`, 'error')
  }
}

async function rotateToken(node) {
  if (!window.confirm(`確定要重設「${node.name}」的加密通道金鑰？舊下載包將立即失效。`)) return
  try {
    await apiFetch(`/api/tunnel/nodes/${encodeURIComponent(node.node_id)}/rotate`, { method: 'POST' })
    emit('toast', '已重設加密金鑰，請重新下載客戶端封包', 'success')
    await loadNodes()
  } catch (e) {
    emit('toast', `重設金鑰失敗：${e.message || e}`, 'error')
  }
}

async function deleteNode(node) {
  if (!window.confirm(`確定要刪除外網節點「${node.name}」並立即中斷其通道？`)) return
  try {
    await apiFetch(`/api/tunnel/nodes/${encodeURIComponent(node.node_id)}`, { method: 'DELETE' })
    emit('toast', `已刪除外網節點「${node.name}」`, 'success')
    await loadNodes()
  } catch (e) {
    emit('toast', `刪除失敗：${e.message || e}`, 'error')
  }
}

function closeRemoteControl() {
  if (screenBlobUrl.value) {
    URL.revokeObjectURL(screenBlobUrl.value)
    screenBlobUrl.value = ''
  }
  remoteNode.value = null
  screenError.value = ''
  execOutput.value = ''
}

async function lockRemoteScreen(node) {
  if (!node || !node.node_id) return
  try {
    await apiFetch(`/api/tunnel/nodes/${encodeURIComponent(node.node_id)}/lock-screen`, { method: 'POST' })
    emit('toast', `已遠端鎖定「${node.name}」螢幕`, 'success')
  } catch (e) {
    emit('toast', `遠端鎖屏失敗：${e.message || e}`, 'error')
  }
}

async function openRemoteControl(node) {
  closeRemoteControl()
  remoteNode.value = node
  await refreshScreen()
}

async function refreshScreen() {
  if (!remoteNode.value) return
  screenBusy.value = true
  screenError.value = ''
  try {
    const tok = getAuthToken()
    const resp = await fetch(`/api/tunnel/nodes/${encodeURIComponent(remoteNode.value.node_id)}/screen.jpg?t=${Date.now()}`, {
      headers: tok ? { Authorization: `Bearer ${tok}` } : {},
    })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const blob = await resp.blob()
    if (screenBlobUrl.value) URL.revokeObjectURL(screenBlobUrl.value)
    screenBlobUrl.value = URL.createObjectURL(blob)
  } catch (e) {
    screenError.value = `無法擷取畫面：${e.message || e}`
  } finally {
    screenBusy.value = false
  }
}

async function runRemoteExec() {
  if (!remoteNode.value || !remoteCmd.value.trim()) return
  execBusy.value = true
  try {
    const res = await apiFetch(`/api/tunnel/nodes/${encodeURIComponent(remoteNode.value.node_id)}/exec`, {
      method: 'POST',
      body: { command: remoteCmd.value.trim(), timeout: 25 },
    })
    const out = [res.stdout, res.stderr ? `[stderr]\n${res.stderr}` : ''].filter(Boolean).join('\n')
    execOutput.value = `$ ${remoteCmd.value.trim()} (exit ${res.returncode})\n${out || '(無輸出)'}`
  } catch (e) {
    execOutput.value = `執行失敗：${e.message || e}`
  } finally {
    execBusy.value = false
  }
}

async function loadDiscordBot() {
  const sn = schoolNodeOnline.value
  if (!sn) return
  dcBotLoading.value = true
  try {
    const res = await apiFetch(`/api/tunnel/nodes/${encodeURIComponent(sn.node_id)}/discord-bot/status`, { noCache: true })
    dcBot.value = {
      running: !!res.running,
      pid: res.pid || 0,
      mem_mb: res.mem_mb || 0,
      started_at: res.started_at || '',
      dashboard: res.dashboard || null,
      recent_logs: Array.isArray(res.recent_logs) ? res.recent_logs : (res.recent_logs ? [String(res.recent_logs)] : []),
    }
  } catch (e) {
    emit('toast', `讀取 Discord 機器人失敗：${e.message || e}`, 'error')
  } finally {
    dcBotLoading.value = false
  }
}

async function ctrlDiscordBot(action) {
  const sn = schoolNodeOnline.value
  if (!sn) return
  dcBotBusy.value = true
  try {
    await apiFetch(`/api/tunnel/nodes/${encodeURIComponent(sn.node_id)}/discord-bot/action`, {
      method: 'POST',
      body: { action },
    })
    emit('toast', `已送出 Discord 機器人指令：${action}`, 'success')
    setTimeout(loadDiscordBot, 3500)
  } catch (e) {
    emit('toast', `操作失敗：${e.message || e}`, 'error')
  } finally {
    dcBotBusy.value = false
  }
}

onMounted(async () => {
  await loadNodes()
  if (schoolNodeOnline.value) loadDiscordBot()
})
</script>
