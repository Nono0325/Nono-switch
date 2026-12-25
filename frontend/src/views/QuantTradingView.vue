<template>
  <div class="space-y-5">
    <div class="rounded-lg border p-4 sm:p-5 bg-white transition duration-150"
      :class="isLockedDown ? 'border-[#EF4444]' : 'border-[#E5E7EB]'">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div class="space-y-1.5">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-base sm:text-lg font-semibold text-[#111827]">{{ $t('Rack Quant · OKX 帳戶監控與量化中心') }}</span>
            <span class="inline-flex items-center gap-1.5 text-[11px] px-2.5 py-0.5 rounded-full border font-medium"
              :class="isLockedDown ? 'bg-[#FEF2F2] text-[#991B1B] border-[#FECACA]' : 'bg-[#F8F9FA] text-[#111827] border-[#E5E7EB]'">
              <span class="w-1.5 h-1.5 rounded-full" :class="isLockedDown ? 'bg-[#EF4444]' : 'bg-[#10B981]'"></span>
              {{ isLockedDown ? $t('風控鎖死 / 急停生效中') : (overview.execution_mode === 'live' ? $t('OKX 實盤模式 (現貨 1x)') : (overview.execution_mode === 'okx_demo' ? $t('OKX 官方模擬盤') : $t('本地即時紙上模擬'))) }}
            </span>
            <span class="text-[10px] px-2 py-0.5 rounded bg-[#F8F9FA] border border-[#E5E7EB] text-[#6B7280] font-mono tabular-nums">
              {{ overview.live_unlock?.eligible ? $t('僅限現貨 1x · 實盤門檻已解鎖') : $t('僅限現貨 1x · 實盤鎖定中') }}
            </span>
          </div>
          <p class="text-xs text-[#6B7280] leading-relaxed">
            {{ $t('Pi 4 主控 24/7 硬風控執行 · Jetson AGX Xavier 定期 Purged Walk-Forward 自我學習 · 影子擂台實戰考核晉升') }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button @click="toggleAutoTrade" :disabled="busy"
            class="px-3 py-1.5 rounded-md border text-xs font-medium transition duration-150"
            :class="overview.auto_trade ? 'bg-[#111827] border-[#111827] text-white' : 'bg-white border-[#E5E7EB] text-[#374151] hover:bg-[#F3F4F6]'">
            {{ overview.auto_trade ? $t('自動策略：開啟') : $t('自動策略：暫停') }}
          </button>
          <button @click="runTickNow" :disabled="busy"
            class="px-3 py-1.5 rounded-md bg-white hover:bg-[#F3F4F6] border border-[#E5E7EB] text-[#111827] text-xs font-medium transition duration-150">
            {{ $t('立即掃描行情') }}
          </button>
          <button v-if="!isLockedDown" @click="triggerKillSwitch" :disabled="busy"
            class="px-3.5 py-1.5 rounded-md bg-white hover:bg-[#FEF2F2] border border-[#EF4444] text-[#991B1B] text-xs font-medium transition duration-150">
            {{ $t('一鍵急停 (Kill-Switch)') }}
          </button>
          <button v-else @click="resetKillSwitch" :disabled="busy"
            class="px-3.5 py-1.5 rounded-md bg-[#111827] hover:bg-[#1F2937] text-white text-xs font-medium transition duration-150">
            {{ $t('解除急停與熔斷鎖定') }}
          </button>
        </div>
      </div>

      <div v-if="isLockedDown" class="mt-3 p-2.5 rounded-xl bg-rose-950/80 border border-rose-500/40 text-xs text-rose-200">
        {{ $t('⚠️ 鎖定原因：{reason}', { reason: $td(overview.risk?.kill_switch_reason || overview.risk?.breaker_reason || $t('風控安全熔斷已觸發，禁止一切開新倉委託。')) }) }}
      </div>

      <!-- P0-1: OKX IP 白名單漂移 / API 同步異常顯眼警告橫幅 -->
      <div v-if="okxSyncErrorInfo"
        class="mt-3 p-3 rounded-xl border flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 text-xs"
        :class="okxSyncErrorInfo.is_ip_whitelist ? 'bg-amber-950/75 border-amber-500/60 text-amber-100' : 'bg-rose-950/60 border-rose-500/45 text-rose-100'">
        <div class="space-y-0.5 min-w-0">
          <div v-if="okxSyncErrorInfo.is_ip_whitelist" class="font-semibold text-amber-200">
            {{ $t('🚨 家中對外 IP 已變更為 {ip}，OKX 白名單阻擋連線 (50110)', { ip: okxSyncErrorInfo.detected_ip || '?' }) }}
          </div>
          <div v-else class="font-semibold text-rose-200">
            {{ $t('⚠️ OKX 私有 API 同步異常') }}
          </div>
          <div class="text-[11px] opacity-90 break-all">
            {{ okxSyncErrorInfo.is_ip_whitelist ? $t('目前顯示的是舊快取餘額；請複製新 IP 貼至 OKX API IP 白名單後點右側重新同步（申請固定 IP 可一勞永逸）。') : okxSyncErrorInfo.message }}
          </div>
        </div>
        <div class="flex items-center gap-2 shrink-0 flex-wrap">
          <button v-if="okxSyncErrorInfo.detected_ip" @click="copyDetectedIp(okxSyncErrorInfo.detected_ip)"
            class="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs transition">
            {{ $t('📋 複製新 IP ({ip})', { ip: okxSyncErrorInfo.detected_ip }) }}
          </button>
          <button v-if="quantTab !== 'settings'" @click="setQuantTab('settings')"
            class="px-3 py-1.5 rounded-lg bg-sky-600/80 hover:bg-sky-500 text-white font-semibold text-xs transition">
            {{ $t('🌐 設定固定出口 Proxy') }}
          </button>
          <button @click="refreshOkxAccount" :disabled="busy"
            class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-600 text-slate-100 font-semibold text-xs transition">
            {{ $t('🔄 重新同步') }}
          </button>
        </div>
      </div>
    </div>

    <!-- 4 大功能分頁導覽列（最直覺日常動線：帳戶復盤 → 行情交易 → AI 回測 → 設定安全鎖） -->
    <div class="flex flex-wrap items-center gap-2 border-b border-rack-border pb-3">
      <button v-for="tab in quantTabs" :key="tab.id" @click="setQuantTab(tab.id)"
        class="px-3.5 py-2 rounded-xl text-xs font-semibold transition border flex items-center gap-1.5"
        :class="quantTab === tab.id
          ? 'bg-sky-600/20 text-sky-200 border-sky-400/50 shadow-sm'
          : 'bg-rack-panel text-slate-400 border-rack-border hover:text-slate-200 hover:border-slate-600'">
        <span>{{ $t(tab.label) }}</span>
        <span v-if="tab.badge" class="text-[10px] font-mono px-1.5 py-0.2 rounded-full bg-slate-800 text-slate-300">{{ tab.badge }}</span>
      </button>
    </div>

    <ArbitrageGridCard v-if="quantTab === 'market' || quantTab === 'account'" @toast="(m, tp) => $emit('toast', m, tp)" />

    <!-- ================================================================ -->
    <!-- TAB 1：🏦 帳戶與今日復盤（每日打開最先看的核心畫面）                 -->
    <!-- ================================================================ -->
    <template v-if="quantTab === 'account'">
      <!-- OKX 交易所帳戶即時狀態卡片 -->
      <div class="bg-rack-panel border border-sky-500/35 rounded-2xl p-4 sm:p-5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-2 flex-wrap">
            <h3 class="text-sm font-bold text-white">{{ $t('🏦 OKX 交易所帳戶即時狀態') }}</h3>
            <span v-if="overview.okx_account" class="text-[10px] px-2 py-0.5 rounded-full font-bold border"
              :class="overview.okx_account.key_env === 'live' ? 'bg-amber-500/20 text-amber-300 border-amber-400/40' : 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40'">
              {{ overview.okx_account.key_env === 'live' ? $t('LIVE 實盤帳戶') : $t('DEMO 模擬盤帳戶') }}
            </span>
            <span v-if="overview.okx_account?.verdict" class="text-[10px] px-2 py-0.5 rounded-full font-mono font-bold border"
              :class="(overview.okx_account.daily_delta_usd || 0) > 0 ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' : ((overview.okx_account.daily_delta_usd || 0) < 0 ? 'bg-rose-500/15 text-rose-300 border-rose-500/35' : 'bg-slate-800 text-slate-300 border-slate-700')">
              {{ $t('今日{verdict} {sign}${usd} ({sign}{pct}%)', { verdict: $td(overview.okx_account.verdict), sign: (overview.okx_account.daily_delta_usd || 0) >= 0 ? '+' : '', usd: Number(overview.okx_account.daily_delta_usd || 0).toFixed(2), pct: Number(overview.okx_account.daily_delta_pct || 0).toFixed(2) }) }}
            </span>
            <span v-if="overview.okx_account?.ip_whitelist" class="text-[10px] px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300 font-mono">
              IP: {{ overview.okx_account.ip_whitelist }}
            </span>
            <span v-if="overview.okx_account && !overview.okx_account.has_withdraw" class="text-[10px] px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
              {{ $t('無提幣權限') }}
            </span>
            <span v-if="okxSyncAgeInfo" class="text-[10px] px-2 py-0.5 rounded font-mono border"
              :class="okxSyncAgeInfo.stale ? 'bg-amber-500/15 text-amber-300 border-amber-500/40' : 'bg-slate-900 text-slate-400 border-slate-700'">
              {{ okxSyncAgeInfo.stale ? $t('⚠️ 快取 · {age}', { age: okxSyncAgeInfo.label }) : $t('✓ 同步於 {age}', { age: okxSyncAgeInfo.label }) }}
            </span>
          </div>
          <div class="flex items-center gap-2.5 flex-wrap">
            <div v-if="overview.okx_account" class="text-right mr-1">
              <div class="text-[10px] text-slate-400">{{ $t('OKX 總資產估值 (USD)') }}</div>
              <div class="text-lg font-bold font-mono text-white">${{ formatNum(overview.okx_account.total_eq_usd) }}</div>
            </div>
            <button v-if="overview.has_okx_credentials" @click="refreshOkxAccount" :disabled="busy"
              class="px-3 py-1.5 rounded-lg bg-sky-600/80 hover:bg-sky-500 text-white text-xs font-semibold transition">
              {{ $t('🔄 刷新 OKX 餘額') }}
            </button>
            <button v-else @click="setQuantTab('settings')"
              class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-sky-300 text-xs font-semibold transition">
              {{ $t('前往設定 OKX API →') }}
            </button>
            <button @click="generateDigestNow" :disabled="digestBusy"
              class="px-3 py-1.5 rounded-lg bg-violet-600/85 hover:bg-violet-500 text-white text-xs font-semibold transition">
              {{ digestBusy ? $t('⏳ 統整分析中...') : $t('📊 立即生成今日 OKX 帳戶復盤') }}
            </button>
          </div>
        </div>

        <div v-if="overview.okx_account?.balances?.length" class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5">
          <div v-for="b in overview.okx_account.balances" :key="b.ccy"
            class="bg-slate-900/80 border border-slate-800 rounded-xl p-3 space-y-1">
            <div class="flex items-center justify-between">
              <span class="text-xs font-bold text-white font-mono">{{ b.ccy }}</span>
              <span class="text-[11px] font-mono text-emerald-400">${{ formatNum(b.eq_usd) }}</span>
            </div>
            <div class="text-xs font-mono text-slate-200">{{ Number(b.eq).toFixed(b.eq >= 1 ? 4 : 6) }}</div>
            <div class="text-[10px] font-mono text-slate-400 flex items-center justify-between">
              <span>{{ $t('可用 {avail}', { avail: Number(b.avail_bal).toFixed(b.avail_bal >= 1 ? 4 : 6) }) }}</span>
              <span v-if="b.share_pct !== undefined">{{ b.share_pct }}%</span>
            </div>
          </div>
        </div>
        <div v-else class="text-xs text-slate-400">
          {{ $t('尚未抓取 OKX 帳戶餘額，請點擊右側「刷新 OKX 餘額」進行唯讀連線查詢。') }}
        </div>

        <div v-if="overview.okx_account" class="pt-2 border-t border-slate-800/80 space-y-2 text-xs">
          <div class="flex flex-wrap items-center justify-between gap-2 text-slate-300">
            <span class="font-mono text-[11px]">
              {{ $t('近 24h 活動：成交 {fills} 筆（買 {buys} / 賣 {sells}）· 帳單異動 {bills} 筆 · 掛單 {open} 筆', { fills: overview.okx_account.fills_24h_count ?? 0, buys: overview.okx_account.buy_count_24h ?? 0, sells: overview.okx_account.sell_count_24h ?? 0, bills: overview.okx_account.bills_24h_count ?? 0, open: overview.okx_account.open_orders_count ?? 0 }) }}
            </span>
            <span class="text-[11px] text-slate-400">
              {{ $t('每日 {time} 自動統整並產出 AI 建議日報（可於下方歷史日報查閱）', { time: overview.schedules?.daily_digest_time || '21:30' }) }}
            </span>
          </div>
          <div v-if="overview.okx_account.fills_24h?.length" class="grid grid-cols-1 md:grid-cols-2 gap-1.5">
            <div v-for="(f, idx) in overview.okx_account.fills_24h.slice(0, 4)" :key="idx"
              class="px-2.5 py-1.5 rounded-lg bg-slate-950/70 border border-slate-800/80 flex items-center justify-between font-mono text-[11px]">
              <span :class="f.side === 'buy' ? 'text-emerald-300' : 'text-amber-300'">{{ f.inst_id }} {{ (f.side || '').toUpperCase() }}</span>
              <span class="text-slate-300">{{ f.fill_sz }} @ ${{ f.fill_px }}</span>
              <span :class="(f.fill_pnl || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'">{{ (f.fill_pnl || 0) >= 0 ? '+' : '' }}{{ f.fill_pnl }}</span>
            </div>
          </div>
          <div v-if="overview.okx_account.open_orders?.length" class="grid grid-cols-1 md:grid-cols-2 gap-1.5">
            <div v-for="(o, idx) in overview.okx_account.open_orders.slice(0, 4)" :key="'o'+idx"
              class="px-2.5 py-1.5 rounded-lg bg-slate-950/70 border border-sky-800/50 flex items-center justify-between font-mono text-[11px]">
              <span class="text-sky-300">{{ $t('掛單') }} {{ o.inst_id }} {{ (o.side || '').toUpperCase() }}</span>
              <span class="text-slate-300">{{ o.sz }} @ ${{ o.px }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- 今日尚未產出 OKX 復盤提示條 -->
      <div v-if="!hasTodayDigest && !digestBusy"
        class="rounded-2xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span class="text-amber-200 font-medium">
          {{ $t('📅 今日 ({date}) 尚未產出 OKX 帳戶復盤（排程 {time}）', { date: todayIsoStr, time: overview.schedules?.daily_digest_time || '21:30' }) }}
        </span>
        <button @click="generateDigestNow" :disabled="digestBusy || busy"
          class="px-3 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs transition">
          {{ $t('📊 立即生成今日 OKX 帳戶復盤') }}
        </button>
      </div>

      <!-- 每日 AI 交易所與策略復盤日報（置頂全寬閱讀，最直覺） -->
      <div class="bg-rack-panel border border-amber-500/30 rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between gap-2 flex-wrap">
          <div>
            <h3 class="text-sm font-bold text-amber-200">{{ $t('🏦 每日 OKX 交易帳戶與策略 AI 復盤日報') }}</h3>
            <p class="text-[11px] text-slate-400">{{ $t('嚴格唯讀權限 (零下單權) · 每日統整交易所做了什麼、賺還是賠、現在資產與 AI 風控建議') }}</p>
          </div>
          <div class="flex items-center gap-2.5 flex-wrap">
            <label class="inline-flex items-center gap-1.5 text-xs font-semibold cursor-pointer">
              <input type="checkbox" v-model="schedForm.daily_digest_enabled" class="accent-amber-400 w-4 h-4" />
              <span :class="schedForm.daily_digest_enabled ? 'text-emerald-300' : 'text-slate-400'">
                {{ schedForm.daily_digest_enabled ? $t('每日自動') : $t('僅手動') }}
              </span>
            </label>
            <input v-model="schedForm.daily_digest_time" type="time"
              class="bg-slate-900 border border-slate-700 rounded-lg px-2 py-1 text-xs text-slate-200 outline-none font-mono" />
            <LocalModelSelect v-model="schedForm.digest_model" />
            <span v-if="schedDirty" class="text-[10px] font-semibold text-amber-300 animate-pulse">{{ $t('● 有未儲存變更') }}</span>
            <button @click="saveSchedules" :disabled="busy"
              class="px-2.5 py-1.5 rounded-lg border text-xs font-semibold transition"
              :class="schedDirty ? 'bg-amber-500/25 border-amber-400 text-amber-200 ring-2 ring-amber-400/40' : 'bg-slate-800 hover:bg-slate-700 border-slate-700 text-sky-300'">
              {{ $t('💾 儲存排程與日報設定') }}
            </button>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2 text-xs">
          <button @click="generateDigestNow" :disabled="digestBusy || busy"
            class="px-3.5 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 font-bold transition">
            {{ digestBusy ? $t('⏳ AI 撰寫覆盤中...') : $t('📝 立即生成覆盤日報') }}
          </button>
          <button @click="openClawInWorkspace"
            class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-amber-200 font-semibold transition">
            {{ $t('🦞 在工作台開啟 OpenClaw') }}
          </button>
        </div>

        <!-- M4: AI 生成即時狀態條 -->
        <div v-if="digestBusy"
          class="flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl bg-amber-500/10 border border-amber-400/35 text-xs text-amber-200">
          <span class="w-4 h-4 rounded-full border-2 border-amber-400 border-t-transparent animate-spin shrink-0"></span>
          <span>{{ $t('🤖 正在透過機櫃本地 AI 同步 OKX 近 24h 活動並撰寫今日復盤（通常約 5–15 秒）...') }}</span>
        </div>

        <div v-if="activeDigest" class="bg-slate-950/85 border border-slate-800 rounded-xl p-4 space-y-3">
          <div class="flex items-center justify-between gap-2 text-xs flex-wrap">
            <span class="font-bold text-amber-300">{{ activeDigest.title }}</span>
            <div class="flex items-center gap-1.5 shrink-0">
              <span class="px-2 py-0.5 rounded bg-slate-800 text-sky-300 font-mono text-[10px]">
                {{ activeDigest.engine === 'openclaw_ollama' ? 'AI ' + activeDigest.model_name : $t('休眠保底引擎') }}
              </span>
              <button @click="copyDigestForOpenClaw" class="px-2 py-0.5 rounded bg-indigo-600/30 hover:bg-indigo-600/50 text-indigo-200 text-[10px]">
                {{ $t('📋 複製去問 OpenClaw') }}
              </button>
            </div>
          </div>

          <!-- M1: 4 格 3 秒極簡結論條 -->
          <div v-if="digestSummaryStrip" class="grid grid-cols-2 lg:grid-cols-4 gap-2">
            <div class="rounded-lg bg-slate-900/90 border border-slate-800 px-3 py-2">
              <div class="text-[10px] text-slate-400">{{ $t('📋 今日動作') }}</div>
              <div class="text-xs font-mono text-slate-100 mt-0.5">
                {{ $t('{fills} 筆成交 · {bills} 筆異動 · {open} 掛單', { fills: digestSummaryStrip.fills, bills: digestSummaryStrip.bills, open: digestSummaryStrip.open }) }}
              </div>
            </div>
            <div class="rounded-lg bg-slate-900/90 border border-slate-800 px-3 py-2">
              <div class="text-[10px] text-slate-400">{{ $t('💹 今日賺賠') }}</div>
              <div class="text-xs font-mono font-bold mt-0.5"
                :class="digestSummaryStrip.deltaUsd > 0 ? 'text-emerald-400' : (digestSummaryStrip.deltaUsd < 0 ? 'text-rose-400' : 'text-slate-200')">
                {{ $td(digestSummaryStrip.verdict) }} {{ digestSummaryStrip.deltaUsd >= 0 ? '+' : '' }}${{ digestSummaryStrip.deltaUsd.toFixed(2) }} ({{ digestSummaryStrip.deltaPct >= 0 ? '+' : '' }}{{ digestSummaryStrip.deltaPct.toFixed(2) }}%)
              </div>
            </div>
            <div class="rounded-lg bg-slate-900/90 border border-slate-800 px-3 py-2">
              <div class="text-[10px] text-slate-400">{{ $t('💰 總資產估值') }}</div>
              <div class="text-xs font-mono font-bold text-white mt-0.5">
                ${{ formatNum(digestSummaryStrip.totalEq) }} USD
                <span v-if="digestSummaryStrip.topCcy" class="text-[10px] font-normal text-sky-300 ml-1">
                  {{ $t('主力 {ccy} {pct}%', { ccy: digestSummaryStrip.topCcy, pct: digestSummaryStrip.topPct }) }}
                </span>
              </div>
            </div>
            <div class="rounded-lg bg-slate-900/90 border border-slate-800 px-3 py-2">
              <div class="text-[10px] text-slate-400">{{ $t('🕒 報告日期') }}</div>
              <div class="text-xs font-mono text-amber-200 mt-0.5">{{ activeDigest.date_str }}</div>
            </div>
          </div>

          <!-- M1: 結構化乾淨排版（無 ### / ** / ` 雜訊、零 XSS） -->
          <div class="space-y-2 max-h-96 overflow-y-auto pr-1 text-xs sm:text-[13px] leading-relaxed">
            <template v-for="(blk, bIdx) in parsedDigestBlocks" :key="bIdx">
              <hr v-if="blk.type === 'hr'" class="border-slate-800 my-2" />
              <div v-else-if="blk.type === 'heading'"
                class="pt-2 first:pt-0 text-xs sm:text-sm font-bold text-amber-200 flex items-center gap-1.5">
                <span>{{ blk.text }}</span>
              </div>
              <div v-else-if="blk.type === 'bullet'" class="flex items-start gap-2 text-slate-200" :class="blk.indent ? 'pl-4 text-slate-300' : 'pl-1'">
                <span class="text-sky-400 mt-0.5 shrink-0">•</span>
                <span>
                  <template v-for="(seg, sIdx) in blk.segments" :key="sIdx">
                    <strong v-if="seg.bold" class="text-white font-semibold">{{ seg.text }}</strong>
                    <code v-else-if="seg.code" class="px-1 py-0.2 rounded bg-slate-800/90 text-sky-300 font-mono text-[11px]">{{ seg.text }}</code>
                    <span v-else>{{ seg.text }}</span>
                  </template>
                </span>
              </div>
              <p v-else class="text-slate-200">
                <template v-for="(seg, sIdx) in blk.segments" :key="sIdx">
                  <strong v-if="seg.bold" class="text-white font-semibold">{{ seg.text }}</strong>
                  <code v-else-if="seg.code" class="px-1 py-0.2 rounded bg-slate-800/90 text-sky-300 font-mono text-[11px]">{{ seg.text }}</code>
                  <span v-else>{{ seg.text }}</span>
                </template>
              </p>
            </template>
          </div>

          <div v-if="(overview.digests || []).length > 1" class="flex items-center gap-1.5 pt-2 border-t border-slate-800/80 overflow-x-auto">
            <span class="text-[10px] text-slate-500 shrink-0">{{ $t('歷史日報:') }}</span>
            <button v-for="(d, idx) in (overview.digests || []).slice(0, 7)" :key="d.id" @click="selectedDigestIdx = idx"
              class="px-2 py-0.5 rounded text-[10px] font-mono shrink-0"
              :class="selectedDigestIdx === idx ? 'bg-amber-500/25 text-amber-200 border border-amber-400/40' : 'bg-slate-900 text-slate-400'">
              {{ d.date_str }}
            </button>
          </div>
        </div>
        <div v-else class="py-7 text-center text-xs text-slate-500 bg-slate-950/60 border border-slate-800/80 rounded-xl">
          {{ $t('尚無覆盤日報紀錄，點擊「📝 立即生成覆盤日報」即可由機櫃 AI 為您撰寫今日績效與風控覆盤！') }}
        </div>
      </div>

      <!-- M1: 模擬策略對照條（與真實 OKX 帳戶明確分離，預設精簡收合） -->
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-3.5 sm:p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-xs font-bold text-slate-200">{{ $t('🧪 模擬策略演練對照（本地紙上本金 · 非真實 OKX 資金）') }}</span>
            <span class="text-[11px] font-mono text-slate-400">
              {{ $t('淨值 {eq} USDT · 今日 {sign}{pct}% · 回撤 -{dd}%', { eq: formatNum(pf.equity_usdt), sign: (pf.daily_pnl_pct || 0) >= 0 ? '+' : '', pct: pf.daily_pnl_pct ?? 0, dd: pf.drawdown_pct ?? 0 }) }}
            </span>
          </div>
          <button @click="togglePaperKpi"
            class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-[11px] text-slate-300 font-medium transition">
            {{ showPaperKpi ? $t('收合 ▴') : $t('展開 4 項指標 ▾') }}
          </button>
        </div>

        <div v-if="showPaperKpi" class="grid grid-cols-2 lg:grid-cols-4 gap-3 pt-1">
          <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3.5 space-y-1">
            <div class="text-xs text-slate-400">{{ $t('💰 模擬總淨值 (USDT)') }}</div>
            <div class="text-xl font-bold font-mono text-white">{{ formatNum(pf.equity_usdt) }}</div>
            <div class="text-xs font-mono" :class="(pf.total_return_pct || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'">
              {{ $t('累計 {sign}{pct}% · 可用現金 {cash}', { sign: (pf.total_return_pct || 0) >= 0 ? '+' : '', pct: pf.total_return_pct ?? 0, cash: formatNum(pf.cash_usdt) }) }}
            </div>
          </div>

          <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3.5 space-y-1">
            <div class="text-xs text-slate-400">{{ $t('📊 今日盈虧 & 日內熔斷線') }}</div>
            <div class="text-xl font-bold font-mono" :class="(pf.daily_pnl_usdt || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'">
              {{ (pf.daily_pnl_usdt || 0) >= 0 ? '+' : '' }}{{ formatNum(pf.daily_pnl_usdt) }}
            </div>
            <div class="text-xs font-mono text-slate-400">
              {{ $t('今日 {sign}{pct}% · 熔斷紅線 -{limit}%', { sign: (pf.daily_pnl_pct || 0) >= 0 ? '+' : '', pct: pf.daily_pnl_pct ?? 0, limit: ((riskCfg.max_daily_loss_pct || 0.03) * 100).toFixed(1) }) }}
            </div>
          </div>

          <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3.5 space-y-1.5">
            <div class="flex items-center justify-between text-xs text-slate-400">
              <span>{{ $t('🛡️ 最大回撤安全餘量') }}</span>
              <span class="font-mono text-amber-300">-{{ pf.drawdown_pct ?? 0 }}% / -{{ ((riskCfg.max_drawdown_pct || 0.08) * 100).toFixed(1) }}%</span>
            </div>
            <div class="w-full bg-slate-950 h-2 rounded-full overflow-hidden border border-slate-800">
              <div class="h-full transition-all"
                :class="ddRatio > 70 ? 'bg-rose-500' : (ddRatio > 40 ? 'bg-amber-400' : 'bg-emerald-400')"
                :style="{ width: Math.min(100, ddRatio) + '%' }"></div>
            </div>
            <div class="text-[11px] text-slate-400 font-mono">
              {{ $t('已實現 {rsign}{r} · 浮動 {usign}{u}', { rsign: (pf.realized_pnl || 0) >= 0 ? '+' : '', r: formatNum(pf.realized_pnl), usign: (pf.unrealized_pnl || 0) >= 0 ? '+' : '', u: formatNum(pf.unrealized_pnl) }) }}
            </div>
          </div>

          <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3.5 space-y-1">
            <div class="text-xs text-slate-400">{{ $t('⚖️ 倉位水位 & 勝率統計') }}</div>
            <div class="text-xl font-bold font-mono text-sky-300">{{ pf.exposure_pct ?? 0 }}%</div>
            <div class="text-xs font-mono text-slate-400">
              {{ $t('上限 {cap}% · 勝率 {wr}% ({count} 筆)', { cap: ((riskCfg.max_total_exposure_pct || 0.6) * 100).toFixed(0), wr: pf.win_rate_pct ?? 0, count: pf.closed_trades ?? 0 }) }}
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- ================================================================ -->
    <!-- TAB 2：📈 行情、持倉與紀錄                                         -->
    <!-- ================================================================ -->
    <template v-else-if="quantTab === 'trading'">
      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 class="text-sm sm:text-base font-bold text-white">{{ $t('📡 OKX 即時現貨報價 & AI 市場狀態濾網') }}</h3>
            <p class="text-xs text-slate-400">{{ $t('白名單鎖定主流高流動性幣種 · 每次下單自動附掛交易所/本地硬止損保護') }}</p>
          </div>
          <span class="text-[11px] font-mono text-slate-400">
            {{ $t('上次行情同步：{time}', { time: overview.last_tick_ts ? formatTime(overview.last_tick_ts) : $t('初始化中...') }) }}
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
                {{ $t('價差 {bps} bps · RSI {rsi}', { bps: sym.spread_bps, rsi: sym.rsi_14 }) }}
              </div>
            </div>

            <div class="text-[11px] text-slate-300 bg-slate-950/70 border border-slate-800/80 rounded-lg p-2 min-h-[42px]">
              <span class="font-semibold text-indigo-300">{{ $t('AI 訊號 ({pct}%):', { pct: Math.round((sym.confidence || 0) * 100) }) }}</span>
              {{ $td(sym.reason) || $t('等待下一根 K 線評估...') }}
            </div>

            <div class="flex items-center gap-2 pt-1">
              <button @click="manualOrder(sym.inst_id, 'buy', 200)" :disabled="busy || isLockedDown"
                class="flex-1 py-1.5 rounded-lg bg-emerald-600/80 hover:bg-emerald-500 disabled:opacity-40 text-white text-xs font-semibold transition">
                {{ $t('🧪 模擬買 $200') }}
              </button>
              <button @click="manualOrder(sym.inst_id, 'sell', 0)" :disabled="busy || !hasPosition(sym.inst_id)"
                class="flex-1 py-1.5 rounded-lg bg-amber-600/80 hover:bg-amber-500 disabled:opacity-35 text-white text-xs font-semibold transition">
                {{ $t('模擬全平') }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
          <div class="flex items-center justify-between">
            <h3 class="text-sm font-bold text-white">{{ $t('📈 模擬帳戶權益曲線 (Equity Curve)') }}</h3>
            <span class="text-[11px] font-mono text-slate-400">{{ $t('{count} 個時序點', { count: (overview.equity_curve || []).length }) }}</span>
          </div>
          <div class="bg-slate-950/80 border border-slate-800 rounded-xl p-3 h-44 flex items-center justify-center">
            <svg v-if="equityPoints" viewBox="0 0 400 120" class="w-full h-full overflow-visible">
              <polyline fill="none" stroke="#38bdf8" stroke-width="2.5" :points="equityPoints" />
            </svg>
            <div v-else class="text-xs text-slate-500">{{ $t('剛啟動模擬帳本，系統將持續繪製即時淨值曲線...') }}</div>
          </div>
        </div>

        <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
          <div class="flex items-center justify-between">
            <h3 class="text-sm font-bold text-white">{{ $t('📦 當前模擬持倉 (全面受硬止損保護)') }}</h3>
            <span class="text-xs font-mono text-sky-300">{{ $t('{count} 筆持倉', { count: (pf.positions_list || []).length }) }}</span>
          </div>
          <div v-if="(pf.positions_list || []).length" class="space-y-2 max-h-44 overflow-y-auto">
            <div v-for="pos in pf.positions_list" :key="pos.inst_id"
              class="bg-slate-900/90 border border-slate-800 rounded-xl p-3 flex items-center justify-between gap-2 text-xs">
              <div>
                <div class="font-bold text-white font-mono">{{ pos.inst_id }} <span class="text-slate-400 font-normal">({{ Number(pos.qty).toFixed(5) }})</span></div>
                <div class="text-[11px] font-mono text-slate-400">
                  {{ $t('成本 ${entry} · 現價 ${mark}', { entry: formatPrice(pos.avg_entry_px), mark: formatPrice(pos.mark_px) }) }}
                </div>
                <div class="text-[10px] font-mono text-rose-300">
                  {{ $t('🛡️ 強制止損 ${sl} · 🎯 止盈 ${tp}', { sl: formatPrice(pos.stop_loss_px), tp: formatPrice(pos.take_profit_px) }) }}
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
          <div v-else class="py-12 text-center text-xs text-slate-500">{{ $t('目前 100% 持有 USDT 安全空倉中') }}</div>
        </div>
      </div>

      <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
        <h3 class="text-sm font-bold text-white">{{ $t('📜 最近模擬委託、影子帳本與風控審核明細') }}</h3>
        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="text-[11px] text-slate-400 border-b border-slate-800">
              <tr>
                <th class="py-2 pr-3">{{ $t('時間') }}</th>
                <th class="py-2 pr-3">{{ $t('角色 / 模式') }}</th>
                <th class="py-2 pr-3">{{ $t('交易對') }}</th>
                <th class="py-2 pr-3">{{ $t('方向') }}</th>
                <th class="py-2 pr-3">{{ $t('成交價') }}</th>
                <th class="py-2 pr-3">{{ $t('金額 (USDT)') }}</th>
                <th class="py-2 pr-3">{{ $t('狀態') }}</th>
                <th class="py-2">{{ $t('風控與策略原因') }}</th>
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
                    {{ o.status === 'filled' ? $t('已成交') : $t('風控拒單') }}
                  </span>
                </td>
                <td class="py-2 text-slate-400 font-sans max-w-md truncate" :title="o.reason">{{ $td(o.reason) }}</td>
              </tr>
              <tr v-if="!(overview.orders || []).length">
                <td colspan="8" class="py-8 text-center text-slate-500 font-sans">{{ $t('尚無模擬委託紀錄，您可點擊上方「🧪 模擬買 $200」立即驗證硬風控防火牆與強制止損流程。') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <!-- ================================================================ -->
    <!-- TAB 3：🧠 AI 學習與回測                                           -->
    <!-- ================================================================ -->
    <template v-else-if="quantTab === 'research'">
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
            <div class="text-[10px] rm-text-muted">{{ $t('最大連虧筆數') }}</div>
            <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ $t('{count} 筆', { count: instMetrics.max_consecutive_losses ?? 0 }) }}</div>
          </div>
          <div class="rm-inset px-3 py-2">
            <div class="text-[10px] rm-text-muted">{{ $t('累積手續費') }}</div>
            <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ instMetrics.total_fees_usdt ?? 0 }} U</div>
          </div>
        </div>
        <a :href="exportCsvUrl" class="px-3.5 py-2 rounded-lg text-xs font-medium rm-btn-ghost shrink-0 transition">
          {{ $t('匯出 CSV 對帳單 ↓') }}
        </a>
      </div>

      <div class="bg-rack-panel border border-indigo-500/30 rounded-2xl p-4 sm:p-5 space-y-4">
        <div class="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div>
            <h3 class="text-sm sm:text-base font-bold text-indigo-200">{{ $t('🧠 自我學習模型擂台 (Champion vs. Challenger 影子考場)') }}</h3>
            <p class="text-xs text-slate-400">
              {{ $t('Jetson AGX Xavier 執行 Purged Walk-Forward + GBDT 學習；新模型僅跑虛擬影子帳本，考核達標後由您一鍵確認晉升，杜絕 AI 學歪傷及本金。') }}
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <button @click="triggerTraining" :disabled="training.running || busy"
              class="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold transition shadow">
              {{ training.running ? $t('⏳ Xavier 訓練學習中...') : $t('🚀 在 Jetson Xavier 啟動自我學習') }}
            </button>
            <button @click="rollbackModel" :disabled="busy"
              class="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
              {{ $t('⏪ 一鍵回滾上版模型') }}
            </button>
          </div>
        </div>

        <div v-if="training.status !== 'idle'" class="p-3 rounded-xl border text-xs space-y-1"
          :class="training.status === 'failed' ? 'bg-rose-950/50 border-rose-500/40 text-rose-200' : (training.running ? 'bg-indigo-950/50 border-indigo-500/40 text-indigo-200' : 'bg-emerald-950/40 border-emerald-500/30 text-emerald-200')">
          <div class="font-semibold flex items-center justify-between">
            <span>{{ $td(training.message) }}</span>
            <span class="font-mono text-[11px] opacity-80">{{ $t('節點: {id}', { id: training.node_id }) }}</span>
          </div>
          <pre v-if="training.logs" class="text-[10px] font-mono text-slate-300 bg-slate-950/70 p-2 rounded-lg overflow-x-auto max-h-28">{{ training.logs }}</pre>
        </div>

        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div class="bg-slate-900/90 border border-emerald-500/35 rounded-xl p-4 space-y-2.5">
            <div class="flex items-center justify-between">
              <span class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 text-xs font-bold">{{ $t('🏆 現役 Champion') }}</span>
              <span class="text-[11px] font-mono text-slate-400">{{ arena.champion?.model_id || 'baseline_v1_0_0' }}</span>
            </div>
            <div class="text-xs text-slate-300">{{ $td(arena.champion?.notes) || $t('內建多狀態安全基線策略') }}</div>
            <div class="grid grid-cols-3 gap-2 text-center">
              <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                <div class="text-[10px] text-slate-400">{{ $t('模擬報酬') }}</div>
                <div class="text-sm font-bold font-mono text-emerald-300">{{ pf.total_return_pct ?? 0 }}%</div>
              </div>
              <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                <div class="text-[10px] text-slate-400">{{ $t('OOS 夏普') }}</div>
                <div class="text-sm font-bold font-mono text-sky-300">{{ arena.champion?.backtest_metrics?.oos_sharpe ?? '--' }}</div>
              </div>
              <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                <div class="text-[10px] text-slate-400">{{ $t('實測回撤') }}</div>
                <div class="text-sm font-bold font-mono text-amber-300">-{{ pf.drawdown_pct ?? 0 }}%</div>
              </div>
            </div>
            <div class="text-[10px] font-mono text-slate-500 truncate">SHA256: {{ arena.champion?.sha256 || '--' }}</div>
          </div>

          <div class="bg-slate-900/90 border border-indigo-500/35 rounded-xl p-4 space-y-2.5">
            <div class="flex items-center justify-between">
              <span class="px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 border border-indigo-500/40 text-xs font-bold">{{ $t('🧪 影子挑戰者 Challenger') }}</span>
              <span class="text-[11px] font-mono text-slate-400">{{ arena.challenger?.model_id || $t('尚無候選模型') }}</span>
            </div>

            <template v-if="arena.has_challenger">
              <div class="text-xs text-slate-300">{{ $td(arena.challenger?.notes) }}</div>
              <div class="grid grid-cols-3 gap-2 text-center">
                <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                  <div class="text-[10px] text-slate-400">{{ $t('影子報酬') }}</div>
                  <div class="text-sm font-bold font-mono text-indigo-300">{{ arena.challenger_shadow?.total_return_pct ?? 0 }}%</div>
                </div>
                <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                  <div class="text-[10px] text-slate-400">{{ $t('OOS 夏普') }}</div>
                  <div class="text-sm font-bold font-mono text-sky-300">{{ arena.challenger?.backtest_metrics?.oos_sharpe ?? '--' }}</div>
                </div>
                <div class="bg-slate-950/80 rounded-lg p-2 border border-slate-800">
                  <div class="text-[10px] text-slate-400">{{ $t('OOS 回撤') }}</div>
                  <div class="text-sm font-bold font-mono text-amber-300">-{{ arena.challenger?.backtest_metrics?.oos_max_dd_pct ?? 0 }}%</div>
                </div>
              </div>
              <div class="flex items-center justify-between gap-2 pt-1">
                <span class="text-[11px] text-slate-400">{{ $td(arena.promotion_note) }}</span>
                <button @click="promoteChallenger(!arena.promotion_ready)" :disabled="busy"
                  class="shrink-0 px-3 py-1.5 rounded-lg text-xs font-bold transition"
                  :class="arena.promotion_ready ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'bg-slate-800 hover:bg-indigo-600 text-slate-200'">
                  {{ arena.promotion_ready ? $t('✅ 達標！確認晉升') : $t('手動強制晉升') }}
                </button>
              </div>
            </template>
            <div v-else class="py-5 text-center text-xs text-slate-400">
              {{ $t('尚未有挑戰者進入影子考場。點擊右上方「🚀 在 Jetson Xavier 啟動自我學習」即可自動抓取 OKX 歷史 K 線並訓練新模型。') }}
            </div>
          </div>
        </div>
      </div>

      <div class="bg-rack-panel border border-sky-500/30 rounded-2xl p-4 sm:p-5 space-y-3.5">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-bold text-sky-200">{{ $t('⏰ 每週自動喚醒 Jetson Xavier 自我學習排程') }}</h3>
            <p class="text-[11px] text-slate-400">{{ $t('休眠中自動發送 WoL + GPIO 喚醒訓練，完畢後自動送回夜間省電') }}</p>
          </div>
          <label class="inline-flex items-center gap-1.5 text-xs font-semibold cursor-pointer">
            <input type="checkbox" v-model="schedForm.weekly_train_enabled" class="accent-sky-500 w-4 h-4" />
            <span :class="schedForm.weekly_train_enabled ? 'text-emerald-300' : 'text-slate-400'">
              {{ schedForm.weekly_train_enabled ? $t('已啟用') : $t('已關閉') }}
            </span>
          </label>
        </div>

        <div class="grid grid-cols-3 gap-2.5 text-xs">
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('執行週期') }}</span>
            <select v-model.number="schedForm.weekly_train_weekday" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-2 text-slate-200 outline-none">
              <option :value="6">{{ $t('每週日') }}</option>
              <option :value="5">{{ $t('每週六') }}</option>
              <option :value="0">{{ $t('每週一') }}</option>
              <option :value="2">{{ $t('每週三') }}</option>
              <option :value="4">{{ $t('每週五') }}</option>
              <option :value="-1">{{ $t('每天凌晨') }}</option>
            </select>
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('執行時間') }}</span>
            <input v-model="schedForm.weekly_train_time" type="time"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('歷史 K 線數') }}</span>
            <select v-model.number="schedForm.weekly_train_bars" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2 py-2 text-slate-200 outline-none font-mono">
              <option :value="300">{{ $t('300 根 (~3天)') }}</option>
              <option :value="400">{{ $t('400 根 (~4天)') }}</option>
              <option :value="600">{{ $t('600 根 (~6天)') }}</option>
              <option :value="900">{{ $t('900 根 (~9天)') }}</option>
            </select>
          </label>
        </div>

        <div class="space-y-1.5 text-xs text-slate-300 bg-slate-900/70 border border-slate-800 rounded-xl p-3">
          <label class="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" v-model="schedForm.auto_wake_xavier" class="accent-amber-400 w-3.5 h-3.5" />
            <span>{{ $t('☀️ 排程啟動前若 Jetson Xavier 處於休眠，自動透過 WoL + GPIO 喚醒') }}</span>
          </label>
          <label class="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" v-model="schedForm.auto_sleep_xavier_after" class="accent-indigo-400 w-3.5 h-3.5" />
            <span>{{ $t('🌙 自我學習完畢並推送模型後，自動將 Xavier 送回夜間休眠省電') }}</span>
          </label>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
          <span class="text-[11px] font-mono text-slate-400">
            {{ $t('上次排程訓練：{date}', { date: overview.schedules?.last_scheduled_train_date || $t('尚未執行 (等待排程)') }) }}
          </span>
          <button @click="saveSchedules" :disabled="busy"
            class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
            {{ $t('💾 儲存排程與日報設定') }}
          </button>
        </div>
      </div>

      <QuantBacktestCard @toast="(m, tp) => emit('toast', m, tp)" />
    </template>

    <!-- ================================================================ -->
    <!-- TAB 4：⚙️ API、風控與安全鎖                                        -->
    <!-- ================================================================ -->
    <template v-else-if="quantTab === 'settings'">
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
          <div class="flex items-center justify-between gap-2 flex-wrap">
            <h3 class="text-sm font-bold text-white">{{ $t('🔐 OKX API 加密設定 & 硬風控紅線') }}</h3>
            <div class="flex items-center gap-2">
              <span v-if="settingsDirty" class="text-[10px] font-semibold text-amber-300 animate-pulse">{{ $t('● 有未儲存變更') }}</span>
              <span class="text-[10px] px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">{{ $t('AES-GCM 密文儲存') }}</span>
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
            <label class="space-y-1">
              <span class="text-slate-400">{{ $t('執行環境隔離模式') }}</span>
              <select v-model="form.execution_mode" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none">
                <option value="paper">{{ $t('🧪 本地即時紙上模擬 (免 API Key)') }}</option>
                <option value="okx_demo">{{ $t('🧪 OKX 官方模擬盤 (x-simulated-trading: 1)') }}</option>
                <option value="live" :disabled="!overview.live_unlock?.eligible">
                  {{ overview.live_unlock?.eligible ? $t('🔓 OKX 實盤模式 (5 道門檻已解鎖 · 僅現貨 1x)') : $t('🔒 實盤模式 (未達 5 道安全門檻，物理鎖定)') }}
                </option>
              </select>
            </label>
            <label class="space-y-1">
              <span class="text-slate-400">{{ $t('單筆最高下單上限 (% 淨值，天花板 15%)') }}</span>
              <input v-model.number="form.max_single_pct" type="number" step="0.5" min="1" max="15"
                class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
            </label>
            <label class="space-y-1">
              <span class="text-slate-400">{{ $t('日內虧損自動熔斷線 (%，天花板 5%)') }}</span>
              <input v-model.number="form.max_daily_loss_pct" type="number" step="0.5" min="0.5" max="5"
                class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
            </label>
            <label class="space-y-1">
              <span class="text-slate-400">{{ $t('最大回撤鎖死紅線 (%，天花板 15%)') }}</span>
              <input v-model.number="form.max_dd_pct" type="number" step="0.5" min="2" max="15"
                class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
            </label>
          </div>

          <div class="pt-2 border-t border-slate-800 space-y-2 text-xs">
            <div class="text-slate-300 font-semibold">{{ $t('OKX API 憑證（支援實盤唯讀與模擬盤，嚴禁開啟提幣權限）') }}</div>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input v-model="form.api_key" type="password" placeholder="OKX API Key" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
              <input v-model="form.secret_key" type="password" placeholder="Secret Key" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
              <input v-model="form.passphrase" type="password" placeholder="Passphrase" class="bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none" />
            </div>

            <!-- 方案 3: OKX 專用固定出口 Proxy（僅影響 OKX API，徹底解決家用浮動 IP 漂移） -->
            <div class="pt-2 border-t border-slate-800/80 space-y-2">
              <div class="flex items-center justify-between gap-2 flex-wrap">
                <span class="text-slate-300 font-semibold">{{ $t('🌐 OKX 專用固定出口 Proxy（選配 · 徹底解決浮動 IP 漂移）') }}</span>
                <span class="text-[10px] font-mono px-2 py-0.5 rounded border"
                  :class="overview.proxy_configured ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' : 'bg-slate-900 text-slate-400 border-slate-700'">
                  {{ overview.proxy_configured ? $t('✓ 固定出口 Proxy 啟用中') : $t('目前直連家用網路') }}
                </span>
              </div>
              <div class="flex flex-col sm:flex-row gap-2">
                <input v-model="form.proxy_url" type="text" autocomplete="off"
                  :placeholder="$t('socks5h://user:pass@固定IP主機:1080 或 http://...（留空為直連）')"
                  class="flex-1 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono text-[11px]" />
                <button @click="testEgressIp" :disabled="egressBusy || busy"
                  class="px-3 py-2 rounded-lg bg-indigo-600/80 hover:bg-indigo-500 disabled:opacity-50 text-white font-semibold transition shrink-0">
                  {{ egressBusy ? $t('⏳ 偵測中...') : $t('🔍 測試目前出口 IP') }}
                </button>
              </div>
              <p class="text-[11px] text-slate-400">
                {{ $t('僅 OKX API 流量經由此代理（支援 socks5 / socks5h / http / https），不影響全屋網路；帳密同樣以 AES-GCM 加密儲存。') }}
              </p>
              <div v-if="egressResult"
                class="px-3 py-2 rounded-lg bg-slate-950/85 border border-sky-500/35 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <div class="font-mono text-slate-200">
                  {{ $t('實際出口 IP：') }}
                  <strong class="text-sky-300">{{ egressResult.ip }}</strong>
                  <span class="text-slate-400 ml-2">
                    ({{ egressResult.via_proxy ? $t('經由固定出口 Proxy') : $t('直連') }} · {{ egressResult.latency_ms }} ms)
                  </span>
                </div>
                <button @click="copyDetectedIp(egressResult.ip)"
                  class="px-2.5 py-1 rounded bg-sky-600/30 hover:bg-sky-600/50 text-sky-200 font-semibold transition">
                  {{ $t('📋 複製此 IP 貼入 OKX 白名單') }}
                </button>
              </div>
            </div>

            <div class="flex flex-wrap items-center gap-2 pt-1">
              <button @click="saveSettings" :disabled="busy"
                class="px-4 py-2 rounded-lg text-white font-semibold transition"
                :class="settingsDirty ? 'bg-amber-500 hover:bg-amber-400 text-slate-950 ring-2 ring-amber-400/40' : 'bg-sky-600 hover:bg-sky-500'">
                {{ $t('💾 加密儲存設定') }}
              </button>
              <button @click="testOkxDemo" :disabled="busy" class="px-3.5 py-2 rounded-lg bg-emerald-700/80 hover:bg-emerald-600 text-white font-semibold transition">
                {{ $t('🛡️ 測試連線與權限安檢') }}
              </button>
              <button @click="resetPaper" :disabled="busy" class="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition">
                {{ $t('🔄 重置 $10,000 模擬本金') }}
              </button>
            </div>
          </div>
        </div>

        <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3.5">
          <div class="flex items-center justify-between">
            <h3 class="text-sm font-bold text-white">{{ $t('🔒 實盤解鎖 5 道物理安全門檻') }}</h3>
            <span class="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-amber-300">
              {{ overview.live_unlock?.eligible ? $t('全數達標') : $t('物理鎖定保護中') }}
            </span>
          </div>
          <div class="space-y-1.5">
            <div v-for="chk in (overview.live_unlock?.checks || [])" :key="chk.id"
              class="flex items-center justify-between text-xs px-3 py-1.5 rounded-lg bg-slate-900/80 border border-slate-800">
              <span class="text-slate-300">{{ $td(chk.label) }}</span>
              <span class="font-bold font-mono" :class="chk.passed ? 'text-emerald-400' : 'text-slate-500'">
                {{ chk.passed ? $t('✓ 通過') : $t('🔒 未達標') }}
              </span>
            </div>
          </div>

          <div class="pt-2 border-t border-slate-800 space-y-1.5">
            <div class="text-xs font-semibold text-slate-300">{{ $t('🛡️ 風控防火牆最近審計紀錄') }}</div>
            <div class="space-y-1 max-h-40 overflow-y-auto text-[11px]">
              <div v-for="ev in (overview.risk_events || []).slice(0, 12)" :key="ev.id"
                class="px-2.5 py-1.5 rounded bg-slate-950/70 border border-slate-800/80 flex items-start justify-between gap-2">
                <span :class="ev.severity === 'critical' ? 'text-rose-300' : (ev.severity === 'warning' ? 'text-amber-300' : 'text-sky-300')">
                  {{ $td(ev.detail) }}
                </span>
                <span class="font-mono text-[10px] text-slate-500 shrink-0">{{ formatTime(ev.ts) }}</span>
              </div>
              <div v-if="!(overview.risk_events || []).length" class="text-slate-500 text-center py-3">{{ $t('尚無異常風控攔截事件') }}</div>
            </div>
          </div>
        </div>
      </div>
    </template>

    <div class="rm-inset px-4 py-3 text-[11px] rm-text-muted leading-relaxed">
      <strong class="rm-text-secondary">{{ $t('金融與模擬交易風險聲明：') }}</strong>
      {{ $t('本量化模組僅供個人技術研究、演算法學習與模擬盤（Paper / OKX Demo）演練用途，不構成任何投資建議、財務顧問或收益保證。歷史回測與模擬績效不代表未來真實市場表現，任何交易損益與法規責任均由使用者自行承擔。') }}
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch, getAuthToken } from '../api'
import { useI18n } from '../i18n'
import QuantBacktestCard from '../components/QuantBacktestCard.vue'
import LocalModelSelect from '../components/LocalModelSelect.vue'
import ArbitrageGridCard from '../components/ArbitrageGridCard.vue'

