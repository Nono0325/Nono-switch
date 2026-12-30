<template>
  <div class="min-h-screen flex flex-col bg-rack-dark rm-text transition-colors duration-200">
    <!-- 載入中畫面 -->
    <div v-if="bootState === 'loading'" class="min-h-screen flex flex-col items-center justify-center gap-3">
      <div class="w-5 h-5 rounded-full border-2 border-zinc-500 border-t-transparent animate-spin"></div>
      <div class="text-xs tracking-wide rm-text-muted">{{ $t('正在載入 Rack Master...') }}</div>
    </div>

    <!-- 首次開機設定精靈 -->
    <OnboardingWizard v-else-if="bootState === 'onboarding'" @completed="handleAuthReady" @open-legal="legalModalOpen = true" />

    <!-- 管理員安全登入頁 -->
    <LoginView v-else-if="bootState === 'login'" :setup-info="setupInfo" @logged-in="handleAuthReady" @open-legal="legalModalOpen = true" />

    <!-- 極簡編輯風可摺疊左側邊欄工作站 (GEMINI.md) -->
    <template v-else>
      <div class="min-h-screen flex bg-rack-dark rm-text">
        <!-- 手機端側欄遮罩 -->
        <div v-if="mobileNavOpen" @click="mobileNavOpen = false"
          class="fixed inset-0 z-40 bg-black/40 lg:hidden"></div>

        <!-- 左側導航邊欄：純白／單色極簡細邊框，零漸層、零陰影、統一線條圖示 -->
        <aside
          class="fixed lg:sticky top-0 left-0 z-50 h-screen flex flex-col bg-rack-panel border-r border-rack-border transition-all duration-150 shrink-0"
          :class="[
            sidebarCollapsed ? 'lg:w-[64px]' : 'lg:w-[236px]',
            mobileNavOpen ? 'translate-x-0 w-[252px]' : '-translate-x-full lg:translate-x-0'
          ]">
          <!-- 品牌標頭 -->
          <div class="h-14 flex items-center border-b border-rack-border shrink-0"
            :class="sidebarCollapsed && !mobileNavOpen ? 'justify-center px-2' : 'justify-between px-4'">
            <button v-show="!sidebarCollapsed || mobileNavOpen" @click="selectNav('rack')" class="flex items-center gap-2.5 min-w-0 text-left">
              <span class="w-7 h-7 rounded-md rm-btn-primary flex items-center justify-center text-xs font-semibold tracking-tight shrink-0">R</span>
              <div class="min-w-0">
                <div class="text-xs font-semibold tracking-tight rm-text truncate">RACK MASTER</div>
                <div class="text-[10px] font-mono tabular-nums rm-text-muted truncate">{{ rackName }} · v{{ appVersion }}</div>
              </div>
            </button>
            <button @click="toggleSidebar"
              class="hidden lg:inline-flex items-center justify-center rounded-md rm-btn-ghost transition-colors duration-150 shrink-0"
              :class="sidebarCollapsed ? 'w-8 h-8' : 'w-7 h-7 border-transparent'"
              :title="sidebarCollapsed ? $t('展開側邊欄') : $t('收合側邊欄')">
              <EditorialIcon :name="sidebarCollapsed ? 'chevron-right' : 'chevron-left'" :size="15" />
            </button>
            <button @click="mobileNavOpen = false" class="lg:hidden inline-flex items-center justify-center w-7 h-7 rounded-md rm-btn-ghost">
              <EditorialIcon name="x" :size="15" />
            </button>
          </div>

          <!-- 分群直達選單（我的常用釘選 + 可摺疊群組） -->
          <nav class="flex-1 overflow-y-auto px-2.5 py-3.5 space-y-4 no-scrollbar">
            <!-- 我的常用（頂部釘選） -->
            <div v-if="pinnedNavItems.length" class="space-y-0.5 pb-3 border-b border-rack-border">
              <div v-show="!sidebarCollapsed || mobileNavOpen"
                class="px-2.5 pb-1 text-[10px] font-medium uppercase tracking-wider rm-text-muted flex items-center justify-between">
                <span>{{ $t('我的常用') }}</span>
                <span class="font-mono tabular-nums text-[10px]">{{ pinnedNavItems.length }}</span>
              </div>
              <div v-for="item in pinnedNavItems" :key="'pin-' + item.id" class="relative group flex items-center">
                <button
                  @click="selectNav(item.id)" @mouseenter="prefetchTab(item.id)"
                  :title="sidebarCollapsed ? item.label : ''"
                  class="w-full flex items-center gap-2 py-1.5 rounded-md text-xs transition-colors duration-150"
                  :class="[
                    sidebarCollapsed && !mobileNavOpen ? 'justify-center px-0' : 'justify-between px-2.5 pr-7',
                    currentTab === item.id
                      ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)] font-medium'
                      : 'rm-text-secondary hover:rm-text hover:bg-[var(--rm-hover)] font-normal'
                  ]">
                  <div class="flex items-center gap-2.5 min-w-0">
                    <EditorialIcon :name="item.iconName || item.id" :size="15" />
                    <span v-show="!sidebarCollapsed || mobileNavOpen" class="truncate">{{ item.label }}</span>
                  </div>
                  <div v-show="!sidebarCollapsed || mobileNavOpen" class="flex items-center gap-1.5 shrink-0">
                    <span v-if="item.dot" class="w-1.5 h-1.5 rounded-full" :class="item.dot"></span>
                    <span v-if="item.badge" class="text-[10px] font-mono tabular-nums px-1.5 py-0.2 rounded border"
                      :class="currentTab === item.id ? 'border-current/25 opacity-90' : 'border-rack-border rm-text-muted'">
                      {{ item.badge }}
                    </span>
                  </div>
                </button>
                <button v-show="!sidebarCollapsed || mobileNavOpen"
                  @click.stop="togglePinTab(item.id)"
                  :title="$t('取消釘選')"
                  class="absolute right-1.5 opacity-0 group-hover:opacity-100 p-1 transition-opacity duration-150"
                  :class="currentTab === item.id ? 'text-[var(--rm-accent-fg)]' : 'rm-text-muted hover:rm-text'">
                  <EditorialIcon name="star-filled" :size="12" />
                </button>
              </div>
            </div>

            <div v-for="grp in navGroups" :key="grp.id" class="space-y-0.5">
              <button v-show="!sidebarCollapsed || mobileNavOpen"
                @click="toggleNavGroup(grp.id)"
                class="w-full px-2.5 py-1 text-[10px] font-medium uppercase tracking-wider rm-text-muted hover:rm-text flex items-center justify-between transition-colors duration-150">
                <span>{{ grp.label }}</span>
                <EditorialIcon :name="isGroupCollapsed(grp.id) ? 'chevron-right' : 'chevron-down'" :size="12" />
              </button>
              <template v-if="sidebarCollapsed && !mobileNavOpen || !isGroupCollapsed(grp.id)">
                <div v-for="item in grp.items" :key="item.id" class="relative group flex items-center">
                  <button
                    @click="selectNav(item.id)" @mouseenter="prefetchTab(item.id)"
                    :title="sidebarCollapsed ? item.label : ''"
                    class="w-full flex items-center gap-2 py-1.5 rounded-md text-xs transition-colors duration-150"
                    :class="[
                      sidebarCollapsed && !mobileNavOpen ? 'justify-center px-0' : 'justify-between px-2.5 pr-7',
                      currentTab === item.id
                        ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)] font-medium'
                        : 'rm-text-secondary hover:rm-text hover:bg-[var(--rm-hover)] font-normal'
                    ]">
                    <div class="flex items-center gap-2.5 min-w-0">
                      <EditorialIcon :name="item.iconName || item.id" :size="15" />
                      <span v-show="!sidebarCollapsed || mobileNavOpen" class="truncate">{{ item.label }}</span>
                    </div>
                    <div v-show="!sidebarCollapsed || mobileNavOpen" class="flex items-center gap-1.5 shrink-0">
                      <span v-if="item.dot" class="w-1.5 h-1.5 rounded-full" :class="item.dot"></span>
                      <span v-if="item.badge" class="text-[10px] font-mono tabular-nums px-1.5 py-0.2 rounded border"
                        :class="currentTab === item.id ? 'border-current/25 opacity-90' : 'border-rack-border rm-text-muted'">
                        {{ item.badge }}
                      </span>
                    </div>
                  </button>
                  <button v-show="!sidebarCollapsed || mobileNavOpen"
                    @click.stop="togglePinTab(item.id)"
                    :title="isTabPinned(item.id) ? $t('取消釘選') : $t('釘選到常用')"
                    class="absolute right-1.5 p-1 transition-opacity duration-150"
                    :class="currentTab === item.id
                      ? 'text-[var(--rm-accent-fg)] opacity-80 hover:opacity-100'
                      : (isTabPinned(item.id) ? 'opacity-70 rm-text hover:opacity-100' : 'opacity-0 group-hover:opacity-60 hover:!opacity-100 rm-text-muted')">
                    <EditorialIcon :name="isTabPinned(item.id) ? 'star-filled' : 'star'" :size="12" />
                  </button>
                </div>
              </template>
            </div>
          </nav>

          <!-- 邊欄底部：情境精簡切換 + 即時連線狀態 -->
          <div class="p-3 border-t border-rack-border shrink-0 space-y-2">
            <div v-show="!sidebarCollapsed || mobileNavOpen" class="space-y-1">
              <div class="text-[10px] font-medium rm-text-muted px-1">{{ $t('工作區情境') }}</div>
              <select
                v-model="workspaceProfile"
                @change="saveWorkspaceProfile"
                class="w-full px-2 py-1 text-[11px] rounded border border-rack-border bg-rack-dark rm-text"
              >
                <option value="full">{{ $t('全能完整模式') }}</option>
                <option value="core">{{ $t('極簡核心模式 (Core 4 頁)') }}</option>
                <option value="nas">{{ $t('私有雲 NAS 模式') }}</option>
                <option value="ai">{{ $t('AI 算力池模式') }}</option>
              </select>
            </div>
            <div class="flex items-center gap-2 py-1 text-[11px] rm-text-secondary"
              :class="sidebarCollapsed && !mobileNavOpen ? 'justify-center px-0' : 'justify-between px-1.5'">
              <div class="flex items-center gap-2 min-w-0">
                <span class="w-1.5 h-1.5 rounded-full shrink-0" :class="wsConnected ? 'bg-emerald-600' : 'bg-amber-500'"></span>
                <span v-show="!sidebarCollapsed || mobileNavOpen" class="truncate">
                  {{ wsConnected ? $t('即時連線中') : $t('輪詢同步中') }}
                </span>
              </div>
              <span v-show="!sidebarCollapsed || mobileNavOpen" class="font-mono tabular-nums text-[10px] rm-text-muted">
                {{ autoRefreshSec > 0 ? `${autoRefreshSec}s` : $t('手動') }}
              </span>
            </div>
          </div>
        </aside>

        <!-- 右側主容器 -->
        <div class="flex-1 flex flex-col min-w-0">
          <!-- 極簡編輯風頂欄：無投影、無模糊漸層、功能導向 -->
          <header class="sticky top-0 z-30 h-14 bg-rack-panel border-b border-rack-border px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-3">
            <!-- 左側：手機漢堡鍵 + 當前頁麵包屑 -->
            <div class="flex items-center gap-2.5 min-w-0">
              <button @click="mobileNavOpen = true" class="lg:hidden p-1.5 rounded-md rm-btn-ghost">
                <EditorialIcon name="menu" :size="16" />
              </button>
              <div class="flex items-center gap-2 text-xs min-w-0">
                <span class="hidden sm:inline rm-text-muted truncate">{{ activeNavMeta.group }}</span>
                <span class="hidden sm:inline rm-text-muted">/</span>
                <span class="font-semibold rm-text truncate flex items-center gap-1.5">
                  <EditorialIcon :name="activeNavMeta.iconName" :size="14" class="rm-text-secondary" />
                  <span>{{ activeNavMeta.label }}</span>
                </span>
              </div>
            </div>

            <!-- 右側：全域搜尋 + 夜間模式 + 刷新 + 通知 + 偏好與帳號選單 -->
            <div class="flex items-center gap-2 shrink-0">
              <button @click="cmdPaletteOpen = true"
                class="inline-flex items-center gap-2 px-3 py-1.5 rounded-md border border-rack-border bg-rack-dark hover:bg-[var(--rm-hover)] text-xs rm-text-secondary transition-colors duration-150"
                :title="$t('開啟全域快捷指令列 (Ctrl+K)')">
                <EditorialIcon name="search" :size="13" />
                <span class="hidden md:inline">{{ $t('快速搜尋頁面、課程或節點...') }}</span>
                <span class="text-[10px] font-mono tabular-nums px-1.5 py-0.2 rounded border border-rack-border rm-text-muted">⌘K</span>
              </button>

              <button @click="snapshot.night_mode?.active ? handleNightWake() : handleNightSleep()"
                :disabled="nightLoading"
                class="px-2.5 py-1.5 rounded-md text-xs font-medium whitespace-nowrap flex items-center gap-1.5 rm-btn-ghost">
                <span class="w-1.5 h-1.5 rounded-full" :class="snapshot.night_mode?.active ? 'bg-zinc-500' : 'bg-emerald-600'"></span>
                <span class="hidden sm:inline">{{ snapshot.night_mode?.active ? $t('喚醒機櫃') : $t('夜間模式') }}</span>
              </button>

              <button @click="rackCardOpen = true"
                class="px-2.5 h-8 rounded-md rm-btn-ghost inline-flex items-center gap-1.5 text-xs font-medium"
                :title="$t('機櫃戰力卡片匯出')">
                <span class="hidden lg:inline">{{ $t('戰力卡') }}</span>
              </button>

              <button @click="toggleTheme"
                class="px-2.5 h-8 rounded-md rm-btn-ghost inline-flex items-center gap-1.5 text-xs font-medium"
                :title="theme === 'dark' ? $t('切換淺色極簡主題') : $t('切換深色黑曜主題')">
                <EditorialIcon :name="theme === 'dark' ? 'sun' : 'moon'" :size="13" />
                <span class="hidden md:inline">{{ theme === 'dark' ? $t('淺色') : $t('深色') }}</span>
              </button>

              <button @click="triggerAutoRefresh(true)"
                class="w-8 h-8 rounded-md rm-btn-ghost inline-flex items-center justify-center"
                :title="$t('立即刷新') + (lastRefreshLabel ? ' · ' + lastRefreshLabel : '')">
                <EditorialIcon name="refresh" :size="14" :class="refreshSpinning ? 'animate-spin' : ''" />
              </button>

              <!-- 全站頂欄通知中心抽屜 -->
              <div class="relative">
                <button @click.stop="alertsOpen = !alertsOpen; if (alertsOpen) prefsOpen = false"
                  class="relative w-8 h-8 rounded-md rm-btn-ghost inline-flex items-center justify-center"
                  :title="$t('機櫃通知中心')">
                  <EditorialIcon name="bell" :size="14" />
                  <span v-if="totalAlertBadgeCount > 0"
                    class="absolute -top-1 -right-1 min-w-[15px] h-[15px] px-1 rounded-full bg-rose-600 text-white text-[9px] font-mono tabular-nums font-semibold flex items-center justify-center">
                    {{ totalAlertBadgeCount > 9 ? '9+' : totalAlertBadgeCount }}
                  </span>
                </button>

                <div v-if="alertsOpen" @click.stop
                  class="absolute right-0 mt-2 w-80 sm:w-96 bg-rack-panel rounded-lg p-3.5 space-y-2.5 z-50 border border-[var(--rm-border-strong)]">
                  <div class="flex items-center justify-between border-b border-rack-border pb-2.5">
                    <div class="flex items-center gap-2">
                      <span class="text-xs font-semibold rm-text">{{ $t('機櫃通知中心') }}</span>
                      <span v-if="totalAlertBadgeCount > 0" class="rm-badge rm-badge-err font-mono tabular-nums">
                        {{ $t('{count} 則未讀', { count: totalAlertBadgeCount }) }}
                      </span>
                    </div>
                    <div class="flex items-center gap-2">
                      <button v-if="(snapshot.active_alerts_count || 0) > 0" @click="acknowledgeAllAlerts"
                        class="text-[11px] rm-text-secondary hover:rm-text underline underline-offset-2 transition-colors duration-150">
                        {{ $t('全部已讀') }}
                      </button>
                      <button @click="alertsOpen = false" class="p-0.5 rm-text-muted hover:rm-text">
                        <EditorialIcon name="x" :size="14" />
                      </button>
                    </div>
                  </div>

                  <!-- 即時置頂：OKX IP 白名單 / 同步異常 -->
                  <button v-if="snapshot.quant_summary?.okx_sync_error"
                    @click="alertsOpen = false; selectNav('quant')"
                    class="w-full text-left p-2.5 rounded-md bg-rack-dark border border-rack-border border-l-2 border-l-amber-600 hover:bg-[var(--rm-hover)] transition-colors duration-150 space-y-1">
                    <div class="flex items-center justify-between gap-2 text-[11px] font-semibold rm-text">
                      <span class="truncate">
                        {{ snapshot.quant_summary.okx_sync_error.is_ip_whitelist
                          ? $t('OKX IP 白名單阻擋 ({ip})', { ip: snapshot.quant_summary.okx_sync_error.detected_ip || '50110' })
                          : $t('OKX 同步異常') }}
                      </span>
                      <span class="text-[10px] shrink-0 rm-text-secondary inline-flex items-center gap-0.5">
                        <span>{{ $t('前往處理') }}</span>
                        <EditorialIcon name="arrow-right" :size="11" />
                      </span>
                    </div>
                    <div class="text-[11px] rm-text-muted line-clamp-2 leading-relaxed">
                      {{ snapshot.quant_summary.okx_sync_error.message }}
                    </div>
                  </button>

                  <div class="max-h-72 overflow-y-auto divide-y divide-rack-border">
                    <button v-for="ev in (snapshot.recent_alerts || []).slice(0, 12)" :key="ev.id || ev.ts"
                      @click="openAlertTarget(ev)"
                      class="w-full text-left py-2.5 px-1.5 hover:bg-[var(--rm-hover)] transition-colors duration-150 space-y-0.5"
                      :class="ev.acknowledged ? 'opacity-65 hover:opacity-100' : ''">
                      <div class="flex items-center justify-between gap-2">
                        <div class="flex items-center gap-2 min-w-0">
                          <span class="w-1.5 h-1.5 rounded-full shrink-0"
                            :class="ev.severity === 'critical' ? 'bg-rose-600' : (ev.severity === 'warning' ? 'bg-amber-500' : 'bg-zinc-500')"></span>
                          <span class="text-xs font-medium rm-text truncate">{{ $td(ev.title) }}</span>
                        </div>
                        <span class="text-[10px] font-mono tabular-nums rm-text-muted shrink-0">{{ formatAlertTime(ev.ts) }}</span>
                      </div>
                      <div class="text-[11px] rm-text-muted line-clamp-2 pl-3.5 leading-relaxed">{{ $td(ev.message) }}</div>
                    </button>
                    <div v-if="!(snapshot.recent_alerts || []).length && !snapshot.quant_summary?.okx_sync_error"
                      class="py-6 text-center text-xs rm-text-muted">
                      {{ $t('目前無告警，系統正常運作。') }}
                    </div>
                  </div>

                  <div class="pt-2 border-t border-rack-border flex items-center justify-between text-[11px]">
                    <button @click="alertsOpen = false; selectNav('energy')" class="rm-text-secondary hover:rm-text inline-flex items-center gap-1 transition-colors duration-150">
                      <span>{{ $t('管理告警規則') }}</span>
                      <EditorialIcon name="arrow-right" :size="12" />
                    </button>
                  </div>
                </div>
              </div>

              <!-- 個人與介面偏好下拉選單 -->
              <div class="relative">
                <button @click.stop="prefsOpen = !prefsOpen; if (prefsOpen) alertsOpen = false"
                  class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md rm-btn-ghost text-xs font-medium">
                  <EditorialIcon name="user" :size="14" />
                  <span class="hidden sm:inline max-w-[84px] truncate">{{ currentUser?.username || 'Admin' }}</span>
                  <EditorialIcon name="chevron-down" :size="12" class="opacity-70" />
                </button>

                <div v-if="prefsOpen" @click.stop
                  class="absolute right-0 mt-2 w-64 bg-rack-panel rounded-lg p-3.5 space-y-3 z-50 border border-[var(--rm-border-strong)]">
                  <div class="flex items-center justify-between border-b border-rack-border pb-2.5">
                    <div class="min-w-0">
                      <div class="text-xs font-semibold rm-text truncate">{{ currentUser?.username || 'Admin' }}</div>
                      <div class="text-[10px] font-mono tabular-nums rm-text-muted uppercase">{{ currentUser?.role || 'admin' }} · v{{ appVersion }}</div>
                    </div>
                    <button @click="prefsOpen = false" class="p-0.5 rm-text-muted hover:rm-text">
                      <EditorialIcon name="x" :size="14" />
                    </button>
                  </div>

                  <div class="flex items-center justify-between gap-2 text-xs">
                    <span class="rm-text-secondary">{{ $t('介面主題') }}</span>
                    <button @click="rackCardOpen = true"
                class="px-2.5 h-8 rounded-md rm-btn-ghost inline-flex items-center gap-1.5 text-xs font-medium"
                :title="$t('機櫃戰力卡片匯出')">
                <span class="hidden lg:inline">{{ $t('戰力卡') }}</span>
              </button>

              <button @click="toggleTheme" class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md rm-btn-ghost text-[11px]">
                      <EditorialIcon :name="theme === 'dark' ? 'sun' : 'moon'" :size="12" />
                      <span>{{ theme === 'dark' ? $t('切換亮色') : $t('切換暗色') }}</span>
                    </button>
                  </div>

                  <div class="flex items-center justify-between gap-2 text-xs">
                    <span class="rm-text-secondary">{{ $t('自動刷新頻率') }}</span>
                    <select v-model.number="autoRefreshSec"
                      class="rm-inset px-2 py-1 rounded-md text-[11px] font-mono tabular-nums rm-text outline-none cursor-pointer">
                      <option :value="10">10s</option>
                      <option :value="15">15s</option>
                      <option :value="30">30s</option>
                      <option :value="60">60s</option>
                      <option :value="0">{{ $t('關閉') }}</option>
                    </select>
                  </div>

                  <div class="flex items-center justify-between gap-2 text-xs">
                    <span class="rm-text-secondary">{{ $t('顯示語言') }}</span>
                    <LanguageSwitcher />
                  </div>

                  <div class="pt-2 border-t border-rack-border">
                    <button @click="prefsOpen = false; logout()"
                      class="w-full py-1.5 rounded-md rm-btn-ghost text-xs font-medium">
                      {{ $t('登出帳號') }}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </header>

          <!-- 主內容容器：充裕留白 -->
          <main class="flex-1 w-full mx-auto px-4 sm:px-6 lg:px-10 py-8"
            :class="['openwebui', 'openclaw', 'courses', 'quant', 'devstudio'].includes(currentTab) ? 'max-w-[1440px]' : 'max-w-7xl'"
            @click="prefsOpen = false; alertsOpen = false">
        <!-- SSD 掉線自動容災降級橫幅（收斂語意狀態色：細紅左線 + 淡底標籤） -->
        <div v-if="snapshot.storage_ha && snapshot.storage_ha.boot_media === 'sd_failover'"
          class="mb-6 rm-card px-5 py-4 border-l-2 border-l-rose-600 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div class="text-xs rm-text-secondary leading-relaxed space-y-1">
            <div class="flex items-center gap-2">
              <span class="rm-badge rm-badge-err">
                <span class="w-1.5 h-1.5 rounded-full bg-rose-600"></span>
                <span>{{ $t('容災降級模式（備援 SD 卡運行中）：') }}</span>
              </span>
              <span v-if="snapshot.storage_ha.last_sync_iso" class="font-mono tabular-nums text-[11px] rm-text-muted">
                {{ $t('最近鏡像：') }}{{ snapshot.storage_ha.last_sync_iso }}
              </span>
            </div>
            <p>{{ $t('主 USB NVMe SSD 異常離線，Pi 4 Master 已自動切換至備援 microSD 卡接手運作，並已安全鎖定停止反向同步。請盡快檢查或更換主 SSD。') }}</p>
          </div>
          <div class="flex flex-wrap items-center gap-2 shrink-0">
            <button v-if="snapshot.storage_ha.can_failback_ssd" @click="handleFailbackSsd" :disabled="failbackBusy"
              class="px-3.5 py-1.5 rounded-md rm-btn-primary text-xs font-medium disabled:opacity-50">
              {{ failbackBusy ? $t('正在檢查並切回 SSD...') : $t('一鍵切回主 NVMe SSD') }}
            </button>
            <button @click="selectNav('settings')"
              class="px-3.5 py-1.5 rounded-md rm-btn-ghost text-xs font-medium inline-flex items-center gap-1">
              <span>{{ $t('檢視雙碟容災狀態') }}</span>
              <EditorialIcon name="arrow-right" :size="12" />
            </button>
          </div>
        </div>

        <!-- 零硬體 Demo 沙盒體驗模式提示橫幅 -->
        <div v-if="demoMode"
          class="mb-5 rm-card px-5 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div class="text-xs rm-text-secondary leading-relaxed">
            <strong class="rm-text">{{ $t('DEMO 沙盒模式：') }}</strong>
            {{ $t('目前展示虛擬 6 節點即時遙測，所有關機、重啟與破壞性控制均安全模擬，不會異動真實硬體。') }}
          </div>
          <span class="rm-badge font-mono shrink-0">RACKMASTER_DEMO_MODE=1</span>
        </div>

        <!-- 首次法律與免責聲明確認橫幅（已同意後自動隱藏） -->
        <div v-if="legalStatus && legalStatus.accepted === false"
          class="mb-6 rm-card px-5 py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div class="text-xs rm-text-secondary leading-relaxed">
            <strong class="rm-text">{{ $t('使用者聲明與風險告知：') }}</strong>
            {{ $t('本平台僅供自建機櫃管理、研究與模擬盤演練（不構成投資建議）；首次使用請檢閱並同意《免責聲明與 MIT 授權條款》。') }}
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button @click="legalModalOpen = true" class="px-3 py-1.5 rounded-md text-xs rm-btn-ghost">{{ $t('檢閱完整條款') }}</button>
            <button @click="acceptLegalNotice" :disabled="legalAccepting" class="px-3.5 py-1.5 rounded-md text-xs font-medium rm-btn-primary">
              {{ legalAccepting ? $t('記錄中...') : $t('我已閱讀並同意') }}
            </button>
          </div>
        </div>

        <RackOverviewView v-if="currentTab === 'rack'"
          :nodes="snapshot.nodes"
          :racks="snapshot.racks"
          :pending-devices="snapshot.pending_devices"
          :night-mode="snapshot.night_mode"
          :night-loading="nightLoading"
          :energy-live="snapshot.energy_live"
          :license="license"
          :workloads="snapshot.workloads"
          :compute-queue="snapshot.compute_queue"
          :quant-summary="snapshot.quant_summary"
          :storage-ha="snapshot.storage_ha"
          :embed-config="embedConfig"
          :enabled-tabs="enabledTabsList"
          :plugin-widgets="snapshot.plugin_widgets || []"
          :active-alerts-count="snapshot.active_alerts_count"
          :last-refresh="lastRefreshLabel"
          @control="handleControl"
          @open-ssh="sshTarget = $event"
          @night-sleep="handleNightSleep"
          @night-wake="handleNightWake"
          @night-settings="handleNightSettings"
          @approve-node="approveNode"
          @reject-node="rejectNode"
          @navigate="navigateToTab"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <PrivacyAIConsoleView v-else-if="currentTab === 'privacy_ai'"
          @toast="showToast"
        />

        <AIMarketplaceView v-else-if="currentTab === 'ai'"
          :nodes="snapshot.nodes"
          @navigate="navigateToTab"
          @toast="showToast"
        />

        <QuantTradingView v-else-if="currentTab === 'quant'"
          @navigate="navigateToTab"
          @toast="showToast"
        />

        <DevStudioView v-else-if="currentTab === 'devstudio'"
          @toast="showToast"
        />

        <EnergyAlertsView v-else-if="currentTab === 'energy'"
          @toast="showToast"
        />

        <FirewallView v-else-if="currentTab === 'netsec'"
          :tailscale="snapshot.tailscale"
          :pihole="snapshot.pihole"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <DockerFleetView v-else-if="currentTab === 'docker'"
          @toast="showToast"
        />

        <NewsCenterView v-else-if="currentTab === 'news'"
          @navigate="navigateToTab"
          @toast="showToast"
        />

        <GitHubTrendingView v-else-if="currentTab === 'github_trending'"
          @toast="showToast"
        />

        <CourseHubView v-else-if="currentTab === 'courses'"
          @toast="showToast"
        />

        <IntegrationsView v-else-if="['nas', 'ha'].includes(currentTab)"
          :mode="currentTab"
          :nas-overview="snapshot.nas_overview"
          :ha="snapshot.homeassistant"
          :tailscale="snapshot.tailscale"
          :pihole="snapshot.pihole"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <SettingsOtaView v-else-if="currentTab === 'settings'"
          :license="license"
          :current-user="currentUser"
          @refresh="fetchSnapshot"
          @toast="showToast"
        />

        <V5OperationsSuiteCard v-else-if="currentTab === 'tft'"
          section="tft_ops"
          @toast="showToast"
        />

        <!-- v11.1 原生輕量插件 P1–P4 (語音筆記 / 訂閱保固 / 網頁剪藏 / 網路診斷) -->
        <PluginAppsView v-else-if="['voice_notes', 'subscriptions', 'web_clipper', 'net_diag'].includes(currentTab)"
          :app-mode="currentTab"
          @toast="showToast"
        />

        <!-- v11.2 原生插件 P11 (台灣資工碩班二階報名雷達 & AI 書審顧問) -->
        <CSGradAssistantView v-else-if="currentTab === 'cs_grad'"
          @toast="showToast"
        />

        <!-- v12.3 原生插件 (Femme Soule 病嬌酒鬼女神 Discord AI 陪聊設定中心) -->
        <FemmeSouleBotView v-else-if="currentTab === 'femme_soule'"
          @toast="showToast"
        />

        <!-- v14.3 原生插件 (YouTube Music × YTM-Immersion 同步歌詞沉浸播放器) -->
        <YtmMusicView v-else-if="currentTab === 'ytm_music'"
          @toast="showToast"
        />

        <!-- v15 智慧維運升級中控 (AIOps / AirPlay / 剪貼簿 / RAG / OKX 回測) -->
        <V15OpsHubView v-else-if="currentTab === 'v15_ops'"
          @toast="showToast"
        />

        <!-- E1/E2: Rack Store 獨立插件商店與 Manifest v2 擴充中心 -->
        <PluginStoreView v-else-if="currentTab === 'store'"
          @toast="showToast"
          @navigate="navigateToTab"
          @refresh="fetchSnapshot"
        />

        <!-- 使用者自訂插件工作台 -->
        <div v-else-if="activeCustomPlugin" class="rm-card p-5 space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="text-base font-semibold rm-text">{{ activeCustomPlugin.label }}</h2>
              <p class="text-xs rm-text-muted mt-0.5">{{ activeCustomPlugin.description }}</p>
            </div>
            <a v-if="activeCustomPlugin.embed_url" :href="activeCustomPlugin.embed_url" target="_blank" rel="noopener"
              class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md rm-btn-primary text-xs font-medium">
              <span>{{ $t('新分頁開啟') }}</span>
              <EditorialIcon name="arrow-up-right" :size="13" />
            </a>
          </div>
          <iframe v-if="activeCustomPlugin.embed_url && activeCustomPlugin.open_mode !== 'new_tab'"
            :src="activeCustomPlugin.embed_url"
            class="w-full h-[72vh] rounded-md border border-rack-border bg-black"
            referrerpolicy="no-referrer"
          ></iframe>
          <div v-else class="rm-inset p-6 rounded-md text-center text-xs rm-text-muted space-y-2">
            <p>{{ activeCustomPlugin.embed_url ? $t('此插件設定為獨立分頁開啟，請點擊右上角按鈕前往。') : $t('尚未設定此自訂插件的嵌入網址，請至「系統設定 → 插件市集與模組」點擊修改。') }}</p>
          </div>
        </div>

        <!-- 工作台同源內嵌 Open WebUI / OpenClaw（保活 v-show，切換分頁不中斷 AI 對話與連線） -->
        <EmbeddedWorkspaceView
          v-if="mountedEmbeds.openwebui"
          v-show="currentTab === 'openwebui'"
          app-id="openwebui"
          :embed-config="embedConfig"
        />
        <EmbeddedWorkspaceView
          v-if="mountedEmbeds.openclaw"
          v-show="currentTab === 'openclaw'"
          app-id="openclaw"
          :embed-config="embedConfig"
        />
      </main>

          <!-- 極簡法律與免責頁尾（行動端預留底部快捷列空間） -->
          <footer class="border-t border-rack-border bg-rack-dark/80 mt-6 pb-16 lg:pb-0">
            <div class="max-w-7xl mx-auto px-4 sm:px-8 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-[11px] rm-text-muted">
              <span>{{ $t('Rack Master v{version} · MIT License · 僅供研究、模擬演練與自有合法設備管理，不構成任何投資建議', { version: appVersion }) }}</span>
              <div class="flex items-center gap-3">
                <span v-if="legalStatus?.accepted" class="font-mono">{{ $t('已同意條款 v{version}', { version: legalStatus.version }) }}</span>
                <button @click="legalModalOpen = true" class="underline underline-offset-4 hover:rm-text transition">
                  {{ $t('免責聲明與使用者同意書') }}
                </button>
              </div>
            </div>
          </footer>
        </div>
      </div>

      <!-- 手機 / iPad 底部 4 鍵動態單手快捷列（統一細線條圖示、無陰影） -->
      <nav class="fixed bottom-0 inset-x-0 z-40 lg:hidden bg-rack-panel border-t border-rack-border px-2 py-1.5 grid grid-cols-4 gap-1">
        <button @click="selectNav('rack')"
          class="flex flex-col items-center justify-center py-1.5 rounded-md text-[10px] font-medium transition-colors duration-150"
          :class="currentTab === 'rack' ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)]' : 'rm-text-secondary'">
          <EditorialIcon name="rack" :size="16" />
          <span class="mt-0.5 truncate max-w-full px-1">{{ $t('總覽') }}</span>
        </button>
        <button v-for="mItem in mobileQuickItems" :key="'mob-' + mItem.id"
          @click="selectNav(mItem.id)"
          class="flex flex-col items-center justify-center py-1.5 rounded-md text-[10px] font-medium transition-colors duration-150 min-w-0"
          :class="currentTab === mItem.id ? 'bg-[var(--rm-accent)] text-[var(--rm-accent-fg)]' : 'rm-text-secondary'">
          <EditorialIcon :name="mItem.iconName || mItem.id" :size="16" />
          <span class="mt-0.5 truncate max-w-full px-1">{{ mItem.shortLabel || mItem.label }}</span>
        </button>
        <button @click="mobileNavOpen = true"
          class="flex flex-col items-center justify-center py-1.5 rounded-md text-[10px] font-medium transition-colors duration-150 rm-text-secondary">
          <EditorialIcon name="menu" :size="16" />
          <span class="mt-0.5">{{ $t('更多') }}</span>
        </button>
      </nav>

      <WebSshModal v-if="sshTarget" :device="sshTarget" @close="sshTarget = null" />
      <RackCardModal :open="rackCardOpen" :snapshot="snapshot" :rack-name="rackName" :app-version="appVersion" @close="rackCardOpen = false" />
      <CommandPalette
        :open="cmdPaletteOpen"
        :nodes="snapshot.nodes"
        :ha="snapshot.homeassistant"
        :night-active="Boolean(snapshot.night_mode?.active)"
        :theme="theme"
        :enabled-tabs="enabledTabsList"
        :embed-config="embedConfig"
        @close="cmdPaletteOpen = false"
        @navigate="navigateToTab"
        @open-ssh="sshTarget = $event"
        @night-sleep="handleNightSleep"
        @night-wake="handleNightWake"
        @toggle-theme="toggleTheme"
        @ha-toggle="handleHaToggleFromPalette"
      />
    </template>

    <!-- 全站法律免責與同意書視窗 (登入前後皆可查閱) -->
    <LegalNoticeModal
      :open="legalModalOpen"
      :legal-status="legalStatus"
      :can-accept="bootState === 'ready'"
      :accepting="legalAccepting"
      @close="legalModalOpen = false"
      @accept="acceptLegalNotice"
    />

    <!-- 極簡右下角通知 Toast（白底細框、無厚重投影） -->
    <div v-if="toast.msg"
      class="fixed bottom-20 lg:bottom-6 right-4 lg:right-6 z-50 px-4 py-2.5 rounded-md border text-xs font-medium transition-opacity duration-150 bg-rack-panel"
      :class="toast.type === 'error'
        ? 'border-rose-600/50 border-l-2 border-l-rose-600 rm-text'
        : 'border-[var(--rm-border-strong)] rm-text'">
      {{ toast.msg }}
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, defineAsyncComponent, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch, setAuthToken, getAuthToken, onUnauthorized } from './api'
import { useI18n } from './i18n'
import LanguageSwitcher from './components/LanguageSwitcher.vue'
import LoginView from './components/LoginView.vue'
import CommandPalette from './components/CommandPalette.vue'
import LegalNoticeModal from './components/LegalNoticeModal.vue'
import EditorialIcon from './components/EditorialIcon.vue'
import RackOverviewView from './views/RackOverviewView.vue'

