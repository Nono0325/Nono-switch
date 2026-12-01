<template>
  <div class="space-y-5">
    <!-- 0. 30 秒防鎖死自動回滾確認橫幅 (Dead-Man's Switch) -->
    <div v-if="overview.pending_confirm" class="bg-amber-950/80 border-2 border-amber-400 rounded-2xl p-4 shadow-xl flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="space-y-1">
        <div class="text-sm sm:text-base font-bold text-amber-200">
          ⏱️ 防鎖死確認倒數中（剩餘 {{ remainingSecs }} 秒）！
        </div>
        <p class="text-xs text-amber-100/90">
          新的系統 UFW 防火牆規則已生效。若您目前網頁連線完全正常，請立即點擊右側確認按鈕永久保留；若未確認，系統將自動停用回滾以防遠端失聯。
        </p>
      </div>
      <button @click="confirmUfw" :disabled="busy"
        class="shrink-0 px-5 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs sm:text-sm font-bold shadow-lg transition">
        ✅ 確認連線正常，永久套用
      </button>
    </div>

    <!-- 1. 24h 核心服務 SLA 可用率綠條牆 (對標 Uptime Kuma) -->
    <UptimeWallCard @toast="$emit('toast', $event)" />

    <!-- 2. 頂部雙層防火牆總覽橫幅 -->
    <div class="bg-gradient-to-r from-emerald-950/50 via-rack-panel to-sky-950/50 border border-emerald-500/35 rounded-2xl p-4 sm:p-5 shadow-lg">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div class="space-y-1.5">
          <div class="flex items-center gap-2 flex-wrap">
            <h2 class="text-base sm:text-lg font-bold text-white">🛡️ 機櫃雙層智慧防火牆 & 網路安全中心</h2>
            <span class="text-[11px] px-2.5 py-0.5 rounded-full border font-bold"
              :class="overview.settings?.app_waf_enabled ? 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40' : 'bg-slate-800 text-slate-400 border-slate-700'">
              應用層防爆破：{{ overview.settings?.app_waf_enabled ? '運行保護中' : '已暫停' }}
            </span>
            <span class="text-[11px] px-2.5 py-0.5 rounded-full border font-bold"
              :class="overview.system_ufw?.active ? 'bg-sky-500/20 text-sky-300 border-sky-400/40' : 'bg-amber-500/15 text-amber-300 border-amber-500/30'">
              系統 UFW：{{ overview.system_ufw?.active ? '已啟用核心封鎖' : (overview.system_ufw?.installed ? '已安裝待啟用' : '尚未安裝 (可一鍵部署)') }}
            </span>
          </div>
          <p class="text-xs text-slate-300">
            內建 7 條核心防鎖死保護規則（區網 SSH / 8080 / Agent / DNS + Tailscale 異地救援）· 變更附帶 30 秒防鎖死自動回滾保險
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button @click="toggleAppWaf" :disabled="busy"
            class="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
            {{ overview.settings?.app_waf_enabled ? '⏸️ 暫停應用層 WAF' : '▶️ 啟用應用層 WAF' }}
          </button>
          <button v-if="!overview.system_ufw?.active" @click="applyUfw(true)" :disabled="busy"
            class="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold shadow transition">
            🛡️ {{ overview.system_ufw?.installed ? '啟用並套用 UFW (30s防鎖死)' : '一鍵安裝並啟用 UFW (30s防鎖死)' }}
          </button>
          <template v-else>
            <button @click="applyUfw(true)" :disabled="busy"
              class="px-3.5 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold transition">
              🔄 同步最新規則至 UFW
            </button>
            <button @click="applyUfw(false)" :disabled="busy"
              class="px-3 py-2 rounded-xl bg-rose-700/80 hover:bg-rose-600 text-white text-xs font-semibold transition">
              停用系統 UFW
            </button>
          </template>
        </div>
      </div>
    </div>

    <!-- 2. 防火牆規則清單 (含不可刪除之核心防鎖死規則) & IP 黑名單封鎖管理 -->
    <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <!-- 左 7 格：防火牆放行/封鎖規則表 -->
      <div class="lg:col-span-7 bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-white">📜 防火牆規則表 ({{ (overview.rules || []).length }} 條)</h3>
          <span class="text-[11px] text-emerald-300 font-mono">🔒 標記規則受防鎖死硬體鎖保護，禁止刪除</span>
        </div>

        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="text-[11px] text-slate-400 border-b border-slate-800">
              <tr>
                <th class="py-2 pr-2">規則名稱</th>
                <th class="py-2 pr-2">動作</th>
                <th class="py-2 pr-2">連接埠 / 協定</th>
                <th class="py-2 pr-2">來源網段</th>
                <th class="py-2 text-right">操作</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-800/60">
              <tr v-for="r in (overview.rules || [])" :key="r.id" class="hover:bg-slate-900/40">
                <td class="py-2 pr-2 text-slate-200 font-medium">
                  <span v-if="r.protected" class="mr-1" title="核心防鎖死規則">🔒</span>{{ r.name }}
                </td>
                <td class="py-2 pr-2">
                  <span class="px-1.5 py-0.5 rounded font-mono text-[10px] font-bold"
                    :class="r.action === 'deny' ? 'bg-rose-500/20 text-rose-300' : (r.action === 'limit' ? 'bg-amber-500/20 text-amber-300' : 'bg-emerald-500/20 text-emerald-300')">
                    {{ r.action.toUpperCase() }}
                  </span>
                </td>
                <td class="py-2 pr-2 font-mono text-sky-300">{{ r.port }}/{{ r.proto }}</td>
                <td class="py-2 pr-2 font-mono text-slate-400">{{ r.source_cidr }}</td>
                <td class="py-2 text-right">
                  <span v-if="r.protected" class="text-[10px] text-slate-500 font-mono">防鎖死保護</span>
                  <button v-else @click="deleteRule(r.id)" :disabled="busy"
                    class="px-2 py-0.5 rounded bg-rose-600/20 hover:bg-rose-600/50 text-rose-300 text-[11px]">刪除</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 新增自訂規則 -->
        <div class="pt-3 border-t border-slate-800 grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
          <input v-model="newRule.name" type="text" placeholder="規則名稱 (例: WebUI)" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none" />
          <select v-model="newRule.action" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5 text-slate-200 outline-none">
            <option value="allow">ALLOW (放行)</option>
            <option value="limit">LIMIT (限速)</option>
            <option value="deny">DENY (封鎖)</option>
          </select>
          <input v-model="newRule.port" type="text" placeholder="Port (如 3000)" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none font-mono" />
          <input v-model="newRule.source_cidr" type="text" placeholder="192.168.50.0/24" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none font-mono" />
          <button @click="addRule" :disabled="busy || !newRule.port" class="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
            + 新增規則
          </button>
        </div>
      </div>

      <!-- 右 5 格：IP 黑名單封鎖與防暴力破解 -->
      <div class="lg:col-span-5 bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-white">🚫 IP 黑名單 & 防暴力破解封鎖</h3>
          <span class="text-[11px] font-mono text-rose-300">已封鎖 {{ (overview.blocked_ips || []).length }} 筆</span>
        </div>
        <p class="text-[11px] text-slate-400">
          規則：同一 IP 於 5 分鐘內連續輸錯密碼 {{ overview.settings?.bruteforce_max_attempts || 5 }} 次，自動封鎖 {{ overview.settings?.bruteforce_ban_minutes || 30 }} 分鐘並推播告警（禁止封鎖本機或當前管理員 IP）。
        </p>

        <div class="flex gap-2 text-xs">
          <input v-model="blockForm.ip" type="text" placeholder="輸入可疑 IP 或 CIDR (如 203.0.113.5)"
            class="flex-1 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200 outline-none font-mono" />
          <button @click="blockIp" :disabled="busy || !blockForm.ip.trim()"
            class="px-3.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-semibold shrink-0 transition">
            🚫 立即封鎖
          </button>
        </div>

        <div class="space-y-1.5 max-h-48 overflow-y-auto">
          <div v-for="b in (overview.blocked_ips || [])" :key="b.ip"
            class="p-2.5 rounded-xl bg-rose-950/35 border border-rose-500/30 flex items-center justify-between gap-2 text-xs">
            <div class="min-w-0">
              <div class="font-mono font-bold text-rose-200">{{ b.ip }} <span class="text-[10px] font-normal text-slate-400">({{ b.source }})</span></div>
              <div class="text-[11px] text-slate-400 truncate">{{ b.reason }}</div>
            </div>
            <button @click="unblockIp(b.ip)" :disabled="busy"
              class="shrink-0 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-emerald-600 text-slate-200 hover:text-white text-[11px] transition">
              解封
            </button>
          </div>
          <div v-if="!(overview.blocked_ips || []).length" class="py-6 text-center text-xs text-slate-500">
            目前無封鎖中的異常 IP，區網環境安全良好。
          </div>
        </div>
      </div>
    </div>

    <!-- 3. 即時開放連接埠盤點 (ss -tulnp) + 防火牆審計日誌 -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-white">🔍 樹莓派即時監聽連接埠審計 (ss -tulnp)</h3>
          <button @click="fetchOverview" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300">🔄 重掃</button>
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-3 gap-2 max-h-48 overflow-y-auto text-xs font-mono">
          <div v-for="p in (overview.listening_ports || [])" :key="p.proto + p.address + p.port"
            class="p-2.5 rounded-xl bg-slate-900/80 border flex flex-col justify-between"
            :class="p.exposed_all ? 'border-amber-500/35' : 'border-slate-800'">
            <div class="flex items-center justify-between">
              <span class="font-bold text-sky-300">:{{ p.port }}</span>
              <span class="text-[10px] uppercase text-slate-400">{{ p.proto }}</span>
            </div>
            <div class="text-[10px] text-slate-300 truncate mt-1">{{ p.process }}</div>
            <div class="text-[9px]" :class="p.exposed_all ? 'text-amber-300' : 'text-emerald-400'">
              {{ p.exposed_all ? '對外監聽 (0.0.0.0)' : '僅本機 (' + p.address + ')' }}
            </div>
          </div>
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
        <h3 class="text-sm font-bold text-white">📋 防火牆安全審計日誌</h3>
        <div class="space-y-1.5 max-h-48 overflow-y-auto text-[11px]">
          <div v-for="ev in (overview.audit_logs || [])" :key="ev.id"
            class="px-2.5 py-1.5 rounded-lg bg-slate-950/75 border border-slate-800/80 flex items-start justify-between gap-2">
            <span :class="ev.severity === 'critical' ? 'text-rose-300' : (ev.severity === 'warning' ? 'text-amber-300' : 'text-slate-300')">
              {{ ev.detail }}
            </span>
            <span class="font-mono text-[10px] text-slate-500 shrink-0">{{ formatTime(ev.ts) }}</span>
          </div>
          <div v-if="!(overview.audit_logs || []).length" class="py-8 text-center text-slate-500">尚無安全異動紀錄</div>
        </div>
      </div>
    </div>

    <!-- 4. 整合既有 Tailscale 與 Pi-hole 網安面板 -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-2.5">
        <h3 class="text-sm font-bold text-sky-300">🌐 Tailscale 異地安全穿透內網</h3>
        <div class="text-xs text-slate-300 space-y-1 font-mono bg-slate-900 p-3 rounded-xl border border-slate-800">
          <div>狀態: {{ tailscale?.online ? '已連線' : '待機' }} · 虛擬 IP: {{ tailscale?.ipv4 || '--' }}</div>
          <div>宣告子網: {{ (tailscale?.advertised_routes || []).join(', ') || '192.168.50.0/24' }}</div>
        </div>
      </div>
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-2.5">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-emerald-300">🛡️ Pi-hole 全網 DNS 廣告與惡意域名攔截</h3>
          <button @click="togglePihole" class="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200">
            {{ pihole?.status === 'enabled' ? '暫停 5 分鐘' : '立即啟用' }}
          </button>
        </div>
        <div class="grid grid-cols-2 gap-2.5 text-center font-mono text-xs">
          <div class="p-2.5 rounded-xl bg-slate-900 border border-slate-800">
            <div class="text-[11px] text-slate-400">攔截規則數</div>
            <div class="text-base font-bold text-emerald-400">{{ pihole?.domains_being_blocked ?? 0 }}</div>
          </div>
          <div class="p-2.5 rounded-xl bg-slate-900 border border-slate-800">
            <div class="text-[11px] text-slate-400">今日攔截率</div>
            <div class="text-base font-bold text-sky-300">{{ pihole?.ads_percentage_today ?? 0 }}%</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch } from '../api'
