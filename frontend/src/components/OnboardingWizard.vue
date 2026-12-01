<template>
  <div class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-br from-slate-950 via-rack-dark to-slate-900">
    <div class="w-full max-w-2xl bg-rack-panel border border-rack-border rounded-2xl shadow-2xl overflow-hidden">
      <div class="px-6 py-5 bg-slate-900/90 border-b border-rack-border flex items-center justify-between gap-3">
        <div class="flex items-center gap-3 min-w-0">
          <div class="w-3 h-8 bg-sky-500 rounded-sm shrink-0"></div>
          <div class="min-w-0">
            <h1 class="text-lg sm:text-xl font-bold text-sky-400 tracking-wide truncate">{{ $t('RACK MASTER v3.3 首次開機設定精靈') }}</h1>
            <p class="text-xs text-slate-400">{{ $t('零指令開箱即用 · AES 加密憑證庫 · 區網自動探索') }}</p>
          </div>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <LanguageSwitcher />
          <span class="text-xs font-mono px-2.5 py-1 rounded-full bg-sky-500/10 text-sky-300 border border-sky-500/30">
            {{ $t('步驟 {step} / 4', { step }) }}
          </span>
        </div>
      </div>

      <div v-if="step === 1" class="p-6 space-y-5">
        <h2 class="text-base font-semibold text-white">{{ $t('1. 命名您的智慧機櫃與電費基準') }}</h2>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label class="block text-xs text-slate-400 mb-1.5">{{ $t('機櫃顯示名稱') }}</label>
            <input v-model="form.rack_name" type="text" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3.5 py-2.5 text-sm focus:border-sky-500 outline-none" :placeholder="$t('例如：Nono 邊緣 AI 主機櫃')" />
          </div>
          <div>
            <label class="block text-xs text-slate-400 mb-1.5">{{ $t('放置位置') }}</label>
            <input v-model="form.location" type="text" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3.5 py-2.5 text-sm focus:border-sky-500 outline-none" :placeholder="$t('書房 / 實驗室 / 機房')" />
          </div>
          <div>
            <label class="block text-xs text-slate-400 mb-1.5">{{ $t('每度電費率 (NT$ / kWh，供夜間省電報表計算)') }}</label>
            <input v-model.number="form.electricity_rate_twd" type="number" step="0.1" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3.5 py-2.5 text-sm focus:border-sky-500 outline-none" />
          </div>
        </div>
        <div class="flex justify-end pt-2">
          <button @click="step = 2" class="px-5 py-2.5 bg-sky-600 hover:bg-sky-500 text-white text-sm font-semibold rounded-xl transition">{{ $t('下一步：設定管理員帳號 →') }}</button>
        </div>
      </div>

      <div v-if="step === 2" class="p-6 space-y-4">
        <h2 class="text-base font-semibold text-white">{{ $t('2. 建立管理員安全登入憑證') }}</h2>
        <p class="text-xs text-slate-400">{{ $t('密碼將以 PBKDF2-HMAC-SHA256 (200,000 次迭代) 雜湊保護，絕不明文落地。') }}</p>
        <div class="space-y-3">
          <div>
            <label class="block text-xs text-slate-400 mb-1">{{ $t('管理員帳號') }}</label>
            <input v-model="form.username" type="text" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3.5 py-2.5 text-sm focus:border-sky-500 outline-none" :placeholder="$t('admin 或 Nono')" />
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label class="block text-xs text-slate-400 mb-1">{{ $t('管理員密碼 (至少 6 碼)') }}</label>
              <input v-model="form.password" type="password" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3.5 py-2.5 text-sm focus:border-sky-500 outline-none" />
            </div>
            <div>
              <label class="block text-xs text-slate-400 mb-1">{{ $t('確認密碼') }}</label>
              <input v-model="form.password2" type="password" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-3.5 py-2.5 text-sm focus:border-sky-500 outline-none" />
            </div>
          </div>
        </div>
        <p v-if="errMsg" class="text-xs text-rose-400">{{ errMsg }}</p>
        <div class="flex justify-between pt-2">
          <button @click="step = 1" class="px-4 py-2 text-slate-400 hover:text-white text-sm">{{ $t('← 上一步') }}</button>
          <button @click="validateStep2" class="px-5 py-2.5 bg-sky-600 hover:bg-sky-500 text-white text-sm font-semibold rounded-xl transition">{{ $t('下一步：自動掃描區網節點 →') }}</button>
        </div>
      </div>

      <div v-if="step === 3" class="p-6 space-y-4">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h2 class="text-base font-semibold text-white">{{ $t('3. 掃描並核准區網內的受控節點') }}</h2>
            <p class="text-xs text-slate-400">{{ $t('勾選的節點將自動派發 256-bit X-Rack-Agent-Token 安全配對金鑰') }}</p>
          </div>
          <div class="flex items-center gap-2">
            <input v-model="subnet" class="w-28 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-mono" placeholder="192.168.50" />
            <button @click="scanLan" :disabled="scanning" class="px-3 py-1.5 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold rounded-lg">
              {{ scanning ? $t('掃描中...') : $t('🔍 立即掃描') }}
            </button>
          </div>
        </div>

        <div v-if="discovered.length === 0" class="py-8 text-center text-xs text-slate-400 bg-slate-900/60 rounded-xl border border-slate-800">
          {{ scanning ? $t('正在探測網段 .1 ~ .254 上的 Rack Agent (Port 9100)...') : $t('尚未發現待配對節點，可點擊右上角掃描，或進入系統後隨時新增。') }}
        </div>
        <div v-else class="space-y-2 max-h-56 overflow-y-auto">
          <label v-for="d in discovered" :key="d.id" class="flex items-center justify-between p-3 rounded-xl bg-slate-900/80 border border-slate-800 cursor-pointer hover:border-sky-500/50">
            <div class="flex items-center gap-3">
              <input type="checkbox" :value="d.id" v-model="form.approve_device_ids" class="accent-sky-500 w-4 h-4" />
              <div>
                <div class="text-sm font-semibold text-white">{{ d.name }} <span class="text-xs text-sky-400 font-mono">({{ d.ip }})</span></div>
                <div class="text-[11px] text-slate-400">{{ $t('類型: {type} · 版本: v{ver}', { type: d.type, ver: d.agent_version || '2.0' }) }}</div>
              </div>
            </div>
            <span class="text-[11px] px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">{{ $t('待配對') }}</span>
          </label>
        </div>

        <div class="flex justify-between pt-2">
          <button @click="step = 2" class="px-4 py-2 text-slate-400 hover:text-white text-sm">{{ $t('← 上一步') }}</button>
          <button @click="step = 4" class="px-5 py-2.5 bg-sky-600 hover:bg-sky-500 text-white text-sm font-semibold rounded-xl transition">{{ $t('下一步：選擇版本授權 →') }}</button>
        </div>
      </div>

      <div v-if="step === 4" class="p-6 space-y-4">
        <h2 class="text-base font-semibold text-white">{{ $t('4. 選擇版本模式並啟動系統') }}</h2>
        <div class="p-4 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2">
          <div class="text-xs text-slate-300">{{ $t('留空即以 Community 社群開源版（免費支援 8 節點與完整資安）啟動；若有商業授權碼或輸入 DEMO-PRO 即可解鎖多機櫃、電費精算與主動推播告警。') }}</div>
          <input v-model="form.license_key" type="text" class="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs font-mono focus:border-amber-400 outline-none" :placeholder="$t('選填：輸入 RMPRO-... 授權金鑰 (留空使用免費社群版)')" />
        </div>

        <label class="flex items-start gap-2.5 p-3.5 rounded-xl bg-slate-900/70 border border-slate-800 cursor-pointer text-xs text-slate-300 leading-relaxed">
          <input v-model="form.legal_accepted" type="checkbox" class="mt-0.5 accent-emerald-500 w-4 h-4 shrink-0" />
          <span>
            {{ $t('我已詳閱並同意') }}
            <button type="button" @click.stop="$emit('open-legal')" class="underline underline-offset-4 text-sky-400 hover:text-sky-300">
              {{ $t('《法律聲明、免責條款與 MIT 開源授權》') }}
            </button>
            {{ $t('，理解本系統僅供研究、模擬演練與自有合法設備管理，不構成任何投資建議，且由本人自行承擔操作風險。') }}
          </span>
        </label>

        <p v-if="errMsg" class="text-xs text-rose-400">{{ errMsg }}</p>
        <div class="flex justify-between pt-2">
          <button @click="step = 3" class="px-4 py-2 text-slate-400 hover:text-white text-sm">{{ $t('← 上一步') }}</button>
          <button @click="finishSetup" :disabled="submitting || !form.legal_accepted" class="px-6 py-2.5 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-bold rounded-xl shadow-lg transition">
            {{ submitting ? $t('正在加密初始化...') : $t('🚀 同意條款並進入控制中心') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { apiFetch, setAuthToken } from '../api'
import { useI18n } from '../i18n'
import LanguageSwitcher from './LanguageSwitcher.vue'

const { t } = useI18n()
const emit = defineEmits(['completed', 'open-legal'])
const step = ref(1)
const scanning = ref(false)
const submitting = ref(false)
const errMsg = ref('')
const subnet = ref('192.168.50')
const discovered = ref([])

const form = reactive({
  rack_name: t('Rack Master 智慧機櫃'),
  location: t('機房'),
  electricity_rate_twd: 3.5,
  username: 'admin',
  password: '',
  password2: '',
  approve_device_ids: [],
  license_key: '',
  legal_accepted: false
})

function validateStep2() {
  errMsg.value = ''
  if (!form.username || form.username.trim().length < 2) {
    errMsg.value = t('請輸入至少 2 個字元的管理員帳號')
    return
  }
  if (!form.password || form.password.length < 6) {
    errMsg.value = t('密碼長度至少需 6 個字元')
    return
  }
  if (form.password !== form.password2) {
    errMsg.value = t('兩次輸入的密碼不一致')
    return
  }
  step.value = 3
  scanLan()
}

async function scanLan() {
  scanning.value = true
  try {
    const res = await apiFetch('/api/setup/scan-lan', { method: 'POST', body: { subnet: subnet.value } })
    const list = res.pending?.length ? res.pending : (res.discovered || [])
    discovered.value = list
    form.approve_device_ids = list.map(d => d.id)
  } catch (e) {
    // ignore scan errors in offline lab
  } finally {
    scanning.value = false
  }
}

async function finishSetup() {
  errMsg.value = ''
  submitting.value = true
  try {
    const payload = { ...form }
    if (payload.license_key === 'DEMO-PRO') payload.license_key = ''
    const res = await apiFetch('/api/setup/complete', { method: 'POST', body: payload })
    if (res.access_token) setAuthToken(res.access_token)
    if (form.license_key === 'DEMO-PRO') {
      await apiFetch('/api/license/activate', { method: 'POST', body: { mode: 'pro_demo' } })
    }
    emit('completed', res)
  } catch (e) {
    errMsg.value = e.message
  } finally {
    submitting.value = false
  }
}
</script>