// P0-2: 路由與重量級元件非同步按需載入 (Vite Code-Splitting + 懸停預載入)
const TAB_LOADERS = {
  privacy_ai: () => import('./views/PrivacyAIConsoleView.vue'),
  ai: () => import('./views/AIMarketplaceView.vue'),
  quant: () => import('./views/QuantTradingView.vue'),
  devstudio: () => import('./views/DevStudioView.vue'),
  energy: () => import('./views/EnergyAlertsView.vue'),
  netsec: () => import('./views/FirewallView.vue'),
  docker: () => import('./views/DockerFleetView.vue'),
  news: () => import('./views/NewsCenterView.vue'),
  github_trending: () => import('./views/GitHubTrendingView.vue'),
  courses: () => import('./views/CourseHubView.vue'),
  nas: () => import('./views/IntegrationsView.vue'),
  ha: () => import('./views/IntegrationsView.vue'),
  settings: () => import('./views/SettingsOtaView.vue'),
  store: () => import('./views/PluginStoreView.vue'),
  tft: () => import('./components/V5OperationsSuiteCard.vue'),
  voice_notes: () => import('./views/PluginAppsView.vue'),
  subscriptions: () => import('./views/PluginAppsView.vue'),
  web_clipper: () => import('./views/PluginAppsView.vue'),
  net_diag: () => import('./views/PluginAppsView.vue'),
  cs_grad: () => import('./views/CSGradAssistantView.vue'),
  femme_soule: () => import('./views/FemmeSouleBotView.vue'),
  ytm_music: () => import('./views/YtmMusicView.vue'),
  v15_ops: () => import('./views/V15OpsHubView.vue'),
  openwebui: () => import('./views/EmbeddedWorkspaceView.vue'),
  openclaw: () => import('./views/EmbeddedWorkspaceView.vue')
}
const _prefetched = new Set()
function prefetchTab(tabId) {
  if (!tabId || _prefetched.has(tabId) || !TAB_LOADERS[tabId]) return
  _prefetched.add(tabId)
  TAB_LOADERS[tabId]().catch(() => {})
}

