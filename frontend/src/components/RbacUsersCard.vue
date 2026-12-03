<template>
  <section class="rm-card p-6 space-y-4">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">RBAC · Role-Based Access Control</p>
        <h3 class="text-base font-semibold rm-text">{{ $t('多角色帳號權限管理 (Admin / Operator / Viewer)') }}</h3>
        <p class="text-xs rm-text-muted">{{ $t('可建立唯讀檢視者 (Viewer) 或運維操作員 (Operator)，嚴格隔離防火牆、備份與系統設定權限') }}</p>
      </div>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-4 gap-2 text-xs">
      <input v-model="form.username" type="text" :placeholder="$t('新帳號名稱 (如 ops_viewer)')"
        class="rounded-lg border border-rack-border bg-rack-panel px-3 py-2 outline-none" />
      <input v-model="form.password" type="password" :placeholder="$t('初始密碼 (至少 6 碼)')"
        class="rounded-lg border border-rack-border bg-rack-panel px-3 py-2 outline-none" />
      <select v-model="form.role" class="rounded-lg border border-rack-border bg-rack-panel px-3 py-2 outline-none font-mono">
        <option value="viewer">viewer ({{ $t('唯讀檢視') }})</option>
        <option value="operator">operator ({{ $t('運維操作') }})</option>
        <option value="admin">admin ({{ $t('系統管理員') }})</option>
      </select>
      <button @click="createUser" :disabled="busy || !form.username || form.password.length < 6"
        class="px-3.5 py-2 rounded-lg font-medium rm-btn-primary disabled:opacity-50 transition">
        {{ $t('+ 建立 / 更新帳號') }}
      </button>
    </div>

    <div class="divide-y divide-rack-border border border-rack-border rounded-lg overflow-hidden text-xs">
      <div v-for="u in users" :key="u.username"
        class="px-4 py-2.5 bg-rack-panel flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="font-semibold rm-text font-mono">{{ u.username }}</span>
          <span v-if="u.username === currentUsername"
            class="text-[10px] px-1.5 py-0.5 rounded border border-emerald-500/40 text-emerald-400 font-mono">
            {{ $t('目前登入') }}
          </span>
        </div>
        <div class="flex items-center gap-2">
          <select :value="u.role" @change="changeRole(u.username, $event.target.value)" :disabled="busy"
            class="rounded-md border border-rack-border bg-rack-dark px-2 py-1 text-xs font-mono">
            <option value="admin">admin</option>
            <option value="operator">operator</option>
            <option value="viewer">viewer</option>
          </select>
          <button v-if="u.username !== currentUsername" @click="removeUser(u.username)" :disabled="busy"
            class="px-2.5 py-1 rounded-md text-xs text-rose-400 border border-rose-500/30 hover:bg-rose-500/10 transition">
            {{ $t('刪除') }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const props = defineProps({
  currentUsername: { type: String, default: '' }
})
const emit = defineEmits(['toast'])

const users = ref([])
const busy = ref(false)
const form = reactive({ username: '', password: '', role: 'viewer' })

async function loadUsers() {
  try {
    const res = await apiFetch('/api/system/users')
    users.value = res.users || []
  } catch {}
}

async function createUser() {
  busy.value = true
  try {
    const res = await apiFetch('/api/system/users', { method: 'POST', body: { ...form } })
    users.value = res.users || users.value
    form.username = ''
    form.password = ''
    emit('toast', t('已建立並套用帳號角色：{user} ({role})', { user: res.username, role: res.role }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function changeRole(username, role) {
  busy.value = true
  try {
    const res = await apiFetch(`/api/system/users/${encodeURIComponent(username)}/role`, {
      method: 'PATCH',
      body: { role }
    })
    users.value = res.users || users.value
    emit('toast', t('已更新 {user} 角色為 {role}', { user: username, role }))
  } catch (e) {
    emit('toast', e.message, 'error')
    await loadUsers()
  } finally {
    busy.value = false
  }
}

async function removeUser(username) {
  if (!window.confirm(t('確定刪除帳號 {user}？', { user: username }))) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/system/users/${encodeURIComponent(username)}`, { method: 'DELETE' })
    users.value = res.users || users.value
    emit('toast', t('已刪除帳號：{user}', { user: username }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(loadUsers)
</script>
