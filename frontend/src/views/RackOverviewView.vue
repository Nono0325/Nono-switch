<template>
  <div class="space-y-10">
    <!-- 編輯風頁首：系統標題、資料更新時間、核心篩選器（零招呼廢話） -->
    <div class="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
      <div class="space-y-1.5">
        <div class="flex items-center gap-2.5 text-[11px] font-mono tabular-nums rm-text-muted">
          <span class="uppercase tracking-[0.14em]">Cluster Overview</span>
          <span v-if="lastRefresh">·</span>
          <span v-if="lastRefresh">{{ $t('最後更新 {time}', { time: lastRefresh }) }}</span>
        </div>
        <h1 class="text-2xl font-semibold tracking-tight rm-text leading-tight">{{ $t('機架與專案總覽') }}</h1>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <div class="inline-flex items-center p-0.5 rounded-md border border-rack-border bg-rack-panel">
          <button @click="selectedRack = 'all'"
            class="px-3 py-1 rounded text-xs font-medium tabular-nums transition-colors duration-150"
            :class="selectedRack === 'all' ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)]' : 'rm-text-muted hover:rm-text'">
            {{ $t('全部 ({count})', { count: Object.keys(nodes || {}).length }) }}
          </button>
          <button v-for="r in racks" :key="r.id" @click="selectedRack = r.id"
            class="px-3 py-1 rounded text-xs font-medium transition-colors duration-150"
            :class="selectedRack === r.id ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)]' : 'rm-text-muted hover:rm-text'">
            {{ r.name }}
          </button>
        </div>

        <button @click="showAddRack = !showAddRack"
          class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
          <EditorialIcon name="plus" :size="13" />
          <span>{{ $t('新增機櫃') }}</span>
        </button>
      </div>
    </div>

    <div v-if="showAddRack" class="rm-card p-5 flex flex-wrap items-end gap-4">
      <div>
        <label class="block text-[11px] rm-text-muted mb-1.5">{{ $t('機櫃代碼') }}</label>
        <input v-model="newRack.id" class="rm-inset px-3 py-1.5 text-xs font-mono outline-none rm-text" placeholder="rack_lab2" />
      </div>
      <div>
        <label class="block text-[11px] rm-text-muted mb-1.5">{{ $t('機櫃名稱') }}</label>
        <input v-model="newRack.name" class="rm-inset px-3 py-1.5 text-xs outline-none rm-text" :placeholder="$t('二號 AI 推論櫃')" />
      </div>
      <div>
        <label class="block text-[11px] rm-text-muted mb-1.5">{{ $t('位置') }}</label>
        <input v-model="newRack.location" class="rm-inset px-3 py-1.5 text-xs outline-none rm-text" :placeholder="$t('實驗室 B')" />
      </div>
      <button @click="createRack" class="px-4 py-1.5 rounded-md text-xs font-medium rm-btn-primary">{{ $t('建立機櫃') }}</button>
    </div>

    <!-- 頂部 KPI 摘要區（GEMINI.md §2：無外框圓角大卡片，改用極細分隔線 + 大量留白 + tabular-nums） -->
    <section class="border-y border-rack-border grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-rack-border">
      <div class="py-5 pr-6 lg:pl-0 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium rm-text-muted">{{ $t('在線節點') }}</span>
          <span class="w-1.5 h-1.5 rounded-full" :class="onlineCount === totalNodeCount && totalNodeCount > 0 ? 'bg-emerald-600' : 'bg-amber-500'"></span>
        </div>
        <div class="text-2xl font-semibold tracking-tight font-mono tabular-nums rm-text">
          {{ onlineCount }} <span class="text-sm font-normal rm-text-muted">/ {{ totalNodeCount }}</span>
        </div>
        <div class="text-[11px] rm-text-muted leading-relaxed">{{ $t('實體運算與網路骨幹節點') }}</div>
      </div>

      <div class="py-5 px-0 lg:px-6 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium rm-text-muted">{{ $t('運行中專案與服務') }}</span>
          <span class="w-1.5 h-1.5 rounded-full" :class="computeQueue?.busy ? 'bg-blue-600' : 'bg-emerald-600'"></span>
        </div>
        <div class="text-2xl font-semibold tracking-tight font-mono tabular-nums rm-text">
          {{ workloads?.running_projects ?? 0 }} <span class="text-sm font-normal rm-text-muted">{{ $t('/ {total} 項', { total: workloads?.total_projects ?? 0 }) }}</span>
        </div>
        <div class="text-[11px] rm-text-muted truncate leading-relaxed">
          {{ computeQueue?.busy
            ? $t('{node} 執行中：{title}', { node: computeQueue.active_job?.node_label || primaryAiNodeLabel, title: computeQueue.active_job?.title || $t('AI 任務') })
            : $t('AI 算力佇列待命中（主力：{node}）', { node: primaryAiNodeLabel }) }}
        </div>
      </div>

      <div class="py-5 pr-6 lg:px-6 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium rm-text-muted">{{ $t('整櫃即時功耗') }}</span>
          <span class="rm-badge font-mono">
            {{ nightMode?.active ? $t('夜間省電') : $t('日間全速') }}
          </span>
        </div>
        <div class="text-2xl font-semibold tracking-tight font-mono tabular-nums rm-text">
          {{ energyLive?.total_watts ?? '--' }} <span class="text-sm font-normal rm-text-muted">W</span>
        </div>
        <div class="text-[11px] rm-text-muted leading-relaxed">
          {{ $t('策略：{label}', { label: strategyLabel }) }}
        </div>
      </div>

      <button type="button"
        @click="$emit('navigate', quantSummary?.kill_switch_active ? 'quant' : (activeAlertsCount > 0 ? 'energy' : 'netsec'))"
        class="text-left py-5 pl-0 lg:pl-6 space-y-1.5 hover:bg-[var(--rm-hover)] transition-colors duration-150">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[11px] font-medium rm-text-muted">{{ $t('安全與風控狀態') }}</span>
          <span class="w-1.5 h-1.5 rounded-full" :class="securityStatusDot"></span>
        </div>
        <div class="text-2xl font-semibold tracking-tight rm-text">
          {{ securityStatusLabel }}
        </div>
        <div class="text-[11px] rm-text-muted font-mono tabular-nums truncate leading-relaxed">
          <template v-if="quantSummary?.equity_usdt">
            {{ $t('模擬淨值 {eq} U ({sign}{pct}%)', { eq: Number(quantSummary.equity_usdt).toLocaleString(undefined, { maximumFractionDigits: 1 }), sign: quantSummary.total_return_pct >= 0 ? '+' : '', pct: quantSummary.total_return_pct ?? 0 }) }}
          </template>
          <template v-else>
            {{ $t('雙層防火牆與風控正常守護中') }}
          </template>
        </div>
      </button>
    </section>

    <!-- 快捷動作列（克制單色細線圖示 + 動詞標籤 + 雙碟健康狀態膠囊） -->
    <div class="flex flex-wrap items-center gap-2">
      <button @click="toggleQuickPcPool" :disabled="quickBusy"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium"
        :class="pcPoolNode?.compute_pool?.compute_pool_active ? 'rm-btn-primary' : 'rm-btn-ghost'">
        <EditorialIcon name="zap" :size="13" />
        <span>{{ pcPoolNode?.online ? (pcPoolNode?.compute_pool?.compute_pool_active ? $t('RTX 4070 已併入（點此釋放）') : $t('併入 RTX 4070 算力')) : $t('喚醒 RTX 4070 (WoL)') }}</span>
      </button>
      <button v-if="isTabEnabled('quant')" @click="$emit('navigate', 'quant')"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
        <EditorialIcon name="quant" :size="13" />
        <span>{{ $t('OKX 帳戶與今日復盤') }}</span>
      </button>
      <button v-if="isTabEnabled('courses')" @click="$emit('navigate', 'courses')"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
        <EditorialIcon name="courses" :size="13" />
        <span>{{ $t('課程講義秒查') }}</span>
      </button>
      <button v-if="isTabEnabled('femme_soule')" @click="$emit('navigate', 'femme_soule')"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
        <EditorialIcon name="femme_soule" :size="13" />
        <span>{{ $t('Femme Soule 陪聊機器人') }}</span>
      </button>
      <button v-if="isTabEnabled('tft')" @click="$emit('navigate', 'tft')"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
        <EditorialIcon name="tft" :size="13" />
        <span>{{ $t('2.8 吋實體螢幕') }}</span>
      </button>
      <button @click="$emit('navigate', 'store')"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
        <EditorialIcon name="store" :size="13" />
        <span>{{ $t('插件商店') }}</span>
      </button>
      <button @click="sendQuickBriefing" :disabled="quickBusy"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
        <EditorialIcon name="file-text" :size="13" />
        <span>{{ $t('發送綜合晨報') }}</span>
      </button>
      <!-- 雙碟容災健康狀態標籤（收斂膠囊標籤） -->
      <button v-if="storageHa?.boot_media" @click="$emit('navigate', 'settings')"
        class="ml-auto rm-badge transition-colors duration-150 cursor-pointer"
        :class="storageHa.boot_media === 'sd_failover' ? 'rm-badge-err' : 'rm-badge-ok'">
        <span class="w-1.5 h-1.5 rounded-full" :class="storageHa.boot_media === 'sd_failover' ? 'bg-rose-600' : 'bg-emerald-600'"></span>
        <span>{{ storageHa.boot_media === 'sd_failover' ? $t('備援 SD 運行中') : $t('NVMe SSD 正常') }}</span>
        <span v-if="storageHa.last_sync_iso" class="font-mono tabular-nums opacity-80 hidden sm:inline">
          {{ $t('· 鏡像 {time}', { time: String(storageHa.last_sync_iso).slice(11, 16) || storageHa.last_sync_iso }) }}
        </span>
      </button>
    </div>

    <!-- OKX 帳戶 10 秒晨檢直達列（極簡底線條） -->
    <section v-if="isTabEnabled('quant') && quantSummary?.okx_total_eq_usd != null"
      @click="$emit('navigate', 'quant')"
      class="rm-card px-5 py-3.5 hover:bg-[var(--rm-hover)] cursor-pointer transition-colors duration-150 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="flex flex-wrap items-center gap-3">
        <span class="inline-flex items-center gap-1.5 text-xs font-semibold rm-text">
          <EditorialIcon name="quant" :size="14" class="rm-text-secondary" />
          <span>{{ $t('OKX 今日晨檢') }}</span>
        </span>
        <span class="text-lg font-semibold font-mono tabular-nums rm-text">
          ${{ Number(quantSummary.okx_total_eq_usd || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }}
          <span class="text-[11px] font-normal rm-text-muted">USD</span>
        </span>
        <span v-if="quantSummary.okx_verdict" class="rm-badge font-mono tabular-nums"
          :class="(quantSummary.okx_daily_delta_usd || 0) > 0 ? 'rm-badge-ok' : ((quantSummary.okx_daily_delta_usd || 0) < 0 ? 'rm-badge-err' : '')">
          {{ $td(quantSummary.okx_verdict) }} {{ (quantSummary.okx_daily_delta_usd || 0) >= 0 ? '+' : '' }}${{ Number(quantSummary.okx_daily_delta_usd || 0).toFixed(2) }} ({{ (quantSummary.okx_daily_delta_pct || 0) >= 0 ? '+' : '' }}{{ Number(quantSummary.okx_daily_delta_pct || 0).toFixed(2) }}%)
        </span>
        <span class="text-[11px] font-mono tabular-nums rm-text-muted">
          {{ $t('24h 成交 {fills} 筆 · 掛單 {open} 筆', { fills: quantSummary.okx_fills_24h ?? 0, open: quantSummary.okx_open_orders ?? 0 }) }}
        </span>
      </div>
      <div class="flex items-center gap-2.5 shrink-0 flex-wrap">
        <span v-if="quantSummary?.okx_sync_error?.is_ip_whitelist" class="rm-badge rm-badge-err font-mono tabular-nums">
          <span class="w-1.5 h-1.5 rounded-full bg-rose-600"></span>
          <span>{{ $t('IP 變更 ({ip})', { ip: quantSummary.okx_sync_error.detected_ip || '50110' }) }}</span>
        </span>
        <span class="rm-badge font-mono tabular-nums"
          :class="isTodayDigestReady ? 'rm-badge-ok' : ''">
          {{ isTodayDigestReady ? $t('今日復盤已就緒 ({date})', { date: quantSummary.latest_digest_date }) : $t('尚未產出今日復盤') }}
        </span>
        <span class="text-xs font-medium rm-text inline-flex items-center gap-1">
          <span>{{ $t('查看完整復盤') }}</span>
          <EditorialIcon name="arrow-right" :size="13" />
        </span>
      </div>
    </section>

    <!-- 首頁動態插件 Widget 捷徑區（單色線條圖示，無 Emoji） -->
    <section v-if="(pluginWidgets || []).length" class="space-y-3">
      <div class="flex items-center justify-between pb-2 border-b border-rack-border">
        <span class="text-sm font-semibold tracking-tight rm-text">{{ $t('已啟用插件') }}</span>
        <button @click="$emit('navigate', 'store')" class="text-xs rm-text-secondary hover:rm-text inline-flex items-center gap-1 transition-colors duration-150">
          <span>{{ $t('管理插件商店') }}</span>
          <EditorialIcon name="arrow-right" :size="12" />
        </button>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        <button v-for="w in pluginWidgets" :key="w.id" @click="$emit('navigate', w.tab)"
          class="bg-rack-panel border border-rack-border rounded-md p-3.5 text-left hover:bg-[var(--rm-hover)] transition-colors duration-150 space-y-1.5 group">
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-medium rm-text truncate flex items-center gap-2">
              <EditorialIcon :name="w.tab || 'grid'" :size="14" class="rm-text-secondary" />
              <span class="truncate">{{ $td(w.title) }}</span>
            </span>
            <EditorialIcon name="arrow-right" :size="12" class="rm-text-muted group-hover:rm-text transition-colors duration-150" />
          </div>
          <div class="text-xs font-mono tabular-nums font-semibold rm-text truncate">{{ $td(w.value) }}</div>
          <div class="text-[11px] rm-text-muted truncate">{{ $td(w.sub) }}</div>
        </button>
      </div>
    </section>

    <!-- 全機櫃服務快速啟動器 -->
    <QuickAppLauncher :embed-config="embedConfig" :enabled-tabs="enabledTabs" @navigate="$emit('navigate', $event)" @toast="(m, tp) => $emit('toast', m, tp)" />

    <div v-if="pendingDevices?.length" class="rm-card p-5 border-l-2 border-l-emerald-600 space-y-3">
      <div class="flex items-center gap-2 text-xs font-medium rm-text">
        <span class="w-1.5 h-1.5 rounded-full bg-emerald-600"></span>
        <span>{{ $t('安全配對中心：偵測到 {count} 台待核准新節點', { count: pendingDevices.length }) }}</span>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div v-for="p in pendingDevices" :key="p.id" class="rm-inset p-3.5 flex items-center justify-between gap-3">
          <div class="min-w-0">
            <div class="text-xs font-semibold rm-text truncate">{{ p.name }} <span class="font-mono tabular-nums rm-text-muted">({{ p.ip }}:{{ p.port }})</span></div>
            <div class="text-[11px] rm-text-muted">{{ $t('類型 {type} · Agent v{ver}', { type: p.type, ver: p.agent_version || '2.0' }) }}</div>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button @click="$emit('approve-node', p.id)" class="px-3 py-1.5 rounded-md text-xs font-medium rm-btn-primary">{{ $t('核准') }}</button>
            <button @click="$emit('reject-node', p.id)" class="px-2.5 py-1.5 rounded-md text-xs rm-btn-ghost">{{ $t('忽略') }}</button>
          </div>
        </div>
      </div>
    </div>

    <section v-if="activeTasks.length" class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-rack-border">
        <div>
          <h2 class="text-sm font-semibold tracking-tight rm-text">{{ $t('全機櫃活躍專案與排程進度') }}</h2>
          <p class="text-xs rm-text-muted mt-0.5 leading-relaxed">{{ $t('即時追蹤各主機正在執行的核心專案與 Xavier 算力佇列，點擊任一項目直達工作台') }}</p>
        </div>
        <span v-if="computeQueue?.queued_count > 0" class="rm-badge font-mono tabular-nums">
          {{ $t('佇列等待中：{count} 項', { count: computeQueue.queued_count }) }}
        </span>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <button v-for="task in activeTasks" :key="task.id + '_' + task.node_id"
          @click="$emit('navigate', task.target_tab)"
          class="rm-card p-4 text-left hover:bg-[var(--rm-hover)] transition-colors duration-150 space-y-2.5 group">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="projectDotClass(task.status)"></span>
              <span class="text-xs font-semibold rm-text truncate">{{ $td(task.name) }}</span>
            </div>
            <span class="text-[11px] font-mono tabular-nums rm-text-secondary shrink-0">
              {{ task.progress_pct }}%
            </span>
          </div>

          <div class="w-full h-1 rounded-full bg-rack-border overflow-hidden">
            <div class="h-full rounded-full transition-all duration-150"
              :class="projectBarClass(task.status)"
              :style="{ width: Math.max(4, Math.min(100, task.progress_pct || 0)) + '%' }">
            </div>
          </div>

          <div class="flex items-center justify-between gap-2 text-[11px]">
            <span class="rm-text-muted truncate">{{ $td(task.detail) }}</span>
            <span class="font-mono rm-text-muted shrink-0 group-hover:rm-text inline-flex items-center gap-1 transition-colors duration-150">
              <span>{{ shortNodeName(task.node_name) }}</span>
              <EditorialIcon name="arrow-right" :size="11" />
            </span>
          </div>
        </button>
      </div>
    </section>

    <section class="space-y-4">
      <div class="flex items-center justify-between flex-wrap gap-2 pb-2 border-b border-rack-border">
        <div>
          <h2 class="text-sm font-semibold tracking-tight rm-text">{{ $t('運算與主控節點') }}</h2>
          <p class="text-xs rm-text-muted mt-0.5 leading-relaxed">{{ $t('每台機器即時負載、當前執行的專案進度與獨立睡眠策略') }}</p>
        </div>
        <div class="flex items-center gap-2.5">
          <div class="inline-flex items-center p-0.5 rounded-md border border-rack-border bg-rack-panel text-[11px]">
            <button @click="setCompactNodes(true)" class="px-2.5 py-1 rounded transition-colors duration-150 font-medium"
              :class="compactNodes ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)]' : 'rm-text-muted hover:rm-text'">
              {{ $t('精簡視圖') }}
            </button>
            <button @click="setCompactNodes(false)" class="px-2.5 py-1 rounded transition-colors duration-150 font-medium"
              :class="!compactNodes ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)]' : 'rm-text-muted hover:rm-text'">
              {{ $t('詳細視圖') }}
            </button>
          </div>
          <span class="text-xs font-mono tabular-nums rm-text-muted">{{ $t('{count} 台主機', { count: computeNodes.length }) }}</span>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2" :class="compactNodes ? 'gap-4' : 'gap-6'">
        <div v-for="node in computeNodes" :key="node.id"
          class="rm-card flex flex-col justify-between transition-colors duration-150"
          :class="isNodeExpanded(node.id) ? 'p-6 gap-6' : 'p-5 gap-4'">
          <div :class="isNodeExpanded(node.id) ? 'space-y-5' : 'space-y-3.5'">
            <div class="flex items-start justify-between gap-3">
              <div class="min-w-0 space-y-1">
                <div class="flex items-center gap-2">
                  <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="node.online ? 'bg-emerald-600' : 'bg-zinc-400'"></span>
                  <h3 class="text-sm font-semibold tracking-tight rm-text truncate">{{ node.name }}</h3>
                </div>
                <div class="flex items-center gap-2 text-xs font-mono tabular-nums rm-text-muted pl-3.5">
                  <span>{{ node.ip }}</span>
                  <span>·</span>
                  <span>{{ $td(node.category || $t('節點')) }}</span>
                </div>
              </div>

              <div class="flex items-center gap-1.5 shrink-0">
                <button v-if="node.ota?.needs_upgrade && node.online" type="button"
                  @click.stop="upgradeNodeFromCard(node)"
                  :disabled="upgradingNodeId === node.id"
                  :title="node.ota?.reason || $t('點擊立即安全升級此節點 Agent')"
                  class="rm-badge rm-badge-warn font-mono tabular-nums cursor-pointer disabled:opacity-50">
                  {{ upgradingNodeId === node.id ? $t('升級中...') : `v${node.ota.current_version}→${node.ota.target_version}` }}
                </button>
                <span v-else-if="node.ota?.current_version"
                  :title="node.ota?.commit ? `commit ${node.ota.commit}` : (node.ota?.reason || '')"
                  class="px-2 py-0.5 rounded border border-rack-border text-[10px] font-mono tabular-nums rm-text-muted">
                  v{{ node.ota.current_version }}
                </span>
                <span class="rm-badge" :class="node.online ? 'rm-badge-ok' : ''">
                  {{ node.online ? (node.compute_pool?.compute_pool_active ? $t('算力已併入') : $t('在線')) : (node.ephemeral ? $t('休眠待命') : $t('離線')) }}
                </span>
              </div>
            </div>

            <!-- 單節點即時指標列（細分隔線、等寬數字） -->
            <div class="grid border-y border-rack-border divide-x divide-rack-border" :class="node.gpu_util !== undefined ? 'grid-cols-4' : 'grid-cols-3'">
              <div v-if="node.gpu_util !== undefined" class="py-2.5 pr-3">
                <div class="flex items-center justify-between gap-1">
                  <span class="text-[10px] rm-text-muted">GPU</span>
                  <span v-if="node.gpu_vram_gb > 0" class="text-[10px] font-mono tabular-nums rm-text-secondary truncate"
                    :title="(node.gpu_models || []).join(', ')">
                    {{ node.gpu_vram_gb }}G
                  </span>
                </div>
                <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ node.gpu_util }}%</div>
              </div>
              <div class="py-2.5" :class="node.gpu_util !== undefined ? 'px-3' : 'pr-3'">
                <div class="text-[10px] rm-text-muted">CPU</div>
                <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ node.cpu_percent ?? 0 }}%</div>
              </div>
              <div class="py-2.5 px-3">
                <div class="text-[10px] rm-text-muted">{{ $t('記憶體') }}</div>
                <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ node.memory?.percent ?? 0 }}%</div>
              </div>
              <div class="py-2.5 pl-3">
                <div class="text-[10px] rm-text-muted">{{ $t('溫度 / 功耗') }}</div>
                <div class="text-xs font-semibold font-mono tabular-nums rm-text mt-1 truncate">
                  {{ node.temp_c ? node.temp_c + '°C' : '--' }} · {{ node.power_w ? node.power_w + 'W' : '--' }}
                </div>
              </div>
            </div>

            <!-- 精簡模式摘要列 -->
            <div v-if="!isNodeExpanded(node.id)" class="flex items-center justify-between gap-2 text-[11px] rm-text-muted">
              <div class="flex items-center gap-2 min-w-0 truncate font-mono tabular-nums">
                <span>{{ $t('{count} 項服務', { count: nodeWorkloads(node.id).length }) }}</span>
                <span>·</span>
                <span class="truncate">↓ {{ node.network?.rx_speed || '0 B/s' }} ↑ {{ node.network?.tx_speed || '0 B/s' }}</span>
              </div>
              <button @click="toggleNodeExpand(node.id)"
                class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md rm-btn-ghost text-[11px] shrink-0">
                <span>{{ $t('展開明細') }}</span>
                <EditorialIcon name="chevron-down" :size="12" />
              </button>
            </div>

            <template v-else>
            <div class="space-y-2.5">
              <div class="flex items-center justify-between">
                <span class="text-[11px] font-medium uppercase tracking-wider rm-text-muted">{{ $t('執行專案與進度') }}</span>
                <div class="flex items-center gap-2">
                  <span class="text-[11px] font-mono tabular-nums rm-text-muted">{{ $t('{count} 項', { count: nodeWorkloads(node.id).length }) }}</span>
                  <button v-if="compactNodes" @click="toggleNodeExpand(node.id)"
                    class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md rm-btn-ghost text-[10px]">
                    <span>{{ $t('收合') }}</span>
                    <EditorialIcon name="chevron-up" :size="11" />
                  </button>
                </div>
              </div>

              <div class="divide-y divide-rack-border border-y border-rack-border">
                <button v-for="proj in nodeWorkloads(node.id)" :key="proj.id"
                  @click="$emit('navigate', proj.target_tab)"
                  class="w-full py-2.5 px-1.5 text-left hover:bg-[var(--rm-hover)] transition-colors duration-150 space-y-1.5 group">
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-2 min-w-0">
                      <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="projectDotClass(proj.status)"></span>
                      <span class="text-xs font-medium rm-text truncate">{{ $td(proj.name) }}</span>
                    </div>
                    <span class="text-[11px] font-mono tabular-nums rm-text-secondary shrink-0">
                      {{ projectStatusBadge(proj) }}
                    </span>
                  </div>

                  <div class="w-full h-1 rounded-full bg-rack-border overflow-hidden">
                    <div class="h-full rounded-full transition-all duration-150"
                      :class="projectBarClass(proj.status)"
                      :style="{ width: Math.max(proj.status === 'offline' || proj.status === 'sleep' ? 0 : 4, Math.min(100, proj.progress_pct || 0)) + '%' }">
                    </div>
                  </div>

                  <div class="flex items-center justify-between gap-2 text-[11px]">
                    <span class="rm-text-muted truncate">{{ $td(proj.detail) }}</span>
                    <span class="rm-text-muted opacity-0 group-hover:opacity-100 inline-flex items-center gap-0.5 transition-opacity duration-150 shrink-0">
                      <span>{{ $t('檢視詳情') }}</span>
                      <EditorialIcon name="arrow-right" :size="11" />
                    </span>
                  </div>
                </button>
              </div>
            </div>

            <div class="flex items-center justify-between gap-4 pt-1">
              <div class="text-[11px] font-mono tabular-nums rm-text-muted whitespace-nowrap">
                ↓ {{ node.network?.rx_speed || '0 B/s' }} &nbsp; ↑ {{ node.network?.tx_speed || '0 B/s' }}
              </div>
              <svg viewBox="0 0 160 22" class="w-32 h-5 overflow-visible shrink-0">
                <polyline fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"
                  class="rm-text"
                  :points="sparklinePoints(node.network?.sparkline, 160, 22)" />
              </svg>
            </div>

            <div v-if="node.available_power_modes?.length" class="space-y-2 pt-3 border-t border-rack-border">
              <div class="flex items-center justify-between text-[11px]">
                <span class="rm-text-muted">{{ $t('功耗模式') }}</span>
                <span class="font-mono rm-text-secondary">{{ node.nvpmodel || 'MAXN' }}</span>
              </div>
              <div class="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
                <button v-for="m in node.available_power_modes" :key="m.id"
                  @click="$emit('control', node.id, 'power_mode', { mode_id: m.id })"
                  class="px-2 py-1 rounded-md text-[11px] font-mono truncate"
                  :class="isCurrentMode(node.nvpmodel, m.name) ? 'rm-btn-primary font-medium' : 'rm-btn-ghost'">
                  {{ m.name }}
                </button>
              </div>
            </div>

            <div v-if="node.storage?.disks?.length" class="flex items-center justify-between text-xs pt-3 border-t border-rack-border">
              <span class="rm-text-muted">{{ $t('儲存池 ({count} 顆硬碟)', { count: node.storage.disks.length }) }}</span>
              <span class="font-mono tabular-nums rm-text-secondary flex items-center gap-2">
                <span>{{ node.storage.summary?.total_capacity_tb }} TB</span>
                <span class="rm-badge" :class="allDisksHealthy(node.storage.disks) ? 'rm-badge-ok' : 'rm-badge-err'">
                  {{ allDisksHealthy(node.storage.disks) ? $t('SMART 正常') : $t('異常警告') }}
                </span>
              </span>
            </div>

            <div v-if="node.type !== 'master'" class="flex items-center justify-between gap-2 pt-3 border-t border-rack-border text-xs">
              <span class="rm-text-muted">{{ $t('夜間策略') }}</span>
              <select :value="getNodeStrategy(node.id)" @change="changeNodeStrategy(node.id, $event.target.value)"
                class="rm-inset px-2.5 py-1 text-[11px] rm-text outline-none cursor-pointer">
                <option value="default">{{ $t('跟隨全域 ({label})', { label: strategyLabel }) }}</option>
                <option value="suspend">{{ $t('S3 記憶體休眠 (~1W)') }}</option>
                <option value="eco">{{ $t('ECO 降頻靜音 (不斷線)') }}</option>
                <option value="poweroff">{{ $t('S5 完全關機 (0W)') }}</option>
                <option value="keep_awake">{{ $t('保持開機 (不休眠)') }}</option>
              </select>
            </div>
            </template>

            <!-- 單色極簡歷史遙測曲線 (GEMINI.md §3：單色階灰黑 + 單一強調折線) -->
            <div v-if="expandedHistory[node.id]" class="rm-inset p-3.5 space-y-3">
              <div class="flex items-center justify-between gap-2">
                <span class="text-[11px] font-medium rm-text-secondary font-mono tabular-nums">
                  {{ $t('歷史遙測曲線 ({hours}h · {count} 點)', { hours: historyHours[node.id] || 24, count: historyData[node.id]?.count || 0 }) }}
                </span>
                <div class="inline-flex items-center gap-1">
                  <button v-for="h in [6, 24, 168]" :key="h" @click="loadNodeHistory(node.id, h)"
                    class="px-2 py-0.5 rounded text-[10px] font-mono tabular-nums"
                    :class="(historyHours[node.id] || 24) === h ? 'rm-btn-primary' : 'rm-btn-ghost'">
                    {{ h === 168 ? '7d' : h + 'h' }}
                  </button>
                </div>
              </div>

              <div v-if="(historyData[node.id]?.points || []).length < 2" class="text-[11px] rm-text-muted py-3 text-center">
                {{ $t('累積時序取樣中（每 60 秒寫入一筆，2 分鐘後即可繪製連續趨勢曲線）') }}
              </div>
              <div v-else class="grid grid-cols-2 gap-3">
                <div class="bg-rack-panel border border-rack-border rounded-md p-2.5 space-y-1.5">
                  <div class="flex justify-between text-[10px] font-mono tabular-nums">
                    <span class="rm-text-muted">CPU / GPU</span>
                    <span class="rm-text-secondary">MAX {{ historyData[node.id].summary.cpu_pct.max }}% / {{ historyData[node.id].summary.gpu_pct.max }}%</span>
                  </div>
                  <svg viewBox="0 0 180 42" class="w-full h-10 overflow-visible">
                    <polyline fill="none" stroke="var(--rm-text)" stroke-width="1.5" :points="historyPolyline(node.id, 'cpu_pct', 100)" />
                    <polyline v-if="node.gpu_util !== undefined" fill="none" stroke="var(--rm-accent-blue)" stroke-width="1.5" :points="historyPolyline(node.id, 'gpu_pct', 100)" />
                  </svg>
                </div>
                <div class="bg-rack-panel border border-rack-border rounded-md p-2.5 space-y-1.5">
                  <div class="flex justify-between text-[10px] font-mono tabular-nums">
                    <span class="rm-text-muted">{{ $t('溫度 / 功耗') }}</span>
                    <span class="rm-text-secondary">MAX {{ historyData[node.id].summary.temp_c.max }}°C · {{ historyData[node.id].summary.power_w.max }}W</span>
                  </div>
                  <svg viewBox="0 0 180 42" class="w-full h-10 overflow-visible">
                    <polyline fill="none" stroke="var(--rm-text)" stroke-width="1.5" :points="historyPolyline(node.id, 'temp_c', 95)" />
                    <polyline fill="none" stroke="#9ca3af" stroke-width="1.5" stroke-dasharray="3,2" :points="historyPolyline(node.id, 'power_w', 45)" />
                  </svg>
                </div>
              </div>
            </div>
          </div>

          <div class="pt-4 border-t border-rack-border flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <button @click="$emit('open-ssh', node)" class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
                <EditorialIcon name="terminal" :size="13" />
                <span>SSH</span>
              </button>
              <a :href="'/api/remote/rdp/' + node.id" class="px-3 py-1.5 rounded-md text-xs font-medium rm-btn-ghost">
                RDP
              </a>
              <button @click="toggleNodeHistory(node.id)" class="px-3 py-1.5 rounded-md text-xs font-medium"
                :class="expandedHistory[node.id] ? 'rm-btn-primary' : 'rm-btn-ghost'">
                {{ $t('歷史曲線') }}
              </button>
            </div>
            <div v-if="node.type !== 'master'" class="flex items-center gap-2">
              <button v-if="node.has_gpio_relay" @click="$emit('control', node.id, 'power_short_press')"
                class="px-2.5 py-1.5 rounded-md text-xs rm-btn-ghost">{{ $t('開機') }}</button>
              <button v-if="node.has_gpio_relay" @click="$emit('control', node.id, 'power_long_press')"
                class="px-2.5 py-1.5 rounded-md text-xs border border-rose-600/30 text-rose-700 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/30 transition-colors duration-150">{{ $t('斷電') }}</button>
              <button @click="$emit('control', node.id, 'reboot')"
                class="px-2.5 py-1.5 rounded-md text-xs rm-btn-ghost">{{ $t('重啟') }}</button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <section class="rm-card p-6 space-y-4">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div class="space-y-1.5">
          <div class="flex items-center gap-2.5 flex-wrap">
            <h2 class="text-sm font-semibold tracking-tight rm-text">{{ $t('夜間省電與智慧喚醒') }}</h2>
            <span class="rm-badge font-mono">
              {{ nightMode?.active ? $t('休眠生效中') : $t('日間全速') }}
            </span>
            <button @click="toggleNightSchedule"
              class="rm-badge font-mono tabular-nums cursor-pointer"
              :class="nightMode?.schedule_enabled ? 'rm-badge-ok' : ''">
              <EditorialIcon name="clock" :size="11" />
              <span>{{ nightMode?.schedule_enabled
                ? $t('自動排程 ON ({sleep}–{wake})', { sleep: nightMode?.sleep_time || '23:30', wake: nightMode?.wake_time || '07:30' })
                : $t('自動排程 OFF') }}</span>
            </button>
            <button @click="showCustomNodeModes = !showCustomNodeModes"
              class="text-xs rm-text-secondary hover:rm-text underline underline-offset-4 transition-colors duration-150 ml-1">
              {{ showCustomNodeModes ? $t('收合各機自訂') : $t('自訂各機模式') }}
            </button>
          </div>
          <p class="text-xs rm-text-muted leading-relaxed">
            {{ $t('全域策略：{label}', { label: strategyLabel }) }}
            <span v-if="customSummary">{{ $t(' · 各機自訂：{summary}', { summary: customSummary }) }}</span>
            {{ $t(' · 自動保護主控、路由器與交換機不斷線') }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <select :value="nightMode?.sleep_strategy || 'suspend'" @change="changeStrategy($event.target.value)"
            class="rm-inset px-3 py-1.5 text-xs rm-text outline-none">
            <option value="suspend">{{ $t('S3 記憶體休眠 (~1W)') }}</option>
            <option value="eco">{{ $t('ECO 降頻靜音 (不斷線)') }}</option>
            <option value="poweroff">{{ $t('完全關機 (0W)') }}</option>
          </select>
          <button @click="$emit('night-sleep')" :disabled="nightLoading"
            class="px-4 py-1.5 rounded-md text-xs font-medium rm-btn-ghost disabled:opacity-50">
            {{ $t('一鍵休眠') }}
          </button>
          <button @click="$emit('night-wake')" :disabled="nightLoading"
            class="px-4 py-1.5 rounded-md text-xs font-medium rm-btn-primary disabled:opacity-50">
            {{ $t('一鍵喚醒') }}
          </button>
        </div>
      </div>

      <div v-if="showCustomNodeModes" class="pt-4 border-t border-rack-border grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
        <div v-for="node in customNodeList" :key="node.id"
          class="rm-inset p-3.5 flex items-center justify-between gap-3">
          <div class="min-w-0">
            <div class="text-xs font-medium rm-text truncate flex items-center gap-2">
              <span class="w-1.5 h-1.5 rounded-full" :class="node.online ? 'bg-emerald-600' : 'bg-zinc-400'"></span>
              <span>{{ node.name }}</span>
            </div>
            <div class="text-[11px] font-mono tabular-nums rm-text-muted">{{ node.ip }}</div>
          </div>
          <select :value="getNodeStrategy(node.id)" @change="changeNodeStrategy(node.id, $event.target.value)"
            class="bg-rack-panel border border-rack-border text-xs rm-text rounded-md px-2 py-1 outline-none shrink-0">
            <option value="default">{{ $t('跟隨全域') }}</option>
            <option value="suspend">{{ $t('S3 休眠') }}</option>
            <option value="eco">{{ $t('ECO 降頻') }}</option>
            <option value="poweroff">{{ $t('S5 關機') }}</option>
            <option value="keep_awake">{{ $t('保持開機') }}</option>
          </select>
        </div>
      </div>
    </section>

    <section v-if="switchNodes.length || routerNodes.length" class="space-y-4">
      <div class="pb-2 border-b border-rack-border">
        <h2 class="text-sm font-semibold tracking-tight rm-text">{{ $t('網路骨幹設施') }}</h2>
        <p class="text-xs rm-text-muted mt-0.5 leading-relaxed">{{ $t('2.5G / 10G 實體交換機端口連線與核心閘道吞吐') }}</p>
      </div>

      <div v-for="sw in switchNodes" :key="sw.id" class="rm-card p-6 space-y-5">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-3 flex-wrap">
            <span class="w-1.5 h-1.5 rounded-full" :class="sw.online ? 'bg-emerald-600' : 'bg-rose-600'"></span>
            <h3 class="text-sm font-semibold rm-text">{{ sw.name }}</h3>
            <span class="text-xs font-mono tabular-nums rm-text-muted">{{ sw.ip }}</span>
            <span class="rm-badge font-mono tabular-nums">
              {{ $t('{active}/{total} 埠連線', { active: activeSwitchPorts(sw), total: (sw.ports || []).length || 9 }) }}
            </span>
            <span v-if="sw.firmware" class="text-[11px] font-mono rm-text-muted">v{{ sw.firmware }}</span>
            <span v-if="sw.latency_ms" class="text-[11px] font-mono tabular-nums rm-text-muted">{{ sw.latency_ms }} ms</span>
            <span v-if="sw.uptime" class="text-[11px] font-mono tabular-nums rm-text-muted">{{ sw.uptime }}</span>
          </div>
          <a :href="'http://' + sw.ip" target="_blank" class="inline-flex items-center gap-1 px-3 py-1.5 rounded-md text-xs rm-btn-ghost">
            <span>{{ $t('交換機後台') }}</span>
            <EditorialIcon name="arrow-up-right" :size="12" />
          </a>
        </div>

        <div class="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-9 gap-2.5">
          <button type="button" v-for="p in (sw.ports || [])" :key="p.port"
            @click="openPortEditor(sw, p)"
            :title="$t('點擊設定此端口接入裝置名稱')"
            class="p-3 rounded-md border text-center transition-colors duration-150 space-y-1.5 cursor-pointer hover:bg-[var(--rm-hover)]"
            :class="[
              isPortUp(p) ? 'bg-rack-panel border-[var(--rm-border-strong)]' : 'bg-rack-dark border-rack-border opacity-60 hover:opacity-100',
              editingPort?.swId === sw.id && editingPort?.port === p.port ? 'border-[var(--rm-accent)]' : ''
            ]">
            <div class="flex items-center justify-between">
              <span class="text-[11px] font-mono tabular-nums font-medium rm-text-secondary">P{{ p.port }}</span>
              <span class="w-1.5 h-1.5 rounded-full" :class="isPortUp(p) ? (p.type?.includes('10G') ? 'bg-blue-600' : 'bg-emerald-600') : 'bg-zinc-400'"></span>
            </div>
            <div class="text-[11px] font-mono font-semibold tabular-nums" :class="isPortUp(p) ? 'rm-text' : 'rm-text-muted'">
              {{ p.speed || (p.link ? 'Up' : 'Down') }}
            </div>
            <div class="text-[9px] font-mono rm-text-muted">{{ p.type?.includes('10G') ? '10G SFP+' : '2.5G RJ45' }}</div>
            <div v-if="p.label" class="text-[10px] font-medium rm-text truncate pt-1 border-t border-rack-border" :title="p.label">
              {{ p.label }}
            </div>
            <div v-else class="text-[9px] rm-text-muted truncate pt-1 border-t border-rack-border">
              {{ $t('標記裝置') }}
            </div>
          </button>
        </div>

        <!-- 端口接入裝置名稱編輯列 -->
        <div v-if="editingPort && editingPort.swId === sw.id" class="rm-inset p-4 space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-semibold rm-text">
              {{ $t('設定 {sw} · P{port} 接入裝置名稱', { sw: sw.name, port: editingPort.port }) }}
            </span>
            <button type="button" @click="editingPort = null" class="text-[11px] rm-text-muted hover:rm-text">{{ $t('關閉') }}</button>
          </div>
          <div class="flex flex-wrap gap-2">
            <input v-model="editingPort.label" @keyup.enter="savePortLabel"
              class="flex-1 min-w-[200px] bg-rack-panel border border-rack-border rounded-md px-3 py-1.5 text-xs rm-text outline-none focus:border-[var(--rm-accent)]"
              :placeholder="$t('輸入接入裝置名稱（例如：ASUS 路由器、Pi 4 主控、Jetson Xavier）')" />
            <button type="button" @click="savePortLabel" :disabled="portSaving"
              class="px-4 py-1.5 rounded-md text-xs font-medium rm-btn-primary">
              {{ portSaving ? $t('儲存中...') : $t('儲存名稱') }}
            </button>
            <button type="button" @click="clearPortLabel" :disabled="portSaving"
              class="px-3 py-1.5 rounded-md text-xs rm-btn-ghost">
              {{ $t('清除') }}
            </button>
          </div>
          <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span class="rm-text-muted">{{ $t('快選機櫃設備：') }}</span>
            <button type="button" v-for="chip in portQuickChips" :key="chip"
              @click="editingPort.label = chip"
              class="px-2 py-0.5 rounded rm-btn-ghost">
              {{ chip }}
            </button>
          </div>
        </div>
      </div>

      <div v-for="rt in routerNodes" :key="rt.id" class="rm-card p-6 space-y-5">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-3 flex-wrap">
            <span class="w-1.5 h-1.5 rounded-full" :class="rt.online ? 'bg-emerald-600' : 'bg-rose-600'"></span>
            <h3 class="text-sm font-semibold rm-text">{{ rt.name }}</h3>
            <span class="text-xs font-mono tabular-nums rm-text-muted">{{ rt.ip }}</span>
            <span v-if="rt.wan_ip" class="text-xs font-mono tabular-nums rm-text-secondary">WAN {{ rt.wan_ip }}</span>
          </div>
          <div class="flex items-center gap-2">
            <button v-if="rt.clients?.length" @click="showRouterClients = !showRouterClients" class="px-3 py-1.5 rounded-md text-xs font-mono tabular-nums rm-btn-ghost">
              {{ $t('連線終端 ({count})', { count: rt.client_count || rt.clients.length }) }}
            </button>
            <a :href="'http://' + rt.ip" target="_blank" class="inline-flex items-center gap-1 px-3 py-1.5 rounded-md text-xs rm-btn-ghost">
              <span>{{ $t('路由器後台') }}</span>
              <EditorialIcon name="arrow-up-right" :size="12" />
            </a>
          </div>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 border-y border-rack-border divide-y sm:divide-y-0 sm:divide-x divide-rack-border">
          <div class="py-3 pr-4">
            <div class="text-[11px] rm-text-muted">CPU</div>
            <div class="text-base font-semibold font-mono tabular-nums rm-text mt-0.5">{{ rt.cpu_percent ?? 0 }}%</div>
          </div>
          <div class="py-3 sm:px-4">
            <div class="text-[11px] rm-text-muted">{{ $t('記憶體') }}</div>
            <div class="text-base font-semibold font-mono tabular-nums rm-text mt-0.5">{{ rt.memory?.percent ?? 0 }}%</div>
          </div>
          <div class="py-3 sm:px-4">
            <div class="text-[11px] rm-text-muted">{{ $t('WAN 吞吐') }}</div>
            <div class="text-xs font-mono tabular-nums rm-text mt-1.5">↓ {{ rt.network?.rx_speed || '0 B/s' }} · ↑ {{ rt.network?.tx_speed || '0 B/s' }}</div>
          </div>
          <div class="py-3 sm:pl-4">
            <div class="text-[11px] rm-text-muted">{{ $t('區網終端') }}</div>
            <div class="text-xs font-mono tabular-nums rm-text mt-1.5 truncate">{{ $t('{count} 台在線', { count: rt.client_count || rt.clients?.length || 0 }) }}</div>
          </div>
        </div>

        <!-- 極簡編輯風終端列表（無斑馬紋、無垂直格線、僅 1px 水平分隔線 + 微灰 hover） -->
        <div v-if="showRouterClients && rt.clients?.length" class="max-h-64 overflow-y-auto border-t border-rack-border">
          <table class="rm-table">
            <thead>
              <tr>
                <th>{{ $t('終端名稱') }}</th>
                <th class="text-right">{{ $t('IP 位址') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="c in rt.clients" :key="c.mac || c.ip">
                <td class="font-medium truncate max-w-[260px]">{{ c.name || c.hostname || c.ip }}</td>
                <td class="text-right font-mono tabular-nums rm-text-muted">{{ c.ip }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref, computed, reactive } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import QuickAppLauncher from '../components/QuickAppLauncher.vue'
import EditorialIcon from '../components/EditorialIcon.vue'

const { t } = useI18n()

const props = defineProps({
  nodes: { type: Object, default: () => ({}) },
  racks: { type: Array, default: () => [] },
  pendingDevices: { type: Array, default: () => [] },
  nightMode: { type: Object, default: () => ({}) },
  nightLoading: { type: Boolean, default: false },
  energyLive: { type: Object, default: () => ({}) },
  license: { type: Object, default: () => ({}) },
  workloads: { type: Object, default: () => ({ total_projects: 0, running_projects: 0, active_tasks: [], by_node: {} }) },
  computeQueue: { type: Object, default: () => ({ busy: false, queued_count: 0 }) },
  quantSummary: { type: Object, default: () => ({}) },
  storageHa: { type: Object, default: () => ({}) },
  embedConfig: { type: Object, default: () => ({}) },
  enabledTabs: { type: Array, default: null },
  pluginWidgets: { type: Array, default: () => [] },
  activeAlertsCount: { type: Number, default: 0 },
  lastRefresh: { type: String, default: '' }
})

function isTabEnabled(tabId) {
  if (!tabId || ['rack', 'settings', 'store'].includes(tabId)) return true
  if (!Array.isArray(props.enabledTabs)) return true
  return props.enabledTabs.includes(tabId)
}

const compactNodes = ref(localStorage.getItem('rm_rack_compact_nodes') !== '0')
const expandedNodeIds = reactive({})
function setCompactNodes(v) {
  compactNodes.value = v
  try { localStorage.setItem('rm_rack_compact_nodes', v ? '1' : '0') } catch {}
}
function isNodeExpanded(id) {
  return !compactNodes.value || Boolean(expandedNodeIds[id])
}
function toggleNodeExpand(id) {
  expandedNodeIds[id] = !expandedNodeIds[id]
}
function toggleNightSchedule() {
  emit('night-settings', { schedule_enabled: !props.nightMode?.schedule_enabled })
}
const primaryAiNodeLabel = computed(() => {
  const pc = props.nodes?.pc_rtx4070
  if (pc?.online) return 'RTX 4070'
  const agx = props.nodes?.jetson_agx
  if (agx?.online) return 'Xavier'
  return t('本地 AI')
})

const isTodayDigestReady = computed(() => {
  const d = new Date()
  const today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  return props.quantSummary?.latest_digest_date === today
})

const emit = defineEmits([
  'control', 'open-ssh', 'night-sleep', 'night-wake', 'night-settings',
  'approve-node', 'reject-node', 'navigate', 'refresh', 'toast'
])

const selectedRack = ref('all')
const showRouterClients = ref(false)
const showAddRack = ref(false)
const showCustomNodeModes = ref(false)
const newRack = reactive({ id: '', name: '', location: '' })
const expandedHistory = reactive({})
const historyHours = reactive({})
const historyData = reactive({})

async function loadNodeHistory(nodeId, hours = 24) {
  historyHours[nodeId] = hours
  try {
    historyData[nodeId] = await apiFetch(`/api/nodes/${nodeId}/history?hours=${hours}`)
  } catch {}
}

async function toggleNodeHistory(nodeId) {
  expandedHistory[nodeId] = !expandedHistory[nodeId]
  if (expandedHistory[nodeId]) {
    await loadNodeHistory(nodeId, historyHours[nodeId] || 24)
  }
}

function historyPolyline(nodeId, field, ceiling = 100) {
  const pts = historyData[nodeId]?.points || []
  if (pts.length < 2) return '0,40 180,40'
  const vals = pts.map(p => Number(p[field] || 0))
  const maxV = Math.max(ceiling * 0.25, ...vals, 1)
  return vals.map((v, idx) => {
    const x = (idx / Math.max(1, vals.length - 1)) * 180
    const y = 39 - (Math.min(v, maxV) / maxV) * 35
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
}

const filteredList = computed(() => {
  const list = Object.values(props.nodes || {})
  if (selectedRack.value === 'all') return list
  return list.filter(n => (n.rack_id || 'default') === selectedRack.value)
})

const totalNodeCount = computed(() => filteredList.value.length)
const onlineCount = computed(() => filteredList.value.filter(n => n.online).length)
const quickBusy = ref(false)
const pcPoolNode = computed(() => filteredList.value.find(n => n.ephemeral || n.ephemeral_hint || n.id === 'pc_rtx4070') || null)

async function toggleQuickPcPool() {
  const pc = pcPoolNode.value
  if (!pc) {
    emit('navigate', 'ai')
    return
  }
  quickBusy.value = true
  try {
    if (!pc.online) {
      await apiFetch(`/api/compute-pool/${pc.id}/wol`, { method: 'POST', body: {} })
      emit('toast', t('已發送 Wake-on-LAN 開機封包至 {name}', { name: pc.name }))
    } else {
      const nextVal = !pc.compute_pool?.compute_pool_active
      await apiFetch(`/api/compute-pool/${pc.id}/toggle`, {
        method: 'POST',
        body: { enabled: nextVal, auto_join_on_boot: true, auto_yield_for_games: true },
      })
      emit('toast', nextVal ? t('已將 {name} 併入機櫃算力池', { name: pc.name }) : t('已釋放 {name} 顯卡回本機獨佔', { name: pc.name }))
      emit('refresh')
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    quickBusy.value = false
  }
}

async function sendQuickBriefing() {
  quickBusy.value = true
  try {
    await apiFetch('/api/briefing/daily-unified', { method: 'POST', body: { push: true } })
    emit('toast', t('已產生並推播今日全機櫃綜合晨報'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    quickBusy.value = false
  }
}

const switchNodes = computed(() => filteredList.value.filter(n => n.type === 'switch'))
const routerNodes = computed(() => filteredList.value.filter(n => n.type === 'router'))
const computeNodes = computed(() => filteredList.value.filter(n => n.type !== 'switch' && n.type !== 'router'))

const activeTasks = computed(() => props.workloads?.active_tasks || [])

const securityStatusLabel = computed(() => {
  if (props.quantSummary?.kill_switch_active) return t('急停鎖定')
  if (props.quantSummary?.breaker_tripped) return t('風控熔斷')
  if (props.activeAlertsCount > 0) return t('{count} 則告警', { count: props.activeAlertsCount })
  return t('安全運作')
})

const securityStatusDot = computed(() => {
  if (props.quantSummary?.kill_switch_active || props.quantSummary?.breaker_tripped) return 'bg-rose-600'
  if (props.activeAlertsCount > 0) return 'bg-amber-500'
  return 'bg-emerald-600'
})

const strategyLabel = computed(() => {
  const s = props.nightMode?.sleep_strategy || 'suspend'
  if (s === 'eco') return t('ECO 降頻靜音')
  if (s === 'poweroff') return t('0W 完全關機')
  return t('S3 記憶體休眠')
})

const customNodeList = computed(() => {
  if (props.nightMode?.controllable_nodes?.length) {
    return props.nightMode.controllable_nodes
  }
  return computeNodes.value.filter(n => n.type !== 'master')
})

function nodeWorkloads(nodeId) {
  return props.workloads?.by_node?.[nodeId] || []
}

function projectDotClass(status) {
  if (status === 'busy') return 'bg-blue-600'
  if (status === 'alert') return 'bg-rose-600'
  if (status === 'running') return 'bg-emerald-600'
  if (status === 'sleep') return 'bg-zinc-400'
  return 'bg-zinc-400'
}

function projectBarClass(status) {
  if (status === 'busy') return 'bg-blue-600'
  if (status === 'alert') return 'bg-rose-600'
  if (status === 'running') return 'bg-[var(--rm-accent)]'
  if (status === 'sleep') return 'bg-zinc-400/60'
  return 'bg-zinc-400/50'
}

function projectStatusBadge(proj) {
  if (proj.status === 'busy') return t('執行中 {pct}%', { pct: proj.progress_pct })
  if (proj.status === 'alert') return t('警示')
  if (proj.status === 'sleep') return t('休眠')
  if (proj.status === 'offline') return t('離線')
  if (proj.progress_pct > 0 && proj.progress_pct < 100) return `${proj.progress_pct}%`
  return proj.status === 'running' ? t('運行中') : t('待命')
}

function shortNodeName(name) {
  return String(name || '').replace('Developer Kit', '').replace('Controller', '').trim()
}

function isPortUp(p) {
  return p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')
}

const editingPort = ref(null)
const portSaving = ref(false)
const upgradingNodeId = ref('')

async function upgradeNodeFromCard(node) {
  if (!node?.id || upgradingNodeId.value) return
  upgradingNodeId.value = node.id
  try {
    const res = await apiFetch('/api/ota/upgrade', {
      method: 'POST',
      body: { target_ids: [node.id] },
    })
    const first = (res.results || [])[0] || {}
    if (first.status === 'success') {
      emit('toast', `${node.name} 已升級至 v${first.version || node.ota?.target_version} 並通過健康檢查`)
    } else if (first.status === 'needs_bootstrap') {
      emit('toast', first.detail || `${node.name} 需先於該 PC 更新一次新版 Agent`, 'error')
    } else if (first.status === 'rolled_back') {
      emit('toast', `${node.name} 健康檢查逾時，已自動還原舊版 Agent`, 'error')
    } else {
      emit('toast', `${node.name} 升級失敗：${first.error || first.detail || first.status}`, 'error')
    }
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    upgradingNodeId.value = ''
  }
}
const portQuickChips = computed(() => {
  const names = Object.values(props.nodes || {})
    .filter(n => n.type !== 'switch')
    .map(n => shortNodeName(n.name))
    .filter(Boolean)
  return [...new Set(names)]
})

function openPortEditor(sw, p) {
  editingPort.value = { swId: sw.id, swName: sw.name, port: p.port, label: p.label || '' }
}

async function savePortLabel() {
  if (!editingPort.value) return
  portSaving.value = true
  try {
    const { swId, port, label } = editingPort.value
    await apiFetch(`/api/switch/${swId}/port-labels`, {
      method: 'POST',
      body: { port, label: (label || '').trim() },
    })
    emit('toast', (label || '').trim()
      ? t('已設定 P{port} 接入裝置為「{label}」', { port, label: label.trim() })
      : t('已清除 P{port} 裝置標記', { port }))
    editingPort.value = null
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    portSaving.value = false
  }
}

async function clearPortLabel() {
  if (!editingPort.value) return
  editingPort.value.label = ''
  await savePortLabel()
}

function activeSwitchPorts(sw) {
  return (sw.ports || []).filter(isPortUp).length
}

function getNodeStrategy(nodeId) {
  return props.nightMode?.node_strategies?.[nodeId] || 'default'
}

function getNodeStrategyLabel(strat) {
  if (strat === 'suspend') return 'S3'
  if (strat === 'eco') return 'ECO'
  if (strat === 'poweroff') return '0W'
  if (strat === 'keep_awake') return t('常開')
  return strategyLabel.value
}

const customSummary = computed(() => {
  const strats = props.nightMode?.node_strategies || {}
  const entries = Object.entries(strats).filter(([_, s]) => s && s !== 'default')
  if (!entries.length) return ''
  return entries.map(([id, s]) => {
    const node = Object.values(props.nodes || {}).find(n => n.id === id)
    const name = (node?.name || id).split(' ')[0].replace('Nono-', '').replace('Developer', '')
    return `${name}: ${getNodeStrategyLabel(s)}`
  }).join(' · ')
})

function changeNodeStrategy(nodeId, val) {
  const currentStrats = { ...(props.nightMode?.node_strategies || {}) }
  currentStrats[nodeId] = val
  emit('night-settings', {
    device_id: nodeId,
    strategy: val,
    node_strategies: currentStrats
  })
}

function changeStrategy(val) {
  emit('night-settings', { sleep_strategy: val })
}

function isCurrentMode(current, btnName) {
  if (!current || !btnName) return false
  return current.toUpperCase().includes(btnName.toUpperCase())
}

function allDisksHealthy(disks) {
  return (disks || []).every(d => d.smart_status !== 'FAILED')
}

function sparklinePoints(arr, width = 200, height = 32) {
  const data = (arr && arr.length > 1) ? arr : [0, 0]
  const maxVal = Math.max(...data, 1)
  return data.map((v, idx) => {
    const x = (idx / Math.max(data.length - 1, 1)) * width
    const y = (height - 3) - (v / maxVal) * (height - 6)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
}

async function createRack() {
  if (!newRack.id || !newRack.name) {
    emit('toast', t('請填寫機櫃代碼與名稱'), 'error')
    return
  }
  try {
    await apiFetch('/api/racks', { method: 'POST', body: newRack })
    emit('toast', t('已建立機櫃 {name}', { name: newRack.name }))
    showAddRack.value = false
    newRack.id = ''
    newRack.name = ''
    newRack.location = ''
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}
</script>
