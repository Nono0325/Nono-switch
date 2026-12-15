<template>
  <div class="rm-card p-5 space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 class="text-base font-semibold rm-text">{{ $t('🛡️ 企業級資安加固與金鑰指紋中心') }}</h3>
        <p class="text-xs rm-text-muted mt-0.5">{{ $t('Ed25519 非對稱離線授權與 OTA 程式碼簽章、SSH TOFU 防 MITM 釘選、安全 stdin Sudo 與 OWASP 標頭') }}</p>
      </div>
      <button type="button" @click="load" class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs">
        {{ $t('🔄 重新整理') }}
      </button>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
      <div class="rm-inset p-3 rounded-xl space-y-1">
        <div class="rm-text-muted">{{ $t('授權簽章機制') }}</div>
        <div class="font-mono font-semibold" :class="st.ed25519_license_supported ? 'text-emerald-400' : 'text-amber-300'">
          {{ st.license_signature_scheme === 'ed25519_asymmetric' ? 'Ed25519' : (st.ed25519_license_supported ? 'Ed25519 Ready' : 'Legacy') }}
        </div>
      </div>
      <div class="rm-inset p-3 rounded-xl space-y-1">
        <div class="rm-text-muted">{{ $t('OTA 程式碼簽章公鑰') }}</div>
        <div class="font-mono text-[11px] text-sky-400 truncate" :title="st.ota_ed25519_pubkey">
          {{ st.ota_ed25519_pubkey ? st.ota_ed25519_pubkey.slice(0, 18) + '…' : '--' }}
        </div>
      </div>
      <div class="rm-inset p-3 rounded-xl space-y-1">
        <div class="rm-text-muted">{{ $t('SSH 連線防護') }}</div>
        <div class="font-semibold text-emerald-400">{{ $t('TOFU 釘選 + 無明文 Sudo') }}</div>
      </div>
      <div class="rm-inset p-3 rounded-xl space-y-1">
        <div class="rm-text-muted">{{ $t('Web 安全標頭') }}</div>
        <div class="font-semibold text-emerald-400">{{ $t('CSP / HSTS / nosniff 已啟用') }}</div>
      </div>
    </div>

    <div class="space-y-2">
      <div class="flex items-center justify-between text-xs">
        <span class="font-semibold rm-text">{{ $t('🔐 SSH TOFU 已釘選主機指紋 ({n} 台)', { n: (st.ssh_pinned_hosts || []).length }) }}</span>
        <span class="text-[11px] rm-text-muted">{{ $t('若節點重裝系統導致指紋變更，可在此單獨重置') }}</span>
      </div>
      <div v-if="!(st.ssh_pinned_hosts || []).length" class="rm-inset p-3 rounded-xl text-xs rm-text-muted">
        {{ $t('尚無已釘選 SSH 主機（首次執行遠端連線或 OTA 時將自動釘選指紋）') }}
      </div>
      <div v-else class="space-y-1.5">
        <div v-for="h in st.ssh_pinned_hosts" :key="h.host"
          class="rm-inset px-3 py-2 rounded-xl flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
          <div class="min-w-0 truncate">
            <span class="text-sky-400 font-semibold">{{ h.host }}</span>
            <span class="rm-text-muted ml-2">{{ h.key_type }}</span>
            <span class="rm-text ml-2">{{ h.fingerprint }}</span>
          </div>
          <button type="button" @click="resetPin(h.host)" class="px-2.5 py-1 rounded-lg bg-amber-500/15 hover:bg-amber-500/30 text-amber-300 text-[11px]">
            {{ $t('重置指紋') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])
const st = ref({ ssh_pinned_hosts: [] })

async function load() {
  try {
    st.value = await apiFetch('/api/security/hardening-status')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function resetPin(host) {
  if (!confirm(t('確定重置主機 {host} 的 SSH 指紋釘選？下次連線將重新信任新指紋。', { host }))) return
  try {
    await apiFetch('/api/security/ssh-pins/reset', { method: 'POST', body: { host } })
    emit('toast', t('已重置 {host} SSH 指紋', { host }))
    load()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

onMounted(load)
</script>
