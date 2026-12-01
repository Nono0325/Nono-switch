<template>
  <div class="min-h-screen flex items-center justify-center p-6 bg-rack-dark">
    <div class="w-full max-w-sm rm-card p-8 space-y-8">
      <div class="space-y-2">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2.5">
            <span class="w-2.5 h-2.5 rounded-sm bg-current"></span>
            <h1 class="text-sm font-semibold tracking-tight rm-text">RACK MASTER</h1>
          </div>
          <div class="flex items-center gap-2">
            <LanguageSwitcher />
            <span class="text-[10px] font-mono px-2 py-0.5 rounded border border-rack-border rm-text-muted">
              v{{ setupInfo.version || '3.3.0' }}
            </span>
          </div>
        </div>
        <p class="text-xs rm-text-muted">{{ setupInfo.rack_name || 'Edge AI & Quant Rack OS' }}</p>
      </div>

      <form @submit.prevent="submitLogin" class="space-y-4">
        <div class="space-y-1.5">
          <label class="block text-xs rm-text-secondary">{{ $t('管理員帳號') }}</label>
          <input v-model="username" type="text" autocomplete="username" required
            class="w-full rm-inset px-3.5 py-2.5 text-sm rm-text outline-none focus:border-zinc-400 transition"
            :placeholder="$t('輸入管理員帳號')" />
        </div>
        <div class="space-y-1.5">
          <label class="block text-xs rm-text-secondary">{{ $t('登入密碼') }}</label>
          <input v-model="password" type="password" autocomplete="current-password" required
            class="w-full rm-inset px-3.5 py-2.5 text-sm rm-text outline-none focus:border-zinc-400 transition"
            :placeholder="$t('輸入密碼')" />
        </div>

        <div v-if="needs2fa" class="space-y-1.5">
          <label class="block text-xs text-emerald-500 font-medium">{{ $t('兩步驟動態驗證碼 (Google Authenticator 6 位碼)') }}</label>
          <input v-model="totpCode" type="text" inputmode="numeric" maxlength="6" autocomplete="one-time-code" required
            class="w-full rm-inset px-3.5 py-2.5 text-sm font-mono tracking-[0.25em] text-center rm-text outline-none focus:border-emerald-500 transition"
            placeholder="000000" />
        </div>

        <div v-if="error" class="p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-400">
          {{ $td(error) }}
        </div>

        <button type="submit" :disabled="loading"
          class="w-full py-2.5 rm-btn-primary disabled:opacity-50 font-medium rounded-lg transition text-sm">
          {{ loading ? $t('驗證中...') : $t('登入控制中心') }}
        </button>

        <p class="text-[11px] rm-text-muted text-center leading-relaxed">
          {{ $t('登入即表示您已閱讀並同意') }}
          <button type="button" @click="$emit('open-legal')" class="underline underline-offset-4 rm-text-secondary hover:rm-text">
            {{ $t('《法律聲明與免責條款》') }}
          </button>
        </p>
      </form>

      <div class="pt-4 border-t border-rack-border flex items-center justify-between text-[11px] rm-text-muted">
        <span>{{ $t('100% 離線加密憑證庫') }}</span>
        <span class="font-mono">rackmaster.local</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { apiFetch, setAuthToken } from '../api'
import { useI18n } from '../i18n'
import LanguageSwitcher from './LanguageSwitcher.vue'

defineProps({
  setupInfo: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['logged-in', 'open-legal'])
const { t } = useI18n()

const username = ref('')
const password = ref('')
const totpCode = ref('')
const needs2fa = ref(false)
const loading = ref(false)
const error = ref('')

async function submitLogin() {
  error.value = ''
  loading.value = true
  try {
    const body = { username: username.value, password: password.value }
    if (needs2fa.value && totpCode.value) body.totp_code = totpCode.value
    const res = await apiFetch('/api/auth/login', {
      method: 'POST',
      body
    })
    if (res.requires_2fa) {
      needs2fa.value = true
      return
    }
    if (res.access_token) setAuthToken(res.access_token)
    emit('logged-in', res)
  } catch (e) {
    error.value = e.message || t('帳號或密碼錯誤')
  } finally {
    loading.value = false
  }
}
</script>
