<template>
  <div class="space-y-6">
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4">
        <div class="text-xs text-slate-400">{{ $t('⚡ 整櫃即時總功耗') }}</div>
        <div class="text-2xl font-bold text-amber-300 font-mono mt-1">{{ energy.live?.total_watts ?? '--' }} W</div>
        <div class="text-[11px] text-slate-500 mt-1">{{ $t('日間基準功耗: {w} W', { w: energy.live?.baseline_watts ?? '--' }) }}</div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4">
        <div class="text-xs text-slate-400">{{ $t('📊 預估每月總耗電 / 電費') }}</div>
        <div class="text-2xl font-bold text-sky-300 font-mono mt-1">NT$ {{ energy.projected_monthly_cost ?? '--' }}</div>
        <div class="text-[11px] text-slate-500 mt-1">{{ $t('約 {kwh} 度電 (kWh) · 費率 ${rate}/度', { kwh: energy.projected_monthly_kwh ?? '--', rate: energy.rate_per_kwh }) }}</div>
      </div>

      <div class="bg-gradient-to-br from-emerald-950/70 to-rack-panel border border-emerald-500/40 rounded-2xl p-4">
        <div class="text-xs text-emerald-300 font-semibold">{{ $t('🌙 夜間休眠每月為您省下') }}</div>
        <div class="text-2xl font-bold text-emerald-400 font-mono mt-1">{{ $t('NT$ {cost} / 月', { cost: energy.projected_monthly_saved_cost ?? '--' }) }}</div>
        <div class="text-[11px] text-emerald-200/80 mt-1">{{ $t('省下 {kwh} 度電 · 減碳 {co2} kg CO₂', { kwh: energy.projected_monthly_saved_kwh ?? '--', co2: energy.projected_co2_saved_kg ?? '--' }) }}</div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 space-y-2">
        <div class="text-xs text-slate-400">{{ $t('⚙️ 自訂台電每度費率 (NT$/kWh)') }}</div>
        <div class="flex items-center gap-2">
          <input v-model.number="rateInput" type="number" step="0.1" class="w-24 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-sm font-mono" />
          <button @click="saveRate" class="px-3 py-1.5 bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold rounded-lg">{{ $t('儲存重算') }}</button>
        </div>
        <div class="text-[11px] text-slate-500">{{ $t('已累計紀錄 {kwh} kWh', { kwh: energy.recorded_kwh ?? 0 }) }}</div>
      </div>
    </div>

    <!-- v8.5 省電與溫控 3 大頁內分頁 -->
    <div class="flex flex-wrap items-center gap-2">
      <button v-for="tb in energyTabs" :key="tb.id" @click="energyTab = tb.id"
        class="px-3.5 py-2 rounded-xl text-xs font-semibold border transition"
        :class="energyTab === tb.id ? 'rm-btn-primary border-transparent' : 'rm-inset border-rack-border rm-text-secondary hover:border-sky-400/50'">
        {{ tb.label }}
      </button>
    </div>

    <div v-if="energyTab === 'billing'" class="space-y-5">
    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-3">
      <div class="flex items-center justify-between">
        <div>
          <h3 class="text-base font-bold text-white">{{ $t('📈 整櫃功耗歷史曲線與夜間休眠節能區間') }}</h3>
          <p class="text-xs text-slate-400">{{ $t('SQLite 自動每分鐘取樣，滾動保留 90 天歷史紀錄') }}</p>
        </div>
        <span v-if="!energy.pro_unlocked" class="text-xs px-2.5 py-1 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30">{{ $t('Pro 進階報表') }}</span>
      </div>
      <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-4">
        <svg viewBox="0 0 600 120" class="w-full h-32 overflow-visible">
          <polyline fill="none" stroke="#64748b" stroke-dasharray="4 4" stroke-width="1.5" :points="chartLine('baseline_watts')" />
          <polyline fill="none" stroke="#38bdf8" stroke-width="2.5" stroke-linecap="round" :points="chartLine('watts')" />
        </svg>
        <div class="flex items-center justify-between text-[11px] text-slate-400 mt-2">
          <span>{{ energy.series?.[0]?.label || $t('24 小時前') }}</span>
          <span class="flex items-center gap-4">
            <span class="text-sky-400">{{ $t('● 實際整櫃瓦數 (W)') }}</span>
            <span class="text-slate-400">{{ $t('--- 未休眠基準線') }}</span>
          </span>
          <span>{{ energy.series?.[energy.series.length - 1]?.label || $t('現在') }}</span>
        </div>
      </div>
    </div>

    <!-- #9 各節點台幣電費分攤月報 + CSV 匯出 -->
    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-bold text-white">{{ $t('💡 各節點台幣電費分攤月報') }}</h3>
          <p class="text-xs text-slate-400">{{ $t('依各主機實時與歷史功耗精算每日／每月度數與 NT$ 電費佔比') }}</p>
        </div>
        <a href="/api/energy/export-csv?days=30" download="rack_energy_report.csv"
          class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold">
          {{ $t('📥 匯出電費月報 CSV') }}
        </a>
      </div>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-[11px] text-slate-400 border-b border-slate-800">
            <tr>
              <th class="py-2 pr-2">{{ $t('節點名稱') }}</th>
              <th class="py-2 pr-2">{{ $t('狀態') }}</th>
              <th class="py-2 pr-2">{{ $t('即時 / 平均功耗') }}</th>
              <th class="py-2 pr-2">{{ $t('預估月耗電') }}</th>
              <th class="py-2 pr-2">{{ $t('預估月電費') }}</th>
              <th class="py-2">{{ $t('功耗佔比') }}</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-800/60">
            <tr v-for="n in (energy.per_node || [])" :key="n.id" class="hover:bg-slate-900/40">
              <td class="py-2 pr-2 font-semibold text-white">
                {{ n.name }}
                <span v-if="n.temp_c" class="ml-1.5 text-[10px] font-mono text-amber-300">{{ n.temp_c }}°C</span>
              </td>
              <td class="py-2 pr-2">
                <span class="text-[10px] font-mono px-1.5 py-0.5 rounded"
                  :class="n.online ? 'bg-emerald-500/15 text-emerald-300' : 'bg-slate-800 text-slate-400'">
                  {{ n.online ? $t('運行中') : $t('休眠/離線') }}
                </span>
              </td>
              <td class="py-2 pr-2 font-mono text-sky-300">{{ n.current_watts }} W / {{ n.avg_watts }} W</td>
              <td class="py-2 pr-2 font-mono text-slate-200">{{ n.monthly_kwh }} kWh</td>
              <td class="py-2 pr-2 font-mono font-bold text-amber-300">NT$ {{ n.monthly_cost_twd }}</td>
              <td class="py-2 w-36">
                <div class="flex items-center gap-2">
                  <div class="flex-1 h-1.5 rounded-full bg-slate-800 overflow-hidden">
                    <div class="h-full bg-sky-400 rounded-full" :style="{ width: Math.min(100, n.share_pct) + '%' }"></div>
                  </div>
                  <span class="font-mono text-[11px] text-slate-400 w-10 text-right">{{ n.share_pct }}%</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    </div>

    <!-- #9 主動溫控曲線與 AGX 過熱自動降頻保護 -->
    <div v-else-if="energyTab === 'thermal'" class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-bold text-white">{{ $t('🌡️ 主動溫控風扇曲線與 AGX 過熱自動降頻自保') }}</h3>
          <p class="text-xs text-slate-400">{{ $t('高溫自動聯動 HA 排風扇並切換 AGX nvpmodel 降頻，降溫後自動恢復滿血 MAXN') }}</p>
        </div>
        <div class="flex items-center gap-2">
          <span class="text-xs font-mono px-2.5 py-1 rounded-lg bg-slate-900 border border-slate-700 text-sky-300">
            AGX: {{ thermal.agx_nvp?.mode_name || 'MAXN' }} (ID {{ thermal.agx_nvp?.mode_id ?? 0 }})
          </span>
          <label class="flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
            <input type="checkbox" v-model="thermalForm.enabled" class="accent-emerald-500 w-4 h-4" />
            <span>{{ $t('啟用溫控保護') }}</span>
          </label>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <span class="text-xs text-slate-400">{{ $t('AGX 功耗模式即時切換：') }}</span>
        <button v-for="m in (thermal.nvp_modes || [])" :key="m.id" @click="setAgxMode(m.id)" :disabled="thermalBusy"
          class="px-2.5 py-1.5 rounded-lg text-xs font-semibold border transition"
          :class="thermal.agx_nvp?.mode_id === m.id ? 'bg-sky-600 text-white border-sky-400' : 'bg-slate-900 text-slate-300 border-slate-700 hover:border-sky-500/50'">
          {{ m.label }}
        </button>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
        <label class="space-y-1">
          <span class="text-[11px] text-slate-400">{{ $t('開啟排風扇溫度 (°C)') }}</span>
          <input v-model.number="thermalForm.agx_warn_temp_c" type="number" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono" />
        </label>
        <label class="space-y-1">
          <span class="text-[11px] text-slate-400">{{ $t('過熱降頻溫度 (°C)') }}</span>
          <input v-model.number="thermalForm.agx_throttle_temp_c" type="number" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono" />
        </label>
        <label class="space-y-1">
          <span class="text-[11px] text-slate-400">{{ $t('恢復滿血溫度 (°C)') }}</span>
          <input v-model.number="thermalForm.agx_recover_temp_c" type="number" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono" />
        </label>
        <label class="space-y-1">
          <span class="text-[11px] text-slate-400">{{ $t('過熱降頻目標模式') }}</span>
          <select v-model.number="thermalForm.throttle_nvp_mode" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5">
            <option v-for="m in (thermal.nvp_modes || [])" :key="m.id" :value="m.id">{{ m.label }}</option>
          </select>
        </label>
        <label class="space-y-1">
          <span class="text-[11px] text-slate-400">{{ $t('HA 排風扇實體 ID (選填)') }}</span>
          <input v-model="thermalForm.ha_fan_entity" placeholder="switch.rack_fan" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 font-mono" />
        </label>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap gap-2 text-[11px] font-mono">
          <span v-for="nt in (thermal.node_temps || [])" :key="nt.id" class="px-2 py-0.5 rounded bg-slate-900 border border-slate-800 text-slate-300">
            {{ nt.name }}: <strong :class="nt.temp_c >= 75 ? 'text-rose-400' : 'text-emerald-300'">{{ nt.temp_c }}°C</strong>
          </span>
        </div>
        <button @click="saveThermal" :disabled="thermalBusy" class="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold">
          {{ $t('儲存溫控曲線設定') }}
        </button>
      </div>
    </div>

    <div v-else class="space-y-5">
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-base font-bold text-white">{{ $t('🛡️ 自動化告警閾值 & Home Assistant 排風扇聯動') }}</h3>
          <div class="flex items-center gap-1.5">
            <button v-if="alerts.silence?.active" @click="setSilence(0)"
              class="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-amber-500/20 text-amber-300 border border-amber-500/40">
              {{ $t('🔇 靜音中 ({mins} 分) · 點此解除', { mins: alerts.silence.remaining_mins }) }}
            </button>
            <button v-else @click="setSilence(60)"
              class="px-2.5 py-1 rounded-lg text-[11px] font-medium rm-btn-ghost transition">
              {{ $t('🔇 維護靜音 1 小時') }}
            </button>
          </div>
        </div>
        <div class="space-y-2.5">
          <div v-for="r in alerts.rules || []" :key="r.id" class="p-3 rounded-xl bg-slate-900/80 border border-slate-800 flex flex-wrap items-center justify-between gap-2">
            <div>
              <div class="text-xs font-semibold text-white">{{ $td(r.name) }}</div>
              <div class="text-[11px] text-slate-400">
                {{ $t('指標: {metric} {op} {val}', { metric: r.metric, op: r.operator, val: r.threshold }) }}
                <span v-if="r.trigger_ha_fan" class="text-emerald-400">{{ $t(' · 自動開啟機櫃排風扇') }}</span>
              </div>
            </div>
            <div class="flex items-center gap-2">
              <label class="flex items-center gap-1 text-[10px] text-slate-400">
                <span>{{ $t('閾值') }}</span>
                <input type="number" v-model.number="r.threshold" @change="updateRule(r)" class="w-16 bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs font-mono" />
              </label>
              <label class="flex items-center gap-1 text-[10px] text-slate-400">
                <span>{{ $t('冷卻(分)') }}</span>
                <input type="number" :value="Math.round((r.cooldown_secs || 900) / 60)" @change="r.cooldown_secs = Math.max(60, Number($event.target.value || 15) * 60); updateRule(r)" class="w-14 bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs font-mono" />
              </label>
              <input type="checkbox" :checked="!!r.enabled" @change="r.enabled = $event.target.checked ? 1 : 0; updateRule(r)" class="accent-sky-500 w-4 h-4" />
            </div>
          </div>
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-base font-bold text-white">{{ $t('📲 主動推播通知通道 (Telegram / LINE / Discord)') }}</h3>
          <div class="flex items-center gap-2">
            <button @click="toggleBrowserNotify"
              class="px-2.5 py-1 rounded-lg text-[11px] font-medium rm-btn-ghost transition">
              {{ browserNotifyEnabled ? $t('🔔 PWA 瀏覽器推播：開') : $t('🔕 開啟 PWA 瀏覽器推播') }}
            </button>
            <span class="text-[10px] px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40 font-bold">PRO</span>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <select v-model="newCh.kind" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-xs">
            <option value="discord">Discord Webhook</option>
            <option value="telegram">Telegram Bot</option>
            <option value="line">LINE Notify / Bot</option>
            <option value="webhook">{{ $t('通用 JSON Webhook') }}</option>
          </select>
          <input v-model="newCh.name" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-xs" :placeholder="$t('通道名稱 (如 機房群組)')" />
          <button @click="addChannel" class="px-3 py-2 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold rounded-lg">{{ $t('+ 新增加密通道') }}</button>
        </div>

        <div v-if="newCh.kind === 'telegram'" class="grid grid-cols-2 gap-2">
          <input v-model="newCh.bot_token" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-mono" placeholder="Bot Token" />
          <input v-model="newCh.chat_id" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-mono" placeholder="Chat ID" />
        </div>
        <div v-else-if="newCh.kind === 'line'">
          <input v-model="newCh.token" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-mono" placeholder="LINE Token" />
        </div>
        <div v-else>
          <input v-model="newCh.webhook_url" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-mono" placeholder="https://discord.com/api/webhooks/..." />
        </div>

        <div class="space-y-2">
          <div v-if="!(alerts.channels || []).length"
            class="p-3 rounded-xl bg-indigo-950/35 border border-indigo-500/35 text-[11px] text-indigo-200 leading-relaxed space-y-1">
            <div class="font-bold text-indigo-300">{{ $t('💡 尚未綁定手機推播通道 — 30 秒快速啟用指南') }}</div>
            <div>{{ $t('• Discord（最簡單）：進入任意伺服器頻道設定 → 整合 → Webhook → 複製網址貼到上方即可接收異常與 AI 修復戰報。') }}</div>
            <div>{{ $t('• Telegram：私訊 @BotFather 建立 Bot 取得 Token，並透過 @userinfobot 取得 Chat ID。') }}</div>
            <div>{{ $t('• 2.8 吋實體螢幕同步聯動：發生嚴重異常時，機櫃正面 2.8 吋螢幕亦會自動亮起紅框彈窗，支援現場點擊「AI 修復」。') }}</div>
          </div>
          <div v-for="c in alerts.channels || []" :key="c.id" class="flex items-center justify-between p-2.5 rounded-xl bg-slate-900 border border-slate-800 text-xs">
            <div>
              <span class="font-semibold text-white">{{ c.name }}</span>
              <span class="ml-2 text-[11px] uppercase px-1.5 py-0.5 rounded bg-slate-800 text-sky-300">{{ c.kind }}</span>
            </div>
            <div class="flex items-center gap-1.5">
              <button @click="testChannel(c.id)" class="px-2.5 py-1 rounded bg-sky-600/30 hover:bg-sky-600 text-sky-200">{{ $t('發送測試') }}</button>
              <button @click="removeChannel(c.id)" class="px-2.5 py-1 rounded bg-rose-600/30 hover:bg-rose-600 text-rose-200">{{ $t('刪除') }}</button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- v9.1 本地 AI 離線守護與安全自動修復 -->
    <AIWatchdogCard @toast="(m, tp) => $emit('toast', m, tp)" />

    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-3">
      <div class="flex items-center justify-between">
        <h3 class="text-base font-bold text-white">{{ $t('🔔 最近系統告警事件紀錄') }}</h3>
        <button @click="ackAll" class="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300">{{ $t('全部標為已讀') }}</button>
      </div>
      <div v-if="!alerts.events?.length" class="text-xs text-slate-400 py-4 text-center">{{ $t('目前全機櫃硬碟 SMART 與溫度均正常，無異常告警事件。') }}</div>
      <div v-else class="space-y-2 max-h-56 overflow-y-auto">
        <div v-for="ev in alerts.events" :key="ev.id" class="p-3 rounded-xl bg-slate-900 border border-slate-800 flex items-center justify-between text-xs">
          <div>
            <span class="font-bold" :class="ev.severity === 'critical' ? 'text-rose-400' : 'text-amber-300'">[{{ ev.severity.toUpperCase() }}] {{ $td(ev.title) }}</span>
            <p class="text-slate-400 mt-0.5">{{ $td(ev.message) }}</p>
          </div>
          <span class="text-[11px] text-slate-500 font-mono shrink-0">{{ new Date(ev.ts * 1000).toLocaleString(locale || 'zh-TW') }}</span>
        </div>
      </div>
    </div>
    <!-- v6.1-A 物歸原位：UPS 不斷電監控與停電安全關機併入省電與告警 -->
    <V5OperationsSuiteCard section="ups" @toast="(m, tp) => $emit('toast', m, tp)" />
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import V5OperationsSuiteCard from '../components/V5OperationsSuiteCard.vue'
import AIWatchdogCard from '../components/AIWatchdogCard.vue'