const OnboardingWizard = defineAsyncComponent(() => import('./components/OnboardingWizard.vue'))
const WebSshModal = defineAsyncComponent(() => import('./components/WebSshModal.vue'))
const RackCardModal = defineAsyncComponent(() => import('./components/RackCardModal.vue'))
const PrivacyAIConsoleView = defineAsyncComponent(TAB_LOADERS.privacy_ai)
const AIMarketplaceView = defineAsyncComponent(TAB_LOADERS.ai)
const QuantTradingView = defineAsyncComponent(TAB_LOADERS.quant)
const DevStudioView = defineAsyncComponent(TAB_LOADERS.devstudio)
const EnergyAlertsView = defineAsyncComponent(TAB_LOADERS.energy)
const FirewallView = defineAsyncComponent(TAB_LOADERS.netsec)
const DockerFleetView = defineAsyncComponent(TAB_LOADERS.docker)
const NewsCenterView = defineAsyncComponent(TAB_LOADERS.news)
const GitHubTrendingView = defineAsyncComponent(TAB_LOADERS.github_trending)
const CourseHubView = defineAsyncComponent(TAB_LOADERS.courses)
const IntegrationsView = defineAsyncComponent(TAB_LOADERS.nas)
const SettingsOtaView = defineAsyncComponent(TAB_LOADERS.settings)
const PluginStoreView = defineAsyncComponent(TAB_LOADERS.store)
const V5OperationsSuiteCard = defineAsyncComponent(TAB_LOADERS.tft)
const PluginAppsView = defineAsyncComponent(TAB_LOADERS.voice_notes)
const CSGradAssistantView = defineAsyncComponent(TAB_LOADERS.cs_grad)
const FemmeSouleBotView = defineAsyncComponent(TAB_LOADERS.femme_soule)
const YtmMusicView = defineAsyncComponent(TAB_LOADERS.ytm_music)
const V15OpsHubView = defineAsyncComponent(TAB_LOADERS.v15_ops)
const EmbeddedWorkspaceView = defineAsyncComponent(TAB_LOADERS.openwebui)

