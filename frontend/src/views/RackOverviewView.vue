<template>
  <div class="space-y-5">
    <!-- 1. 多機櫃切換列 (Multi-Rack Bar) + 待核准新節點安全橫幅 -->
    <div class="flex flex-wrap items-center justify-between gap-2 bg-rack-panel/80 border border-rack-border rounded-xl p-2.5">
      <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
        <button @click="selectedRack = 'all'"
          :class="selectedRack === 'all' ? 'bg-sky-600 text-white font-semibold' : 'bg-slate-900 text-slate-400 hover:text-white'"
          class="px-3 py-1.5 rounded-lg text-xs whitespace-nowrap transition">
          全部機櫃 ({{ Object.keys(nodes || {}).length }})
        </button>
        <button v-for="r in racks" :key="r.id" @click="selectedRack = r.id"
          :class="selectedRack === r.id ? 'bg-sky-600 text-white font-semibold' : 'bg-slate-900 text-slate-400 hover:text-white'"
          class="px-3 py-1.5 rounded-lg text-xs whitespace-nowrap transition">
          🗄️ {{ r.name }}
        </button>
        <button @click="showAddRack = !showAddRack"
          class="px-2.5 py-1.5 rounded-lg text-xs bg-slate-900/90 border border-dashed border-slate-700 hover:border-amber-400 text-amber-300 whitespace-nowrap transition">
          + 新增機櫃 <span v-if="!license?.is_pro" class="text-[10px] ml-0.5 px-1 rounded bg-amber-500/20">PRO</span>
        </button>
      </div>
      <div class="flex items-center gap-2 text-xs text-slate-300">
        <span class="px-2.5 py-1 rounded-lg bg-slate-900 border border-slate-800 font-mono text-amber-300">
          ⚡ 整櫃即時功耗: {{ energyLive?.total_watts ?? '--' }} W
        </span>
      </div>
    </div>

    <!-- 新增機櫃表單 -->
    <div v-if="showAddRack" class="bg-rack-panel border border-amber-500/40 rounded-xl p-4 flex flex-wrap items-end gap-3">
      <div>
        <label class="block text-xs text-slate-400 mb-1">機櫃代碼 (英文)</label>
        <input v-model="newRack.id" class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs font-mono" placeholder="rack_lab2" />
      </div>
      <div>
        <label class="block text-xs text-slate-400 mb-1">機櫃名稱</label>
        <input v-model="newRack.name" class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs" placeholder="二號 AI 推論櫃" />
      </div>
      <div>
        <label class="block text-xs text-slate-400 mb-1">位置</label>
        <input v-model="newRack.location" class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs" placeholder="實驗室 B" />
      </div>
      <button @click="createRack" class="px-4 py-1.5 bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs rounded-lg">建立機櫃</button>
    </div>

    <!-- 2. 待核准新設備安全配對橫幅 -->
    <div v-if="pendingDevices?.length" class="bg-emerald-950/60 border border-emerald-500/40 rounded-2xl p-4 space-y-3">
      <div class="flex items-center justify-between">
        <div class="text-sm font-bold text-emerald-300 flex items-center gap-2">
          <span class="w-2.5 h-2.5 rounded-full bg-emerald-400 led-pulse"></span>
          🛡️ 安全配對中心：發現 {{ pendingDevices.length }} 台未核准新節點 (需管理員授權才派發控制金鑰)
        </div>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-2.5">
        <div v-for="p in pendingDevices" :key="p.id" class="flex items-center justify-between gap-2 bg-slate-950/80 border border-emerald-500/20 rounded-xl p-3">
          <div class="min-w-0">
            <div class="text-sm font-semibold text-white truncate">{{ p.name }} <span class="text-xs font-mono text-sky-400">({{ p.ip }}:{{ p.port }})</span></div>
            <div class="text-[11px] text-slate-400">類型: {{ p.type }} · Agent v{{ p.agent_version || '2.0' }}</div>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <button @click="$emit('approve-node', p.id)" class="px-3 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold rounded-lg">✓ 核准配對</button>
            <button @click="$emit('reject-node', p.id)" class="px-2.5 py-1.5 bg-slate-800 hover:bg-rose-600 text-slate-300 hover:text-white text-xs rounded-lg">忽略</button>
          </div>
        </div>
      </div>
    </div>

    <!-- 3. 🌙 夜間省電控制中心 (一鍵休眠 / 一鍵智慧喚醒) -->
    <div class="bg-gradient-to-r from-indigo-950/70 via-rack-panel to-slate-900 border border-indigo-500/30 rounded-2xl p-4 sm:p-5 shadow-lg space-y-3">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div class="space-y-1">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-base sm:text-lg font-bold text-indigo-200">🌙 晚上模式 · 一鍵休眠與智慧喚醒</span>
            <span class="text-[11px] px-2 py-0.5 rounded-full border font-semibold"
              :class="nightMode?.active ? 'bg-indigo-500/20 text-indigo-200 border-indigo-400/40' : 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'">
              {{ nightMode?.active ? '夜間休眠生效中' : '日間全速運行中' }}
            </span>
            <button @click="showCustomNodeModes = !showCustomNodeModes"
              class="px-2.5 py-0.5 rounded-lg bg-indigo-500/20 hover:bg-indigo-500/35 text-indigo-200 border border-indigo-400/30 text-xs font-medium transition flex items-center gap-1.5 ml-1">
              <span>⚙️ 自訂各機模式</span>
              <span class="text-[10px]">{{ showCustomNodeModes ? '▲' : '▼' }}</span>
            </button>
          </div>
          <p class="text-xs text-slate-400">
            全域策略：<strong class="text-indigo-300">{{ strategyLabel }}</strong>
            <span v-if="customSummary" class="text-slate-300"> · 各機自訂：<strong class="text-amber-300">{{ customSummary }}</strong></span>
            · 受控算力節點：{{ (nightMode?.target_devices || []).join(', ') || 'jetson_agx, jetson_nano' }}（自動保護主控、路由器與交換機不斷線）
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <select :value="nightMode?.sleep_strategy || 'suspend'" @change="changeStrategy($event.target.value)"
            class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200 outline-none">
            <option value="suspend">S3 記憶體休眠 (~1W 極速秒醒)</option>
            <option value="eco">ECO 降頻靜音模式 (不斷線)</option>
            <option value="poweroff">完全關機 (0W 搭配 GPIO/WoL 喚醒)</option>
          </select>
          <button @click="$emit('night-sleep')" :disabled="nightLoading"
            class="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold rounded-xl transition shadow">
            🌙 一鍵休眠
          </button>
          <button @click="$emit('night-wake')" :disabled="nightLoading"
            class="px-4 py-2 bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 text-xs font-bold rounded-xl transition shadow">
            ☀️ 一鍵喚醒
          </button>
        </div>
      </div>

      <!-- 展開：每一台節點獨立睡眠模式設定面板 -->
      <div v-if="showCustomNodeModes" class="pt-3 border-t border-indigo-500/20 space-y-2.5">
        <div class="flex items-center justify-between text-xs text-indigo-200 font-semibold">
          <span>🖥️ 每一台節點專屬睡眠模式</span>
          <span class="text-[11px] text-slate-400">若設為「跟隨全域預設」，將自動採用右上方選取的模式</span>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2.5">
          <div v-for="node in customNodeList" :key="node.id"
            class="bg-slate-900/90 border border-slate-800 rounded-xl p-3 flex items-center justify-between gap-3">
            <div class="min-w-0">
              <div class="text-xs font-bold text-white truncate flex items-center gap-1.5">
                <span class="w-2 h-2 rounded-full" :class="node.online ? 'bg-emerald-400 led-pulse' : 'bg-slate-600'"></span>
                <span>{{ node.name }}</span>
              </div>
              <div class="text-[10px] font-mono text-slate-400">{{ node.ip }} · {{ node.id }}</div>
            </div>

            <select :value="getNodeStrategy(node.id)" @change="changeNodeStrategy(node.id, $event.target.value)"
              class="bg-slate-950 border border-slate-700 text-xs text-slate-200 rounded-lg px-2 py-1.5 outline-none font-medium shrink-0 focus:border-indigo-400 transition"
              :class="getNodeStrategy(node.id) !== 'default' ? 'border-amber-500/50 text-amber-200' : ''">
              <option value="default">跟隨全域 ({{ strategyLabel }})</option>
              <option value="suspend">🌙 S3 記憶體休眠 (~1W)</option>
              <option value="eco">🍃 ECO 降頻靜音 (不斷線)</option>
              <option value="poweroff">🔌 S5 完全關機 (0W)</option>
              <option value="keep_awake">⚡ 保持開機 (不休眠)</option>
            </select>
          </div>
        </div>
      </div>
    </div>

    <!-- 4. 1U 交換機視覺化端口面板 (支援 CM754 / SNMP) -->
    <div v-for="sw in switchNodes" :key="sw.id" class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2.5 flex-wrap">
          <span class="px-2 py-0.5 text-[11px] rounded bg-sky-500/15 text-sky-300 border border-sky-500/30 font-semibold">網路交換機</span>
          <h3 class="text-base sm:text-lg font-bold text-white">{{ sw.name }}</h3>
          <span class="text-xs font-mono text-slate-400">{{ sw.ip }}</span>
          <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">驅動: {{ sw.driver || 'cm754' }}</span>
          <span class="px-2 py-0.5 text-xs font-mono rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/25 font-semibold">
            {{ (sw.ports || []).filter(p => p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')).length }}/{{ (sw.ports || []).length || 9 }} 埠連線
          </span>
          <span v-if="sw.mac" class="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-900 text-slate-400 border border-slate-800">MAC: {{ sw.mac }}</span>
          <span v-if="sw.firmware" class="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-900 text-slate-400 border border-slate-800">韌體: v{{ sw.firmware }}</span>
          <span v-if="sw.latency_ms" class="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-900 text-sky-400 border border-slate-800">延遲: {{ sw.latency_ms }} ms</span>
          <span v-if="sw.uptime" class="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-900 text-emerald-400 border border-slate-800">運行: {{ sw.uptime }}</span>
        </div>
        <div class="flex items-center gap-2">
          <a :href="'http://' + sw.ip" target="_blank" class="px-3 py-1 rounded-lg bg-sky-600/20 hover:bg-sky-600/40 text-sky-300 border border-sky-500/30 text-xs transition">打開交換機後台 ↗</a>
          <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold border"
            :class="sw.online ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' : 'bg-rose-500/15 text-rose-300 border-rose-500/30'">
            {{ sw.online ? '在線' : '離線' }}
          </span>
        </div>
      </div>

      <div class="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-9 gap-2.5">
        <div v-for="p in (sw.ports || [])" :key="p.port"
          class="p-2.5 rounded-xl border text-center transition flex flex-col justify-between"
          :class="(p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')) ? 'bg-slate-900 border-emerald-500/40 shadow-sm shadow-emerald-500/10' : 'bg-slate-950/60 border-slate-800/80 opacity-60'">
          <div class="flex items-center justify-between px-1">
            <span class="text-[11px] font-mono font-bold" :class="(p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')) ? 'text-slate-200' : 'text-slate-500'">
              P{{ p.port }}
            </span>
            <span class="w-2.5 h-2.5 rounded-full"
              :class="(p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')) ? (p.type?.includes('10G') ? 'bg-sky-400 led-pulse ring-2 ring-sky-400/30' : 'bg-emerald-400 led-pulse ring-2 ring-emerald-400/30') : 'bg-slate-700'"></span>
          </div>
          <div class="my-2">
            <span class="text-[11px] font-bold font-mono px-1.5 py-0.5 rounded inline-block"
              :class="(p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')) ? 'bg-emerald-950/80 text-emerald-300 border border-emerald-500/30 shadow-inner' : 'text-slate-500 bg-slate-900/60'">
              {{ p.speed || (p.link ? 'Up' : 'Down') }}
            </span>
          </div>
          <div class="text-[9px] font-mono" :class="(p.link === true || p.status === 'Up' || (p.speed && p.speed !== 'Down')) ? 'text-slate-400' : 'text-slate-600'">
            {{ p.type?.includes('10G') ? '10G SFP+' : '2.5G RJ45' }}
          </div>
        </div>
      </div>
    </div>

    <!-- 5. 1U 路由器閘道面板 (支援 ASUS / OpenWrt / UniFi / MikroTik) -->
    <div v-for="rt in routerNodes" :key="rt.id" class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2.5 flex-wrap">
          <span class="px-2 py-0.5 text-[11px] rounded bg-amber-500/15 text-amber-300 border border-amber-500/30 font-semibold">核心閘道器</span>
          <h3 class="text-base sm:text-lg font-bold text-white">{{ rt.name }}</h3>
          <span class="text-xs font-mono text-slate-400">{{ rt.ip }}</span>
          <span v-if="rt.wan_ip" class="text-xs font-mono px-2 py-0.5 rounded bg-slate-900 text-sky-300 border border-slate-800">WAN: {{ rt.wan_ip }}</span>
        </div>
        <div class="flex items-center gap-2">
          <button v-if="rt.clients?.length" @click="showRouterClients = !showRouterClients" class="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200">
            連線裝置 ({{ rt.client_count || rt.clients.length }}) {{ showRouterClients ? '▲' : '▼' }}
          </button>
          <a :href="'http://' + rt.ip" target="_blank" class="px-3 py-1 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/30 text-xs">路由器後台 ↗</a>
          <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold border"
            :class="rt.online ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' : 'bg-rose-500/15 text-rose-300 border-rose-500/30'">
            {{ rt.online ? '在線' : '離線' }}
          </span>
        </div>
      </div>

      <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3">
          <div class="text-xs text-slate-400">CPU 負載</div>
          <div class="text-lg font-bold text-sky-300 font-mono">{{ rt.cpu_percent ?? 0 }}%</div>
        </div>
        <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3">
          <div class="text-xs text-slate-400">記憶體使用</div>
          <div class="text-lg font-bold text-indigo-300 font-mono">{{ rt.memory?.percent ?? 0 }}%</div>
        </div>
        <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3">
          <div class="text-xs text-slate-400">WAN 即時吞吐</div>
          <div class="text-xs font-mono text-emerald-300 mt-1">↓ {{ rt.network?.rx_speed || '0 B/s' }} · ↑ {{ rt.network?.tx_speed || '0 B/s' }}</div>
        </div>
        <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3">
          <div class="text-xs text-slate-400">Wi-Fi / 區網終端</div>
          <div class="text-xs text-slate-200 mt-1 truncate">{{ rt.wifi?.ssid_5g || rt.wifi?.ssid_2g || rt.model || 'Active' }} ({{ rt.client_count || rt.clients?.length || 0 }} 台)</div>
        </div>
      </div>

      <div v-if="showRouterClients && rt.clients?.length" class="bg-slate-950/80 border border-slate-800 rounded-xl p-3 max-h-56 overflow-y-auto">
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 text-xs">
          <div v-for="c in rt.clients" :key="c.mac || c.ip" class="p-2 rounded-lg bg-slate-900 border border-slate-800 flex items-center justify-between gap-2">
            <span class="font-medium text-slate-200 truncate">{{ c.name || c.hostname || c.ip }}</span>
            <span class="font-mono text-sky-400 shrink-0">{{ c.ip }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 6. 運算與主控節點響應式卡片網格 (<1024px 單欄不擠壓，>=1024px 雙欄對齊) -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4 sm:gap-5">
      <div v-for="node in computeNodes" :key="node.id"
        class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 flex flex-col justify-between space-y-4 shadow-lg">
        <div class="space-y-4">
          <!-- 卡片標題列 -->
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0 flex-wrap">
              <span class="px-2 py-0.5 text-[11px] rounded font-semibold shrink-0 border"
                :class="node.category === '算力' ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' : (node.category === '中控' ? 'bg-amber-500/15 text-amber-300 border-amber-500/30' : 'bg-sky-500/15 text-sky-300 border-sky-500/30')">
                {{ node.category || '節點' }}
              </span>
              <h3 class="text-base sm:text-lg font-bold text-white break-words">{{ node.name }}</h3>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <span class="text-xs font-mono text-slate-400">{{ node.ip }}</span>
              <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold border whitespace-nowrap"
                :class="node.online ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' : 'bg-rose-500/15 text-rose-300 border-rose-500/30'">
                {{ node.online ? '在線' : '離線' }}
              </span>
            </div>
          </div>

          <!-- 核心硬體指標方塊 -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <div v-if="node.gpu_util !== undefined" class="bg-slate-900/75 border border-slate-800 rounded-xl p-2.5 text-center">
              <div class="text-[11px] text-slate-400">GPU 負載</div>
              <div class="text-lg font-bold text-emerald-400 font-mono">{{ node.gpu_util }}%</div>
            </div>
            <div class="bg-slate-900/75 border border-slate-800 rounded-xl p-2.5 text-center">
              <div class="text-[11px] text-slate-400">CPU 負載</div>
              <div class="text-lg font-bold text-indigo-300 font-mono">{{ node.cpu_percent ?? 0 }}%</div>
            </div>
            <div class="bg-slate-900/75 border border-slate-800 rounded-xl p-2.5 text-center">
              <div class="text-[11px] text-slate-400">記憶體 ({{ node.memory?.used_gb ?? 0 }}/{{ node.memory?.total_gb ?? 0 }}G)</div>
              <div class="text-lg font-bold text-sky-300 font-mono">{{ node.memory?.percent ?? 0 }}%</div>
            </div>
            <div class="bg-slate-900/75 border border-slate-800 rounded-xl p-2.5 text-center">
              <div class="text-[11px] text-slate-400">溫度 / 即時功耗</div>
              <div class="text-sm font-bold text-amber-300 font-mono mt-0.5">
                {{ node.temp_c ? node.temp_c + '°C' : '--' }} · {{ node.power_w ? node.power_w + 'W' : '--' }}
              </div>
            </div>
          </div>

          <!-- 即時網路吞吐與 SVG Sparkline -->
          <div class="bg-slate-900/70 border border-slate-800 rounded-xl p-3 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <span class="text-slate-400 flex items-center gap-1.5">
                <span class="w-2 h-2 rounded-full" :class="node.online ? 'bg-emerald-400' : 'bg-slate-600'"></span>
                網路即時吞吐 (波動)
              </span>
              <span class="font-mono text-emerald-300">↓ {{ node.network?.rx_speed || '0 B/s' }} &nbsp; <span class="text-sky-300">↑ {{ node.network?.tx_speed || '0 B/s' }}</span></span>
            </div>
            <svg viewBox="0 0 200 32" class="w-full h-7 overflow-visible">
              <polyline fill="none" stroke="#34d399" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"
                :points="sparklinePoints(node.network?.sparkline)" />
            </svg>
          </div>

          <!-- Jetson 多檔位功耗模式切換器 -->
          <div v-if="node.available_power_modes?.length" class="bg-slate-900/70 border border-slate-800 rounded-xl p-3 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <span class="text-slate-300 font-medium">⚡ 功耗模式設定 ({{ node.available_power_modes.length }} 組模式)</span>
              <span class="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 font-mono text-[11px]">當前: {{ node.nvpmodel || 'MAXN' }}</span>
            </div>
            <div class="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
              <button v-for="m in node.available_power_modes" :key="m.id"
                @click="$emit('control', node.id, 'power_mode', { mode_id: m.id })"
                class="px-2 py-1.5 rounded-lg text-[11px] font-mono border transition truncate"
                :class="isCurrentMode(node.nvpmodel, m.name) ? 'bg-sky-600 text-white border-sky-400 font-bold' : 'bg-slate-950/80 text-slate-300 border-slate-800 hover:border-sky-500/50'">
                {{ m.name }}
              </button>
            </div>
          </div>

          <!-- PCIe NAS 實體硬碟與 SMART 摘要條 -->
          <div v-if="node.storage?.disks?.length" class="bg-slate-900/70 border border-slate-800 rounded-xl px-3.5 py-2.5 flex items-center justify-between text-xs">
            <span class="text-sky-300 font-medium">💾 PCIe / SATA 儲存池 ({{ node.storage.disks.length }} 顆硬碟)</span>
            <span class="font-mono text-slate-300">
              {{ node.storage.summary?.total_capacity_tb }} TB · SMART
              <span :class="allDisksHealthy(node.storage.disks) ? 'text-emerald-400' : 'text-rose-400'">
                {{ allDisksHealthy(node.storage.disks) ? '全數健康' : '異常警告' }}
              </span>
            </span>
          </div>

          <!-- 每台專屬夜間睡眠模式快捷調整 -->
          <div v-if="node.type !== 'master'" class="py-1.5 px-3 rounded-xl bg-slate-900/60 border border-slate-800/80 flex items-center justify-between text-xs">
            <span class="text-slate-400 font-mono text-[11px] flex items-center gap-1.5">
              <span>🌙 夜間睡眠模式:</span>
            </span>
            <select :value="getNodeStrategy(node.id)" @change="changeNodeStrategy(node.id, $event.target.value)"
              class="bg-slate-950 border border-slate-700 rounded-lg px-2 py-0.5 text-[11px] text-slate-200 outline-none focus:border-indigo-400 transition"
              :class="getNodeStrategy(node.id) !== 'default' ? 'border-amber-500/50 text-amber-200' : ''">
              <option value="default">跟隨全域預設 ({{ strategyLabel }})</option>
              <option value="suspend">🌙 S3 記憶體休眠</option>
              <option value="eco">🍃 ECO 降頻靜音</option>
              <option value="poweroff">🔌 S5 完全關機</option>
              <option value="keep_awake">⚡ 保持開機 (不休眠)</option>
            </select>
          </div>
        </div>

        <!-- 底部操作按鈕列 -->
        <div class="pt-2 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-1.5">
            <button @click="$emit('open-ssh', node)" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold transition">
              &gt;_ Web SSH
            </button>
            <a :href="'/api/remote/rdp/' + node.id" class="px-3 py-1.5 rounded-lg bg-emerald-600/80 hover:bg-emerald-600 text-white text-xs font-semibold transition">
              🖥️ 遠端桌面
            </a>
          </div>
          <div v-if="node.type !== 'master'" class="flex items-center gap-1.5">
            <button v-if="node.has_gpio_relay" @click="$emit('control', node.id, 'power_short_press')"
              class="px-2.5 py-1.5 rounded-lg bg-emerald-700/70 hover:bg-emerald-600 text-white text-xs transition">GPIO開機</button>
            <button v-if="node.has_gpio_relay" @click="$emit('control', node.id, 'power_long_press')"
              class="px-2.5 py-1.5 rounded-lg bg-rose-700/80 hover:bg-rose-600 text-white text-xs transition">長按斷電</button>
            <button @click="$emit('control', node.id, 'reboot')"
              class="px-2.5 py-1.5 rounded-lg bg-amber-600/80 hover:bg-amber-500 text-white text-xs transition">軟重啟</button>
          </div>
        </div>
      </div>
    </div>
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
  license: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['control', 'open-ssh', 'night-sleep', 'night-wake', 'night-settings', 'approve-node', 'reject-node', 'refresh', 'toast'])

const selectedRack = ref('all')
const showRouterClients = ref(false)
const showAddRack = ref(false)
const newRack = reactive({ id: '', name: '', location: '' })

const filteredList = computed(() => {
  const list = Object.values(props.nodes || {})
  if (selectedRack.value === 'all') return list
  return list.filter(n => (n.rack_id || 'default') === selectedRack.value)
})

const switchNodes = computed(() => filteredList.value.filter(n => n.type === 'switch'))
const routerNodes = computed(() => filteredList.value.filter(n => n.type === 'router'))
const computeNodes = computed(() => filteredList.value.filter(n => n.type !== 'switch' && n.type !== 'router'))

const strategyLabel = computed(() => {
  const s = props.nightMode?.sleep_strategy || 'suspend'
  if (s === 'eco') return 'ECO 低功耗靜音'
  if (s === 'poweroff') return '0W 完全關機'
  return 'S3 記憶體休眠'
})

const showCustomNodeModes = ref(false)

const customNodeList = computed(() => {
  if (props.nightMode?.controllable_nodes?.length) {
    return props.nightMode.controllable_nodes
  }
  return computeNodes.value.filter(n => n.type !== 'master')
})

function getNodeStrategy(nodeId) {
  return props.nightMode?.node_strategies?.[nodeId] || 'default'
}

function getNodeStrategyLabel(strat) {
  if (strat === 'suspend') return 'S3 休眠'
  if (strat === 'eco') return 'ECO 降頻'
  if (strat === 'poweroff') return '0W 關機'
  if (strat === 'keep_awake') return '保持開機'
  return `跟隨全域 (${strategyLabel.value})`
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
  const c = current.toUpperCase()
  const b = btnName.toUpperCase().split('(')[0].trim()
  return c.includes(b) || b.includes(c)
}

function allDisksHealthy(disks) {
  return (disks || []).every(d => d.smart_healthy !== false)
}

function sparklinePoints(arr) {
  const vals = Array.isArray(arr) && arr.length >= 2 ? arr : [5, 8, 6, 10, 9, 12, 8, 10]
  const max = Math.max(...vals, 10)
  const step = 200 / (vals.length - 1)
  return vals.map((v, i) => `${(i * step).toFixed(1)},${(30 - (v / max) * 26).toFixed(1)}`).join(' ')
}

async function createRack() {
  try {
    await apiFetch('/api/racks', { method: 'POST', body: newRack })
    showAddRack.value = false
    newRack.id = ''
    newRack.name = ''
    newRack.location = ''
    emit('toast', '新機櫃分組已建立')
    emit('refresh')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}
</script>
