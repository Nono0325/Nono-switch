<template>
  <div class="space-y-8">
    <!-- 1. 頂部標題與多機櫃篩選列 -->
    <div class="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Cluster Overview</p>
        <h1 class="text-2xl font-semibold tracking-tight rm-text">機架與專案總覽</h1>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <div class="inline-flex items-center p-1 rounded-lg border border-rack-border bg-rack-panel">
          <button @click="selectedRack = 'all'"
            class="px-3 py-1 rounded-md text-xs font-medium transition"
            :class="selectedRack === 'all' ? 'bg-rack-elevated rm-text' : 'rm-text-muted hover:rm-text'">
            全部 ({{ Object.keys(nodes || {}).length }})
          </button>
          <button v-for="r in racks" :key="r.id" @click="selectedRack = r.id"
            class="px-3 py-1 rounded-md text-xs font-medium transition"
            :class="selectedRack === r.id ? 'bg-rack-elevated rm-text' : 'rm-text-muted hover:rm-text'">
            {{ r.name }}
          </button>
        </div>

        <button @click="showAddRack = !showAddRack"
          class="px-3 py-1.5 rounded-lg text-xs font-medium rm-btn-ghost transition">
          + 新增機櫃
        </button>
      </div>
    </div>

    <!-- 新增機櫃表單 -->
    <div v-if="showAddRack" class="rm-card p-5 flex flex-wrap items-end gap-4">
      <div>
        <label class="block text-[11px] rm-text-muted mb-1.5">機櫃代碼</label>
        <input v-model="newRack.id" class="rm-inset px-3 py-1.5 text-xs font-mono outline-none rm-text" placeholder="rack_lab2" />
      </div>
      <div>
        <label class="block text-[11px] rm-text-muted mb-1.5">機櫃名稱</label>
        <input v-model="newRack.name" class="rm-inset px-3 py-1.5 text-xs outline-none rm-text" placeholder="二號 AI 推論櫃" />
      </div>
      <div>
        <label class="block text-[11px] rm-text-muted mb-1.5">位置</label>
        <input v-model="newRack.location" class="rm-inset px-3 py-1.5 text-xs outline-none rm-text" placeholder="實驗室 B" />
      </div>
      <button @click="createRack" class="px-4 py-1.5 rounded-lg text-xs font-medium rm-btn-primary transition">建立機櫃</button>
    </div>

    <!-- 2. 執行摘要指標列 (Executive Metrics Strip) -->
    <section class="grid grid-cols-2 lg:grid-cols-4 gap-4">
      <div class="rm-card p-5 space-y-2">
        <div class="flex items-center justify-between">
          <span class="text-xs rm-text-muted">在線節點</span>
          <span class="w-2 h-2 rounded-full" :class="onlineCount === totalNodeCount && totalNodeCount > 0 ? 'bg-emerald-500' : 'bg-amber-500'"></span>
        </div>
        <div class="text-2xl font-semibold tracking-tight font-mono tabular-nums rm-text">
          {{ onlineCount }} <span class="text-sm font-normal rm-text-muted">/ {{ totalNodeCount }}</span>
        </div>
        <div class="text-[11px] rm-text-muted">實體運算與網路骨幹節點</div>
      </div>

      <div class="rm-card p-5 space-y-2">
        <div class="flex items-center justify-between">
          <span class="text-xs rm-text-muted">運行中專案與服務</span>
          <span class="w-2 h-2 rounded-full" :class="computeQueue?.busy ? 'bg-blue-500 led-pulse' : 'bg-emerald-500'"></span>
        </div>
        <div class="text-2xl font-semibold tracking-tight font-mono tabular-nums rm-text">
          {{ workloads?.running_projects ?? 0 }} <span class="text-sm font-normal rm-text-muted">/ {{ workloads?.total_projects ?? 0 }} 項</span>
        </div>
        <div class="text-[11px] rm-text-muted truncate">
          {{ computeQueue?.busy ? `Xavier 執行中：${computeQueue.active_job?.title || 'AI 任務'}` : 'Xavier 算力佇列待命中' }}
        </div>
      </div>

      <div class="rm-card p-5 space-y-2">
        <div class="flex items-center justify-between">
          <span class="text-xs rm-text-muted">整櫃即時功耗</span>
          <span class="text-[10px] font-mono px-1.5 py-0.5 rounded border border-rack-border rm-text-secondary">
            {{ nightMode?.active ? '夜間省電' : '日間全速' }}
          </span>
        </div>
        <div class="text-2xl font-semibold tracking-tight font-mono tabular-nums rm-text">
          {{ energyLive?.total_watts ?? '--' }} <span class="text-sm font-normal rm-text-muted">W</span>
        </div>
        <div class="text-[11px] rm-text-muted">
          策略：{{ strategyLabel }}
        </div>
      </div>

      <div @click="$emit('navigate', quantSummary?.kill_switch_active ? 'quant' : (activeAlertsCount > 0 ? 'energy' : 'firewall'))"
        class="rm-card p-5 space-y-2 cursor-pointer transition hover:border-zinc-500">
        <div class="flex items-center justify-between">
          <span class="text-xs rm-text-muted">安全與風控狀態</span>
          <span class="w-2 h-2 rounded-full" :class="securityStatusDot"></span>
        </div>
        <div class="text-2xl font-semibold tracking-tight rm-text">
          {{ securityStatusLabel }}
        </div>
        <div class="text-[11px] rm-text-muted font-mono tabular-nums truncate">
          <template v-if="quantSummary?.equity_usdt">
            模擬淨值 {{ Number(quantSummary.equity_usdt).toLocaleString(undefined, { maximumFractionDigits: 1 }) }} U ({{ quantSummary.total_return_pct >= 0 ? '+' : '' }}{{ quantSummary.total_return_pct ?? 0 }}%)
          </template>
          <template v-else>
            雙層防火牆與風控正常守護中
          </template>
        </div>
      </div>
    </section>

    <!-- 3. 待核准新設備安全配對橫幅 (僅發現新節點時出現) -->
    <div v-if="pendingDevices?.length" class="rm-card p-5 border-emerald-500/40 space-y-3">
      <div class="flex items-center gap-2 text-xs font-medium text-emerald-500">
        <span class="w-2 h-2 rounded-full bg-emerald-500 led-pulse"></span>
        <span>安全配對中心：偵測到 {{ pendingDevices.length }} 台待核准新節點</span>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div v-for="p in pendingDevices" :key="p.id" class="rm-inset p-3.5 flex items-center justify-between gap-3">
          <div class="min-w-0">
            <div class="text-xs font-semibold rm-text truncate">{{ p.name }} <span class="font-mono rm-text-muted">({{ p.ip }}:{{ p.port }})</span></div>
            <div class="text-[11px] rm-text-muted">類型 {{ p.type }} · Agent v{{ p.agent_version || '2.0' }}</div>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button @click="$emit('approve-node', p.id)" class="px-3 py-1.5 rounded-lg text-xs font-medium rm-btn-primary">核准</button>
            <button @click="$emit('reject-node', p.id)" class="px-2.5 py-1.5 rounded-lg text-xs rm-btn-ghost">忽略</button>
          </div>
        </div>
      </div>
    </div>

    <!-- 4. 全機櫃「進行中專案與跨機任務」即時總覽列 -->
    <section v-if="activeTasks.length" class="rm-card p-6 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 class="text-sm font-semibold rm-text">全機櫃活躍專案與排程進度</h2>
          <p class="text-xs rm-text-muted mt-0.5">即時追蹤各主機正在執行的核心專案與 Xavier 算力佇列，點擊任一項目直達工作台</p>
        </div>
        <span v-if="computeQueue?.queued_count > 0" class="text-[11px] font-mono tabular-nums px-2.5 py-1 rounded-md border border-rack-border rm-text-secondary">
          佇列等待中：{{ computeQueue.queued_count }} 項
        </span>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <button v-for="task in activeTasks" :key="task.id + '_' + task.node_id"
          @click="$emit('navigate', task.target_tab)"
          class="rm-inset p-4 text-left transition hover:border-zinc-500 space-y-2.5 group">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <span class="w-2 h-2 rounded-full shrink-0" :class="projectDotClass(task.status)"></span>
              <span class="text-xs font-semibold rm-text truncate">{{ task.name }}</span>
            </div>
            <span class="text-[11px] font-mono tabular-nums rm-text-secondary shrink-0">
              {{ task.progress_pct }}%
            </span>
          </div>

          <div class="w-full h-1.5 rounded-full bg-rack-border overflow-hidden">
            <div class="h-full rounded-full transition-all duration-500"
              :class="projectBarClass(task.status)"
              :style="{ width: Math.max(4, Math.min(100, task.progress_pct || 0)) + '%' }">
            </div>
          </div>

          <div class="flex items-center justify-between gap-2 text-[11px]">
            <span class="rm-text-muted truncate">{{ task.detail }}</span>
            <span class="font-mono rm-text-muted shrink-0 group-hover:rm-text transition">{{ shortNodeName(task.node_name) }} →</span>
          </div>
        </button>
      </div>
    </section>

    <!-- 5. 運算與主控節點卡片 (每台內嵌「執行專案與進度」清單) -->
    <section class="space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-sm font-semibold rm-text">運算與主控節點</h2>
          <p class="text-xs rm-text-muted mt-0.5">每台機器即時負載、當前執行的專案進度與獨立睡眠策略</p>
        </div>
        <span class="text-xs font-mono tabular-nums rm-text-muted">{{ computeNodes.length }} 台主機</span>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div v-for="node in computeNodes" :key="node.id"
          class="rm-card p-6 flex flex-col justify-between gap-6 transition hover:border-zinc-500/80">
          <div class="space-y-5">
            <!-- 節點標題列 -->
            <div class="flex items-start justify-between gap-3">
              <div class="min-w-0 space-y-1">
                <div class="flex items-center gap-2.5">
                  <span class="w-2 h-2 rounded-full shrink-0" :class="node.online ? 'bg-emerald-500' : 'bg-zinc-500'"></span>
                  <h3 class="text-base font-semibold tracking-tight rm-text truncate">{{ node.name }}</h3>
                </div>
                <div class="flex items-center gap-2 text-xs font-mono rm-text-muted pl-4.5">
                  <span>{{ node.ip }}</span>
                  <span>·</span>
                  <span>{{ node.category || '節點' }}</span>
                </div>
              </div>

              <span class="px-2.5 py-1 rounded-md border border-rack-border text-[11px] font-medium shrink-0"
                :class="node.online ? 'rm-text' : 'rm-text-muted'">
                {{ node.online ? '在線' : '離線' }}
              </span>
            </div>

            <!-- 核心硬體遙測列 (極簡等寬數字) -->
            <div class="grid gap-2.5" :class="node.gpu_util !== undefined ? 'grid-cols-4' : 'grid-cols-3'">
              <div v-if="node.gpu_util !== undefined" class="rm-inset px-3 py-2.5">
                <div class="flex items-center justify-between gap-1">
                  <span class="text-[10px] rm-text-muted">GPU</span>
                  <span v-if="node.gpu_vram_gb > 0" class="text-[10px] font-mono tabular-nums text-emerald-500 truncate"
                    :title="(node.gpu_models || []).join(', ')">
                    VRAM {{ node.gpu_vram_gb }}G
                  </span>
                </div>
                <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ node.gpu_util }}%</div>
              </div>
              <div class="rm-inset px-3 py-2.5">
                <div class="text-[10px] rm-text-muted">CPU</div>
                <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ node.cpu_percent ?? 0 }}%</div>
              </div>
              <div class="rm-inset px-3 py-2.5">
                <div class="text-[10px] rm-text-muted">記憶體</div>
                <div class="text-sm font-semibold font-mono tabular-nums rm-text mt-0.5">{{ node.memory?.percent ?? 0 }}%</div>
              </div>
              <div class="rm-inset px-3 py-2.5">
                <div class="text-[10px] rm-text-muted">溫度 / 功耗</div>
                <div class="text-xs font-semibold font-mono tabular-nums rm-text mt-1 truncate">
                  {{ node.temp_c ? node.temp_c + '°C' : '--' }} · {{ node.power_w ? node.power_w + 'W' : '--' }}
                </div>
              </div>
            </div>

            <!-- 核心新增：該機器「執行中專案與即時進度」清單 -->
            <div class="space-y-2.5 pt-1">
              <div class="flex items-center justify-between">
                <span class="text-[11px] font-medium uppercase tracking-wider rm-text-muted">執行專案與進度</span>
                <span class="text-[11px] font-mono tabular-nums rm-text-muted">{{ nodeWorkloads(node.id).length }} 項</span>
              </div>

              <div class="space-y-2">
                <button v-for="proj in nodeWorkloads(node.id)" :key="proj.id"
                  @click="$emit('navigate', proj.target_tab)"
                  class="w-full rm-inset px-3.5 py-2.5 text-left transition hover:border-zinc-500 space-y-1.5 group">
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-2 min-w-0">
                      <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="projectDotClass(proj.status)"></span>
                      <span class="text-xs font-medium rm-text truncate">{{ proj.name }}</span>
                    </div>
                    <span class="text-[11px] font-mono tabular-nums rm-text-secondary shrink-0">
                      {{ projectStatusBadge(proj) }}
                    </span>
                  </div>

                  <div class="w-full h-1 rounded-full bg-rack-border overflow-hidden">
                    <div class="h-full rounded-full transition-all duration-500"
                      :class="projectBarClass(proj.status)"
                      :style="{ width: Math.max(proj.status === 'offline' || proj.status === 'sleep' ? 0 : 4, Math.min(100, proj.progress_pct || 0)) + '%' }">
                    </div>
                  </div>

                  <div class="flex items-center justify-between gap-2 text-[11px]">
                    <span class="rm-text-muted truncate">{{ proj.detail }}</span>
                    <span class="rm-text-muted opacity-0 group-hover:opacity-100 transition shrink-0">前往 →</span>
                  </div>
                </button>
              </div>
            </div>

            <!-- 網路即時吞吐 (極簡細線 Sparkline) -->
            <div class="flex items-center justify-between gap-4 pt-1 border-t border-rack-border">
              <div class="text-[11px] font-mono tabular-nums rm-text-muted whitespace-nowrap">
                ↓ {{ node.network?.rx_speed || '0 B/s' }} &nbsp; ↑ {{ node.network?.tx_speed || '0 B/s' }}
              </div>
              <svg viewBox="0 0 160 22" class="w-32 h-5 overflow-visible shrink-0 opacity-80">
                <polyline fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"
                  class="text-emerald-500"
                  :points="sparklinePoints(node.network?.sparkline, 160, 22)" />
              </svg>
            </div>

            <!-- Jetson 功耗模式 (極簡膠囊) -->
            <div v-if="node.available_power_modes?.length" class="space-y-2 pt-2 border-t border-rack-border">
              <div class="flex items-center justify-between text-[11px]">
                <span class="rm-text-muted">功耗模式</span>
                <span class="font-mono rm-text-secondary">{{ node.nvpmodel || 'MAXN' }}</span>
              </div>
              <div class="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
                <button v-for="m in node.available_power_modes" :key="m.id"
                  @click="$emit('control', node.id, 'power_mode', { mode_id: m.id })"
                  class="px-2 py-1 rounded-md text-[11px] font-mono border transition truncate"
                  :class="isCurrentMode(node.nvpmodel, m.name) ? 'rm-btn-primary font-semibold' : 'rm-btn-ghost'">
                  {{ m.name }}
                </button>
              </div>
            </div>

            <!-- PCIe / SATA 儲存摘要 -->
            <div v-if="node.storage?.disks?.length" class="flex items-center justify-between text-xs pt-2 border-t border-rack-border">
              <span class="rm-text-muted">儲存池 ({{ node.storage.disks.length }} 顆硬碟)</span>
              <span class="font-mono tabular-nums rm-text-secondary">
                {{ node.storage.summary?.total_capacity_tb }} TB ·
                <span :class="allDisksHealthy(node.storage.disks) ? 'text-emerald-500' : 'text-rose-500'">
                  {{ allDisksHealthy(node.storage.disks) ? 'SMART 正常' : '異常警告' }}
                </span>
              </span>
            </div>

            <!-- 單機夜間睡眠模式 -->
            <div v-if="node.type !== 'master'" class="flex items-center justify-between gap-2 pt-2 border-t border-rack-border text-xs">
              <span class="rm-text-muted">夜間策略</span>
              <select :value="getNodeStrategy(node.id)" @change="changeNodeStrategy(node.id, $event.target.value)"
                class="rm-inset px-2.5 py-1 text-[11px] rm-text outline-none cursor-pointer">
                <option value="default">跟隨全域 ({{ strategyLabel }})</option>
                <option value="suspend">S3 記憶體休眠 (~1W)</option>
                <option value="eco">ECO 降頻靜音 (不斷線)</option>
                <option value="poweroff">S5 完全關機 (0W)</option>
                <option value="keep_awake">保持開機 (不休眠)</option>
              </select>
            </div>
            <!-- 展開式 24h / 7d 歷史監控曲線 (對標 Beszel) -->
            <div v-if="expandedHistory[node.id]" class="rm-inset p-3.5 space-y-3">
              <div class="flex items-center justify-between gap-2">
                <span class="text-[11px] font-medium rm-text-secondary">
                  歷史遙測曲線 ({{ historyHours[node.id] || 24 }}h · {{ historyData[node.id]?.count || 0 }} 點)
                </span>
                <div class="inline-flex items-center gap-1">
                  <button v-for="h in [6, 24, 168]" :key="h" @click="loadNodeHistory(node.id, h)"
                    class="px-2 py-0.5 rounded text-[10px] font-mono border transition"
                    :class="(historyHours[node.id] || 24) === h ? 'rm-btn-primary' : 'rm-btn-ghost'">
                    {{ h === 168 ? '7d' : h + 'h' }}
                  </button>
                </div>
              </div>

              <div v-if="(historyData[node.id]?.points || []).length < 2" class="text-[11px] rm-text-muted py-3 text-center">
                累積時序取樣中（每 60 秒寫入一筆，2 分鐘後即可繪製連續趨勢曲線）
              </div>
              <div v-else class="grid grid-cols-2 gap-3">
                <div class="bg-rack-panel border border-rack-border rounded-lg p-2.5 space-y-1">
                  <div class="flex justify-between text-[10px] font-mono tabular-nums">
                    <span class="rm-text-muted">CPU / GPU</span>
                    <span class="rm-text-secondary">MAX {{ historyData[node.id].summary.cpu_pct.max }}% / {{ historyData[node.id].summary.gpu_pct.max }}%</span>
                  </div>
                  <svg viewBox="0 0 180 42" class="w-full h-10 overflow-visible">
                    <polyline fill="none" stroke="#6366f1" stroke-width="1.5" :points="historyPolyline(node.id, 'cpu_pct', 100)" />
                    <polyline v-if="node.gpu_util !== undefined" fill="none" stroke="#10b981" stroke-width="1.5" :points="historyPolyline(node.id, 'gpu_pct', 100)" />
                  </svg>
                </div>
                <div class="bg-rack-panel border border-rack-border rounded-lg p-2.5 space-y-1">
                  <div class="flex justify-between text-[10px] font-mono tabular-nums">
                    <span class="rm-text-muted">溫度 / 功耗</span>
                    <span class="rm-text-secondary">MAX {{ historyData[node.id].summary.temp_c.max }}°C · {{ historyData[node.id].summary.power_w.max }}W</span>
                  </div>
                  <svg viewBox="0 0 180 42" class="w-full h-10 overflow-visible">
                    <polyline fill="none" stroke="#f59e0b" stroke-width="1.5" :points="historyPolyline(node.id, 'temp_c', 95)" />
                    <polyline fill="none" stroke="#38bdf8" stroke-width="1.5" :points="historyPolyline(node.id, 'power_w', 45)" />
                  </svg>
                </div>
              </div>
            </div>
          </div>

          <!-- 卡片底部操作列 -->
          <div class="pt-4 border-t border-rack-border flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <button @click="$emit('open-ssh', node)" class="px-3 py-1.5 rounded-lg text-xs font-medium rm-btn-ghost transition">
                &gt;_ SSH
              </button>
              <a :href="'/api/remote/rdp/' + node.id" class="px-3 py-1.5 rounded-lg text-xs font-medium rm-btn-ghost transition">
                RDP
              </a>
              <button @click="toggleNodeHistory(node.id)" class="px-3 py-1.5 rounded-lg text-xs font-medium transition"
                :class="expandedHistory[node.id] ? 'rm-btn-primary' : 'rm-btn-ghost'">
                歷史曲線
              </button>
            </div>
            <div v-if="node.type !== 'master'" class="flex items-center gap-2">
              <button v-if="node.has_gpio_relay" @click="$emit('control', node.id, 'power_short_press')"
                class="px-2.5 py-1.5 rounded-lg text-xs rm-btn-ghost transition">開機</button>
              <button v-if="node.has_gpio_relay" @click="$emit('control', node.id, 'power_long_press')"
                class="px-2.5 py-1.5 rounded-lg text-xs border border-rose-500/30 text-rose-500 hover:bg-rose-500/10 transition">斷電</button>
              <button @click="$emit('control', node.id, 'reboot')"
                class="px-2.5 py-1.5 rounded-lg text-xs rm-btn-ghost transition">重啟</button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 6. 夜間省電控制中心 (極簡細框面板) -->
    <section class="rm-card p-6 space-y-4">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div class="space-y-1">
          <div class="flex items-center gap-2.5 flex-wrap">
            <h2 class="text-sm font-semibold rm-text">夜間省電與智慧喚醒</h2>
            <span class="text-[11px] font-mono px-2 py-0.5 rounded border border-rack-border rm-text-secondary">
              {{ nightMode?.active ? '休眠生效中' : '日間全速' }}
            </span>
            <button @click="showCustomNodeModes = !showCustomNodeModes"
              class="text-xs rm-text-secondary hover:rm-text underline underline-offset-4 transition ml-1">
              {{ showCustomNodeModes ? '收合各機自訂' : '自訂各機模式' }}
            </button>
          </div>
          <p class="text-xs rm-text-muted">
            全域策略：{{ strategyLabel }}
            <span v-if="customSummary"> · 各機自訂：{{ customSummary }}</span>
            · 自動保護主控、路由器與交換機不斷線
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <select :value="nightMode?.sleep_strategy || 'suspend'" @change="changeStrategy($event.target.value)"
            class="rm-inset px-3 py-2 text-xs rm-text outline-none">
            <option value="suspend">S3 記憶體休眠 (~1W)</option>
            <option value="eco">ECO 降頻靜音 (不斷線)</option>
            <option value="poweroff">完全關機 (0W)</option>
          </select>
          <button @click="$emit('night-sleep')" :disabled="nightLoading"
            class="px-4 py-2 rounded-lg text-xs font-medium rm-btn-ghost disabled:opacity-50 transition">
            一鍵休眠
          </button>
          <button @click="$emit('night-wake')" :disabled="nightLoading"
            class="px-4 py-2 rounded-lg text-xs font-medium rm-btn-primary disabled:opacity-50 transition">
            一鍵喚醒
          </button>
        </div>
      </div>

      <div v-if="showCustomNodeModes" class="pt-4 border-t border-rack-border grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
        <div v-for="node in customNodeList" :key="node.id"
          class="rm-inset p-3.5 flex items-center justify-between gap-3">
          <div class="min-w-0">
            <div class="text-xs font-medium rm-text truncate flex items-center gap-2">
              <span class="w-1.5 h-1.5 rounded-full" :class="node.online ? 'bg-emerald-500' : 'bg-zinc-500'"></span>
              <span>{{ node.name }}</span>
            </div>
            <div class="text-[11px] font-mono rm-text-muted">{{ node.ip }}</div>
          </div>
          <select :value="getNodeStrategy(node.id)" @change="changeNodeStrategy(node.id, $event.target.value)"
            class="bg-rack-panel border border-rack-border text-xs rm-text rounded-lg px-2 py-1 outline-none shrink-0">
            <option value="default">跟隨全域</option>
            <option value="suspend">S3 休眠</option>
            <option value="eco">ECO 降頻</option>
            <option value="poweroff">S5 關機</option>
            <option value="keep_awake">保持開機</option>
          </select>
        </div>
      </div>
    </section>

    <!-- 7. 底層網路骨幹：交換機與核心路由器 -->
    <section v-if="switchNodes.length || routerNodes.length" class="space-y-4">
      <div>
        <h2 class="text-sm font-semibold rm-text">網路骨幹設施</h2>
        <p class="text-xs rm-text-muted mt-0.5">2.5G / 10G 實體交換機端口連線與核心閘道吞吐</p>
      </div>

      <!-- 交換機卡片 -->
      <div v-for="sw in switchNodes" :key="sw.id" class="rm-card p-6 space-y-5">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-3 flex-wrap">
            <span class="w-2 h-2 rounded-full" :class="sw.online ? 'bg-emerald-500' : 'bg-rose-500'"></span>
            <h3 class="text-sm font-semibold rm-text">{{ sw.name }}</h3>
            <span class="text-xs font-mono rm-text-muted">{{ sw.ip }}</span>
            <span class="text-xs font-mono tabular-nums px-2 py-0.5 rounded border border-rack-border rm-text-secondary">
              {{ activeSwitchPorts(sw) }}/{{ (sw.ports || []).length || 9 }} 埠連線
            </span>
            <span v-if="sw.firmware" class="text-[11px] font-mono rm-text-muted">v{{ sw.firmware }}</span>
            <span v-if="sw.latency_ms" class="text-[11px] font-mono tabular-nums rm-text-muted">{{ sw.latency_ms }} ms</span>
            <span v-if="sw.uptime" class="text-[11px] font-mono rm-text-muted">{{ sw.uptime }}</span>
          </div>
          <a :href="'http://' + sw.ip" target="_blank" class="px-3 py-1.5 rounded-lg text-xs rm-btn-ghost transition">
            交換機後台 ↗
          </a>
        </div>

        <div class="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-9 gap-2.5">
          <div v-for="p in (sw.ports || [])" :key="p.port"
            class="p-3 rounded-lg border text-center transition space-y-1.5"
            :class="isPortUp(p) ? 'rm-inset border-emerald-500/40' : 'bg-rack-dark/40 border-rack-border opacity-55'">
            <div class="flex items-center justify-between">
              <span class="text-[11px] font-mono font-medium rm-text-secondary">P{{ p.port }}</span>
              <span class="w-2 h-2 rounded-full" :class="isPortUp(p) ? (p.type?.includes('10G') ? 'bg-blue-500' : 'bg-emerald-500') : 'bg-zinc-600'"></span>
            </div>
            <div class="text-[11px] font-mono font-semibold tabular-nums" :class="isPortUp(p) ? 'rm-text' : 'rm-text-muted'">
              {{ p.speed || (p.link ? 'Up' : 'Down') }}
            </div>
            <div class="text-[9px] font-mono rm-text-muted">{{ p.type?.includes('10G') ? '10G SFP+' : '2.5G RJ45' }}</div>
          </div>
        </div>
      </div>

      <!-- 路由器卡片 -->
      <div v-for="rt in routerNodes" :key="rt.id" class="rm-card p-6 space-y-5">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-3 flex-wrap">
            <span class="w-2 h-2 rounded-full" :class="rt.online ? 'bg-emerald-500' : 'bg-rose-500'"></span>
            <h3 class="text-sm font-semibold rm-text">{{ rt.name }}</h3>
            <span class="text-xs font-mono rm-text-muted">{{ rt.ip }}</span>
            <span v-if="rt.wan_ip" class="text-xs font-mono rm-text-secondary">WAN {{ rt.wan_ip }}</span>
          </div>
          <div class="flex items-center gap-2">
            <button v-if="rt.clients?.length" @click="showRouterClients = !showRouterClients" class="px-3 py-1.5 rounded-lg text-xs rm-btn-ghost transition">
              連線終端 ({{ rt.client_count || rt.clients.length }})
            </button>
            <a :href="'http://' + rt.ip" target="_blank" class="px-3 py-1.5 rounded-lg text-xs rm-btn-ghost transition">路由器後台 ↗</a>
          </div>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div class="rm-inset p-3.5">
            <div class="text-[11px] rm-text-muted">CPU</div>
            <div class="text-base font-semibold font-mono tabular-nums rm-text mt-0.5">{{ rt.cpu_percent ?? 0 }}%</div>
          </div>
          <div class="rm-inset p-3.5">
            <div class="text-[11px] rm-text-muted">記憶體</div>
            <div class="text-base font-semibold font-mono tabular-nums rm-text mt-0.5">{{ rt.memory?.percent ?? 0 }}%</div>
          </div>
          <div class="rm-inset p-3.5">
            <div class="text-[11px] rm-text-muted">WAN 吞吐</div>
            <div class="text-xs font-mono tabular-nums rm-text mt-1.5">↓ {{ rt.network?.rx_speed || '0 B/s' }} · ↑ {{ rt.network?.tx_speed || '0 B/s' }}</div>
          </div>
          <div class="rm-inset p-3.5">
            <div class="text-[11px] rm-text-muted">區網終端</div>
            <div class="text-xs font-mono tabular-nums rm-text mt-1.5 truncate">{{ rt.client_count || rt.clients?.length || 0 }} 台在線</div>
          </div>
        </div>

        <div v-if="showRouterClients && rt.clients?.length" class="rm-inset p-3.5 max-h-56 overflow-y-auto grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 text-xs">
          <div v-for="c in rt.clients" :key="c.mac || c.ip" class="px-3 py-2 rounded-md bg-rack-panel border border-rack-border flex items-center justify-between gap-2">
            <span class="rm-text truncate">{{ c.name || c.hostname || c.ip }}</span>
            <span class="font-mono rm-text-muted shrink-0">{{ c.ip }}</span>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref, computed, reactive } from 'vue'
