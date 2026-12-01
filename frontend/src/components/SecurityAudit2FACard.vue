<template>
  <section class="rm-card p-6 space-y-6">
    <!-- 1. TOTP 兩步驟驗證 (2FA · Google Authenticator) -->
    <div class="space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div class="space-y-1">
          <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Security · TOTP 2FA & Audit Trail</p>
          <h3 class="text-base font-semibold rm-text">兩步驟驗證（Google Authenticator 2FA）與安全稽核日誌</h3>
          <p class="text-xs rm-text-muted">採用 RFC 6238 標準動態 6 位數驗證碼，密鑰以 AES-GCM 加密儲存，強化公網 Cloudflare Tunnel 存取保護</p>
        </div>
        <span class="text-xs font-mono px-2.5 py-1 rounded-md border border-rack-border"
          :class="tfa.enabled ? 'text-emerald-500' : 'rm-text-muted'">
          2FA 狀態：{{ tfa.enabled ? `已啟用 (${tfa.enabled_at})` : '未啟用（選配）' }}
        </span>
      </div>

      <div v-if="!tfa.enabled" class="rm-inset p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs rm-text-secondary">為目前帳號（<strong class="rm-text font-mono">{{ tfa.username || 'admin' }}</strong>）綁定 Google Authenticator / 1Password 動態驗證碼</span>
          <button @click="beginSetup" :disabled="busy" class="px-3.5 py-1.5 rounded-lg text-xs font-medium rm-btn-primary transition">
            產生 2FA 設定金鑰
          </button>
        </div>

        <div v-if="setupData" class="pt-3 border-t border-rack-border space-y-3 text-xs">
          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div class="bg-rack-panel border border-rack-border rounded-lg p-3 space-y-1">
              <div class="text-[10px] rm-text-muted">手動輸入設定金鑰 (Base32 · 時間制 TOTP)</div>
              <div class="font-mono text-sm font-semibold rm-text select-all tracking-wider">{{ setupData.secret_formatted }}</div>
            </div>
            <div class="bg-rack-panel border border-rack-border rounded-lg p-3 space-y-1">
              <div class="text-[10px] rm-text-muted">驗證並啟用（輸入 App 顯示之 6 位數碼）</div>
              <div class="flex items-center gap-2">
                <input v-model="verifyCode" maxlength="6" inputmode="numeric" placeholder="000000"
                  class="flex-1 rm-inset px-3 py-1.5 font-mono text-sm rm-text outline-none" />
                <button @click="confirmEnable" :disabled="busy || verifyCode.length < 6"
                  class="px-3.5 py-1.5 rounded-lg text-xs font-medium rm-btn-primary disabled:opacity-50">
                  確認啟用
                </button>
              </div>
            </div>
          </div>
          <p class="text-[11px] rm-text-muted">{{ setupData.note }}</p>
        </div>
      </div>

      <div v-else class="rm-inset p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <span class="text-emerald-500 font-medium">✓ 已為帳號 {{ tfa.username }} 啟用兩步驟動態驗證碼保護</span>
        <div class="flex items-center gap-2">
          <input v-model="disableCode" maxlength="6" inputmode="numeric" placeholder="輸入 6 位碼停用"
            class="w-36 bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1 font-mono text-xs rm-text outline-none" />
          <button @click="disable2fa" :disabled="busy"
            class="px-3 py-1.5 rounded-lg text-xs border border-rose-500/30 text-rose-500 hover:bg-rose-500/10 transition">
            停用 2FA
          </button>
        </div>
      </div>
    </div>

    <!-- 2. 全站高敏感操作稽核日誌 (Audit Trail) -->
    <div class="pt-5 border-t border-rack-border space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 class="text-sm font-semibold rm-text">全站安全稽核軌跡（Audit Trail）</h4>
          <p class="text-xs rm-text-muted">不可篡改記錄每次登入、電源控制、Docker 啟停、2FA 異動與災難備份操作</p>
        </div>
        <div class="flex items-center gap-2">
          <input v-model="auditFilter" @keyup.enter="loadAudit" placeholder="篩選動作..."
            class="w-36 rm-inset px-2.5 py-1 text-xs rm-text outline-none" />
          <button @click="loadAudit" class="px-3 py-1 rounded-lg text-xs rm-btn-ghost">重新整理</button>
        </div>
      </div>

      <div class="overflow-x-auto border border-rack-border rounded-lg">
        <table class="w-full text-left text-xs">
          <thead class="bg-rack-elevated/60 text-[11px] rm-text-muted border-b border-rack-border">
            <tr>
              <th class="py-2 px-3">時間</th>
              <th class="py-2 px-3">操作者 / IP</th>
              <th class="py-2 px-3">動作</th>
              <th class="py-2 px-3">目標</th>
              <th class="py-2 px-3">結果與說明</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-rack-border">
            <tr v-for="row in auditLogs" :key="row.id" class="hover:bg-rack-elevated/40">
              <td class="py-2 px-3 font-mono tabular-nums rm-text-muted whitespace-nowrap">{{ formatTs(row.ts) }}</td>
              <td class="py-2 px-3 font-mono rm-text-secondary whitespace-nowrap">{{ row.actor }} · {{ row.ip || 'local' }}</td>
              <td class="py-2 px-3 font-mono rm-text">{{ row.action }}</td>
              <td class="py-2 px-3 font-mono rm-text-secondary truncate max-w-[160px]">{{ row.target || '--' }}</td>
              <td class="py-2 px-3 truncate max-w-[260px]">
                <span class="mr-1.5 font-mono text-[10px] px-1.5 py-0.5 rounded border border-rack-border"
                  :class="row.status === 'success' ? 'text-emerald-500' : 'text-rose-500'">
                  {{ row.status }}
                </span>
                <span class="rm-text-muted">{{ row.detail }}</span>
              </td>
            </tr>
            <tr v-if="!auditLogs.length">
              <td colspan="5" class="py-6 text-center rm-text-muted">尚無稽核紀錄</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiFetch } from '../api'

const emit = defineEmits(['toast'])

const tfa = ref({ username: '', enabled: false, enabled_at: '' })
const setupData = ref(null)
const verifyCode = ref('')
const disableCode = ref('')
const auditLogs = ref([])
const auditFilter = ref('')
const busy = ref(false)

function formatTs(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString('zh-TW', { hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

async function load2fa() {
  try {
    tfa.value = await apiFetch('/api/auth/2fa/status')
  } catch {}
}

async function loadAudit() {
  try {
    const qs = auditFilter.value.trim() ? `?limit=50&q=${encodeURIComponent(auditFilter.value.trim())}` : '?limit=50'
    const res = await apiFetch(`/api/audit/logs${qs}`)
    auditLogs.value = res.logs || []
  } catch {}
}

async function beginSetup() {
  busy.value = true
  try {
    setupData.value = await apiFetch('/api/auth/2fa/setup', { method: 'POST' })
    verifyCode.value = ''
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function confirmEnable() {
  busy.value = true
  try {
    tfa.value = await apiFetch('/api/auth/2fa/enable', { method: 'POST', body: { code: verifyCode.value } })
    setupData.value = null
    verifyCode.value = ''
    emit('toast', '已成功啟用 Google Authenticator 兩步驟驗證 (2FA)')
    loadAudit()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function disable2fa() {
  busy.value = true
  try {
    tfa.value = await apiFetch('/api/auth/2fa/disable', { method: 'POST', body: { code: disableCode.value } })
    disableCode.value = ''
    emit('toast', '已停用兩步驟驗證')
    loadAudit()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  load2fa()
  loadAudit()
})
</script>
