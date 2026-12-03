<template>
  <section class="rm-card p-5 space-y-4">
    <div class="flex flex-col md:flex-row md:items-center justify-between gap-3">
      <div class="space-y-0.5">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Historical Backtest Sandbox · 4H OHLCV</p>
        <h3 class="text-sm sm:text-base font-semibold rm-text">{{ $t('90 天歷史策略回測沙盒 (含手續費、滑點與 Buy&Hold 基準)') }}</h3>
      </div>
      <button @click="runBacktest" :disabled="running"
        class="px-4 py-2 rounded-lg text-xs font-medium rm-btn-primary disabled:opacity-50 transition shrink-0">
        {{ running ? $t('回測運算中...') : $t('執行歷史策略回測') }}
      </button>
    </div>

    <div class="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-xs">
      <label class="space-y-1">
        <span class="text-[11px] rm-text-muted block">{{ $t('交易對') }}</span>
        <select v-model="params.inst_id" class="w-full rounded-lg border border-rack-border bg-rack-panel px-2.5 py-1.5 font-mono">
          <option value="BTC-USDT">BTC-USDT</option>
          <option value="ETH-USDT">ETH-USDT</option>
          <option value="SOL-USDT">SOL-USDT</option>
        </select>
      </label>
      <label class="space-y-1">
        <span class="text-[11px] rm-text-muted block">{{ $t('回測天數') }}</span>
        <select v-model.number="params.days" class="w-full rounded-lg border border-rack-border bg-rack-panel px-2.5 py-1.5 font-mono">
          <option :value="30">30D</option>
          <option :value="60">60D</option>
          <option :value="90">90D</option>
          <option :value="180">180D</option>
        </select>
      </label>
      <label class="space-y-1">
        <span class="text-[11px] rm-text-muted block">{{ $t('硬止損 (%)') }}</span>
        <input v-model.number="params.stop_loss_pct" type="number" step="0.5" min="0.5" max="15"
          class="w-full rounded-lg border border-rack-border bg-rack-panel px-2.5 py-1.5 font-mono" />
      </label>
      <label class="space-y-1">
        <span class="text-[11px] rm-text-muted block">{{ $t('止盈目標 (%)') }}</span>
        <input v-model.number="params.take_profit_pct" type="number" step="1" min="1" max="40"
          class="w-full rounded-lg border border-rack-border bg-rack-panel px-2.5 py-1.5 font-mono" />
      </label>
      <label class="space-y-1">
        <span class="text-[11px] rm-text-muted block">{{ $t('單筆倉位 (%)') }}</span>
        <input v-model.number="params.position_pct" type="number" step="5" min="5" max="60"
          class="w-full rounded-lg border border-rack-border bg-rack-panel px-2.5 py-1.5 font-mono" />
      </label>
    </div>

    <div v-if="result" class="space-y-3.5">
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs">
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">{{ $t('策略總報酬') }}</div>
          <div class="text-sm font-semibold font-mono tabular-nums mt-0.5"
            :class="result.total_return_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'">
            {{ result.total_return_pct >= 0 ? '+' : '' }}{{ result.total_return_pct }}%
          </div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">Buy &amp; Hold</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">
            {{ result.benchmark_return_pct >= 0 ? '+' : '' }}{{ result.benchmark_return_pct }}%
          </div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">{{ $t('超額 Alpha') }}</div>
          <div class="text-sm font-semibold font-mono tabular-nums mt-0.5"
            :class="result.alpha_pct >= 0 ? 'text-sky-400' : 'text-amber-400'">
            {{ result.alpha_pct >= 0 ? '+' : '' }}{{ result.alpha_pct }}%
          </div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">{{ $t('最大回撤') }}</div>
          <div class="text-sm font-semibold font-mono tabular-nums text-rose-400 mt-0.5">
            -{{ result.max_drawdown_pct }}%
          </div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">Sharpe Ratio</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ result.sharpe_ratio }}</div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">{{ $t('勝率 / 交易次數') }}</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">
            {{ result.win_rate_pct }}% ({{ result.trades_count }})
          </div>
        </div>
      </div>

      <div class="rm-inset p-3.5 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] rm-text-muted">
          <span class="font-mono">{{ result.inst_id }} · {{ result.candles_used }} bars · {{ result.data_source }}</span>
          <span class="flex items-center gap-4">
            <span class="text-emerald-400 font-medium">{{ $t('● 量化策略淨值') }}</span>
            <span class="rm-text-secondary">{{ $t('--- Buy&Hold 基準') }}</span>
          </span>
        </div>
        <svg viewBox="0 0 600 120" class="w-full h-32 overflow-visible">
          <polyline fill="none" stroke="#94a3b8" stroke-dasharray="4 4" stroke-width="1.5" :points="curvePoints(result.benchmark_curve)" />
          <polyline fill="none" stroke="#10b981" stroke-width="2.2" stroke-linecap="round" :points="curvePoints(result.equity_curve)" />
        </svg>
        <div class="flex items-center justify-between text-[11px] font-mono rm-text-muted">
          <span>{{ $t('期初本金: {cap} USDT', { cap: result.initial_capital }) }}</span>
          <span>{{ $t('期末淨值: {eq} USDT', { eq: result.final_equity_usdt }) }}</span>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const running = ref(false)
const result = ref(null)
const params = reactive({
  inst_id: 'BTC-USDT',
  days: 90,
  stop_loss_pct: 3.0,
  take_profit_pct: 8.0,
  position_pct: 25
})

function curvePoints(series) {
  const arr = series || []
  if (arr.length < 2) return '0,60 600,60'
  const all = [...(result.value?.equity_curve || []), ...(result.value?.benchmark_curve || [])]
  const minV = Math.min(...all)
  const maxV = Math.max(...all)
  const span = Math.max(1, maxV - minV)
  const step = 600 / (arr.length - 1)
  return arr.map((v, i) => `${(i * step).toFixed(1)},${(110 - ((v - minV) / span) * 96).toFixed(1)}`).join(' ')
}

async function runBacktest() {
  running.value = true
  try {
    result.value = await apiFetch('/api/quant/backtest', {
      method: 'POST',
      body: {
        inst_id: params.inst_id,
        days: params.days,
        stop_loss_pct: params.stop_loss_pct / 100,
        take_profit_pct: params.take_profit_pct / 100,
        position_pct: params.position_pct / 100,
        initial_capital: 10000
      }
    })
    emit('toast', t('歷史回測完成：{sym} 報酬 {ret}% (Alpha {alpha}%)', {
      sym: result.value.inst_id,
      ret: result.value.total_return_pct,
      alpha: result.value.alpha_pct
    }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    running.value = false
  }
}
</script>