const { t, td } = useI18n()
const bootState = ref('loading')
const setupInfo = ref({})
const currentUser = ref(null)
const license = ref({})
const rackName = ref('Rack Master 智慧機櫃')
const appVersion = ref('13.0.0')
const demoMode = ref(false)
const rackCardOpen = ref(false)
const workspaceProfile = ref(localStorage.getItem('rm_workspace_profile_v1') || 'full')
function saveWorkspaceProfile() {
  try { localStorage.setItem('rm_workspace_profile_v1', workspaceProfile.value) } catch {}
}
const PROFILE_ALLOW_TABS = {
  core: new Set(['rack', 'nas', 'ai', 'v15_ops', 'store', 'settings']),
  nas: new Set(['rack', 'nas', 'v15_ops', 'settings']),
  ai: new Set(['rack', 'ai', 'privacy_ai', 'v15_ops', 'settings']),
}
function resolveInitialTab() {
  try {
    const rawHash = (window.location.hash || '').replace(/^#/, '')
    const mainPart = rawHash.split('/')[0]
    if (mainPart && (mainPart === 'rack' || TAB_LOADERS[mainPart])) return mainPart
    const saved = localStorage.getItem('rm_last_tab')
    if (saved && (saved === 'rack' || TAB_LOADERS[saved])) return saved
  } catch {}
  return 'rack'
}
const currentTab = ref(resolveInitialTab())
const sidebarCollapsed = ref(localStorage.getItem('rm_sidebar_collapsed') === '1')
const mobileNavOpen = ref(false)
const prefsOpen = ref(false)
const alertsOpen = ref(false)
const wsConnected = ref(false)

const DEFAULT_PINNED_TABS = ['rack', 'quant', 'femme_soule', 'news', 'store']
function loadPinnedTabs() {
  try {
    const raw = localStorage.getItem('rm_pinned_tabs')
    if (raw) {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed) && parsed.length) return parsed
    }
  } catch {}
  return [...DEFAULT_PINNED_TABS]
}
const pinnedTabIds = ref(loadPinnedTabs())
let lastServerPrefsTs = 0
function isTabPinned(id) {
  return pinnedTabIds.value.includes(id)
}
function persistUiPrefsToServer() {
  apiFetch('/api/plugins/ui-prefs', {
    method: 'POST',
    body: {
      pinned_tabs: pinnedTabIds.value,
      collapsed_groups: collapsedGroups.value
    }
  }).then(res => {
    if (res?.updated_at) lastServerPrefsTs = Number(res.updated_at)
  }).catch(() => {})
}
function togglePinTab(id) {
  const idx = pinnedTabIds.value.indexOf(id)
  if (idx >= 0) {
    pinnedTabIds.value = pinnedTabIds.value.filter(x => x !== id)
  } else {
    pinnedTabIds.value = [...pinnedTabIds.value, id]
  }
  try { localStorage.setItem('rm_pinned_tabs', JSON.stringify(pinnedTabIds.value)) } catch {}
  persistUiPrefsToServer()
}