import { apiFetch } from '../api'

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
  activeAlertsCount: { type: Number, default: 0 }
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

const switchNodes = computed(() => filteredList.value.filter(n => n.type === 'switch'))
const routerNodes = computed(() => filteredList.value.filter(n => n.type === 'router'))
const computeNodes = computed(() => filteredList.value.filter(n => n.type !== 'switch' && n.type !== 'router'))

const activeTasks = computed(() => props.workloads?.active_tasks || [])

const securityStatusLabel = computed(() => {
  if (props.quantSummary?.kill_switch_active) return '急停鎖定'
  if (props.quantSummary?.breaker_tripped) return '風控熔斷'
  if (props.activeAlertsCount > 0) return `${props.activeAlertsCount} 則告警`
  return '安全運作'
})

const securityStatusDot = computed(() => {
  if (props.quantSummary?.kill_switch_active || props.quantSummary?.breaker_tripped) return 'bg-rose-500 led-pulse'
  if (props.activeAlertsCount > 0) return 'bg-amber-500'
  return 'bg-emerald-500'
})

const strategyLabel = computed(() => {
  const s = props.nightMode?.sleep_strategy || 'suspend'
  if (s === 'eco') return 'ECO 降頻靜音'
  if (s === 'poweroff') return '0W 完全關機'
  return 'S3 記憶體休眠'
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
  if (status === 'busy') return 'bg-blue-500 led-pulse'
  if (status === 'alert') return 'bg-rose-500 led-pulse'
  if (status === 'running') return 'bg-emerald-500'
  if (status === 'sleep') return 'bg-indigo-400'
  return 'bg-zinc-500'
}

function projectBarClass(status) {
  if (status === 'busy') return 'bg-blue-500'
  if (status === 'alert') return 'bg-rose-500'
  if (status === 'running') return 'bg-emerald-500/80'
  if (status === 'sleep') return 'bg-indigo-400/50'
  return 'bg-zinc-500/50'
}

function projectStatusBadge(proj) {
  if (proj.status === 'busy') return `執行中 ${proj.progress_pct}%`
  if (proj.status === 'alert') return '警示'
  if (proj.status === 'sleep') return '休眠'
  if (proj.status === 'offline') return '離線'
  if (proj.progress_pct > 0 && proj.progress_pct < 100) return `${proj.progress_pct}%`
  return proj.status === 'running' ? '運行中' : '待命'
}

function shortNodeName(name) {
  return String(name || '').replace('Developer Kit', '').replace('Controller', '').trim()
}

function isPortUp(p) {
  return p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')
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
  if (strat === 'keep_awake') return '常開'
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
    emit('toast', '請填寫機櫃代碼與名稱', 'error')
    return
  }
  try {
    await apiFetch('/api/racks', { method: 'POST', body: newRack })
    emit('toast', `已建立機櫃 ${newRack.name}`)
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