const { t, locale } = useI18n()
const emit = defineEmits(['toast', 'navigate'])

const overview = ref({})
const busy = ref(false)
const digestBusy = ref(false)
const selectedDigestIdx = ref(0)
const showPaperKpi = ref(localStorage.getItem('rm_quant_show_paper_kpi') === '1')
function togglePaperKpi() {
  showPaperKpi.value = !showPaperKpi.value
  try { localStorage.setItem('rm_quant_show_paper_kpi', showPaperKpi.value ? '1' : '0') } catch {}
}

const VALID_TABS = new Set(['account', 'trading', 'research', 'settings'])
function resolveInitialQuantTab() {
  try {
    const rawHash = (window.location.hash || '').replace(/^#/, '')
    const parts = rawHash.split('/')
    if (parts[0] === 'quant' && VALID_TABS.has(parts[1])) return parts[1]
    const saved = localStorage.getItem('rm_quant_tab')
    if (saved && VALID_TABS.has(saved)) return saved
  } catch {}
  return 'account'
}
const quantTab = ref(resolveInitialQuantTab())
function setQuantTab(id) {
  if (!VALID_TABS.has(id)) return
  quantTab.value = id
  try {
    localStorage.setItem('rm_quant_tab', id)
    if (window.location.hash !== `#quant/${id}`) {
      window.history.replaceState(null, '', `#quant/${id}`)
    }
  } catch {}
}
const quantTabs = computed(() => [
  { id: 'account', label: '🏦 帳戶與今日復盤', badge: overview.value?.okx_account ? `$${formatNum(overview.value.okx_account.total_eq_usd)}` : '' },
  { id: 'trading', label: '📈 行情、持倉與紀錄', badge: (pf.value?.positions_list?.length || 0) ? String(pf.value.positions_list.length) : '' },
  { id: 'research', label: '🧠 AI 學習與回測', badge: '' },
  { id: 'settings', label: '⚙️ API、風控與安全鎖', badge: overview.value?.live_unlock?.eligible ? '5/5' : '' },
])
let pollTimer = null

const todayIsoStr = computed(() => {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
})

const hasTodayDigest = computed(() => {
  const list = overview.value.digests || []
  return list.some(d => d.date_str === todayIsoStr.value)
})

function parseInlineMarkdown(line) {
  const segs = []
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g
  let last = 0
  let m
  while ((m = re.exec(line)) !== null) {
    if (m.index > last) segs.push({ text: line.slice(last, m.index) })
    const tok = m[0]
    if (tok.startsWith('**') && tok.endsWith('**')) {
      segs.push({ text: tok.slice(2, -2), bold: true })
    } else if (tok.startsWith('`') && tok.endsWith('`')) {
      segs.push({ text: tok.slice(1, -1), code: true })
    }
    last = m.index + tok.length
  }
  if (last < line.length) segs.push({ text: line.slice(last) })
  return segs.length ? segs : [{ text: line }]
}

const parsedDigestBlocks = computed(() => {
  const md = activeDigest.value?.summary_md || ''
  if (!md) return []
  const out = []
  for (const raw of md.split(/\r?\n/)) {
    const trimmed = raw.trim()
    if (!trimmed) continue
    if (/^-{3,}$/.test(trimmed)) {
      out.push({ type: 'hr' })
      continue
    }
    const hm = trimmed.match(/^#{1,4}\s+(.*)$/)
    if (hm) {
      out.push({ type: 'heading', text: hm[1].replace(/\*\*/g, '').replace(/`/g, '').trim() })
      continue
    }
    const bm = raw.match(/^(\s*)[-*•]\s+(.*)$/)
    if (bm) {
      out.push({ type: 'bullet', indent: bm[1].length >= 2, segments: parseInlineMarkdown(bm[2].trim()) })
      continue
    }
    out.push({ type: 'p', segments: parseInlineMarkdown(trimmed) })
  }
  return out
})

const digestSummaryStrip = computed(() => {
  const okx = activeDigest.value?.metrics?.okx_exchange || overview.value?.okx_account
  if (!okx) return null
  const bals = Array.isArray(okx.balances) ? okx.balances : []
  const top = bals.find(b => !['USDT', 'USDC', 'USDG'].includes(String(b.ccy || '').toUpperCase())) || bals[0]
  return {
    fills: Number(okx.fills_24h_count ?? 0),
    bills: Number(okx.bills_24h_count ?? 0),
    open: Number(okx.open_orders_count ?? 0),
    verdict: okx.verdict || '持平',
    deltaUsd: Number(okx.daily_delta_usd ?? 0),
    deltaPct: Number(okx.daily_delta_pct ?? 0),
    totalEq: Number(okx.total_eq_usd ?? 0),
    topCcy: top ? top.ccy : '',
    topPct: top && top.share_pct !== undefined ? top.share_pct : '',
  }
})

const formBaseline = ref('')
const schedBaseline = ref('')
const settingsDirty = computed(() => Boolean(formBaseline.value) && JSON.stringify(form) !== formBaseline.value)
const schedDirty = computed(() => Boolean(schedBaseline.value) && JSON.stringify(schedForm) !== schedBaseline.value)

const okxSyncErrorInfo = computed(() => {
  if (overview.value?.okx_sync_error) return overview.value.okx_sync_error
  const le = overview.value?.last_error || ''
  if (!le) return null
  const mIp = le.match(/Your IP\s+([0-9a-fA-F.:]+)/)
  return {
    code: le.includes('50110') ? '50110' : '',
    message: le,
    detected_ip: mIp ? mIp[1] : '',
    is_ip_whitelist: le.includes('50110') || le.includes('IP whitelist') || Boolean(mIp),
  }
})

const okxSyncAgeInfo = computed(() => {
  const ts = Number(overview.value?.okx_account?.updated_ts || 0)
  if (!ts) return null
  const mins = Math.max(0, Math.floor((Date.now() / 1000 - ts) / 60))
  const stale = Boolean(okxSyncErrorInfo.value) || mins >= 30
  let label = ''
  if (mins < 1) label = t('剛剛')
  else if (mins < 60) label = t('{m} 分鐘前', { m: mins })
  else {
    const hrs = Math.floor(mins / 60)
    label = t('{h} 小時前', { h: hrs })
  }
  return { mins, stale, label }
})

async function copyDetectedIp(ip) {
  try {
    await navigator.clipboard.writeText(ip)
    emit('toast', t('📋 已複製新對外 IP：{ip}，請貼至 OKX API 白名單！', { ip }))
  } catch {
    emit('toast', ip)
  }
}

const form = reactive({
  execution_mode: 'paper',
  max_single_pct: 5.0,
  max_daily_loss_pct: 3.0,
  max_dd_pct: 8.0,
  api_key: '',
  secret_key: '',
  passphrase: '',
  proxy_url: ''
})
const egressBusy = ref(false)
const egressResult = ref(null)

const schedForm = reactive({
  weekly_train_enabled: true,
  weekly_train_weekday: 6,
  weekly_train_time: '03:00',
  weekly_train_bars: 400,
  auto_wake_xavier: true,
  auto_sleep_xavier_after: true,
  daily_digest_enabled: true,
  daily_digest_time: '21:30',
  digest_model: ''
})

const activeDigest = computed(() => {
  const list = overview.value.digests || []
  return list[selectedDigestIdx.value] || list[0] || null
})

const pf = computed(() => overview.value.portfolio || {})
const instMetrics = computed(() => overview.value.institutional_metrics || {})
const exportCsvUrl = computed(() => `/api/quant/export.csv`)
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
  if (r === 'trend_up') return t('📈 順勢多頭')
  if (r === 'trend_down') return t('📉 趨勢轉弱')
  if (r === 'high_vol_crash') return t('🚨 極端防禦空倉')
  return t('↔️ 區間震盪')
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
  return new Date(ts * 1000).toLocaleTimeString(locale.value || 'zh-TW', { hour12: false })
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
  if (!form.proxy_url && data?.proxy_masked) form.proxy_url = data.proxy_masked
  const sc = data?.schedules || {}
  if (sc.weekly_train_enabled !== undefined) schedForm.weekly_train_enabled = Boolean(sc.weekly_train_enabled)
  if (sc.weekly_train_weekday !== undefined) schedForm.weekly_train_weekday = Number(sc.weekly_train_weekday)
  if (sc.weekly_train_time) schedForm.weekly_train_time = sc.weekly_train_time
  if (sc.weekly_train_bars) schedForm.weekly_train_bars = Number(sc.weekly_train_bars)
  if (sc.auto_wake_xavier !== undefined) schedForm.auto_wake_xavier = Boolean(sc.auto_wake_xavier)
  if (sc.auto_sleep_xavier_after !== undefined) schedForm.auto_sleep_xavier_after = Boolean(sc.auto_sleep_xavier_after)
  if (sc.daily_digest_enabled !== undefined) schedForm.daily_digest_enabled = Boolean(sc.daily_digest_enabled)
  if (sc.daily_digest_time) schedForm.daily_digest_time = sc.daily_digest_time
  if (sc.digest_model !== undefined) schedForm.digest_model = (sc.digest_model === 'qwen2.5:1.5b' ? '' : (sc.digest_model || ''))
  formBaseline.value = JSON.stringify(form)
  schedBaseline.value = JSON.stringify(schedForm)
}

async function saveSchedules() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/schedules', {
      method: 'POST',
      body: { ...schedForm }
    })
    overview.value = res.overview || overview.value
    schedBaseline.value = JSON.stringify(schedForm)
    emit('toast', t('✓ 已儲存每週 Xavier 自動喚醒訓練與每日覆盤日報排程'))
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
    const eng = res.digest?.engine === 'openclaw_ollama' ? `AI (${res.digest.model_name})` : t('休眠保底模板')
    emit('toast', t('✓ 已透過 {eng} 生成今日量化覆盤日報並記錄！', { eng }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    digestBusy.value = false
  }
}

async function copyDigestForOpenClaw() {
  if (!activeDigest.value) return
  try {
    await navigator.clipboard.writeText(`${activeDigest.value.summary_md}`)
    emit('toast', t('📋 已複製覆盤日報，請直接貼入 OpenClaw 對話框深度追問！'))
  } catch {
    emit('toast', t('已備妥覆盤內容，可開啟 OpenClaw 視窗進行討論'))
  }
}

async function openClawInWorkspace() {
  if (activeDigest.value) await copyDigestForOpenClaw()
  emit('navigate', 'openclaw')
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
    emit('toast', t('✓ 已同步 OKX 最新行情並完成策略與風控掃描'))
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
    emit('toast', overview.value.auto_trade ? t('已開啟自動模擬策略執行') : t('已暫停自動模擬策略'))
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
      emit('toast', side === 'buy' ? t('✓ 模擬買入 {inst} 已通過風控並成交', { inst: instId }) : t('✓ 模擬平倉 {inst} 已通過風控並成交', { inst: instId }))
    } else {
      emit('toast', t('🛡️ 風控防火牆攔截：{reasons}', { reasons: (res.order?.reasons || []).join('; ') }), 'error')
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
      body: { close_positions: true, reason: 'Manual emergency kill-switch triggered from console' }
    })
    overview.value = res.overview || overview.value
    emit('toast', t('🛑 緊急急停已啟動！已鎖死交易引擎並平倉所有模擬部位'), 'error')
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
    emit('toast', t('🔓 已手動解除急停與熔斷鎖定'))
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
    emit('toast', t('🚀 已派發自我學習任務至 Jetson AGX Xavier，完成後自動進入影子考場'))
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
    emit('toast', t('🏆 模型 {id} 已正式晉升為現役 Champion！', { id: res.model_id }))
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
    emit('toast', t('⏪ 已安全回滾至穩定模型 {id}', { id: res.model_id }))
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
        proxy_url: form.proxy_url,
        risk_config: {
          max_single_order_pct: form.max_single_pct / 100,
          max_daily_loss_pct: form.max_daily_loss_pct / 100,
          max_drawdown_pct: form.max_dd_pct / 100
        }
      }
    })
    if (overview.value?.proxy_masked) form.proxy_url = overview.value.proxy_masked
    formBaseline.value = JSON.stringify(form)
    emit('toast', t('✓ 已透過 AES-GCM 加密儲存 OKX 設定與風控紅線'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function testEgressIp() {
  egressBusy.value = true
  try {
    const res = await apiFetch('/api/quant/egress-ip', {
      method: 'POST',
      body: { proxy_url: form.proxy_url }
    })
    egressResult.value = res
    emit('toast', t('✓ 偵測完成：出口 IP 為 {ip}（{mode}）', { ip: res.ip, mode: res.via_proxy ? t('經由固定出口 Proxy') : t('直連') }))
  } catch (e) {
    egressResult.value = null
    emit('toast', e.message, 'error')
  } finally {
    egressBusy.value = false
  }
}

async function refreshOkxAccount() {
  busy.value = true
  try {
    const res = await apiFetch('/api/quant/okx-account/refresh', { method: 'POST' })
    const eq = res?.okx_account?.total_eq_usd ?? 0
    const fills = res?.okx_account?.fills_24h_count ?? 0
    emit('toast', t('✓ OKX 帳戶已更新：總資產 ${eq} USD · 近 24h 成交 {fills} 筆', { eq, fills }))
    await fetchOverview()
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
    emit('toast', t('✓ OKX 模擬盤連線與權限安檢通過！模擬餘額約 ${eq} USD', { eq: res.total_eq_usd }))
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
    emit('toast', t('✓ 已重置模擬帳本本金為 10,000 USDT'))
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
