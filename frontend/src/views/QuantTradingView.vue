<template>
  <div class="space-y-5">
    <!-- 1. 頂部安全護盾橫幅 & 一鍵緊急急停 (Kill-Switch) -->
    <div class="rounded-2xl border p-4 sm:p-5 shadow-lg transition"
      :class="isLockedDown ? 'bg-rose-950/60 border-rose-500/60' : 'bg-gradient-to-r from-emerald-950/50 via-rack-panel to-slate-900 border-emerald-500/35'">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div class="space-y-1.5">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-base sm:text-lg font-bold text-white">📈 Rack Quant · OKX 自我學習量化模擬中心</span>
            <span class="text-[11px] px-2.5 py-0.5 rounded-full border font-bold"
              :class="isLockedDown ? 'bg-rose-600/30 text-rose-200 border-rose-400' : 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40'">
              {{ isLockedDown ? '🛑 風控鎖死 / 急停生效中' : (overview.execution_mode === 'okx_demo' ? '🧪 OKX 官方模擬盤 (x-simulated-trading: 1)' : '🧪 本地即時紙上模擬 (零資金風險)') }}
            </span>
            <span class="text-[10px] px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300 font-mono">
              僅限現貨 1x · 實盤物理鎖定中
            </span>
          </div>
          <p class="text-xs text-slate-300">
            Pi 4 主控 24/7 硬風控執行 · Jetson AGX Xavier 定期 Purged Walk-Forward 自我學習 · 新模型須經影子擂台實戰考核方可晉升
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button @click="toggleAutoTrade" :disabled="busy"
            class="px-3 py-2 rounded-xl border text-xs font-semibold transition"
            :class="overview.auto_trade ? 'bg-sky-600/25 border-sky-400/50 text-sky-200' : 'bg-slate-900 border-slate-700 text-slate-400'">
            {{ overview.auto_trade ? '🤖 自動模擬策略：開啟' : '⏸️ 自動模擬策略：暫停' }}
          </button>
          <button @click="runTickNow" :disabled="busy"
            class="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
            🔄 立即掃描行情
          </button>
          <button v-if="!isLockedDown" @click="triggerKillSwitch" :disabled="busy"
            class="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold shadow-lg shadow-rose-900/40 transition">
            🛑 一鍵緊急急停 (Kill-Switch)
          </button>
          <button v-else @click="resetKillSwitch" :disabled="busy"
            class="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition">
            🔓 解除急停與熔斷鎖定
          </button>
        </div>
      </div>

      <div v-if="isLockedDown" class="mt-3 p-2.5 rounded-xl bg-rose-950/80 border border-rose-500/40 text-xs text-rose-200">
        ⚠️ 鎖定原因：{{ overview.risk?.kill_switch_reason || overview.risk?.breaker_reason || '風控安全熔斷已觸發，禁止一切開新倉委託。' }}
      </div>
    </div>

    <!-- 2. 核心資產與風控儀表卡 (4 KPI) -->
    <div class="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 space-y-1">
        <div class="text-xs text-slate-400">💰 模擬總淨值 (USDT)</div>
        <div class="text-2xl font-bold font-mono text-white">{{ formatNum(pf.equity_usdt) }}</div>
        <div class="text-xs font-mono" :class="(pf.total_return_pct || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'">
          累計 {{ (pf.total_return_pct || 0) >= 0 ? '+' : '' }}{{ pf.total_return_pct ?? 0 }}% · 可用現金 {{ formatNum(pf.cash_usdt) }}
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 space-y-1">
        <div class="text-xs text-slate-400">📊 今日盈虧 & 日內熔斷線</div>
        <div class="text-2xl font-bold font-mono" :class="(pf.daily_pnl_usdt || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'">
          {{ (pf.daily_pnl_usdt || 0) >= 0 ? '+' : '' }}{{ formatNum(pf.daily_pnl_usdt) }}
        </div>
        <div class="text-xs font-mono text-slate-400">
          今日 {{ (pf.daily_pnl_pct || 0) >= 0 ? '+' : '' }}{{ pf.daily_pnl_pct ?? 0 }}% · 熔斷紅線 -{{ ((riskCfg.max_daily_loss_pct || 0.03) * 100).toFixed(1) }}%
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 space-y-1.5">
        <div class="flex items-center justify-between text-xs text-slate-400">
          <span>🛡️ 最大回撤安全餘量</span>
          <span class="font-mono text-amber-300">-{{ pf.drawdown_pct ?? 0 }}% / -{{ ((riskCfg.max_drawdown_pct || 0.08) * 100).toFixed(1) }}%</span>
        </div>
        <div class="w-full bg-slate-900 h-2.5 rounded-full overflow-hidden border border-slate-800">
          <div class="h-full transition-all"
            :class="ddRatio > 70 ? 'bg-rose-500' : (ddRatio > 40 ? 'bg-amber-400' : 'bg-emerald-400')"
            :style="{ width: Math.min(100, ddRatio) + '%' }"></div>
        </div>
        <div class="text-[11px] text-slate-400 font-mono">
          已實現 {{ (pf.realized_pnl || 0) >= 0 ? '+' : '' }}{{ formatNum(pf.realized_pnl) }} · 浮動 {{ (pf.unrealized_pnl || 0) >= 0 ? '+' : '' }}{{ formatNum(pf.unrealized_pnl) }}
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 space-y-1">
        <div class="text-xs text-slate-400">⚖️ 倉位水位 & 勝率統計</div>
        <div class="text-2xl font-bold font-mono text-sky-300">{{ pf.exposure_pct ?? 0 }}%</div>
        <div class="text-xs font-mono text-slate-400">
          上限 {{ ((riskCfg.max_total_exposure_pct || 0.6) * 100).toFixed(0) }}% · 勝率 {{ pf.win_rate_pct ?? 0 }}% ({{ pf.closed_trades ?? 0 }} 筆)
        </div>
      </div>
    </div>

    <!-- 2.5 專業機構量化績效指標列 (Sharpe / Sortino / Profit Factor / Calmar / 連虧 / CSV 匯出) -->
    <div class="rm-card p-4 flex flex-wrap items-center justify-between gap-4">
      <div class="grid grid-cols-3 sm:grid-cols-6 gap-3 flex-1">
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">Sharpe Ratio</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ instMetrics.sharpe_ratio ?? '0.00' }}</div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">Sortino Ratio</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ instMetrics.sortino_ratio ?? '0.00' }}</div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">Profit Factor</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ instMetrics.profit_factor ?? '0.00' }}</div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">Calmar Ratio</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ instMetrics.calmar_ratio ?? '0.00' }}</div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">最大連虧筆數</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ instMetrics.max_consecutive_losses ?? 0 }} 筆</div>
        </div>
        <div class="rm-inset px-3 py-2">
          <div class="text-[10px] rm-text-muted">累積手續費</div>
          <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ instMetrics.total_fees_usdt ?? 0 }} U</div>
        </div>
      </div>
      <a :href="exportCsvUrl" class="px-3.5 py-2 rounded-lg text-xs font-medium rm-btn-ghost shrink-0 transition">
        匯出 CSV 對帳單 ↓
      </a>
    </div>

    <!-- 3. OKX 即時白名單行情、市場狀態與 AI 訊號 + 模擬測試下單 -->
    <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm sm:text-base font-bold text-white">📡 OKX 即時現貨報價 & AI 市場狀態濾網</h3>
          <p class="text-xs text-slate-400">白名單鎖定主流高流動性幣種 · 每次下單自動附掛交易所/本地硬止損保護</p>
        </div>
        <span class="text-[11px] font-mono text-slate-400">
          上次行情同步：{{ overview.last_tick_ts ? formatTime(overview.last_tick_ts) : '初始化中...' }}
        </span>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
        <div v-for="sym in symbolCards" :key="sym.inst_id"
          class="bg-slate-900/80 border border-slate-800 rounded-xl p-4 space-y-2.5">
          <div class="flex items-center justify-between">
            <div class="flex items-center gap-2">
              <span class="text-sm font-bold text-white font-mono">{{ sym.inst_id }}</span>
              <span class="text-[10px] px-2 py-0.5 rounded border font-semibold" :class="regimeBadgeClass(sym.regime)">
                {{ regimeLabel(sym.regime) }}
              </span>
            </div>
            <span class="text-xs font-mono font-bold" :class="sym.change_24h_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'">
              {{ sym.change_24h_pct >= 0 ? '+' : '' }}{{ sym.change_24h_pct }}%
            </span>
          </div>

          <div class="flex items-baseline justify-between">
            <div class="text-xl font-bold font-mono text-sky-300">${{ formatPrice(sym.last) }}</div>
            <div class="text-[11px] font-mono text-slate-400">
              價差 {{ sym.spread_bps }} bps · RSI {{ sym.rsi_14 }}
            </div>
          </div>

          <div class="text-[11px] text-slate-300 bg-slate-950/70 border border-slate-800/80 rounded-lg p-2 min-h-[42px]">
            <span class="font-semibold text-indigo-300">AI 訊號 ({{ Math.round((sym.confidence || 0) * 100) }}%):</span>
            {{ sym.reason || '等待下一根 K 線評估...' }}
          </div>

          <div class="flex items-center gap-2 pt-1">
            <button @click="manualOrder(sym.inst_id, 'buy', 200)" :disabled="busy || isLockedDown"
              class="flex-1 py-1.5 rounded-lg bg-emerald-600/80 hover:bg-emerald-500 disabled:opacity-40 text-white text-xs font-semibold transition">
              🧪 模擬買 $200
            </button>
            <button @click="manualOrder(sym.inst_id, 'sell', 0)" :disabled="busy || !hasPosition(sym.inst_id)"
              class="flex-1 py-1.5 rounded-lg bg-amber-600/80 hover:bg-amber-500 disabled:opacity-35 text-white text-xs font-semibold transition">
              模擬全平
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 4. 自我學習模型擂台 (Champion vs Challenger 影子考場) + Jetson Xavier 訓練觸發 -->
    <div class="bg-rack-panel border border-indigo-500/30 rounded-2xl p-4 sm:p-5 space-y-4">
      <div class="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <h3 class="text-sm sm:text-base font-bold text-indigo-200">🧠 自我學習模型擂台 (Champion vs. Challenger 影子考場)</h3>
          <p class="text-xs text-slate-400">
            Jetson AGX Xavier 執行 Purged Walk-Forward + GBDT 學習；新模型僅跑虛擬影子帳本，考核達標後由您一鍵確認晉升，杜絕 AI 學歪傷及本金。
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button @click="triggerTraining" :disabled="training.running || busy"
            class="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold transition shadow">
            {{ training.running ? '⏳ Xavier 訓練學習中...' : '🚀 在 Jetson Xavier 啟動自我學習' }}
          </button>
          <button @click="rollbackModel" :disabled="busy"
            class="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
            ⏪ 一鍵回滾上版模型
          </button>
        </div>
      </div>

      <!-- 訓練狀態提示列 -->
      <div v-if="training.status !== 'idle'" class="p-3 rounded-xl border text-xs space-y-1"
        :class="training.status === 'failed' ? 'bg-rose-950/50 border-rose-500/40 text-rose-200' : (training.running ? 'bg-indigo-950/50 border-indigo-500/40 text-indigo-200' : 'bg-emerald-950/40 border-emerald-500/30 text-emerald-200')">
        <div class="font-semibold flex items-center justify-between">
          <span>{{ training.message }}</span>
          <span class="font-mono text-[11px] opacity-80">節點: {{ training.node_id }}</span>
        </div>
        <pre v-if="training.logs" class="text-[10px] font-mono text-slate-300 bg-slate-950/70 p-2 rounded-lg overflow-x-auto max-h-28">{{ training.logs }}</pre>
      </div>

      <!-- Champion vs Challenger 雙卡對比 -->
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <!-- Champion 卡 -->
        <div class="bg-slate-900/90 border border-emerald-500/35 rounded-xl p-4 space-y-2.5">
          <div class="flex items-center justify-between">
            <span class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 text-xs font-bold">🏆 現役 Champion</span>
            <span class="text-[11px] font-mono text-slate-400">{{ arena.champion?.model_id || 'baseline_v1_0_0' }}</span>
          </div>
          <div class="text-xs text-slate-300">{{ arena.champion?.notes || '內建多狀態安全基線策略' }}</div>
          <div class="grid grid-cols-3 gap-2 text-center">
            <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
              <div class="text-[10px] text-slate-400">模擬報酬</div>
              <div class="text-sm font-bold font-mono text-emerald-300">{{ pf.total_return_pct ?? 0 }}%</div>
            </div>
            <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
              <div class="text-[10px] text-slate-400">OOS 夏普</div>
              <div class="text-sm font-bold font-mono text-sky-300">{{ arena.champion?.backtest_metrics?.oos_sharpe ?? '--' }}</div>
            </div>
            <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
              <div class="text-[10px] text-slate-400">實測回撤</div>
              <div class="text-sm font-bold font-mono text-amber-300">-{{ pf.drawdown_pct ?? 0 }}%</div>
            </div>
          </div>
          <div class="text-[10px] font-mono text-slate-500 truncate">SHA256: {{ arena.champion?.sha256 || '--' }}</div>
        </div>

        <!-- Challenger 影子考場卡 -->
        <div class="bg-slate-900/90 border border-indigo-500/35 rounded-xl p-4 space-y-2.5">
          <div class="flex items-center justify-between">
            <span class="px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 border border-indigo-500/40 text-xs font-bold">🧪 影子挑戰者 Challenger</span>
            <span class="text-[11px] font-mono text-slate-400">{{ arena.challenger?.model_id || '尚無候選模型' }}</span>
          </div>

          <template v-if="arena.has_challenger">
            <div class="text-xs text-slate-300">{{ arena.challenger?.notes }}</div>
            <div class="grid grid-cols-3 gap-2 text-center">
              <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                <div class="text-[10px] text-slate-400">影子報酬</div>
                <div class="text-sm font-bold font-mono text-indigo-300">{{ arena.challenger_shadow?.total_return_pct ?? 0 }}%</div>
              </div>
              <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                <div class="text-[10px] text-slate-400">OOS 夏普</div>
                <div class="text-sm font-bold font-mono text-sky-300">{{ arena.challenger?.backtest_metrics?.oos_sharpe ?? '--' }}</div>
              </div>
              <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                <div class="text-[10px] text-slate-400">OOS 回撤</div>
                <div class="text-sm font-bold font-mono text-amber-300">-{{ arena.challenger?.backtest_metrics?.oos_max_dd_pct ?? 0 }}%</div>
              </div>
            </div>
            <div class="flex items-center justify-between gap-2 pt-1">
              <span class="text-[11px] text-slate-400">{{ arena.promotion_note }}</span>
              <button @click="promoteChallenger(!arena.promotion_ready)" :disabled="busy"
                class="shrink-0 px-3 py-1.5 rounded-lg text-xs font-bold transition"
                :class="arena.promotion_ready ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'bg-slate-800 hover:bg-indigo-600 text-slate-200'">
                {{ arena.promotion_ready ? '✅ 達標！確認晉升' : '手動強制晉升' }}
              </button>
            </div>
          </template>
          <div v-else class="py-5 text-center text-xs text-slate-400">
            尚未有挑戰者進入影子考場。<br />點擊右上方「🚀 在 Jetson Xavier 啟動自我學習」即可自動抓取 OKX 歷史 K 線並訓練新模型。
          </div>
        </div>
      </div>
    </div>

    <!-- 4.5 ⏰ 每週自動喚醒 Xavier 定期自我學習排程 & 🦞 OpenClaw 每日量化覆盤日報 -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <!-- 左側：每週自動喚醒 Xavier 定期學習排程 -->
      <div class="bg-rack-panel border border-sky-500/30 rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-bold text-sky-200">⏰ 每週自動喚醒 Jetson Xavier 自我學習排程</h3>
            <p class="text-[11px] text-slate-400">休眠中自動發送 WoL + GPIO 喚醒訓練，完畢後自動送回夜間省電</p>
          </div>
          <label class="inline-flex items-center gap-1.5 text-xs font-semibold cursor-pointer">
            <input type="checkbox" v-model="schedForm.weekly_train_enabled" class="accent-sky-500 w-4 h-4" />
            <span :class="schedForm.weekly_train_enabled ? 'text-emerald-300' : 'text-slate-400'">
              {{ schedForm.weekly_train_enabled ? '已啟用' : '已關閉' }}
            </span>
          </label>
        </div>

        <div class="grid grid-cols-3 gap-2.5 text-xs">
          <label class="space-y-1">
            <span class="text-slate-400">執行週期</span>
            <select v-model.number="schedForm.weekly_train_weekday" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-2 text-slate-200 outline-none">
              <option :value="6">每週日</option>
              <option :value="5">每週六</option>
              <option :value="0">每週一</option>
              <option :value="2">每週三</option>
              <option :value="4">每週五</option>
              <option :value="-1">每天凌晨</option>
            </select>
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">執行時間</span>
            <input v-model="schedForm.weekly_train_time" type="time"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">歷史 K 線數</span>
            <select v-model.number="schedForm.weekly_train_bars" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-2 text-slate-200 outline-none font-mono">
              <option :value="300">300 根 (~3天)</option>
              <option :value="400">400 根 (~4天)</option>
              <option :value="600">600 根 (~6天)</option>
              <option :value="900">900 根 (~9天)</option>
            </select>
          </label>
        </div>

        <div class="space-y-1.5 text-xs text-slate-300 bg-slate-900/70 border border-slate-800 rounded-xl p-3">
          <label class="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" v-model="schedForm.auto_wake_xavier" class="accent-amber-400 w-3.5 h-3.5" />
            <span>☀️ 排程啟動前若 Jetson Xavier 處於休眠，自動透過 WoL + GPIO 喚醒</span>
          </label>
          <label class="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" v-model="schedForm.auto_sleep_xavier_after" class="accent-indigo-400 w-3.5 h-3.5" />
            <span>🌙 自我學習完畢並推送模型後，自動將 Xavier 送回夜間休眠省電</span>
          </label>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
          <span class="text-[11px] font-mono text-slate-400">
            上次排程訓練：{{ overview.schedules?.last_scheduled_train_date || '尚未執行 (等待排程)' }}
          </span>
          <button @click="saveSchedules" :disabled="busy"
            class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
            💾 儲存排程與日報設定
          </button>
        </div>
      </div>

      <!-- 右側：OpenClaw / Ollama 每日量化覆盤日報 -->
      <div class="bg-rack-panel border border-amber-500/30 rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between gap-2 flex-wrap">
          <div>
            <h3 class="text-sm font-bold text-amber-200">🦞 OpenClaw / Ollama 每日量化覆盤日報</h3>
            <p class="text-[11px] text-slate-400">嚴格唯讀權限 (零下單權) · 每日定時總結淨值、止損距離與影子模型表現</p>
          </div>
          <label class="inline-flex items-center gap-1.5 text-xs font-semibold cursor-pointer">
            <input type="checkbox" v-model="schedForm.daily_digest_enabled" class="accent-amber-400 w-4 h-4" />
            <span :class="schedForm.daily_digest_enabled ? 'text-emerald-300' : 'text-slate-400'">
              {{ schedForm.daily_digest_enabled ? '每日自動' : '僅手動' }}
            </span>
          </label>
        </div>

        <div class="flex flex-wrap items-center gap-2 text-xs">
          <input v-model="schedForm.daily_digest_time" type="time"
            class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5 text-slate-200 outline-none font-mono" />
          <select v-model="schedForm.digest_model" class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1.5 text-slate-200 outline-none font-mono">
            <option value="qwen2.5:1.5b">Qwen2.5 1.5B (極速)</option>
            <option value="qwen2.5:7b">Qwen2.5 7B (深度)</option>
          </select>
          <button @click="generateDigestNow" :disabled="digestBusy || busy"
            class="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 font-bold transition">
            {{ digestBusy ? '⏳ AI 撰寫覆盤中...' : '📝 立即生成覆盤日報' }}
          </button>
          <a :href="overview.schedules?.openclaw_url || 'http://192.168.50.229:18789'" target="_blank"
            class="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-amber-200 font-semibold transition">
            🦞 開啟 OpenClaw ↗
          </a>
        </div>

        <div v-if="activeDigest" class="bg-slate-950/85 border border-slate-800 rounded-xl p-3 space-y-2">
          <div class="flex items-center justify-between gap-2 text-[11px]">
            <span class="font-bold text-amber-300 truncate">{{ activeDigest.title }}</span>
            <div class="flex items-center gap-1.5 shrink-0">
              <span class="px-1.5 py-0.5 rounded bg-slate-800 text-sky-300 font-mono text-[10px]">
                {{ activeDigest.engine === 'openclaw_ollama' ? 'AI ' + activeDigest.model_name : '休眠保底引擎' }}
              </span>
              <button @click="copyDigestForOpenClaw" class="px-2 py-0.5 rounded bg-indigo-600/30 hover:bg-indigo-600/50 text-indigo-200 text-[10px]">
                📋 複製去問 OpenClaw
              </button>
            </div>
          </div>
          <pre class="text-xs text-slate-200 whitespace-pre-wrap font-sans leading-relaxed max-h-44 overflow-y-auto pr-1">{{ activeDigest.summary_md }}</pre>
          <div v-if="(overview.digests || []).length > 1" class="flex items-center gap-1.5 pt-1 border-t border-slate-800/80 overflow-x-auto">
            <span class="text-[10px] text-slate-500 shrink-0">歷史日報:</span>
            <button v-for="(d, idx) in (overview.digests || []).slice(0, 5)" :key="d.id" @click="selectedDigestIdx = idx"
              class="px-2 py-0.5 rounded text-[10px] font-mono shrink-0"
              :class="selectedDigestIdx === idx ? 'bg-amber-500/25 text-amber-200 border border-amber-400/40' : 'bg-slate-900 text-slate-400'">
              {{ d.date_str }}
            </button>
          </div>
        </div>
        <div v-else class="py-7 text-center text-xs text-slate-500 bg-slate-950/60 border border-slate-800/80 rounded-xl">
          尚無覆盤日報紀錄，點擊「📝 立即生成覆盤日報」即可由機櫃 AI 為您撰寫今日績效與風控覆盤！
        </div>
      </div>
    </div>

    <!-- 5. 權益曲線 + 當前持倉 (附強制止損價) -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-white">📈 模擬帳戶權益曲線 (Equity Curve)</h3>
          <span class="text-[11px] font-mono text-slate-400">{{ (overview.equity_curve || []).length }} 個時序點</span>
        </div>
        <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-3 h-44 flex items-center justify-center">
          <svg v-if="equityPoints" viewBox="0 0 400 120" class="w-full h-full overflow-visible">
            <polyline fill="none" stroke="#38bdf8" stroke-width="2.5" :points="equityPoints" />
          </svg>
          <div v-else class="text-xs text-slate-500">剛啟動模擬帳本，系統將持續繪製即時淨值曲線...</div>
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-white">📦 當前模擬持倉 (全面受硬止損保護)</h3>
          <span class="text-xs font-mono text-sky-300">{{ (pf.positions_list || []).length }} 筆持倉</span>
        </div>
        <div v-if="(pf.positions_list || []).length" class="space-y-2 max-h-44 overflow-y-auto">
          <div v-for="pos in pf.positions_list" :key="pos.inst_id"
            class="bg-slate-900/90 border border-slate-800 rounded-xl p-3 flex items-center justify-between gap-2 text-xs">
            <div>
              <div class="font-bold text-white font-mono">{{ pos.inst_id }} <span class="text-slate-400 font-normal">({{ Number(pos.qty).toFixed(5) }})</span></div>
              <div class="text-[11px] font-mono text-slate-400">
                成本 ${{ formatPrice(pos.avg_entry_px) }} · 現價 ${{ formatPrice(pos.mark_px) }}
              </div>
              <div class="text-[10px] font-mono text-rose-300">
                🛡️ 強制止損 ${{ formatPrice(pos.stop_loss_px) }} · 🎯 止盈 ${{ formatPrice(pos.take_profit_px) }}
              </div>
            </div>
            <div class="text-right">
              <div class="font-bold font-mono" :class="pos.unrealized_pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'">
                {{ pos.unrealized_pnl >= 0 ? '+' : '' }}{{ formatNum(pos.unrealized_pnl) }}
              </div>
              <div class="text-[11px] font-mono" :class="pos.unrealized_pnl_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'">
                ({{ pos.unrealized_pnl_pct >= 0 ? '+' : '' }}{{ pos.unrealized_pnl_pct }}%)
              </div>
            </div>
          </div>
        </div>
        <div v-else class="py-12 text-center text-xs text-slate-500">目前 100% 持有 USDT 安全空倉中</div>
      </div>
    </div>

    <!-- 6. OKX 加密金庫設定、硬風控參數與實盤 5 道物理鎖狀態 -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <!-- 左側：OKX Demo API 加密設定與風控上限 -->
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-white">🔐 OKX 模擬盤 API 加密設定 & 硬風控紅線</h3>
          <span class="text-[10px] px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">AES-GCM 密文儲存</span>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
          <label class="space-y-1">
            <span class="text-slate-400">執行環境隔離模式</span>
            <select v-model="form.execution_mode" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none">
              <option value="paper">🧪 本地即時紙上模擬 (免 API Key)</option>
              <option value="okx_demo">🧪 OKX 官方模擬盤 (x-simulated-trading: 1)</option>
              <option value="live" :disabled="!overview.live_unlock?.eligible">🔒 實盤模式 (未達 5 道安全門檻，物理鎖定)</option>
            </select>
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">單筆最高下單上限 (% 淨值，天花板 15%)</span>
            <input v-model.number="form.max_single_pct" type="number" step="0.5" min="1" max="15"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">日內虧損自動熔斷線 (%，天花板 5%)</span>
            <input v-model.number="form.max_daily_loss_pct" type="number" step="0.5" min="0.5" max="5"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">最大回撤鎖死紅線 (%，天花板 15%)</span>
            <input v-model.number="form.max_dd_pct" type="number" step="0.5" min="2" max="15"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
        </div>

        <div class="pt-2 border-t border-slate-800 space-y-2 text-xs">
          <div class="text-slate-300 font-semibold">OKX 模擬盤 API 憑證（請在 OKX 模擬盤頁面建立，嚴禁開啟提幣權限）</div>
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <input v-model="form.api_key" type="password" placeholder="OKX Demo API Key" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
            <input v-model="form.secret_key" type="password" placeholder="Secret Key" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
            <input v-model="form.passphrase" type="password" placeholder="Passphrase" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
          </div>
          <div class="flex flex-wrap items-center gap-2 pt-1">
            <button @click="saveSettings" :disabled="busy" class="px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
              💾 加密儲存設定
            </button>
            <button @click="testOkxDemo" :disabled="busy" class="px-3.5 py-2 rounded-lg bg-emerald-700/80 hover:bg-emerald-600 text-white font-semibold transition">
              🛡️ 測試模擬盤連線與權限安檢
            </button>
            <button @click="resetPaper" :disabled="busy" class="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition">
              🔄 重置 $10,000 模擬本金
            </button>
          </div>
        </div>
      </div>

      <!-- 右側：實盤 5 道物理安全門檻 + 風控審計日誌 -->
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-white">🔒 實盤解鎖 5 道物理安全門檻</h3>
          <span class="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-amber-300">
            {{ overview.live_unlock?.eligible ? '全數達標' : '物理鎖定保護中' }}
          </span>
        </div>
        <div class="space-y-1.5">
          <div v-for="chk in (overview.live_unlock?.checks || [])" :key="chk.id"
            class="flex items-center justify-between text-xs px-3 py-1.5 rounded-lg bg-slate-900/80 border border-slate-800">
            <span class="text-slate-300">{{ chk.label }}</span>
            <span class="font-bold font-mono" :class="chk.passed ? 'text-emerald-400' : 'text-slate-500'">
              {{ chk.passed ? '✓ 通過' : '🔒 未達標' }}
            </span>
          </div>
        </div>

        <div class="pt-2 border-t border-slate-800 space-y-1.5">
          <div class="text-xs font-semibold text-slate-300">🛡️ 風控防火牆最近審計紀錄</div>
          <div class="space-y-1 max-h-32 overflow-y-auto text-[11px]">
            <div v-for="ev in (overview.risk_events || []).slice(0, 8)" :key="ev.id"
              class="px-2.5 py-1.5 rounded bg-slate-950/70 border border-slate-800/80 flex items-start justify-between gap-2">
              <span :class="ev.severity === 'critical' ? 'text-rose-300' : (ev.severity === 'warning' ? 'text-amber-300' : 'text-sky-300')">
                {{ ev.detail }}
              </span>
              <span class="font-mono text-[10px] text-slate-500 shrink-0">{{ formatTime(ev.ts) }}</span>
            </div>
            <div v-if="!(overview.risk_events || []).length" class="text-slate-500 text-center py-3">尚無異常風控攔截事件</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 7. 最近模擬委託與成交審計明細 -->
    <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
      <h3 class="text-sm font-bold text-white">📜 最近模擬委託、影子帳本與風控審核明細</h3>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-[11px] text-slate-400 border-b border-slate-800">
            <tr>
              <th class="py-2 pr-3">時間</th>
              <th class="py-2 pr-3">角色 / 模式</th>
              <th class="py-2 pr-3">交易對</th>
              <th class="py-2 pr-3">方向</th>
              <th class="py-2 pr-3">成交價</th>
              <th class="py-2 pr-3">金額 (USDT)</th>
              <th class="py-2 pr-3">狀態</th>
              <th class="py-2">風控與策略原因</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-800/60 font-mono">
            <tr v-for="o in (overview.orders || []).slice(0, 15)" :key="o.id" class="hover:bg-slate-900/50">
              <td class="py-2 pr-3 text-slate-400 whitespace-nowrap">{{ formatTime(o.ts) }}</td>
              <td class="py-2 pr-3">
                <span class="px-1.5 py-0.5 rounded text-[10px]"
                  :class="o.role === 'champion' ? 'bg-emerald-500/15 text-emerald-300' : 'bg-indigo-500/15 text-indigo-300'">
                  {{ o.role }} · {{ o.mode }}
                </span>
              </td>
              <td class="py-2 pr-3 text-white font-semibold">{{ o.inst_id }}</td>
              <td class="py-2 pr-3 font-bold" :class="o.side === 'buy' ? 'text-emerald-400' : 'text-amber-400'">{{ o.side.toUpperCase() }}</td>
              <td class="py-2 pr-3 text-slate-200">${{ formatPrice(o.price) }}</td>
              <td class="py-2 pr-3 text-slate-200">{{ formatNum(o.notional_usdt) }}</td>
              <td class="py-2 pr-3">
                <span class="px-1.5 py-0.5 rounded text-[10px] font-bold"
                  :class="o.status === 'filled' ? 'bg-emerald-500/20 text-emerald-300' : 'bg-rose-500/20 text-rose-300'">
                  {{ o.status === 'filled' ? '已成交' : '風控拒單' }}
                </span>
              </td>
              <td class="py-2 text-slate-400 font-sans max-w-md truncate" :title="o.reason">{{ o.reason }}</td>
            </tr>
            <tr v-if="!(overview.orders || []).length">
              <td colspan="8" class="py-8 text-center text-slate-500 font-sans">尚無模擬委託紀錄，您可點擊上方「🧪 模擬買 $200」立即驗證硬風控防火牆與強制止損流程。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 金融風險揭露與非投資建議警語 -->
    <div class="rm-inset px-4 py-3 text-[11px] rm-text-muted leading-relaxed">
      <strong class="rm-text-secondary">金融與模擬交易風險聲明：</strong>
      本量化模組僅供個人技術研究、演算法學習與模擬盤（Paper / OKX Demo）演練用途，不構成任何投資建議、財務顧問或收益保證。歷史回測與模擬績效不代表未來真實市場表現，任何交易損益與法規責任均由使用者自行承擔。
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch, getAuthToken } from '../api'

