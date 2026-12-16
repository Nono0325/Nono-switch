<template>
  <div class="space-y-6">
    <!-- ==================== P1. 本地語音轉文字 & AI 筆記 ==================== -->
    <template v-if="appMode === 'voice_notes'">
      <div class="rm-card p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-lg font-bold rm-text">{{ $t('🎙️ 本地語音轉文字 & 會議／上課 AI 筆記') }}</h2>
            <p class="text-xs rm-text-muted mt-0.5">{{ $t('上傳錄音檔或貼上逐字稿，由機櫃本地 Whisper + Ollama 自動整理重點摘要與待辦清單（零雲端費用）') }}</p>
          </div>
          <div class="w-60">
            <LocalModelSelect v-model="voiceForm.model" />
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <input v-model="voiceForm.title" class="rm-inset px-3 py-2 rm-text" :placeholder="$t('筆記標題（如：作業系統第 6 週課程／專題會議）')" />
          <input type="file" accept="audio/*,video/*" @change="onVoiceFileChange" class="rm-inset px-3 py-1.5 rm-text text-xs" />
        </div>
        <textarea v-model="voiceForm.transcript" rows="4" class="w-full rm-inset px-3 py-2 text-xs rm-text"
          :placeholder="$t('選填：直接貼上課堂或會議逐字稿（若有上傳音檔且本機有 Whisper 將自動轉錄）...')"></textarea>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-[11px] rm-text-muted">{{ voiceFile ? $t('已選取音檔：{name}', { name: voiceFile.name }) : $t('支援 mp3 / m4a / wav / mp4（上限 50 MB）或純逐字稿') }}</span>
          <button type="button" @click="submitVoiceNote" :disabled="busy" class="px-4 py-2 rounded-xl rm-btn-primary text-xs font-semibold">
            {{ busy ? $t('AI 整理中...') : $t('✨ 建立並生成 AI 重點筆記') }}
          </button>
        </div>
      </div>

      <div class="rm-card p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-sm font-bold rm-text">{{ $t('📝 歷史語音筆記 ({n} 筆)', { n: voiceNotes.length }) }}</h3>
          <input v-model="voiceSearch" @keyup.enter="loadVoiceNotes" class="rm-inset px-3 py-1.5 text-xs rm-text w-56" :placeholder="$t('搜尋標題、逐字稿或標籤...')" />
        </div>
        <div v-if="!voiceNotes.length" class="rm-inset p-6 text-center text-xs rm-text-muted">{{ $t('尚無語音筆記，請於上方上傳錄音或貼入逐字稿開始使用。') }}</div>
        <div v-else class="space-y-3">
          <div v-for="n in voiceNotes" :key="n.id" class="rm-inset p-4 rounded-xl space-y-2.5">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div>
                <div class="text-sm font-bold rm-text">{{ n.title }}</div>
                <div class="text-[11px] font-mono rm-text-muted mt-0.5">
                  {{ formatTs(n.created_ts) }} · {{ n.ai_model || 'local' }} · {{ n.whisper_engine }}
                </div>
              </div>
              <div class="flex items-center gap-1.5">
                <button type="button" @click="resummarizeVoice(n)" :disabled="busy" class="px-2.5 py-1 rounded-lg bg-sky-600/20 hover:bg-sky-600/40 text-sky-300 text-xs">{{ $t('↻ AI 重整') }}</button>
                <button type="button" @click="deleteVoice(n.id)" :disabled="busy" class="px-2.5 py-1 rounded-lg bg-rose-600/20 hover:bg-rose-600/40 text-rose-300 text-xs">{{ $t('🗑️ 刪除') }}</button>
              </div>
            </div>
            <div class="flex flex-wrap gap-1.5">
              <span v-for="tg in n.tags || []" :key="tg" class="text-[10px] px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-300">#{{ tg }}</span>
            </div>
            <pre class="whitespace-pre-wrap text-xs rm-text font-sans bg-black/20 p-3 rounded-lg">{{ n.summary_md }}</pre>
            <div v-if="(n.todos || []).length" class="space-y-1 text-xs">
              <div class="font-semibold text-amber-300">{{ $t('✅ 提取待辦事項') }}</div>
              <ul class="list-disc pl-5 space-y-0.5 rm-text-secondary">
                <li v-for="(tdItem, idx) in n.todos" :key="idx">{{ tdItem }}</li>
              </ul>
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- ==================== P2. 訂閱、帳單與硬體保固管家 ==================== -->
    <template v-else-if="appMode === 'subscriptions'">
      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div class="rm-card p-4">
          <div class="text-[11px] rm-text-muted">{{ $t('每月固定訂閱支出') }}</div>
          <div class="text-xl font-bold font-mono text-sky-400 mt-1">NT$ {{ subData.summary?.monthly_twd || 0 }}</div>
        </div>
        <div class="rm-card p-4">
          <div class="text-[11px] rm-text-muted">{{ $t('預估年度總支出') }}</div>
          <div class="text-xl font-bold font-mono rm-text mt-1">NT$ {{ subData.summary?.yearly_twd || 0 }}</div>
        </div>
        <div class="rm-card p-4">
          <div class="text-[11px] rm-text-muted">{{ $t('訂閱 / 硬體保固項目') }}</div>
          <div class="text-xl font-bold font-mono text-emerald-400 mt-1">{{ subData.summary?.active_subscriptions || 0 }} / {{ subData.summary?.warranties || 0 }}</div>
        </div>
        <div class="rm-card p-4">
          <div class="text-[11px] rm-text-muted">{{ $t('近期即將到期提醒') }}</div>
          <div class="text-xl font-bold font-mono mt-1" :class="(subData.summary?.upcoming_due_count || 0) > 0 ? 'text-amber-400' : 'text-emerald-400'">
            {{ subData.summary?.upcoming_due_count || 0 }}
          </div>
        </div>
      </div>

      <div class="rm-card p-5 space-y-4">
        <h2 class="text-base font-bold rm-text">{{ $t('📦 新增訂閱服務或機櫃硬體保固') }}</h2>
        <div class="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs">
          <input v-model="subForm.name" class="rm-inset px-3 py-2 rm-text sm:col-span-2" :placeholder="$t('名稱（如：Samsung 970 EVO 1TB 保固 / Netflix）')" />
          <select v-model="subForm.kind" class="rm-inset px-3 py-2 rm-text">
            <option value="subscription">{{ $t('定期訂閱') }}</option>
            <option value="warranty">{{ $t('硬體保固') }}</option>
          </select>
          <input v-model.number="subForm.amount" type="number" step="0.01" class="rm-inset px-3 py-2 font-mono rm-text" :placeholder="$t('金額')" />
          <select v-model="subForm.currency" class="rm-inset px-3 py-2 font-mono rm-text">
            <option value="TWD">TWD</option>
            <option value="USD">USD</option>
            <option value="JPY">JPY</option>
          </select>
          <select v-model="subForm.billing_cycle" class="rm-inset px-3 py-2 rm-text">
            <option value="monthly">{{ $t('月繳') }}</option>
            <option value="yearly">{{ $t('年繳') }}</option>
            <option value="quarterly">{{ $t('季繳') }}</option>
            <option value="one_time">{{ $t('單次購買') }}</option>
          </select>
          <input v-model="subForm.next_due_date" type="date" class="rm-inset px-3 py-2 font-mono rm-text" />
          <input v-model.number="subForm.remind_days" type="number" min="0" max="90" class="rm-inset px-3 py-2 font-mono rm-text" :placeholder="$t('提前提醒天數')" />
          <input v-model="subForm.vendor" class="rm-inset px-3 py-2 rm-text" :placeholder="$t('供應商／通路')" />
          <input v-model="subForm.notes" class="rm-inset px-3 py-2 rm-text sm:col-span-2" :placeholder="$t('發票編號、序號或備註')" />
          <button type="button" @click="saveSub" :disabled="busy" class="px-4 py-2 rounded-xl rm-btn-primary text-xs font-semibold">
            {{ $t('+ 儲存項目') }}
          </button>
        </div>
      </div>

      <div class="rm-card p-5 space-y-3">
        <h3 class="text-sm font-bold rm-text">{{ $t('📋 已追蹤清單 ({n} 筆)', { n: (subData.items || []).length }) }}</h3>
        <div v-if="!(subData.items || []).length" class="rm-inset p-6 text-center text-xs rm-text-muted">{{ $t('尚未新增任何訂閱或硬體保固，歡迎記錄您的 SSD 保固、網域或雲端訂閱！') }}</div>
        <div v-else class="overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="rm-text-muted border-b border-rack-border">
              <tr>
                <th class="py-2">{{ $t('項目名稱') }}</th>
                <th class="py-2">{{ $t('類型 / 週期') }}</th>
                <th class="py-2">{{ $t('金額') }}</th>
                <th class="py-2">{{ $t('到期／扣款日') }}</th>
                <th class="py-2 text-right">{{ $t('操作') }}</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-rack-border/60">
              <tr v-for="s in subData.items" :key="s.id">
                <td class="py-2.5 font-semibold rm-text">
                  {{ s.kind === 'warranty' ? '🛡️' : '💳' }} {{ s.name }}
                  <div v-if="s.notes || s.vendor" class="text-[11px] font-normal rm-text-muted">{{ s.vendor }} {{ s.notes }}</div>
                </td>
                <td class="py-2.5 rm-text-secondary">{{ s.kind === 'warranty' ? $t('硬體保固') : $t('定期訂閱') }} · {{ s.billing_cycle }}</td>
                <td class="py-2.5 font-mono rm-text">{{ s.amount }} {{ s.currency }}</td>
                <td class="py-2.5 font-mono">
                  <span>{{ s.next_due_date || '--' }}</span>
                  <span v-if="s.days_left !== null && s.days_left !== undefined" class="ml-2 px-2 py-0.5 rounded-full text-[10px]"
                    :class="s.days_left <= s.remind_days ? 'bg-amber-500/20 text-amber-300' : 'bg-emerald-500/15 text-emerald-400'">
                    {{ s.days_left < 0 ? $t('已過期') : $t('剩 {d} 天', { d: s.days_left }) }}
                  </span>
                </td>
                <td class="py-2.5 text-right">
                  <button type="button" @click="deleteSub(s.id)" class="px-2.5 py-1 rounded-lg bg-rose-600/20 hover:bg-rose-600/40 text-rose-300">{{ $t('🗑️ 刪除') }}</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <!-- ==================== P3. AI 網頁剪藏與稍後閱讀 ==================== -->
    <template v-else-if="appMode === 'web_clipper'">
      <div class="rm-card p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-lg font-bold rm-text">{{ $t('🔖 AI 網頁剪藏與離線稍後閱讀庫') }}</h2>
            <p class="text-xs rm-text-muted mt-0.5">{{ $t('貼上公開文章網址，系統自動離線永久保存全文並以本地 AI 萃取重點與標籤（內建 SSRF 防護）') }}</p>
          </div>
          <div class="w-60">
            <LocalModelSelect v-model="clipForm.model" />
          </div>
        </div>
        <div class="flex flex-wrap gap-2 text-xs">
          <input v-model="clipForm.url" @keyup.enter="submitClip" class="flex-1 min-w-[240px] rm-inset px-3 py-2 font-mono rm-text" placeholder="https://..." />
          <input v-model="clipForm.title" class="w-52 rm-inset px-3 py-2 rm-text" :placeholder="$t('自訂標題（選填）')" />
          <button type="button" @click="submitClip" :disabled="busy" class="px-4 py-2 rounded-xl rm-btn-primary font-semibold">
            {{ busy ? $t('抓取並 AI 摘要中...') : $t('📥 離線剪藏') }}
          </button>
        </div>
      </div>

      <div class="rm-card p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <button type="button" @click="clipFilter = 'all'; loadClips()" class="px-3 py-1 rounded-lg text-xs border" :class="clipFilter === 'all' ? 'bg-sky-600/25 text-sky-300 border-sky-500/40' : 'rm-btn-ghost border-rack-border'">{{ $t('全部') }}</button>
            <button type="button" @click="clipFilter = 'unread'; loadClips()" class="px-3 py-1 rounded-lg text-xs border" :class="clipFilter === 'unread' ? 'bg-sky-600/25 text-sky-300 border-sky-500/40' : 'rm-btn-ghost border-rack-border'">{{ $t('未讀') }}</button>
            <button type="button" @click="clipFilter = 'fav'; loadClips()" class="px-3 py-1 rounded-lg text-xs border" :class="clipFilter === 'fav' ? 'bg-sky-600/25 text-sky-300 border-sky-500/40' : 'rm-btn-ghost border-rack-border'">{{ $t('⭐ 收藏') }}</button>
          </div>
          <input v-model="clipSearch" @keyup.enter="loadClips" class="rm-inset px-3 py-1.5 text-xs rm-text w-56" :placeholder="$t('搜尋標題、摘要或離線全文...')" />
        </div>

        <div v-if="!webClips.length" class="rm-inset p-6 text-center text-xs rm-text-muted">{{ $t('尚未剪藏任何網頁文章，貼上網址即可開始累積私有知識庫。') }}</div>
        <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div v-for="c in webClips" :key="c.id" class="rm-inset p-4 rounded-xl space-y-2.5 flex flex-col justify-between">
            <div class="space-y-2">
              <div class="flex items-start justify-between gap-2">
                <a :href="c.url" target="_blank" rel="noopener" class="text-sm font-bold text-sky-400 hover:underline line-clamp-2">{{ c.title }}</a>
                <button type="button" @click="toggleClipFlag(c, 'is_favorite')" class="text-sm shrink-0">{{ c.is_favorite ? '⭐' : '☆' }}</button>
              </div>
              <div class="text-[11px] font-mono rm-text-muted">{{ c.domain }} · {{ formatTs(c.created_ts) }}</div>
              <div class="flex flex-wrap gap-1">
                <span v-for="tg in c.tags || []" :key="tg" class="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300">#{{ tg }}</span>
              </div>
              <pre class="whitespace-pre-wrap text-xs rm-text-secondary font-sans bg-black/20 p-2.5 rounded-lg max-h-40 overflow-y-auto">{{ c.summary_md }}</pre>
            </div>
            <div class="flex items-center justify-between pt-2 border-t border-rack-border/60 text-xs">
              <button type="button" @click="toggleClipFlag(c, 'is_read')" class="rm-text-muted hover:rm-text">
                {{ c.is_read ? $t('✓ 已讀') : $t('○ 標記已讀') }}
              </button>
              <div class="flex items-center gap-2">
                <button type="button" @click="readingClip = c" class="text-sky-400 hover:underline">{{ $t('📖 離線閱讀') }}</button>
                <button type="button" @click="deleteClip(c.id)" class="text-rose-400 hover:underline">{{ $t('🗑️ 刪除') }}</button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div v-if="readingClip" class="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
        <div class="rm-card max-w-3xl w-full max-h-[82vh] flex flex-col p-5 space-y-3 border border-sky-500/40">
          <div class="flex items-center justify-between gap-2">
            <h4 class="text-sm font-bold rm-text truncate">{{ readingClip.title }}</h4>
            <button type="button" @click="readingClip = null" class="text-xs rm-text-muted hover:rm-text">✕</button>
          </div>
          <pre class="flex-1 overflow-y-auto whitespace-pre-wrap text-xs rm-text font-sans rm-inset p-4 rounded-xl">{{ readingClip.content_text }}</pre>
        </div>
      </div>
    </template>

    <!-- ==================== P4. 全屋網路診斷與區網測速工具箱 ==================== -->
    <template v-else-if="appMode === 'net_diag'">
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <!-- Ping 工具 -->
        <div class="rm-card p-5 space-y-3">
          <h3 class="text-sm font-bold rm-text">{{ $t('📡 ICMP Ping 延遲與掉包檢測') }}</h3>
          <div class="flex gap-2 text-xs">
            <input v-model="diag.pingHost" class="flex-1 rm-inset px-3 py-2 font-mono rm-text" placeholder="192.168.50.1" />
            <button type="button" @click="runPing" :disabled="busy" class="px-4 py-2 rounded-xl rm-btn-primary font-semibold">{{ $t('執行 Ping') }}</button>
          </div>
          <pre v-if="diag.pingOut" class="rm-inset p-3 rounded-xl text-[11px] font-mono rm-text overflow-x-auto max-h-48">{{ diag.pingOut }}</pre>
        </div>

        <!-- DNS & AdGuard 驗證 -->
        <div class="rm-card p-5 space-y-3">
          <h3 class="text-sm font-bold rm-text">{{ $t('🛡️ DNS 解析與 AdGuard 去廣告驗證') }}</h3>
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
            <input v-model="diag.dnsDomain" class="rm-inset px-3 py-2 font-mono rm-text" placeholder="doubleclick.net" />
            <input v-model="diag.dnsServer" class="rm-inset px-3 py-2 font-mono rm-text" placeholder="192.168.50.239" />
            <button type="button" @click="runDns" :disabled="busy" class="px-4 py-2 rounded-xl rm-btn-primary font-semibold">{{ $t('檢測 DNS') }}</button>
          </div>
          <div v-if="diag.dnsRes" class="rm-inset p-3 rounded-xl text-xs space-y-1 font-mono">
            <div class="flex items-center gap-2">
              <span>{{ diag.dnsRes.domain }}</span>
              <span class="px-2 py-0.5 rounded-full text-[10px]" :class="diag.dnsRes.ad_blocked ? 'bg-emerald-500/20 text-emerald-300' : 'bg-sky-500/15 text-sky-300'">
                {{ diag.dnsRes.ad_blocked ? $t('✅ AdGuard 已攔截') : `${diag.dnsRes.latency_ms} ms` }}
              </span>
            </div>
            <div class="rm-text-muted">{{ (diag.dnsRes.resolved_ips || []).join(', ') || diag.dnsRes.error }}</div>
            <pre v-if="diag.dnsRes.dns_server_output" class="text-[10px] rm-text-secondary whitespace-pre-wrap">{{ diag.dnsRes.dns_server_output }}</pre>
          </div>
        </div>

        <!-- TCP 埠口掃描 -->
        <div class="rm-card p-5 space-y-3">
          <h3 class="text-sm font-bold rm-text">{{ $t('🔎 TCP 埠口連通性掃描') }}</h3>
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
            <input v-model="diag.portHost" class="rm-inset px-3 py-2 font-mono rm-text" placeholder="192.168.50.239" />
            <input v-model="diag.portsCsv" class="rm-inset px-3 py-2 font-mono rm-text" placeholder="22,3000,3080,8080,8123" />
            <button type="button" @click="runPorts" :disabled="busy" class="px-4 py-2 rounded-xl rm-btn-primary font-semibold">{{ $t('掃描埠口') }}</button>
          </div>
          <div v-if="(diag.portRes || []).length" class="flex flex-wrap gap-2">
            <span v-for="p in diag.portRes" :key="p.port" class="px-2.5 py-1 rounded-lg font-mono text-xs border"
              :class="p.open ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40' : 'bg-zinc-800/50 rm-text-muted border-rack-border'">
              :{{ p.port }} {{ p.open ? `OPEN (${p.latency_ms}ms)` : 'CLOSED' }}
            </span>
          </div>
        </div>

        <!-- 區網實測頻寬 + WoL 喚醒 -->
        <div class="rm-card p-5 space-y-4">
          <div class="flex items-center justify-between gap-2">
            <h3 class="text-sm font-bold rm-text">{{ $t('⚡ 區網實測頻寬 & Wake-on-LAN') }}</h3>
            <button type="button" @click="runLanSpeed" :disabled="speedTesting" class="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold">
              {{ speedTesting ? $t('測速中...') : $t('🚀 測量內網下載速度') }}
            </button>
          </div>
          <div v-if="lanMbps !== null" class="rm-inset p-3 rounded-xl text-xs font-mono text-emerald-400">
            {{ $t('瀏覽器 ↔ Pi 4 Master 實測內網下載吞吐：{mbps} Mbps', { mbps: lanMbps }) }}
          </div>
          <div class="flex flex-wrap gap-2 text-xs">
            <select v-model="wolSelectedMac" class="flex-1 rm-inset px-3 py-2 font-mono rm-text">
              <option value="">{{ $t('選擇已配對設備 MAC...') }}</option>
              <option v-for="d in wolDevices" :key="d.id" :value="d.mac">{{ d.name }} ({{ d.mac }})</option>
            </select>
            <button type="button" @click="sendWol" :disabled="!wolSelectedMac" class="px-4 py-2 rounded-xl rm-btn-primary font-semibold">{{ $t('⚡ 發送 WoL 喚醒') }}</button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, reactive, watch, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import LocalModelSelect from '../components/LocalModelSelect.vue'