import UptimeWallCard from '../components/UptimeWallCard.vue'

const props = defineProps({
  tailscale: { type: Object, default: () => ({}) },
  pihole: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['refresh', 'toast'])

const overview = ref({})
const busy = ref(false)
const remainingSecs = ref(0)
let tickTimer = null

const newRule = reactive({ name: '', action: 'allow', port: '', proto: 'tcp', source_cidr: '192.168.50.0/24' })
const blockForm = reactive({ ip: '' })

function formatTime(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleTimeString('zh-TW', { hour12: false })
}

async function fetchOverview() {
  try {
    overview.value = await apiFetch('/api/firewall/overview')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function toggleAppWaf() {
  busy.value = true
  try {
    overview.value = await apiFetch('/api/firewall/settings', {
      method: 'POST',
      body: { app_waf_enabled: !overview.value.settings?.app_waf_enabled }
    })
    emit('toast', '✓ 已更新應用層防爆破設定')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function addRule() {
  busy.value = true
  try {
    await apiFetch('/api/firewall/rules', { method: 'POST', body: { ...newRule } })
    newRule.name = ''
    newRule.port = ''
    emit('toast', '✓ 已新增防火牆規則')
    await fetchOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function deleteRule(rid) {
  busy.value = true
  try {
    await apiFetch(`/api/firewall/rules/${rid}`, { method: 'DELETE' })
    emit('toast', '✓ 已刪除自訂防火牆規則')
    await fetchOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function blockIp() {
  busy.value = true
  try {
    const res = await apiFetch('/api/firewall/block-ip', { method: 'POST', body: { ip: blockForm.ip, reason: '管理員於防火牆手動封鎖' } })
    overview.value = res.overview || overview.value
    blockForm.ip = ''
    emit('toast', `🚫 已封鎖 ${res.ip}`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function unblockIp(ip) {
  busy.value = true
  try {
    const res = await apiFetch(`/api/firewall/block-ip/${encodeURIComponent(ip)}`, { method: 'DELETE' })
    overview.value = res.overview || overview.value
    emit('toast', `✓ 已解封 ${ip}`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function applyUfw(enable) {
  busy.value = true
  try {
    const res = await apiFetch('/api/firewall/ufw/apply', { method: 'POST', body: { install_if_missing: true, enable } })
    overview.value = res.overview || overview.value
    emit('toast', enable ? '⏱️ UFW 規則已生效！請在 30 秒內點擊上方確認按鈕以永久保留。' : '已停用系統級 UFW')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function confirmUfw() {
  const token = overview.value.pending_confirm?.token
  if (!token) return
  busy.value = true
  try {
    const res = await apiFetch('/api/firewall/ufw/confirm', { method: 'POST', body: { token } })
    overview.value = res.overview || overview.value
    emit('toast', '✅ 已確認連線正常，系統防火牆規則永久生效！')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function togglePihole() {
  const act = props.pihole?.status === 'enabled' ? 'disable?duration=300' : 'enable'
  await apiFetch(`/api/pihole/${act}`, { method: 'POST' })
  emit('toast', 'Pi-hole 狀態已更新')
  emit('refresh')
}

onMounted(() => {
  fetchOverview()
  tickTimer = setInterval(() => {
    const pc = overview.value.pending_confirm
    if (pc && pc.expires_at) {
      remainingSecs.value = Math.max(0, Math.ceil(pc.expires_at - Date.now() / 1000))
      if (remainingSecs.value === 0) fetchOverview()
    }
  }, 1000)
})

onBeforeUnmount(() => {
  clearInterval(tickTimer)
})
</script>
