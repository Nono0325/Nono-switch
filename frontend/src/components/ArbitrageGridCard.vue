<template>
  <section class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4 text-[#111827]">
    <header class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[#E5E7EB]">
      <div class="space-y-0.5">
        <h3 class="text-sm font-semibold tracking-tight text-[#111827]">OKX 低風險策略雷達：期現資金費率套利 ＋ 動態區間網格</h3>
        <p class="text-xs text-[#6B7280] leading-relaxed">
          即時計算 8 小時資金費率年化（Delta-Neutral 對沖）與 24 小時震盪區間網格參數，協助評估低波動穩定現金流機會。
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <label class="inline-flex items-center gap-1.5 text-xs text-[#374151]">
          <span>試算本金 (USDT)</span>
          <input
            v-model.number="capitalInput"
            type="number"
            min="10"
            step="50"
            @change="loadArb"
            class="w-24 px-2.5 py-1 text-xs font-mono tabular-nums bg-[#F8F9FA] border border-[#E5E7EB] rounded text-[#111827]"
          />
        </label>
        <button
          type="button"
          @click="loadArb"
          :disabled="loading"
          class="px-3 py-1.5 text-xs font-medium text-[#111827] bg-white border border-[#E5E7EB] rounded hover:bg-[#F3F4F6] transition duration-150"
        >
          {{ loading ? '計算中...' : '更新試算' }}
        </button>
        <button
          type="button"
          @click="announceSummary"
          :disabled="announcing || !items.length"
          class="px-3 py-1.5 text-xs font-medium text-white bg-[#111827] rounded hover:bg-[#1F2937] disabled:opacity-40 transition duration-150"
        >
          {{ announcing ? '播報中...' : '語音播報摘要' }}
        </button>
      </div>
    </header>

    <div v-if="!items.length" class="py-6 text-center text-xs text-[#6B7280]">
      尚無行情快取資料，等待 OKX 下一次行情同步後自動顯示。
    </div>

    <div v-else class="overflow-x-auto">
      <table class="w-full text-left border-collapse">
        <thead>
          <tr class="border-b border-[#E5E7EB] text-[11px] font-medium text-[#6B7280]">
            <th class="py-2 pr-3">標的</th>
            <th class="py-2 px-3 text-right">現價 (USDT)</th>
            <th class="py-2 px-3 text-right">8h 資金費率</th>
            <th class="py-2 px-3 text-right">套利年化 APR</th>
            <th class="py-2 px-3 text-right">預估日收益 / 回本天數</th>
            <th class="py-2 px-3">套利判定</th>
            <th class="py-2 pl-3 text-right">建議動態網格區間（淨利/格）</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-[#E5E7EB] text-xs">
          <tr v-for="it in items" :key="it.symbol" class="hover:bg-[#F3F4F6] transition duration-150">
            <td class="py-2.5 pr-3 font-medium text-[#111827]">
              <div>{{ it.symbol }}</div>
              <div class="text-[11px] font-mono tabular-nums" :class="it.change_24h_pct >= 0 ? 'text-[#065F46]' : 'text-[#991B1B]'">
                {{ it.change_24h_pct >= 0 ? '+' : '' }}{{ it.change_24h_pct.toFixed(2) }}%
              </div>
            </td>
            <td class="py-2.5 px-3 text-right font-mono tabular-nums text-[#111827]">
              {{ it.last_price.toLocaleString('en-US', { maximumFractionDigits: 4 }) }}
            </td>
            <td class="py-2.5 px-3 text-right font-mono tabular-nums text-[#374151]">
              {{ it.funding_rate_8h_pct >= 0 ? '+' : '' }}{{ it.funding_rate_8h_pct.toFixed(4) }}%
            </td>
            <td class="py-2.5 px-3 text-right font-mono tabular-nums font-semibold" :class="it.funding_apr_pct >= 10 ? 'text-[#065F46]' : 'text-[#374151]'">
              {{ it.funding_apr_pct.toFixed(2) }}%
            </td>
            <td class="py-2.5 px-3 text-right font-mono tabular-nums text-[#374151]">
              <div>${{ it.est_daily_usdt.toFixed(4) }} / 日</div>
              <div class="text-[11px] text-[#6B7280]">
                {{ it.breakeven_days !== null ? `手續費回本 ${it.breakeven_days} 天` : '負費率不建議' }}
              </div>
            </td>
            <td class="py-2.5 px-3">
              <span class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium"
                :class="it.arb_verdict === '適合建倉' ? 'bg-[#ECFDF5] text-[#065F46]' : (it.arb_verdict.includes('禁止') ? 'bg-[#FEF2F2] text-[#991B1B]' : 'bg-[#F3F4F6] text-[#4B5563]')">
                <span class="w-1.5 h-1.5 rounded-full"
                  :class="it.arb_verdict === '適合建倉' ? 'bg-[#10B981]' : (it.arb_verdict.includes('禁止') ? 'bg-[#EF4444]' : 'bg-[#9CA3AF]')"></span>
                {{ it.arb_verdict }}
              </span>
            </td>
            <td class="py-2.5 pl-3 text-right font-mono tabular-nums text-[#374151]">
              <div>{{ it.grid.lower_price }} – {{ it.grid.upper_price }}</div>
              <div class="text-[11px] text-[#6B7280]">
                {{ it.grid.grid_count }} 格 · 約 {{ it.grid.net_profit_per_grid_pct }}% / 格
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { apiFetch } from '../api'

const emit = defineEmits(['toast'])

const loading = ref(false)
const announcing = ref(false)
const capitalInput = ref(1000)
const items = ref([])
const bestSymbol = ref('')
const bestApr = ref(0)

async function loadArb() {
  loading.value = true
  try {
    const res = await apiFetch(`/api/quant/arbitrage/overview?capital_usdt=${encodeURIComponent(capitalInput.value || 0)}`)
    items.value = res.items || []
    bestSymbol.value = res.best_symbol || ''
    bestApr.value = Number(res.best_apr_pct || 0)
  } catch (e) {
    emit('toast', `讀取套利雷達失敗：${e.message || e}`, 'error')
  } finally {
    loading.value = false
  }
}

async function announceSummary() {
  if (!items.value.length) return
  announcing.value = true
  try {
    const msg = `機櫃量化報告：目前資金費率最高標的為 ${bestSymbol.value}，年化約百分之 ${bestApr.value.toFixed(1)}。`
    await apiFetch('/api/kiosk/speakers/announce', {
      method: 'POST',
      body: { message: msg },
    })
    emit('toast', '已透過 Google Nest Mini 播報量化摘要', 'success')
  } catch (e) {
    emit('toast', `語音播報失敗：${e.message || e}`, 'error')
  } finally {
    announcing.value = false
  }
}

onMounted(loadArb)
</script>