const { t } = useI18n()
const props = defineProps({
  appMode: { type: String, required: true },
})
const emit = defineEmits(['toast'])

const busy = ref(false)

// P1
const voiceNotes = ref([])
const voiceSearch = ref('')
const voiceFile = ref(null)
const voiceForm = reactive({ title: '', transcript: '', model: 'auto:fast' })

// P2
const subData = ref({ items: [], summary: {} })
const subForm = reactive({
  name: '', kind: 'subscription', amount: 0, currency: 'TWD',
  billing_cycle: 'monthly', next_due_date: '', remind_days: 3, vendor: '', notes: '',
})

// P3
const webClips = ref([])
const clipSearch = ref('')
const clipFilter = ref('all')
const clipForm = reactive({ url: '', title: '', model: 'auto:fast' })
const readingClip = ref(null)

// P4
const diag = reactive({
  pingHost: '192.168.50.1', pingOut: '',
  dnsDomain: 'doubleclick.net', dnsServer: '192.168.50.239', dnsRes: null,
  portHost: '192.168.50.239', portsCsv: '22,3000,3001,3080,5230,5678', portRes: [],
})
const speedTesting = ref(false)
const lanMbps = ref(null)
const wolDevices = ref([])
const wolSelectedMac = ref('')

function formatTs(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString()
}