const { t, locale } = useI18n()
const emit = defineEmits(['toast'])
const energy = ref({ series: [], per_node: [] })
const energyTab = ref('billing')
const energyTabs = computed(() => [
  { id: 'billing', label: t('💡 電費月報與功耗') },
  { id: 'thermal', label: t('🌡️ AGX 溫控曲線') },
  { id: 'alerts', label: t('🔔 告警規則、AI 自動修復與 UPS') },
])
const thermal = ref({ config: {}, agx_nvp: {}, nvp_modes: [], node_temps: [], events: [] })
const thermalBusy = ref(false)
const thermalForm = reactive({
  enabled: true,
  agx_warn_temp_c: 72,
  agx_throttle_temp_c: 78,
  agx_recover_temp_c: 65,
  throttle_nvp_mode: 2,
  ha_fan_entity: ''
})
const alerts = ref({ rules: [], channels: [], events: [], silence: { active: false, remaining_mins: 0 } })
const rateInput = ref(3.5)
const browserNotifyEnabled = ref(
  typeof Notification !== 'undefined' &&
  Notification.permission === 'granted' &&
  localStorage.getItem('rm_browser_notify') !== '0'
)
const newCh = reactive({ kind: 'discord', name: '', webhook_url: '', bot_token: '', chat_id: '', token: '' })