const emit = defineEmits(['toast'])

const overview = ref({})
const busy = ref(false)
const digestBusy = ref(false)
const selectedDigestIdx = ref(0)
let pollTimer = null

const form = reactive({
  execution_mode: 'paper',
  max_single_pct: 5.0,
  max_daily_loss_pct: 3.0,
  max_dd_pct: 8.0,
  api_key: '',
  secret_key: '',
  passphrase: ''
})

const schedForm = reactive({
  weekly_train_enabled: true,
  weekly_train_weekday: 6,
  weekly_train_time: '03:00',
  weekly_train_bars: 400,
  auto_wake_xavier: true,
  auto_sleep_xavier_after: true,
  daily_digest_enabled: true,
  daily_digest_time: '21:30',
  digest_model: 'qwen2.5:1.5b'
})

const activeDigest = computed(() => {
  const list = overview.value.digests || []
  return list[selectedDigestIdx.value] || list[0] || null
})

const pf = computed(() => overview.value.portfolio || {})
const instMetrics = computed(() => overview.value.institutional_metrics || {})
const exportCsvUrl = computed(() => `/api/quant/export.csv?token=${encodeURIComponent(getAuthToken() || '')}`)
const riskCfg = computed(() => overview.value.risk?.config || {})
const arena = computed(() => overview.value.arena || {})
const training = computed(() => overview.value.training || { status: 'idle' })