// --- P1 methods ---
function onVoiceFileChange(e) {
  voiceFile.value = e.target?.files?.[0] || null
}
async function loadVoiceNotes() {
  try {
    const q = encodeURIComponent(voiceSearch.value || '')
    const res = await apiFetch(`/api/plugin-apps/voice-notes?q=${q}`)
    voiceNotes.value = res.items || []
  } catch (e) { emit('toast', e.message, 'error') }
}
async function submitVoiceNote() {
  busy.value = true
  try {
    if (voiceFile.value) {
      const fd = new FormData()
      fd.append('file', voiceFile.value)
      fd.append('title', voiceForm.title)
      fd.append('transcript', voiceForm.transcript)
      fd.append('model', voiceForm.model)
      await fetch('/api/plugin-apps/voice-notes/upload', { method: 'POST', body: fd, credentials: 'include' })
    } else {
      await apiFetch('/api/plugin-apps/voice-notes', { method: 'POST', body: { ...voiceForm } })
    }
    voiceForm.title = ''
    voiceForm.transcript = ''
    voiceFile.value = null
    emit('toast', t('已建立並生成 AI 語音筆記'))
    await loadVoiceNotes()
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}
async function resummarizeVoice(n) {
  busy.value = true
  try {
    await apiFetch(`/api/plugin-apps/voice-notes/${n.id}/resummarize`, { method: 'POST', body: { model: voiceForm.model } })
    emit('toast', t('已重新生成 AI 重點摘要'))
    await loadVoiceNotes()
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}
async function deleteVoice(id) {
  busy.value = true
  try {
    await apiFetch(`/api/plugin-apps/voice-notes/${id}`, { method: 'DELETE' })
    await loadVoiceNotes()
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}

// --- P2 methods ---
async function loadSubs() {
  try { subData.value = await apiFetch('/api/plugin-apps/subscriptions') } catch (e) { emit('toast', e.message, 'error') }
}
async function saveSub() {
  busy.value = true
  try {
    subData.value = await apiFetch('/api/plugin-apps/subscriptions', { method: 'POST', body: { ...subForm } })
    subForm.name = ''; subForm.notes = ''; subForm.vendor = ''
    emit('toast', t('已儲存訂閱／保固紀錄'))
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}
async function deleteSub(id) {
  try { subData.value = await apiFetch(`/api/plugin-apps/subscriptions/${id}`, { method: 'DELETE' }) } catch (e) { emit('toast', e.message, 'error') }
}

// --- P3 methods ---
async function loadClips() {
  try {
    const qs = new URLSearchParams({
      q: clipSearch.value || '',
      unread: clipFilter.value === 'unread' ? 'true' : 'false',
      fav: clipFilter.value === 'fav' ? 'true' : 'false',
    })
    const res = await apiFetch(`/api/plugin-apps/web-clips?${qs.toString()}`)
    webClips.value = res.items || []
  } catch (e) { emit('toast', e.message, 'error') }
}
async function submitClip() {
  if (!clipForm.url.trim()) return
  busy.value = true
  try {
    await apiFetch('/api/plugin-apps/web-clips', { method: 'POST', body: { ...clipForm } })
    clipForm.url = ''; clipForm.title = ''
    emit('toast', t('已完成離線剪藏與 AI 重點摘要'))
    await loadClips()
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}
async function toggleClipFlag(c, key) {
  try {
    await apiFetch(`/api/plugin-apps/web-clips/${c.id}`, { method: 'PUT', body: { [key]: !c[key] } })
    await loadClips()
  } catch (e) { emit('toast', e.message, 'error') }
}
async function deleteClip(id) {
  try {
    await apiFetch(`/api/plugin-apps/web-clips/${id}`, { method: 'DELETE' })
    await loadClips()
  } catch (e) { emit('toast', e.message, 'error') }
}

// --- P4 methods ---
async function loadWol() {
  try {
    const res = await apiFetch('/api/plugin-apps/net-diag/wol-logs')
    wolDevices.value = res.devices || []
  } catch {}
}
async function runPing() {
  busy.value = true
  try {
    const r = await apiFetch('/api/plugin-apps/net-diag/ping', { method: 'POST', body: { host: diag.pingHost, count: 4 } })
    diag.pingOut = r.output
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}
async function runDns() {
  busy.value = true
  try {
    diag.dnsRes = await apiFetch('/api/plugin-apps/net-diag/dns', { method: 'POST', body: { domain: diag.dnsDomain, dns_server: diag.dnsServer } })
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}
async function runPorts() {
  busy.value = true
  try {
    const r = await apiFetch('/api/plugin-apps/net-diag/ports', { method: 'POST', body: { host: diag.portHost, ports: diag.portsCsv } })
    diag.portRes = r.results || []
  } catch (e) { emit('toast', e.message, 'error') } finally { busy.value = false }
}
async function runLanSpeed() {
  speedTesting.value = true
  try {
    const t0 = performance.now()
    const r = await fetch('/api/plugin-apps/net-diag/speed-chunk?mb=8', { credentials: 'include' })
    const buf = await r.arrayBuffer()
    const secs = Math.max(0.01, (performance.now() - t0) / 1000)
    lanMbps.value = ((buf.byteLength * 8) / (secs * 1e6)).toFixed(1)
  } catch (e) { emit('toast', e.message, 'error') } finally { speedTesting.value = false }
}
async function sendWol() {
  try {
    const dev = wolDevices.value.find(d => d.mac === wolSelectedMac.value)
    await apiFetch('/api/plugin-apps/net-diag/wol', { method: 'POST', body: { mac: wolSelectedMac.value, target_name: dev?.name || '' } })
    emit('toast', t('已發送 Wake-on-LAN 魔術封包'))
  } catch (e) { emit('toast', e.message, 'error') }
}

function loadByMode(m) {
  if (m === 'voice_notes') loadVoiceNotes()
  else if (m === 'subscriptions') loadSubs()
  else if (m === 'web_clipper') loadClips()
  else if (m === 'net_diag') loadWol()
}

watch(() => props.appMode, loadByMode)
onMounted(() => loadByMode(props.appMode))
</script>