async function loadAll() {
  try {
    const [eRes, aRes, tRes] = await Promise.all([
      apiFetch('/api/energy/report'),
      apiFetch('/api/alerts/overview'),
      apiFetch('/api/v80/thermal/overview').catch(() => null)
    ])
    energy.value = eRes
    rateInput.value = eRes.rate_per_kwh || 3.5
    alerts.value = aRes
    if (tRes) {
      thermal.value = tRes
      Object.assign(thermalForm, tRes.config || {})
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function saveThermal() {
  thermalBusy.value = true
  try {
    const res = await apiFetch('/api/v80/thermal/config', { method: 'POST', body: { ...thermalForm } })
    thermal.value.config = res.config
    emit('toast', t('主動溫控曲線設定已儲存'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    thermalBusy.value = false
  }
}

async function setAgxMode(modeId) {
  thermalBusy.value = true
  try {
    const res = await apiFetch('/api/v80/thermal/nvpmodel', { method: 'POST', body: { mode_id: modeId } })
    emit('toast', t('AGX 已切換為 {label}', { label: res.mode?.label || modeId }))
    await loadAll()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    thermalBusy.value = false
  }
}

function chartLine(field) {
  const s = energy.value?.series || []
  if (s.length < 2) return '0,90 600,90'
  const maxW = Math.max(...s.map(x => Math.max(x.watts, x.baseline_watts)), 50)
  const step = 600 / (s.length - 1)
  return s.map((pt, i) => `${(i * step).toFixed(1)},${(110 - (pt[field] / maxW) * 95).toFixed(1)}`).join(' ')
}

async function saveRate() {
  await apiFetch('/api/energy/settings', { method: 'POST', body: { electricity_rate_twd: rateInput.value } })
  emit('toast', t('電價費率已更新並重新精算'))
  loadAll()
}

async function updateRule(r) {
  await apiFetch(`/api/alerts/rules/${r.id}`, {
    method: 'POST',
    body: { threshold: r.threshold, enabled: !!r.enabled, cooldown_secs: r.cooldown_secs || 900 }
  })
  emit('toast', t('已更新規則：{name}', { name: r.name }))
}

async function setSilence(minutes) {
  try {
    const res = await apiFetch('/api/alerts/silence', { method: 'POST', body: { minutes } })
    alerts.value.silence = res
    emit('toast', minutes > 0 ? t('已啟用告警維護靜音 {mins} 分鐘', { mins: minutes }) : t('已解除告警維護靜音'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function toggleBrowserNotify() {
  if (typeof Notification === 'undefined') {
    emit('toast', t('此瀏覽器不支援系統推播通知 API'), 'error')
    return
  }
  if (browserNotifyEnabled.value) {
    localStorage.setItem('rm_browser_notify', '0')
    browserNotifyEnabled.value = false
    emit('toast', t('已暫停本機瀏覽器 PWA 推播通知'))
    return
  }
  const perm = await Notification.requestPermission()
  if (perm === 'granted') {
    localStorage.setItem('rm_browser_notify', '1')
    browserNotifyEnabled.value = true
    emit('toast', t('已啟用 PWA 瀏覽器即時告警推播通知'))
  } else {
    emit('toast', t('瀏覽器未授與通知權限，請在網址列設定允許通知'), 'error')
  }
}

async function addChannel() {
  try {
    await apiFetch('/api/alerts/channels', {
      method: 'POST',
      body: {
        name: newCh.name || newCh.kind.toUpperCase(),
        kind: newCh.kind,
        config: {
          webhook_url: newCh.webhook_url,
          bot_token: newCh.bot_token,
          chat_id: newCh.chat_id,
          token: newCh.token
        }
      }
    })
    emit('toast', t('推播通道已加密儲存'))
    loadAll()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function testChannel(cid) {
  try {
    await apiFetch(`/api/alerts/channels/${cid}/test`, { method: 'POST' })
    emit('toast', t('測試推播已成功發送！'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function removeChannel(cid) {
  await apiFetch(`/api/alerts/channels/${cid}`, { method: 'DELETE' })
  loadAll()
}

async function ackAll() {
  await apiFetch('/api/alerts/acknowledge', { method: 'POST' })
  loadAll()
}

function onAutoRefresh() {
  loadAll()
}

onMounted(() => {
  loadAll()
  window.addEventListener('rm:auto-refresh', onAutoRefresh)
})

onBeforeUnmount(() => {
  window.removeEventListener('rm:auto-refresh', onAutoRefresh)
})
</script>