function loadCollapsedGroups() {
  try {
    const raw = localStorage.getItem('rm_collapsed_nav_groups')
    if (raw) return JSON.parse(raw) || {}
  } catch {}
  return {}
}
const collapsedGroups = ref(loadCollapsedGroups())
function isGroupCollapsed(grpId) {
  return Boolean(collapsedGroups.value[grpId])
}
function toggleNavGroup(grpId) {
  collapsedGroups.value = { ...collapsedGroups.value, [grpId]: !collapsedGroups.value[grpId] }
  try { localStorage.setItem('rm_collapsed_nav_groups', JSON.stringify(collapsedGroups.value)) } catch {}
  persistUiPrefsToServer()
}

function syncUiPrefsFromSnapshot(data) {
  const up = data?.ui_prefs
  if (!up || typeof up !== 'object') return
  const srvTs = Number(up.updated_at || 0)
  if (srvTs > 0 && srvTs >= lastServerPrefsTs) {
    lastServerPrefsTs = srvTs
    if (Array.isArray(up.pinned_tabs)) {
      pinnedTabIds.value = up.pinned_tabs
      try { localStorage.setItem('rm_pinned_tabs', JSON.stringify(up.pinned_tabs)) } catch {}
    }
    if (up.collapsed_groups && typeof up.collapsed_groups === 'object') {
      collapsedGroups.value = up.collapsed_groups
      try { localStorage.setItem('rm_collapsed_nav_groups', JSON.stringify(up.collapsed_groups)) } catch {}
    }
  } else if (Array.isArray(data?.plugins_nav?.enabled_tabs)) {
    // 即使伺服器尚無偏好時間戳，也立即過濾掉已被刪除的釘選分頁
    const enSet = new Set([...data.plugins_nav.enabled_tabs, 'rack', 'settings', 'store'])
    const filtered = pinnedTabIds.value.filter(id => enSet.has(id))
    if (filtered.length !== pinnedTabIds.value.length) {
      pinnedTabIds.value = filtered
      try { localStorage.setItem('rm_pinned_tabs', JSON.stringify(filtered)) } catch {}
    }
  }
}

