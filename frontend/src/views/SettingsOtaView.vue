<template>
  <div class="space-y-6">
    <!-- v6.1-A 系統 3 分頁重組導航列（消除 9 層巨頁，算力池／LAN／UPS／NAS檔案皆已物歸原位） -->
    <div class="rm-card p-3 flex flex-wrap items-center justify-between gap-3">
      <div class="flex flex-wrap items-center gap-1.5">
        <button v-for="st in sysTabs" :key="st.id" type="button" @click="sysTab = st.id"
          class="px-3.5 py-2 rounded-lg text-xs font-medium transition border"
          :class="sysTab === st.id ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
          {{ st.label }}
        </button>
      </div>
      <div class="flex items-center gap-1.5">
        <button v-for="item in locales" :key="item.code" type="button" @click="setLocale(item.code)"
          class="px-2.5 py-1.5 rounded-lg text-[11px] font-medium transition border"
          :class="locale === item.code ? 'bg-rack-elevated rm-text border-rack-border' : 'rm-text-muted border-transparent hover:rm-text'">
          {{ item.label }}
        </button>
      </div>
    </div>

    <!-- 分頁 1：安全與權限 (資安加固 + 2FA/稽核 + RBAC + 修改密碼) -->
    <template v-if="sysTab === 'security'">
      <SecurityHardeningCard @toast="(m, tp) => $emit('toast', m, tp)" />
      <V12OpsHardeningCard @toast="(m, tp) => $emit('toast', m, tp)" />

      <SecurityAudit2FACard @toast="(m, tp) => $emit('toast', m, tp)" />

      <RbacUsersCard v-if="!currentUser || currentUser.role === 'admin'" :current-username="currentUser?.username || ''" @toast="(m, tp) => $emit('toast', m, tp)" />

      <div class="rm-card p-5 space-y-3">
        <h3 class="text-base font-semibold rm-text">{{ $t('🔑 修改管理員密碼') }}</h3>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <input v-model="pw.old_password" type="password" class="rm-inset px-3 py-2 text-xs rm-text" :placeholder="$t('目前密碼')" />
          <input v-model="pw.new_password" type="password" class="rm-inset px-3 py-2 text-xs rm-text" :placeholder="$t('新密碼 (至少 6 碼)')" />
          <button @click="changePw" class="px-4 py-2 rm-btn-primary text-xs font-semibold rounded-xl">{{ $t('更新登入密碼') }}</button>
        </div>
      </div>
    </template>

    <!-- 分頁 2：災備與運維 (加密備份 + 2.8吋螢幕 + 即時日誌) -->
    <template v-if="sysTab === 'ops'">
      <BackupVaultCard @toast="(m, tp) => $emit('toast', m, tp)" />

      <V5OperationsSuiteCard section="tft_ops" @toast="(m, tp) => $emit('toast', m, tp)" />

      <SystemLogsCard @toast="(m, tp) => $emit('toast', m, tp)" />
    </template>

    <!-- 分頁 4：插件市集與模組管理 (新增 / 修改 / 停用 / 刪除) -->
    <template v-if="sysTab === 'plugins'">
      <PluginManagerCard @refresh="$emit('refresh')" @toast="(m, tp) => $emit('toast', m, tp)" />
    </template>

    <!-- 分頁 3：節點、授權與 OTA -->
    <template v-if="sysTab === 'nodes'">
    <RemoteTunnelCard @toast="(m, tp) => $emit('toast', m, tp)" />

    <div class="rm-card border-amber-500/30 p-5 space-y-4">
      <div class="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <div class="flex items-center gap-2">
            <h2 class="text-lg font-bold text-amber-300">{{ $t('👑 Open-Core 版本與商業授權中心') }}</h2>
            <span class="text-xs px-2.5 py-0.5 rounded-full font-bold border"
              :class="license?.is_pro ? 'bg-amber-500/20 text-amber-300 border-amber-400/50' : 'bg-sky-500/15 text-sky-300 border-sky-500/30'">
              {{ $td(license?.edition_label) }}
            </span>
          </div>
          <p class="text-xs text-slate-400 mt-1">
            {{ $t('授權對象：{holder} · 節點上限：{limit} · 100% 離線簽章驗證', { holder: license?.holder || '--', limit: license?.is_pro ? $t('無限制 (支援多機櫃)') : $t('8 節點 (單機櫃)') }) }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button v-if="license?.is_pro" @click="switchTier('community')" class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300">
            {{ $t('預覽 Community 開源版介面') }}
          </button>
          <button v-else @click="switchTier('pro_demo')" class="px-3.5 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs">
            {{ $t('✨ 一鍵啟用 Pro 旗艦授權') }}
          </button>
        </div>
      </div>

      <div class="flex gap-2">
        <input v-model="licenseInput" class="flex-1 bg-slate-950 border border-slate-700 rounded-xl px-3.5 py-2 text-xs font-mono" :placeholder="$t('貼上離線商業授權金鑰 RMPRO-...')" />
        <button @click="activateKey" class="px-4 py-2 bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs rounded-xl">{{ $t('套用金鑰') }}</button>
      </div>
    </div>

    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-base font-bold text-white">{{ $t('🚀 全機櫃節點 Agent 自動更新與 OTA 中心 (主控 v{ver})', { ver: ota.master_version || '10.1.0' }) }}</h3>
            <span v-if="ota.master_commit" class="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300">{{ ota.master_commit }}</span>
            <span v-if="ota.outdated_count > 0" class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/40">
              {{ $t('{n} 台有新版本', { n: ota.outdated_count }) }}
            </span>
            <span v-else class="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
              {{ $t('全機櫃版本一致') }}
            </span>
          </div>
          <p class="text-xs text-slate-400 mt-1">{{ $t('支援 Linux SSH 與 Windows Pull-OTA 雙模派送、SHA256 雙因子校驗、金絲雀滾動升級與 15 秒健康檢查自動回滾') }}</p>
        </div>
        <button @click="runBatchOta()" :disabled="otaRunning" class="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-bold rounded-xl shadow">
          {{ otaRunning ? $t('正在金絲雀滾動升級並驗證...') : $t('⚡ 全機櫃一鍵金絲雀升級') }}
        </button>
      </div>

      <!-- 自動更新排程策略設定 -->
      <div class="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs font-semibold text-sky-300">{{ $t('🤖 節點版本自動更新策略 (Auto-OTA v2)') }}</span>
          <span v-if="otaPolicy.last_auto_summary" class="text-[11px] font-mono text-slate-400">{{ otaPolicy.last_auto_summary }}</span>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('更新模式') }}</label>
            <select v-model="otaPolicy.mode" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-white">
              <option value="auto_window">{{ $t('每日維護窗自動滾動更新 (推薦)') }}</option>
              <option value="auto_immediate">{{ $t('偵測到新版後自動立即同步') }}</option>
              <option value="notify">{{ $t('僅自動檢查並發送通知') }}</option>
              <option value="manual">{{ $t('純手動更新') }}</option>
            </select>
          </div>
          <div v-if="otaPolicy.mode === 'auto_window'">
            <label class="block text-slate-400 mb-1">{{ $t('維護時段開始') }}</label>
            <input v-model="otaPolicy.window_start" type="time" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono text-white" />
          </div>
          <div v-if="otaPolicy.mode === 'auto_window'">
            <label class="block text-slate-400 mb-1">{{ $t('維護時段結束') }}</label>
            <input v-model="otaPolicy.window_end" type="time" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono text-white" />
          </div>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-3 pt-1 text-xs text-slate-300">
          <div class="flex flex-wrap items-center gap-4">
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input v-model="otaPolicy.include_windows_pc" type="checkbox" class="accent-sky-500" />
              <span>{{ $t('納管 Windows PC (Pull-OTA)') }}</span>
            </label>
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input v-model="otaPolicy.defer_when_busy" type="checkbox" class="accent-sky-500" />
              <span>{{ $t('算力／遊戲忙碌時自動順延') }}</span>
            </label>
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input v-model="otaPolicy.canary_stop_on_error" type="checkbox" class="accent-sky-500" />
              <span>{{ $t('金絲雀保護 (單台異常即中止)') }}</span>
            </label>
          </div>
          <button @click="saveOtaPolicy" :disabled="policySaving" class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white font-semibold text-xs">
            {{ policySaving ? $t('儲存中...') : $t('儲存自動更新策略') }}
          </button>
        </div>
      </div>

      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-slate-400 border-b border-slate-800">
            <tr>
              <th class="py-2">{{ $t('節點名稱') }}</th>
              <th class="py-2">{{ $t('通道 / IP') }}</th>
              <th class="py-2">{{ $t('當前版本') }}</th>
              <th class="py-2">{{ $t('目標版本 / SHA256') }}</th>
              <th class="py-2">{{ $t('狀態') }}</th>
              <th class="py-2 text-right">{{ $t('單機升級') }}</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-800/70">
            <tr v-for="f in ota.fleet || []" :key="f.id">
              <td class="py-2.5 font-semibold text-white">{{ f.name }}</td>
              <td class="py-2.5 font-mono text-sky-400">
                <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 mr-1.5">{{ f.transport === 'pull_http' ? 'PULL' : 'SSH' }}</span>
                {{ f.ip }}
              </td>
              <td class="py-2.5 font-mono" :class="f.needs_upgrade ? 'text-amber-300' : 'text-emerald-400'">
                v{{ f.current_version }}
                <span v-if="f.current_sha256" class="text-[10px] text-slate-500 ml-1">({{ f.current_sha256.slice(0, 8) }})</span>
              </td>
              <td class="py-2.5 font-mono text-slate-400">v{{ f.target_version }} ({{ (f.bundle_sha256 || '').slice(0, 8) }})</td>
              <td class="py-2.5 text-[11px]" :class="f.needs_upgrade ? 'text-amber-300' : 'text-emerald-400'">{{ $td(f.reason || (f.needs_upgrade ? $t('待更新') : $t('已是最新'))) }}</td>
              <td class="py-2.5 text-right">
                <button @click="runBatchOta([f.id])" :disabled="otaRunning || !f.online" class="px-3 py-1 rounded-lg bg-sky-600/30 hover:bg-sky-600 disabled:opacity-40 text-sky-200">{{ $t('派送更新') }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="(ota.history || []).length" class="pt-2 border-t border-slate-800 space-y-1.5">
        <div class="text-[11px] font-semibold text-slate-400">{{ $t('最近 OTA 稽核與回滾紀錄') }}</div>
        <div v-for="h in (ota.history || []).slice(0, 6)" :key="h.id || h.ts" class="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono bg-slate-950/60 px-3 py-1.5 rounded-lg">
          <span class="text-slate-300">{{ h.target_id }} · {{ h.from_version }} → {{ h.to_version }}</span>
          <span :class="h.status === 'success' ? 'text-emerald-400' : (h.rollback_performed ? 'text-amber-300' : 'text-rose-400')">
            {{ h.status }} · {{ h.detail }}
          </span>
        </div>
      </div>
    </div>

    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-bold text-white">{{ $t('🔐 叢集節點與通用網通插件庫 ({count} 台，全憑證加密儲存)', { count: settings.devices?.length || 0 }) }}</h3>
          <p class="text-xs text-slate-400">{{ $t('支援 x86 Mini PC、Proxmox、Jetson、樹莓派，以及 SNMP v2c / OpenWrt / UniFi / MikroTik / CM754 / ASUS 插件') }}</p>
        </div>
        <button @click="openNewDevice" class="px-3.5 py-1.5 bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold rounded-xl">{{ $t('+ 新增設備 / 網通插件') }}</button>
      </div>

      <div v-if="editingDev" class="p-4 rounded-xl bg-slate-900 border border-sky-500/40 space-y-3">
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('設備 ID') }}</label>
            <input v-model="editingDev.id" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono" placeholder="minipc_n100" />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('顯示名稱') }}</label>
            <input v-model="editingDev.name" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5" :placeholder="$t('Intel N100 軟路由/伺服器')" />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('驅動插件類型') }}</label>
            <select v-model="editingDev.driver" @change="syncTypeFromDriver" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5">
              <option value="agent">Rack Agent (Jetson / RPi / x86 Mini PC / Proxmox)</option>
              <option v-for="p in settings.plugins || []" :key="p.driver_id" :value="p.driver_id">
                {{ p.display_name }} {{ p.tier === 'pro' ? '[PRO]' : '' }}
              </option>
            </select>
          </div>
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('IP 位址') }}</label>
            <input v-model="editingDev.ip" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono" placeholder="192.168.50.x" />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('所屬機櫃') }}</label>
            <select v-model="editingDev.rack_id" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5">
              <option v-for="r in settings.racks || []" :key="r.id" :value="r.id">{{ r.name }}</option>
            </select>
          </div>
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('GPIO 繼電器腳位 (BCM，選填)') }}</label>
            <input v-model.number="editingDev.gpio_pin" type="number" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono" :placeholder="$t('如 17')" />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('SSH / 管理帳號') }}</label>
            <input v-model="editingDev.ssh_user" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5" />
          </div>
          <div>
            <label class="block text-slate-400 mb-1">{{ $t('SSH / 插件密碼或 SNMP Community (AES 加密)') }}</label>
            <input v-model="editingDev.ssh_pass" type="password" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5" :placeholder="$t('不修改請留空或保持 ********')" />
          </div>
          <div class="flex items-end pb-1.5">
            <label class="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
              <input v-model="editingDev.ephemeral" type="checkbox" />
              <span>{{ $t('彈性電腦節點（關機不發離線告警）') }}</span>
            </label>
          </div>
        </div>
        <div class="flex justify-end gap-2">
          <button v-if="editingDev.driver !== 'agent'" @click="testDriver" class="px-3 py-1.5 rounded-lg bg-amber-500/20 text-amber-300 border border-amber-500/40 text-xs">{{ $t('⚡ 測試驅動連線') }}</button>
          <button @click="editingDev = null" class="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-slate-300">{{ $t('取消') }}</button>
          <button @click="saveDevice" class="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold">{{ $t('加密儲存') }}</button>
        </div>
      </div>

      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-slate-400 border-b border-slate-800">
            <tr>
              <th class="py-2">{{ $t('排序') }}</th>
              <th class="py-2">{{ $t('名稱') }}</th>
              <th class="py-2">{{ $t('驅動 / 分類') }}</th>
              <th class="py-2">IP:Port</th>
              <th class="py-2">{{ $t('加密憑證') }}</th>
              <th class="py-2 text-right">{{ $t('操作') }}</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-800/70">
            <tr v-for="(d, idx) in settings.devices || []" :key="d.id">
              <td class="py-2.5 font-mono">
                <button @click="moveDev(idx, -1)" class="px-1 text-slate-400 hover:text-white">▲</button>
                <button @click="moveDev(idx, 1)" class="px-1 text-slate-400 hover:text-white">▼</button>
              </td>
              <td class="py-2.5 font-semibold text-white">{{ d.name }}</td>
              <td class="py-2.5 text-slate-300">{{ d.driver }} · {{ $td(d.category) }}</td>
              <td class="py-2.5 font-mono text-sky-400">{{ d.ip }}:{{ d.port }}</td>
              <td class="py-2.5">
                <span class="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/20 text-[11px]">{{ $t('AES-Vault 已保護') }}</span>
              </td>
              <td class="py-2.5 text-right space-x-1.5">
                <button @click="editDevice(d)" class="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200">{{ $t('編輯') }}</button>
                <button v-if="d.id !== 'master_pi'" @click="deleteDevice(d.id)" class="px-2.5 py-1 rounded bg-rose-600/30 hover:bg-rose-600 text-rose-200">{{ $t('移除') }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    </template>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import BackupVaultCard from '../components/BackupVaultCard.vue'
import SecurityAudit2FACard from '../components/SecurityAudit2FACard.vue'
import RbacUsersCard from '../components/RbacUsersCard.vue'
import SystemLogsCard from '../components/SystemLogsCard.vue'
import V5OperationsSuiteCard from '../components/V5OperationsSuiteCard.vue'
import PluginManagerCard from '../components/PluginManagerCard.vue'
import SecurityHardeningCard from '../components/SecurityHardeningCard.vue'
import V12OpsHardeningCard from '../components/V12OpsHardeningCard.vue'
import RemoteTunnelCard from '../components/RemoteTunnelCard.vue'

const { t, locale, locales, setLocale } = useI18n()
const sysTab = ref('ops')
const sysTabs = computed(() => [
  { id: 'ops', label: t('災備、2.8 吋螢幕與日誌') },
  { id: 'security', label: t('安全、2FA 與權限') },
  { id: 'plugins', label: t('🧩 插件市集與模組') },
  { id: 'nodes', label: t('節點、授權與批量 OTA') },
])

defineProps({
  license: { type: Object, default: () => ({}) },
  currentUser: { type: Object, default: null }
})
const emit = defineEmits(['refresh', 'toast'])

const settings = ref({ devices: [], plugins: [], racks: [] })
const ota = ref({ fleet: [], history: [] })
const otaPolicy = reactive({
  mode: 'auto_window',
  window_start: '04:00',
  window_end: '05:00',
  include_windows_pc: true,
  defer_when_busy: true,
  canary_stop_on_error: true,
  last_auto_summary: '',
})
const otaRunning = ref(false)
const policySaving = ref(false)
const licenseInput = ref('')
const editingDev = ref(null)
const pw = reactive({ old_password: '', new_password: '' })

async function loadData() {
  try {
    const [sRes, oRes] = await Promise.all([
      apiFetch('/api/settings'),
      apiFetch('/api/ota/overview')
    ])
    settings.value = sRes
    ota.value = oRes
    if (oRes?.policy) {
      Object.assign(otaPolicy, oRes.policy)
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function saveOtaPolicy() {
  policySaving.value = true
  try {
    const saved = await apiFetch('/api/ota/policy', {
      method: 'POST',
      body: {
        mode: otaPolicy.mode,
        window_start: otaPolicy.window_start,
        window_end: otaPolicy.window_end,
        include_windows_pc: otaPolicy.include_windows_pc,
        defer_when_busy: otaPolicy.defer_when_busy,
        canary_stop_on_error: otaPolicy.canary_stop_on_error,
      }
    })
    Object.assign(otaPolicy, saved)
    emit('toast', '節點自動更新策略已儲存生效')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    policySaving.value = false
  }
}

async function switchTier(mode) {
  await apiFetch('/api/license/activate', { method: 'POST', body: { mode } })
  emit('toast', mode === 'community' ? t('已切換至 Community 社群開源版預覽') : t('已啟用 Pro 專業旗艦版授權'))
  emit('refresh')
  loadData()
}

async function activateKey() {
  try {
    await apiFetch('/api/license/activate', { method: 'POST', body: { license_key: licenseInput.value } })
    licenseInput.value = ''
    emit('toast', t('商業授權金鑰驗證成功！'))
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function runBatchOta(targetIds = null) {
  otaRunning.value = true
  try {
    const res = await apiFetch('/api/ota/upgrade', { method: 'POST', body: { target_ids: targetIds } })
    const okCnt = (res.results || []).filter(r => r.status === 'success').length
    emit('toast', t('OTA 升級完成：{ok}/{total} 台節點通過健康檢查', { ok: okCnt, total: (res.results || []).length }))
    loadData()
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    otaRunning.value = false
  }
}

function openNewDevice() {
  editingDev.value = {
    id: '', name: '', ip: '', port: 9100, rack_id: 'default',
    category: '節點', type: 'universal_agent', driver: 'agent',
    ssh_user: 'root', ssh_pass: '', gpio_pin: null
  }
}

function editDevice(d) {
  editingDev.value = { ...d, ssh_pass: '********' }
}

function syncTypeFromDriver() {
  if (!editingDev.value) return
  const drv = editingDev.value.driver
  if (drv === 'agent') {
    editingDev.value.type = 'universal_agent'
    editingDev.value.category = '算力'
  } else if (drv === 'snmp_generic' || drv === 'cm754') {
    editingDev.value.type = 'switch'
    editingDev.value.category = '網路'
  } else {
    editingDev.value.type = 'router'
    editingDev.value.category = '網路'
  }
}

async function testDriver() {
  try {
    const d = editingDev.value
    const res = await apiFetch('/api/plugins/test', {
      method: 'POST',
      body: {
        driver: d.driver,
        ip: d.ip,
        username: d.ssh_user,
        password: d.ssh_pass === '********' ? '' : d.ssh_pass,
        community: d.ssh_pass === '********' ? 'public' : (d.ssh_pass || 'public')
      }
    })
    emit('toast', res.online ? t('連線成功！型號: {model}', { model: res.model }) : t('連線測試未回應 ({ip})', { ip: d.ip }))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function saveDevice() {
  try {
    const d = { ...editingDev.value }
    if (d.driver !== 'agent') {
      d.extra_config = {
        username: d.ssh_user,
        password: d.ssh_pass,
        community: d.ssh_pass || 'public'
      }
    }
    await apiFetch('/api/settings/device', { method: 'POST', body: d })
    editingDev.value = null
    emit('toast', t('設備已加密寫入 SQLite Vault'))
    loadData()
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function deleteDevice(id) {
  await apiFetch(`/api/settings/device/${id}`, { method: 'DELETE' })
  emit('toast', t('設備已移除'))
  loadData()
  emit('refresh')
}

async function moveDev(idx, dir) {
  const arr = [...(settings.value.devices || [])]
  const target = idx + dir
  if (target < 0 || target >= arr.length) return
  const tmp = arr[idx]
  arr[idx] = arr[target]
  arr[target] = tmp
  settings.value.devices = arr
  await apiFetch('/api/settings/devices/reorder', { method: 'POST', body: { order: arr.map(x => x.id) } })
  emit('refresh')
}

async function changePw() {
  try {
    const res = await apiFetch('/api/auth/change-password', { method: 'POST', body: pw })
    pw.old_password = ''
    pw.new_password = ''
    emit('toast', res.message)
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

onMounted(loadData)
</script>
