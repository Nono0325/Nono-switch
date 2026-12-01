<template>
  <div ref="rootEl" class="relative inline-block">
    <button
      type="button"
      @click="open = !open"
      class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-rack-border text-[11px] font-medium rm-btn-ghost transition whitespace-nowrap"
      :title="$t('切換介面語言')"
      aria-haspopup="listbox"
      :aria-expanded="open"
    >
      <svg class="w-3.5 h-3.5 opacity-80 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="12" cy="12" r="10" />
        <path d="M2 12h20" />
        <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" />
      </svg>
      <span>{{ currentLocaleObj.short }}</span>
      <svg class="w-3 h-3 opacity-60 transition-transform" :class="open ? 'rotate-180' : ''" viewBox="0 0 20 20" fill="currentColor">
        <path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z" clip-rule="evenodd" />
      </svg>
    </button>

    <div
      v-if="open"
      role="listbox"
      class="absolute right-0 mt-1.5 w-36 rm-card py-1 shadow-2xl z-50 border border-rack-border"
    >
      <button
        v-for="item in locales"
        :key="item.code"
        type="button"
        @click="choose(item.code)"
        class="w-full px-3 py-2 text-left text-xs flex items-center justify-between transition"
        :class="locale === item.code ? 'bg-rack-elevated rm-text font-medium' : 'rm-text-secondary hover:bg-rack-elevated/60 hover:rm-text'"
      >
        <span>{{ item.label }}</span>
        <span v-if="locale === item.code" class="text-[10px] text-emerald-500 font-mono">✓</span>
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useI18n } from '../i18n'

const { locale, locales, setLocale } = useI18n()
const open = ref(false)
const rootEl = ref(null)

const currentLocaleObj = computed(() => locales.find(l => l.code === locale.value) || locales[0])

function choose(code) {
  setLocale(code)
  open.value = false
}

function onDocClick(ev) {
  if (open.value && rootEl.value && !rootEl.value.contains(ev.target)) {
    open.value = false
  }
}

function onKeydown(ev) {
  if (ev.key === 'Escape') open.value = false
}

onMounted(() => {
  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick)
  document.removeEventListener('keydown', onKeydown)
})
</script>