function toggleSidebar() {
  sidebarCollapsed.value = !sidebarCollapsed.value
  localStorage.setItem('rm_sidebar_collapsed', sidebarCollapsed.value ? '1' : '0')
}

function selectNav(tabId, skipHashPush = false) {
  currentTab.value = tabId
  mobileNavOpen.value = false
  prefsOpen.value = false
  try {
    localStorage.setItem('rm_last_tab', tabId)
    if (!skipHashPush) {
      const curHash = (window.location.hash || '').replace(/^#/, '')
      if (tabId === 'quant' && curHash.startsWith('quant/')) {
        // 保留既有子分頁 Hash
      } else if (curHash !== tabId) {
        window.history.pushState(null, '', `#${tabId}`)
      }
    }
  } catch {}
}

function onHashChange() {
  const rawHash = (window.location.hash || '').replace(/^#/, '')
  const mainPart = rawHash.split('/')[0]
  if (mainPart && (mainPart === 'rack' || TAB_LOADERS[mainPart]) && mainPart !== currentTab.value) {
    selectNav(mainPart, true)
  }
}
const nightLoading = ref(false)
const sshTarget = ref(null)
const cmdPaletteOpen = ref(false)
const legalModalOpen = ref(false)
const legalAccepting = ref(false)
const legalStatus = ref({ version: '1.0', accepted: true, accepted_at: '' })
const embedConfig = ref({})
const mountedEmbeds = reactive({ openwebui: false, openclaw: false })
const toast = reactive({ msg: '', type: 'info' })

watch(currentTab, (tab) => {
  if (tab === 'openwebui') mountedEmbeds.openwebui = true
  if (tab === 'openclaw') mountedEmbeds.openclaw = true
})

// 主題切換：預設極簡編輯白 (GEMINI.md: #F8F9FA / #FFFFFF / #111827)，支援一鍵切換單色深炭黑
const theme = ref(localStorage.getItem('rm_theme_v2') === 'dark' ? 'dark' : 'light')
function applyTheme(t) {
  theme.value = t
  document.documentElement.setAttribute('data-theme', t)
  if (t === 'dark') {
    document.documentElement.classList.add('dark')
  } else {
    document.documentElement.classList.remove('dark')
  }
  try {
    localStorage.setItem('rm_theme_v2', t)
    localStorage.setItem('rm_theme', t)
  } catch {}
}
function toggleTheme() {
  applyTheme(theme.value === 'dark' ? 'light' : 'dark')
}
applyTheme(theme.value)

const snapshot = ref({
  nodes: {},
  racks: [],
  pending_devices: [],
  nas_overview: {},
  night_mode: {},
  energy_live: {},
  homeassistant: {},
  tailscale: {},
  pihole: {},
  workloads: { total_projects: 0, running_projects: 0, active_tasks: [], by_node: {} },
  compute_queue: { busy: false, queued_count: 0 },
  quant_summary: {},
  active_alerts_count: 0,
  recent_alerts: []
})

const totalAlertBadgeCount = computed(() => {
  const unack = Number(snapshot.value.active_alerts_count || 0)
  const okxErr = snapshot.value.quant_summary?.okx_sync_error ? 1 : 0
  return unack > 0 ? unack : okxErr
})

function formatAlertTime(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })
}

function openAlertTarget(ev) {
  alertsOpen.value = false
  const rid = String(ev?.rule_id || '')
  if (rid.includes('okx') || rid.includes('quant')) selectNav('quant')
  else if (rid.includes('ssd') || rid.includes('backup') || rid.includes('storage')) selectNav('settings')
  else selectNav('energy')
}

async function acknowledgeAllAlerts() {
  try {
    await apiFetch('/api/alerts/acknowledge', { method: 'POST', body: {} })
    snapshot.value.active_alerts_count = 0
    snapshot.value.recent_alerts = (snapshot.value.recent_alerts || []).map(e => ({ ...e, acknowledged: 1 }))
    showToast(t('✓ 已將所有機櫃通知標記為已讀'))
  } catch (e) {
    showToast(e.message, 'error')
  }
}

let ws = null
let reconnectTimer = null
let toastTimer = null
let autoRefreshTimer = null
let lastAlertCount = -1

const savedRefresh = Number(localStorage.getItem('rm_auto_refresh_sec'))
const autoRefreshSec = ref([0, 10, 15, 30, 60].includes(savedRefresh) && localStorage.getItem('rm_auto_refresh_sec') !== null ? savedRefresh : 15)
const refreshSpinning = ref(false)
const lastRefreshLabel = ref('')