const isLockedDown = computed(() => {
  const r = overview.value.risk || {}
  return Boolean(r.kill_switch_active || r.daily_breaker_tripped || r.drawdown_breaker_tripped)
})

const ddRatio = computed(() => {
  const maxDd = (riskCfg.value.max_drawdown_pct || 0.08) * 100
  const cur = pf.value.drawdown_pct || 0
  return maxDd > 0 ? (cur / maxDd) * 100 : 0
})

const symbolCards = computed(() => {
  const syms = riskCfg.value.symbols || ['BTC-USDT', 'ETH-USDT', 'SOL-USDT']
  const mkts = Object.fromEntries((overview.value.markets || []).map(m => [m.inst_id, m]))
  const sigs = Object.fromEntries((overview.value.signals || []).map(s => [s.inst_id, s]))
  return syms.map(id => {
    const m = mkts[id] || {}
    const s = sigs[id] || {}
    return {
      inst_id: id,
      last: m.last || 0,
      change_24h_pct: m.change_24h_pct ?? 0,
      spread_bps: m.spread_bps ?? 0,
      regime: s.regime || 'range',
      confidence: s.confidence || 0,
      rsi_14: s.rsi_14 ?? '--',
      reason: s.reason || ''
    }
  })
})

const equityPoints = computed(() => {
  const arr = overview.value.equity_curve || []
  if (arr.length < 2) return ''
  const vals = arr.map(x => Number(x.equity_usdt || 10000))
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const span = Math.max(max - min, 10)
  const step = 400 / (vals.length - 1)
  return vals.map((v, i) => `${(i * step).toFixed(1)},${(110 - ((v - min) / span) * 95).toFixed(1)}`).join(' ')
})

