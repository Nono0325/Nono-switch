<template>
  <div class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-br from-slate-950 via-rack-dark to-slate-900">
    <div class="w-full max-w-md bg-rack-panel border border-rack-border rounded-2xl shadow-2xl p-6 sm:p-8 space-y-6">
      <div class="flex items-center justify-between">
        <div class="flex items-center gap-3">
          <div class="w-3 h-9 bg-sky-500 rounded-sm shadow-lg shadow-sky-500/30"></div>
          <div>
            <h1 class="text-xl font-bold tracking-wider text-sky-400">RACK MASTER</h1>
            <p class="text-xs text-slate-400">{{ setupInfo.rack_name || 'Edge AI & Mini-Rack OS' }}</p>
          </div>
        </div>
        <span class="text-[11px] px-2.5 py-1 rounded-full border font-semibold"
          :class="setupInfo.edition === 'pro' ? 'bg-amber-500/15 text-amber-300 border-amber-500/40' : 'bg-sky-500/10 text-sky-300 border-sky-500/30'">
          {{ setupInfo.edition === 'pro' ? 'PRO 旗艦版' : 'Community 版' }}
        </span>
      </div>

      <form @submit.prevent="submitLogin" class="space-y-4">
        <div>
          <label class="block text-xs text-slate-400 mb-1.5">管理員帳號</label>
          <input v-model="username" type="text" autocomplete="username" required
            class="w-full bg-slate-900/90 border border-slate-700 rounded-xl px-4 py-2.5 text-sm text-white focus:border-sky-500 outline-none transition"
            placeholder="輸入管理員帳號" />
        </div>
        <div>
          <label class="block text-xs text-slate-400 mb-1.5">登入密碼</label>
          <input v-model="password" type="password" autocomplete="current-password" required
            class="w-full bg-slate-900/90 border border-slate-700 rounded-xl px-4 py-2.5 text-sm text-white focus:border-sky-500 outline-none transition"
            placeholder="輸入密碼" />
        </div>

        <div v-if="error" class="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
          {{ error }}
        </div>

        <button type="submit" :disabled="loading"
          class="w-full py-2.5 bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white font-semibold rounded-xl shadow-lg shadow-sky-600/20 transition text-sm">
          {{ loading ? '安全驗證中...' : '🔐 登入機架控制中心' }}
        </button>
      </form>

      <div class="pt-2 border-t border-slate-800/80 flex items-center justify-between text-[11px] text-slate-500">
        <span>v{{ setupInfo.version || '2.0.0' }} · 100% 離線加密憑證庫</span>
        <span class="font-mono">rackmaster.local</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { apiFetch, setAuthToken } from '../api'

defineProps({
  setupInfo: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['logged-in'])

const username = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')

async function submitLogin() {
  error.value = ''
  loading.value = true
  try {
    const res = await apiFetch('/api/auth/login', {
      method: 'POST',
      body: { username: username.value, password: password.value }
    })
    if (res.access_token) setAuthToken(res.access_token)
    emit('logged-in', res)
  } catch (e) {
    error.value = e.message || '帳號或密碼錯誤'
  } finally {
    loading.value = false
  }
}
</script>