function _isUserTyping() {
  const el = document.activeElement
  if (!el) return false
  const tag = (el.tagName || '').toUpperCase()
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

function triggerAutoRefresh(manual = false) {
  if (bootState.value !== 'ready') return
  if (!manual && (document.visibilityState !== 'visible' || _isUserTyping())) return
  refreshSpinning.value = true
  lastRefreshLabel.value = new Date().toLocaleTimeString('zh-TW', { hour12: false })
  fetchSnapshot()
  window.dispatchEvent(new CustomEvent('rm:auto-refresh', { detail: { manual, ts: Date.now() } }))
  setTimeout(() => { refreshSpinning.value = false }, 450)
}

function restartAutoRefreshTimer() {
  clearInterval(autoRefreshTimer)
  autoRefreshTimer = null
  const sec = Number(autoRefreshSec.value || 0)
  if (sec > 0 && bootState.value === 'ready') {
    autoRefreshTimer = setInterval(() => triggerAutoRefresh(false), sec * 1000)
  }
}

watch(autoRefreshSec, (val) => {
  localStorage.setItem('rm_auto_refresh_sec', String(val))
  restartAutoRefreshTimer()
})

watch(bootState, (st) => {
  if (st === 'ready') restartAutoRefreshTimer()
  else {
    clearInterval(autoRefreshTimer)
    autoRefreshTimer = null
  }
})

function onVisibilityChange() {
  if (document.visibilityState === 'visible' && bootState.value === 'ready' && Number(autoRefreshSec.value || 0) > 0) {
    triggerAutoRefresh(false)
  }
}

// v8.5 現代左側邊欄：依日常心智模型分為 6 大直覺群組（1 次點擊直達）
const navGroups = computed(() => {
  const nodesArr = Object.values(snapshot.value.nodes || {})
  const permNodes = nodesArr.filter(n => !n.ephemeral && !n.ephemeral_hint)
  const permOnline = permNodes.filter(n => n.online).length
  const ephOnline = nodesArr.some(n => (n.ephemeral || n.ephemeral_hint) && n.online)
  const pendingCnt = (snapshot.value.pending_devices || []).length
  const alertCnt = snapshot.value.active_alerts_count || 0
  const cqBusy = Boolean(snapshot.value.compute_queue?.busy)
  const ksActive = Boolean(snapshot.value.quant_summary?.kill_switch_active)

  const nodeBadge = pendingCnt > 0
    ? `+${pendingCnt}`
    : (permNodes.length ? `${permOnline}/${permNodes.length}${ephOnline ? '+' : ''}` : '')

  const rawGroups = [
    {
      id: 'home',
      pluginGroup: 'home',
      label: t('總覽'),
      items: [
        { id: 'rack', iconName: 'rack', label: t('總覽與快捷啟動'), badge: nodeBadge, dot: pendingCnt > 0 ? 'bg-emerald-600' : '' }
      ]
    },
    {
      id: 'ai_study',
      pluginGroup: 'ai',
      label: t('AI 與學習'),
      items: [
        { id: 'courses', iconName: 'courses', label: t('課程講義秒查') },
        { id: 'cs_grad', iconName: 'cs_grad', label: t('資工碩班書審雷達') },
        { id: 'femme_soule', iconName: 'femme_soule', label: t('Femme Soule 陪聊機器人') },
        { id: 'voice_notes', iconName: 'voice_notes', label: t('語音轉文字 AI 筆記') },
        { id: 'web_clipper', iconName: 'web_clipper', label: t('AI 網頁剪藏庫') },
        { id: 'openwebui', iconName: 'openwebui', label: t('Open WebUI 對話') },
        { id: 'openclaw', iconName: 'openclaw', label: t('OpenClaw 代理') },
        { id: 'ai', iconName: 'ai', label: t('模型雷達與算力池'), dot: cqBusy ? 'bg-blue-600' : '' },
        { id: 'devstudio', iconName: 'devstudio', label: t('AI 開發工廠') }
      ]
    },
    {
      id: 'storage_cloud',
      pluginGroup: 'infra',
      label: t('儲存與雲端'),
      items: [
        { id: 'nas', iconName: 'nas', label: t('NAS 與時光機') },
        { id: 'docker', iconName: 'docker', label: t('容器與私有雲應用') }
      ]
    },
    {
      id: 'net_energy',
      pluginGroup: 'ops',
      label: t('網路與能源'),
      items: [
        { id: 'netsec', iconName: 'netsec', label: t('網安、AdGuard 與蜜罐') },
        { id: 'net_diag', iconName: 'net_diag', label: t('網路診斷工具箱') },
        { id: 'energy', iconName: 'energy', label: t('電費月報與溫控'), badge: alertCnt > 0 ? String(alertCnt) : '', dot: alertCnt > 0 ? 'bg-amber-500' : '' },
        { id: 'ha', iconName: 'ha', label: t('智慧家庭 HA') }
      ]
    },
    {
      id: 'finance_info',
      pluginGroup: 'extras',
      label: t('金融與資訊'),
      items: [
        {
          id: 'quant',
          iconName: 'quant',
          label: t('OKX 帳戶與量化'),
          badge: snapshot.value.quant_summary?.okx_total_eq_usd != null
            ? `$${Number(snapshot.value.quant_summary.okx_total_eq_usd).toFixed(0)}`
            : '',
          dot: ksActive ? 'bg-rose-600' : 'bg-emerald-600'
        },
        { id: 'subscriptions', iconName: 'subscriptions', label: t('訂閱與保固管家') },
        { id: 'ytm_music', iconName: 'ytm_music', label: t('YouTube Music 沉浸音樂') },
        { id: 'v15_ops', iconName: 'settings', label: t('v15 智慧維運中控') },
        { id: 'news', iconName: 'news', label: t('每日國際新聞') },
        { id: 'github_trending', iconName: 'github_trending', label: t('GitHub 熱門專案') }
      ]
    },
    {
      id: 'sys_lab',
      pluginGroup: 'system',
      label: t('系統與研究'),
      items: [
        { id: 'privacy_ai', iconName: 'privacy_ai', label: t('隱私 AI 實驗室') },
        { id: 'tft', iconName: 'tft', label: t('2.8 吋實體螢幕') },
        { id: 'store', iconName: 'store', label: t('Rack Store 插件商店') },
        { id: 'settings', iconName: 'settings', label: t('系統設定與 OTA') }
      ]
    }
  ]

  const pNav = snapshot.value.plugins_nav
  const profAllow = PROFILE_ALLOW_TABS[workspaceProfile.value] || null
  if (!pNav || !Array.isArray(pNav.enabled_tabs)) {
    if (!profAllow) return rawGroups
    return rawGroups.map(grp => ({ ...grp, items: grp.items.filter(i => profAllow.has(i.id)) })).filter(g => g.items.length > 0)
  }
  const enabledSet = new Set(pNav.enabled_tabs)
  const overrides = pNav.tab_overrides || {}
  const customList = Array.isArray(pNav.custom_nav) ? pNav.custom_nav : []

  return rawGroups
    .map(grp => {
      const kept = grp.items
        .filter(item => {
          if (profAllow && !profAllow.has(item.id)) return false
          return enabledSet.has(item.id) || item.id === 'rack' || item.id === 'settings' || item.id === 'store'
        })
        .map(item => {
          const ov = overrides[item.id]
          if (!ov) return item
          return {
            ...item,
            label: ov.name ? td(ov.name) : item.label,
          }
        })
      const customs = customList
        .filter(c => (c.group || 'extras') === grp.pluginGroup)
        .map(c => ({ id: c.id, iconName: 'grid', label: c.label }))
      return { ...grp, items: [...kept, ...customs] }
    })
    .filter(grp => grp.items.length > 0)
})

const enabledTabsList = computed(() => {
  const arr = snapshot.value.plugins_nav?.enabled_tabs
  if (!Array.isArray(arr)) return null
  return Array.from(new Set([...arr, 'rack', 'settings', 'store']))
})

const pinnedNavItems = computed(() => {
  const map = new Map()
  for (const grp of navGroups.value) {
    for (const item of grp.items) {
      map.set(item.id, item)
    }
  }
  return pinnedTabIds.value.map(id => map.get(id)).filter(Boolean)
})

// E0: 手機底部中間 2 格動態捷徑（永遠只顯示已啟用的常用插件，絕不殘留已刪除插件）
const mobileQuickItems = computed(() => {
  const picked = []
  const seen = new Set(['rack'])
  for (const item of pinnedNavItems.value) {
    if (!seen.has(item.id)) {
      picked.push({ ...item, shortLabel: item.id === 'quant' ? 'OKX' : item.label.slice(0, 5) })
      seen.add(item.id)
      if (picked.length >= 2) return picked
    }
  }
  for (const grp of navGroups.value) {
    for (const item of grp.items) {
      if (!seen.has(item.id)) {
        picked.push({ ...item, shortLabel: item.id === 'quant' ? 'OKX' : item.label.slice(0, 5) })
        seen.add(item.id)
        if (picked.length >= 2) return picked
      }
    }
  }
  return picked
})

// E0: 前端路由守衛（若其他裝置刪除了當前檢視的插件，自動導回首頁不殘留空殼）
watch([currentTab, enabledTabsList], ([tab, enList]) => {
  if (!enList || tab === 'rack' || tab === 'settings' || tab === 'store') return
  const customIds = new Set((snapshot.value.plugins_nav?.custom_nav || []).map(c => c.id))
  if (!enList.includes(tab) && !customIds.has(tab)) {
    selectNav('rack')
    showToast(t('該插件已停用或移除，已自動返回首頁'))
  }
})

const activeCustomPlugin = computed(() => {
  const list = snapshot.value.plugins_nav?.custom_nav || []
  return list.find(c => c.id === currentTab.value) || null
})

const activeNavMeta = computed(() => {
  for (const grp of navGroups.value) {
    for (const item of grp.items) {
      if (item.id === currentTab.value) {
        return { group: grp.label, iconName: item.iconName || item.id, label: item.label }
      }
    }
  }
  return { group: t('總覽'), iconName: 'rack', label: t('總覽與快捷啟動') }
})

function navigateToTab(target) {
  const mapAlias = {
    overview: 'rack',
    rack: 'rack',
    privacy_ai: 'privacy_ai',
    openwebui: 'openwebui',
    open_webui: 'openwebui',
    openclaw: 'openclaw',
    firewall: 'netsec',
    netsec: 'netsec',
    quant: 'quant',
    devstudio: 'devstudio',
    ai: 'ai',
    courses: 'courses',
    cs_grad: 'cs_grad',
    news: 'news',
    docker: 'docker',
    energy: 'energy',
    nas: 'nas',
    ha: 'ha',
    femme_soule: 'femme_soule',
    ytm_music: 'ytm_music',
    v15_ops: 'v15_ops',
    github_trending: 'github_trending',
    net_diag: 'net_diag',
    tft: 'tft',
    store: 'store',
    settings: 'settings'
  }
  selectNav(mapAlias[target] || target || 'rack')
}

function showToast(msg, type = 'info') {
  toast.msg = td(msg)
  toast.type = type
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.msg = '' }, 3500)
}