function hasPosition(instId) {
  return (pf.value.positions_list || []).some(p => p.inst_id === instId && p.qty > 0)
}

function regimeLabel(r) {
  if (r === 'trend_up') return '📈 順勢多頭'
  if (r === 'trend_down') return '📉 趨勢轉弱'
  if (r === 'high_vol_crash') return '🚨 極端防禦空倉'
  return '↔️ 區間震盪'
}

function regimeBadgeClass(r) {
  if (r === 'trend_up') return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
  if (r === 'high_vol_crash') return 'bg-rose-500/20 text-rose-300 border-rose-500/40'
  if (r === 'trend_down') return 'bg-amber-500/15 text-amber-300 border-amber-500/30'
  return 'bg-sky-500/15 text-sky-300 border-sky-500/30'
}

function formatNum(v) {
  const n = Number(v || 0)
  return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function formatPrice(v) {
  const n = Number(v || 0)
  if (n >= 1000) return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return n.toFixed(3)
}

function formatTime(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleTimeString('zh-TW', { hour12: false })
}

function syncFormFromOverview(data) {
  const rc = data?.risk?.config || {}
  form.execution_mode = data?.execution_mode || 'paper'
  form.max_single_pct = Number(((rc.max_single_order_pct || 0.05) * 100).toFixed(1))
  form.max_daily_loss_pct = Number(((rc.max_daily_loss_pct || 0.03) * 100).toFixed(1))
  form.max_dd_pct = Number(((rc.max_drawdown_pct || 0.08) * 100).toFixed(1))
  const masked = data?.api_credentials_masked || {}
  if (!form.api_key) form.api_key = masked.api_key || ''
  if (!form.secret_key) form.secret_key = masked.secret_key || ''
  if (!form.passphrase) form.passphrase = masked.passphrase || ''
  const sc = data?.schedules || {}
  if (sc.weekly_train_enabled !== undefined) schedForm.weekly_train_enabled = Boolean(sc.weekly_train_enabled)
  if (sc.weekly_train_weekday !== undefined) schedForm.weekly_train_weekday = Number(sc.weekly_train_weekday)
  if (sc.weekly_train_time) schedForm.weekly_train_time = sc.weekly_train_time
  if (sc.weekly_train_bars) schedForm.weekly_train_bars = Number(sc.weekly_train_bars)
  if (sc.auto_wake_xavier !== undefined) schedForm.auto_wake_xavier = Boolean(sc.auto_wake_xavier)
  if (sc.auto_sleep_xavier_after !== undefined) schedForm.auto_sleep_xavier_after = Boolean(sc.auto_sleep_xavier_after)
  if (sc.daily_digest_enabled !== undefined) schedForm.daily_digest_enabled = Boolean(sc.daily_digest_enabled)
  if (sc.daily_digest_time) schedForm.daily_digest_time = sc.daily_digest_time
  if (sc.digest_model) schedForm.digest_model = sc.digest_model
}

async function saveSchedules() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/schedules', {
      method: 'POST',
      body: { ...schedForm }
    })
    overview.value = res.overview || overview.value
    emit('toast', '✓ 已儲存每週 Xavier 自動喚醒訓練與每日覆盤日報排程')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function generateDigestNow() {
  digestBusy.value = true
  try {
    const res = await apiFetch('/api/quant/digest/generate', {
      method: 'POST',
      body: { push_alert: true, model: schedForm.digest_model }
    })
    overview.value = res.overview || overview.value
    selectedDigestIdx.value = 0
    const eng = res.digest?.engine === 'openclaw_ollama' ? `AI (${res.digest.model_name})` : '休眠保底模板'
    emit('toast', `✓ 已透過 ${eng} 生成今日量化覆盤日報並記錄！`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    digestBusy.value = false
  }
}

async function copyDigestForOpenClaw() {
  if (!activeDigest.value) return
  const text = `請幫我針對以下今日 OKX 量化模擬覆盤日報做更深入的風險檢討（僅提供分析建議，不執行下單）：\n\n${activeDigest.value.summary_md}`
  try {
    await navigator.clipboard.writeText(text)
    emit('toast', '📋 已複製覆盤日報，請直接貼入 OpenClaw 對話框深度追問！')
  } catch {
    emit('toast', '已備妥覆盤內容，可開啟 OpenClaw 視窗進行討論')
  }
}

async function fetchOverview(initForm = false) {
  try {
    const data = await apiFetch('/api/quant/overview')
    overview.value = data
    if (initForm) syncFormFromOverview(data)
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function runTickNow() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/tick', { method: 'POST' })
    overview.value = res.overview || overview.value
    emit('toast', '✓ 已同步 OKX 最新行情並完成策略與風控掃描')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function toggleAutoTrade() {
  busy.value = true
  try {
    overview.value = await apiFetch('/api/quant/settings', {
      method: 'POST',
      body: { auto_trade: !overview.value.auto_trade }
    })
    emit('toast', overview.value.auto_trade ? '已開啟自動模擬策略執行' : '已暫停自動模擬策略')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function manualOrder(instId, side, notional) {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/manual-order', {
      method: 'POST',
      body: { inst_id: instId, side, notional_usdt: notional }
    })
    overview.value = res.overview || overview.value
    if (res.status === 'filled') {
      emit('toast', `✓ 模擬${side === 'buy' ? '買入' : '平倉'} ${instId} 已通過風控並成交`)
    } else {
      emit('toast', `🛡️ 風控防火牆攔截：${(res.order?.reasons || []).join('; ')}`, 'error')
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function triggerKillSwitch() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/kill-switch', {
      method: 'POST',
      body: { close_positions: true, reason: '管理員於儀表板按下緊急急停紅鈕' }
    })
    overview.value = res.overview || overview.value
    emit('toast', '🛑 緊急急停已啟動！已鎖死交易引擎並平倉所有模擬部位', 'error')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function resetKillSwitch() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/reset-kill-switch', { method: 'POST' })
    overview.value = res.overview || overview.value
    emit('toast', '🔓 已手動解除急停與熔斷鎖定')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function triggerTraining() {
  busy.value = true
  try {
    await apiFetch('/api/quant/train', { method: 'POST', body: { lookback_bars: 400, node_id: 'jetson_agx' } })
    emit('toast', '🚀 已派發自我學習任務至 Jetson AGX Xavier，完成後自動進入影子考場')
    await fetchOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function promoteChallenger(force = false) {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/models/promote', { method: 'POST', body: { force } })
    overview.value = res.overview || overview.value
    emit('toast', `🏆 模型 ${res.model_id} 已正式晉升為現役 Champion！`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function rollbackModel() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/models/rollback', { method: 'POST', body: {} })
    overview.value = res.overview || overview.value
    emit('toast', `⏪ 已安全回滾至穩定模型 ${res.model_id}`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function saveSettings() {
  busy.value = true
  try {
    overview.value = await apiFetch('/api/quant/settings', {
      method: 'POST',
      body: {
        execution_mode: form.execution_mode,
        api_key: form.api_key,
        secret_key: form.secret_key,
        passphrase: form.passphrase,
        risk_config: {
          max_single_order_pct: form.max_single_pct / 100,
          max_daily_loss_pct: form.max_daily_loss_pct / 100,
          max_drawdown_pct: form.max_dd_pct / 100
        }
      }
    })
    emit('toast', '✓ 已透過 AES-GCM 加密儲存 OKX 設定與風控紅線')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function testOkxDemo() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/test-connection', { method: 'POST' })
    emit('toast', `✓ OKX 模擬盤連線與權限安檢通過！模擬餘額約 $${res.total_eq_usd} USD`)
    await fetchOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function resetPaper() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/reset-paper', { method: 'POST', body: { initial_capital_usdt: 10000 } })
    overview.value = res.overview || overview.value
    emit('toast', '✓ 已重置模擬帳本本金為 10,000 USDT')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  fetchOverview(true)
  pollTimer = setInterval(() => fetchOverview(false), 12000)
})

onBeforeUnmount(() => {
  clearInterval(pollTimer)
})
</script>