async function checkBootState() {
  try {
    apiFetch('/api/health').then(h => {
      if (h?.version) appVersion.value = String(h.version).replace(/\.0$/, '')
      if (h?.demo_mode) demoMode.value = true
    }).catch(() => {})
    const st = await apiFetch('/api/setup/status')
    if (st?.demo_mode) demoMode.value = true
    setupInfo.value = st
    rackName.value = st.rack_name || rackName.value
    legalStatus.value = {
      version: st.legal_version || '1.0',
      accepted: Boolean(st.legal_accepted),
      accepted_at: st.legal_accepted_at || ''
    }
    if (!st.setup_completed) {
      bootState.value = 'onboarding'
      return
    }
    const me = await apiFetch('/api/auth/me')
    currentUser.value = me.user
    license.value = me.license || {}
    rackName.value = me.rack_name || rackName.value
    bootState.value = 'ready'
    await fetchSnapshot()
    apiFetch('/api/workspace/embed-config').then(cfg => { embedConfig.value = cfg || {} }).catch(() => {})
    connectWebSocket()
  } catch {
    bootState.value = 'login'
  }
}

async function handleAuthReady(res) {
  currentUser.value = res.user
  license.value = res.license || {}
  rackName.value = res.rack_name || rackName.value
  bootState.value = 'ready'
  await fetchSnapshot()
  apiFetch('/api/workspace/embed-config').then(cfg => { embedConfig.value = cfg || {} }).catch(() => {})
  connectWebSocket()
}

const failbackBusy = ref(false)

async function handleFailbackSsd() {
  const model = snapshot.value?.storage_ha?.primary_ssd_model || 'NVMe SSD'
  const dev = snapshot.value?.storage_ha?.primary_ssd_device || '/dev/sda2'
  if (!window.confirm(`${t('確定要檢查主 SSD 並安全切回？')}\n(${model} · ${dev})`)) return
  failbackBusy.value = true
  try {
    await apiFetch('/api/v12/storage-ha/failback-ssd', {
      method: 'POST',
      body: { sync_back: true },
    })
    showToast(t('已完成 SSD 檢查與資料回補，Pi 4 將於 2 秒後重啟切回主 NVMe SSD（約 40 秒後自動恢復連線）'), 'success')
  } catch (e) {
    showToast(e.message || t('切回主 SSD 失敗'), 'error')
  } finally {
    failbackBusy.value = false
  }
}

async function fetchSnapshot() {
  try {
    const data = await apiFetch('/api/status')
    snapshot.value = data
    syncUiPrefsFromSnapshot(data)
    if (data.license) license.value = data.license
    if (data.rack_name) rackName.value = data.rack_name
  } catch {}
}

function connectWebSocket() {
  if (ws) {
    try { ws.close() } catch {}
  }
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  ws = new WebSocket(`${proto}://${location.host}/ws/rack`)
  ws.onopen = () => { wsConnected.value = true }
  ws.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data)
      const nextAlerts = Number(data.active_alerts_count || 0)
      if (
        lastAlertCount >= 0 &&
        nextAlerts > lastAlertCount &&
        typeof Notification !== 'undefined' &&
        Notification.permission === 'granted' &&
        localStorage.getItem('rm_browser_notify') !== '0'
      ) {
        try {
          new Notification('Rack Master', {
            body: t('偵測到新機櫃告警（目前未讀 {count} 則），請前往省電與告警頁檢視。', { count: nextAlerts })
          })
        } catch {}
      }
      lastAlertCount = nextAlerts
      snapshot.value = data
      syncUiPrefsFromSnapshot(data)
      if (data.license) license.value = data.license
    } catch {}
  }
  ws.onclose = () => {
    wsConnected.value = false
    if (bootState.value === 'ready') {
      clearTimeout(reconnectTimer)
      reconnectTimer = setTimeout(connectWebSocket, 3000)
    }
  }
}

async function logout() {
  await apiFetch('/api/auth/logout', { method: 'POST' }).catch(() => {})
  setAuthToken('')
  if (ws) {
    try { ws.close() } catch {}
  }
  bootState.value = 'login'
}

async function handleControl(devId, action, payload = {}) {
  try {
    await apiFetch(`/api/control/${devId}/${action}`, { method: 'POST', body: payload })
    showToast(t('已對 {devId} 執行 {action}', { devId, action }))
    setTimeout(fetchSnapshot, 1000)
  } catch (e) {
    showToast(e.message, 'error')
  }
}

async function handleNightSleep() {
  nightLoading.value = true
  try {
    await apiFetch('/api/night-mode/sleep', { method: 'POST', body: {} })
    showToast(t('夜間模式已啟動，受控節點進入省電休眠'))
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  } finally {
    nightLoading.value = false
  }
}

async function handleNightWake() {
  nightLoading.value = true
  try {
    await apiFetch('/api/night-mode/wake', { method: 'POST', body: {} })
    showToast(t('已發送智慧喚醒指令'))
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  } finally {
    nightLoading.value = false
  }
}

async function handleNightSettings(payload) {
  await apiFetch('/api/night-mode/settings', { method: 'POST', body: payload })
  showToast(t('已更新夜間模式休眠策略'))
  await fetchSnapshot()
}

async function approveNode(devId) {
  try {
    await apiFetch(`/api/pairing/approve/${devId}`, { method: 'POST', body: {} })
    showToast(t('已核准節點 {devId} 並綁定安全金鑰', { devId }))
    await fetchSnapshot()
  } catch (e) {
    showToast(e.message, 'error')
  }
}

async function rejectNode(devId) {
  await apiFetch(`/api/pairing/reject/${devId}`, { method: 'POST', body: {} })
  await fetchSnapshot()
}

async function acceptLegalNotice() {
  legalAccepting.value = true
  try {
    const res = await apiFetch('/api/legal/accept', { method: 'POST', body: {} })
    legalStatus.value = {
      version: res.version || '1.0',
      accepted: true,
      accepted_at: res.accepted_at || ''
    }
    legalModalOpen.value = false
    showToast(t('已記錄您同意《法律聲明與免責條款》'))
  } catch (e) {
    showToast(e.message, 'error')
  } finally {
    legalAccepting.value = false
  }
}

async function handleHaToggleFromPalette(entityId, state) {
  try {
    await apiFetch('/api/ha/toggle', { method: 'POST', body: { entity_id: entityId, state } })
    showToast(t('已觸發 {entityId}', { entityId }))
    setTimeout(fetchSnapshot, 600)
  } catch (e) {
    showToast(e.message, 'error')
  }
}

function onGlobalKeydown(ev) {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') {
    ev.preventDefault()
    if (bootState.value === 'ready') {
      cmdPaletteOpen.value = !cmdPaletteOpen.value
    }
  }
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKeydown)
  window.addEventListener('hashchange', onHashChange)
  document.addEventListener('visibilitychange', onVisibilityChange)
  onUnauthorized(() => {
    if (bootState.value === 'ready') bootState.value = 'login'
  })
  checkBootState()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
  window.removeEventListener('hashchange', onHashChange)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  clearTimeout(reconnectTimer)
  clearInterval(autoRefreshTimer)
  if (ws) {
    try { ws.close() } catch {}
  }
})
</script>
