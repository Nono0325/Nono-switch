<template>
  <div class="space-y-5">
    <!-- 頂部控制台與主標題 -->
    <section class="rm-card p-4 sm:p-5 space-y-4">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div class="min-w-0">
          <div class="flex items-center gap-2 flex-wrap">
            <h2 class="text-base sm:text-lg font-bold rm-text">{{ $t('🐙 GitHub 本週熱門專案雷達') }}</h2>
            <span class="text-[10px] px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-400 border border-sky-500/30 font-mono font-semibold">
              {{ engineBadge }}
            </span>
            <span v-if="fetchedLabel" class="text-[11px] font-mono rm-text-muted">
              {{ $t('更新於 {time}', { time: fetchedLabel }) }}
            </span>
          </div>
          <p class="text-xs rm-text-secondary mt-1">
            {{ $t('免 API Key 雙引擎即時追蹤 GitHub 週／日／月熱門榜與近 7 天新秀，支援免跳頁 README 預覽與 AGX 本地 AI 繁中速讀') }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2 shrink-0">
          <button @click="syncNow" :disabled="syncing || loading"
            class="px-3 py-2 rounded-xl rm-btn-ghost border border-rack-border text-xs font-semibold transition">
            {{ syncing ? $t('⏳ 同步榜單中...') : $t('🔄 立即同步') }}
          </button>
          <button @click="generateDigest" :disabled="digestBusy || loading"
            class="px-3.5 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 text-xs font-bold shadow transition">
            {{ digestBusy ? $t('⏳ AGX AI 彙整週報中...') : $t('🤖 生成本週 AI 趨勢週報') }}
          </button>
          <button @click="showSettings = !showSettings"
            class="px-3 py-2 rounded-xl rm-btn-ghost border border-rack-border text-xs font-semibold transition">
            {{ $t('⚙️ 排程與 Token') }} {{ showSettings ? '▲' : '▼' }}
          </button>
        </div>
      </div>

      <!-- 可摺疊：排程與選填 GitHub Token 設定 -->
      <div v-if="showSettings" class="rm-inset border border-rack-border rounded-xl p-4 space-y-3 text-xs">
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <label class="space-y-1">
            <span class="block text-[11px] rm-text-muted">{{ $t('自動刷新快取間隔 (小時)') }}</span>
            <input v-model.number="settingsForm.auto_sync_hours" type="number" min="1" max="48"
              class="w-full px-2.5 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono" />
          </label>
          <label class="space-y-1">
            <span class="block text-[11px] rm-text-muted">{{ $t('指定 AI 模型 (留空自動挑選)') }}</span>
            <input v-model="settingsForm.ai_model" type="text" placeholder="qwen3:8b / qwen2.5:7b"
              class="w-full px-2.5 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono" />
          </label>
          <label class="space-y-1">
            <span class="block text-[11px] rm-text-muted">{{ $t('每週定時生成 AI 週報') }}</span>
            <div class="flex items-center gap-2">
              <input v-model="settingsForm.weekly_digest_enabled" type="checkbox" class="accent-amber-400" />
              <select v-model.number="settingsForm.weekly_digest_day"
                class="flex-1 px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text">
                <option :value="0">{{ $t('每週一') }}</option>
                <option :value="1">{{ $t('每週二') }}</option>
                <option :value="2">{{ $t('每週三') }}</option>
                <option :value="3">{{ $t('每週四') }}</option>
                <option :value="4">{{ $t('每週五') }}</option>
                <option :value="5">{{ $t('每週六') }}</option>
                <option :value="6">{{ $t('每週日') }}</option>
              </select>
              <input v-model="settingsForm.weekly_digest_time" type="time"
                class="w-24 px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono" />
            </div>
          </label>
          <label class="space-y-1">
            <span class="block text-[11px] rm-text-muted">
              {{ $t('GitHub Token (選填，提升限額至 5,000/hr)') }}
              <span v-if="settingsForm.has_github_token" class="text-emerald-400 ml-1">✓ {{ $t('已設定') }}</span>
            </span>
            <input v-model="settingsForm.github_token" type="password" autocomplete="off"
              :placeholder="settingsForm.has_github_token ? $t('留空維持現有 Token') : 'ghp_...'"
              class="w-full px-2.5 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono" />
          </label>
        </div>
        <div class="flex flex-wrap items-center justify-end gap-2 pt-1">
          <button v-if="settingsForm.has_github_token" @click="clearToken" :disabled="savingSettings"
            class="px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-400 hover:bg-rose-500/10 font-semibold">
            {{ $t('清除 Token') }}
          </button>
          <button @click="saveSettings" :disabled="savingSettings"
            class="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold">
            {{ savingSettings ? $t('儲存中...') : $t('💾 儲存設定') }}
          </button>
        </div>
      </div>

      <!-- 警告訊息（如備援降級或快取提示） -->
      <div v-if="warningMsg"
        class="px-3.5 py-2 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center justify-between gap-2">
        <span>⚠️ {{ warningMsg }}</span>
        <button @click="warningMsg = ''" class="text-[11px] opacity-70 hover:opacity-100">✕</button>
      </div>

      <!-- 本週 AI 繁中趨勢週報區塊（可展開/收合） -->
      <div v-if="activeDigest" class="rm-inset border border-rack-border rounded-xl p-4 space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <button @click="digestExpanded = !digestExpanded" class="flex items-center gap-2 text-left min-w-0">
            <span class="text-sm font-bold text-amber-400 truncate">{{ activeDigest.title }}</span>
            <span class="text-[10px] px-2 py-0.5 rounded bg-rack-elevated text-sky-400 font-mono shrink-0">
              {{ activeDigest.engine === 'ollama' ? 'AI ' + activeDigest.model_name : $t('結構化精選榜') }}
            </span>
            <span class="text-[11px] rm-text-muted">{{ digestExpanded ? '▲' : '▼' }}</span>
          </button>
          <div class="flex items-center gap-2 text-[11px]">
            <button @click="copyText(activeDigest.digest_md, $t('已複製趨勢週報 Markdown'))"
              class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border font-semibold">
              {{ $t('📋 複製週報') }}
            </button>
          </div>
        </div>
        <pre v-show="digestExpanded"
          class="text-xs sm:text-sm rm-text whitespace-pre-wrap font-sans leading-relaxed max-h-72 overflow-y-auto pr-1">{{ activeDigest.digest_md }}</pre>
        <div v-if="digests.length > 1 && digestExpanded"
          class="flex items-center gap-1.5 pt-2 border-t border-rack-border overflow-x-auto">
          <span class="text-[10px] rm-text-muted shrink-0">{{ $t('歷史週報:') }}</span>
          <button v-for="(d, idx) in digests.slice(0, 6)" :key="d.id" @click="selectedDigestIdx = idx"
            class="px-2 py-0.5 rounded text-[10px] font-mono shrink-0 border transition"
            :class="selectedDigestIdx === idx
              ? 'bg-amber-500/20 text-amber-300 border-amber-400/40'
              : 'rm-btn-ghost border-rack-border'">
            {{ d.week_key }}
          </button>
        </div>
      </div>
    </section>

    <!-- 時間維度 + 語言篩選 + 搜尋排序控制列 -->
    <section class="rm-card p-4 space-y-3.5">
      <!-- 第一排：時間維度切換 & 收藏過濾 -->
      <div class="flex flex-wrap items-center justify-between gap-2.5">
        <div class="flex items-center gap-1.5 flex-wrap">
          <button v-for="tab in periodTabs" :key="tab.id" @click="selectPeriod(tab.id)"
            class="px-3 py-1.5 rounded-xl text-xs font-semibold border transition"
            :class="activePeriod === tab.id && !bookmarkedOnly
              ? 'bg-sky-500/20 text-sky-400 border-sky-500/40 shadow-sm'
              : 'rm-btn-ghost border-rack-border'">
            {{ tab.label }}
          </button>
          <button @click="toggleBookmarkedOnly"
            class="px-3 py-1.5 rounded-xl text-xs font-semibold border transition"
            :class="bookmarkedOnly
              ? 'bg-amber-500/20 text-amber-300 border-amber-500/40 shadow-sm'
              : 'rm-btn-ghost border-rack-border'">
            ⭐ {{ $t('已收藏') }} ({{ bookmarkCount }})
          </button>
        </div>

        <!-- 搜尋、排序、版型切換 -->
        <div class="flex flex-wrap items-center gap-2">
          <input v-model="searchQuery" type="text" :placeholder="$t('篩選專案名稱、簡介或標籤...')"
            class="w-48 sm:w-56 px-3 py-1.5 rounded-xl bg-rack-dark border border-rack-border text-xs rm-text outline-none focus:border-sky-500/50" />
          <select v-model="sortBy" @change="fetchRepos(false)"
            class="px-2.5 py-1.5 rounded-xl bg-rack-dark border border-rack-border text-xs rm-text outline-none">
            <option value="trending">{{ $t('官方趨勢排行') }}</option>
            <option value="stars_period">{{ $t('區間新增星數') }}</option>
            <option value="stars">{{ $t('總 Star 數') }}</option>
            <option value="forks">{{ $t('Fork 數') }}</option>
          </select>
          <div class="inline-flex rounded-xl border border-rack-border overflow-hidden">
            <button @click="viewMode = 'grid'" class="px-2.5 py-1.5 text-xs transition"
              :class="viewMode === 'grid' ? 'bg-sky-500/20 text-sky-400' : 'rm-btn-ghost'" :title="$t('卡片模式')">▦</button>
            <button @click="viewMode = 'list'" class="px-2.5 py-1.5 text-xs transition"
              :class="viewMode === 'list' ? 'bg-sky-500/20 text-sky-400' : 'rm-btn-ghost'" :title="$t('清單模式')">☰</button>
          </div>
        </div>
      </div>

      <!-- 第二排：程式語言快速膠囊 -->
      <div class="flex items-center gap-1.5 flex-wrap pt-1 border-t border-rack-border/60">
        <button v-for="lang in quickLanguages" :key="lang.id || 'all'" @click="selectLanguage(lang.id)"
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium border transition"
          :class="activeLang === lang.id
            ? 'bg-sky-500/15 text-sky-400 border-sky-500/40'
            : 'rm-inset border-rack-border rm-text-secondary hover:rm-text'">
          <span v-if="lang.id" class="w-2 h-2 rounded-full shrink-0" :style="{ backgroundColor: lang.color }"></span>
          <span>{{ lang.id ? lang.label : $t('全部語言') }}</span>
        </button>

        <select v-model="extraLangSelect" @change="onExtraLangChange"
          class="px-2.5 py-1 rounded-lg bg-rack-dark border border-rack-border text-[11px] rm-text-secondary outline-none">
          <option value="">{{ $t('更多語言...') }}</option>
          <option v-for="lang in moreLanguages" :key="lang.id" :value="lang.id">{{ lang.label }}</option>
        </select>

        <span class="ml-auto text-[11px] font-mono rm-text-muted">
          {{ $t('共 {n} 個專案', { n: filteredRepos.length }) }}
        </span>
      </div>
    </section>

    <!-- 載入中 Skeleton -->
    <div v-if="loading && !repos.length" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <div v-for="i in 6" :key="i" class="rm-card p-5 space-y-3 animate-pulse">
        <div class="h-4 w-2/3 bg-rack-elevated rounded"></div>
        <div class="h-3 w-full bg-rack-elevated rounded"></div>
        <div class="h-3 w-4/5 bg-rack-elevated rounded"></div>
        <div class="h-7 w-full bg-rack-elevated rounded-lg mt-2"></div>
      </div>
    </div>

    <!-- 空狀態 -->
    <div v-else-if="!filteredRepos.length" class="rm-card py-12 px-4 text-center space-y-2">
      <div class="text-2xl">🐙</div>
      <div class="text-sm font-semibold rm-text">
        {{ bookmarkedOnly ? $t('尚未收藏任何 GitHub 專案') : $t('目前篩選條件下沒有相符的專案') }}
      </div>
      <div class="text-xs rm-text-muted">
        {{ bookmarkedOnly ? $t('點擊專案卡片上的「☆」即可加入個人追蹤清單') : $t('請嘗試清除搜尋關鍵字、切換語言，或點擊右上角「🔄 立即同步」') }}
      </div>
    </div>

    <!-- 卡片檢視模式 -->
    <div v-else-if="viewMode === 'grid'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      <article v-for="item in filteredRepos" :key="item.full_name"
        class="rm-card p-4 sm:p-5 flex flex-col justify-between gap-3.5 hover:border-sky-500/45 transition group">
        <div class="space-y-2.5">
          <!-- 頂部：排名 + 專案名 + 本週熱度 -->
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-start gap-2 min-w-0">
              <span class="px-1.5 py-0.5 rounded-md text-[10px] font-mono font-bold shrink-0 mt-0.5 border"
                :class="rankBadgeClass(item.rank)">
                #{{ item.rank }}
              </span>
              <button @click="openDrawer(item, 'readme')" class="text-left min-w-0 group/title">
                <div class="text-[11px] rm-text-muted truncate font-mono">{{ item.owner }} /</div>
                <div class="text-sm font-bold text-sky-400 group-hover/title:underline truncate">
                  {{ item.repo }}
                </div>
              </button>
            </div>

            <span v-if="item.stars_period > 0"
              class="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/35 text-[10px] font-mono font-semibold shrink-0 whitespace-nowrap">
              🔥 +{{ formatNum(item.stars_period) }}{{ periodSuffix }}
            </span>
          </div>

          <!-- 簡介 -->
          <p class="text-xs rm-text-secondary leading-relaxed line-clamp-3 min-h-[3.2rem]" :title="item.description">
            {{ item.description || $t('（此專案尚未填寫簡介，可點擊 README 或 AI 速讀了解用途）') }}
          </p>

          <!-- 語言 + 指標 + AI 快取徽章 -->
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11px] rm-text-muted font-mono">
            <span v-if="item.language" class="inline-flex items-center gap-1.5 rm-text-secondary">
              <span class="w-2.5 h-2.5 rounded-full" :style="{ backgroundColor: item.language_color || '#38bdf8' }"></span>
              {{ item.language }}
            </span>
            <span :title="$t('總 Star 數')">⭐ {{ formatNum(item.stars) }}</span>
            <span v-if="item.forks > 0" :title="$t('Fork 數')">🍴 {{ formatNum(item.forks) }}</span>
            <span v-if="item.has_ai_summary"
              class="px-1.5 py-0.2 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 text-[10px]">
              ✨ {{ $t('已速讀') }}
            </span>
          </div>

          <!-- Topics 或個人收藏備註 -->
          <div v-if="(item.topics && item.topics.length) || item.bookmark_note" class="flex flex-wrap gap-1">
            <span v-for="tp in (item.topics || []).slice(0, 4)" :key="tp"
              class="px-1.5 py-0.5 rounded bg-rack-elevated text-[10px] rm-text-muted font-mono">
              #{{ tp }}
            </span>
            <span v-if="item.bookmark_note"
              class="px-2 py-0.5 rounded bg-amber-500/10 text-amber-300 border border-amber-500/25 text-[10px] truncate max-w-full">
              📝 {{ item.bookmark_note }}
            </span>
          </div>
        </div>

        <!-- 底部快捷動作列 -->
        <div class="flex items-center justify-between gap-1.5 pt-2.5 border-t border-rack-border/70">
          <div class="flex items-center gap-1.5">
            <button @click="openDrawer(item, 'ai')"
              class="px-2.5 py-1.5 rounded-lg bg-indigo-500/15 hover:bg-indigo-500/25 text-indigo-300 border border-indigo-500/30 text-[11px] font-semibold transition">
              ✨ {{ $t('AI 繁中速讀') }}
            </button>
            <button @click="openDrawer(item, 'readme')"
              class="px-2.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-[11px] font-semibold transition">
              📖 README
            </button>
          </div>
          <div class="flex items-center gap-1">
            <button @click="toggleBookmark(item)"
              class="w-7 h-7 rounded-lg border transition inline-flex items-center justify-center text-xs"
              :class="item.bookmarked
                ? 'bg-amber-500/20 border-amber-500/40 text-amber-300'
                : 'rm-btn-ghost border-rack-border'"
              :title="item.bookmarked ? $t('取消收藏') : $t('加入收藏')">
              {{ item.bookmarked ? '★' : '☆' }}
            </button>
            <a :href="item.url" target="_blank" rel="noopener noreferrer"
              class="w-7 h-7 rounded-lg rm-btn-ghost border border-rack-border inline-flex items-center justify-center text-xs transition"
              :title="$t('前往 GitHub')">
              ↗
            </a>
          </div>
        </div>
      </article>
    </div>

    <!-- 精簡列表檢視模式 -->
    <div v-else class="rm-card divide-y divide-rack-border overflow-hidden">
      <div v-for="item in filteredRepos" :key="item.full_name"
        class="p-3.5 sm:px-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-rack-elevated/40 transition">
        <div class="flex items-start gap-3 min-w-0 flex-1">
          <span class="px-1.5 py-0.5 rounded text-[10px] font-mono font-bold shrink-0 mt-0.5 border"
            :class="rankBadgeClass(item.rank)">
            #{{ item.rank }}
          </span>
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2 flex-wrap">
              <button @click="openDrawer(item, 'readme')" class="text-sm font-bold text-sky-400 hover:underline truncate">
                {{ item.full_name }}
              </button>
              <span v-if="item.language" class="inline-flex items-center gap-1 text-[11px] font-mono rm-text-secondary">
                <span class="w-2 h-2 rounded-full" :style="{ backgroundColor: item.language_color || '#38bdf8' }"></span>
                {{ item.language }}
              </span>
              <span v-if="item.stars_period > 0"
                class="px-2 py-0.2 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30 text-[10px] font-mono">
                🔥 +{{ formatNum(item.stars_period) }}{{ periodSuffix }}
              </span>
              <span class="text-[11px] font-mono rm-text-muted">⭐ {{ formatNum(item.stars) }}</span>
            </div>
            <p class="text-xs rm-text-secondary truncate mt-0.5">{{ item.description || $t('無簡介') }}</p>
          </div>
        </div>

        <div class="flex items-center gap-1.5 shrink-0">
          <button @click="openDrawer(item, 'ai')"
            class="px-2.5 py-1 rounded-lg bg-indigo-500/15 hover:bg-indigo-500/25 text-indigo-300 border border-indigo-500/30 text-[11px] font-semibold">
            ✨ {{ $t('AI 速讀') }}
          </button>
          <button @click="openDrawer(item, 'readme')"
            class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px]">
            📖 README
          </button>
          <button @click="toggleBookmark(item)"
            class="w-7 h-7 rounded-lg border inline-flex items-center justify-center text-xs"
            :class="item.bookmarked ? 'bg-amber-500/20 border-amber-500/40 text-amber-300' : 'rm-btn-ghost border-rack-border'">
            {{ item.bookmarked ? '★' : '☆' }}
          </button>
          <a :href="item.url" target="_blank" rel="noopener noreferrer"
            class="w-7 h-7 rounded-lg rm-btn-ghost border border-rack-border inline-flex items-center justify-center text-xs">
            ↗
          </a>
        </div>
      </div>
    </div>

    <!-- 右側專案詳情 & AI 繁中速讀抽屜 (Slide-over Drawer) -->
    <div v-if="drawerOpen" @click.self="closeDrawer"
      class="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm flex justify-end">
      <div class="w-full max-w-2xl h-full bg-rack-panel border-l border-rack-border shadow-2xl flex flex-col overflow-hidden">
        <!-- 抽屜標題列 -->
        <div class="px-5 py-4 border-b border-rack-border flex items-start justify-between gap-3 shrink-0">
          <div class="min-w-0">
            <div class="flex items-center gap-2 flex-wrap">
              <h3 class="text-base font-bold rm-text truncate font-mono">{{ drawerRepo?.full_name }}</h3>
              <span v-if="drawerDetail?.license"
                class="text-[10px] px-2 py-0.5 rounded bg-rack-elevated border border-rack-border rm-text-secondary font-mono">
                {{ drawerDetail.license }}
              </span>
              <span v-if="drawerDetail?.latest_release?.tag_name"
                class="text-[10px] px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 font-mono">
                {{ drawerDetail.latest_release.tag_name }}
              </span>
            </div>
            <p class="text-xs rm-text-secondary mt-1">{{ drawerDetail?.description || drawerRepo?.description || '' }}</p>
          </div>
          <button @click="closeDrawer" class="w-8 h-8 rounded-lg rm-btn-ghost border border-rack-border text-xs shrink-0">✕</button>
        </div>

        <!-- 指標列與快捷動作 -->
        <div class="px-5 py-3 border-b border-rack-border bg-rack-dark/50 flex flex-wrap items-center justify-between gap-2 text-xs shrink-0">
          <div class="flex flex-wrap items-center gap-3 font-mono rm-text-secondary">
            <span>⭐ {{ formatNum(drawerDetail?.stars ?? drawerRepo?.stars ?? 0) }}</span>
            <span>🍴 {{ formatNum(drawerDetail?.forks ?? drawerRepo?.forks ?? 0) }}</span>
            <span v-if="drawerDetail?.open_issues !== undefined">🐞 {{ formatNum(drawerDetail.open_issues) }}</span>
            <span v-if="drawerDetail?.language || drawerRepo?.language">💻 {{ drawerDetail?.language || drawerRepo?.language }}</span>
          </div>
          <div class="flex items-center gap-1.5">
            <button @click="copyCloneCmd"
              class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px] font-mono">
              📋 git clone
            </button>
            <button @click="toggleBookmark(drawerRepo)"
              class="px-2.5 py-1 rounded-lg border text-[11px] font-semibold"
              :class="drawerRepo?.bookmarked
                ? 'bg-amber-500/20 border-amber-500/40 text-amber-300'
                : 'rm-btn-ghost border-rack-border'">
              {{ drawerRepo?.bookmarked ? $t('★ 已收藏') : $t('☆ 收藏') }}
            </button>
            <a :href="drawerDetail?.html_url || drawerRepo?.url" target="_blank" rel="noopener noreferrer"
              class="px-2.5 py-1 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-semibold">
              GitHub ↗
            </a>
          </div>
        </div>

        <!-- 收藏備註欄（收藏後可隨手記一筆） -->
        <div v-if="drawerRepo?.bookmarked" class="px-5 py-2.5 border-b border-rack-border bg-amber-500/5 flex items-center gap-2 shrink-0">
          <input v-model="bookmarkNoteDraft" type="text" :placeholder="$t('新增個人收藏備註（如：準備裝在機櫃、論文參考）...')"
            class="flex-1 px-2.5 py-1 rounded-lg bg-rack-dark border border-rack-border text-xs rm-text outline-none" />
          <button @click="saveBookmarkNote"
            class="px-3 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold shrink-0">
            {{ $t('儲存備註') }}
          </button>
        </div>

        <!-- 分頁切換：AI 繁中速讀 / README 預覽 -->
        <div class="px-5 pt-3 border-b border-rack-border flex items-center justify-between gap-2 shrink-0">
          <div class="flex items-center gap-2">
            <button @click="switchDrawerTab('ai')"
              class="px-3 py-2 text-xs font-semibold border-b-2 transition"
              :class="drawerTab === 'ai' ? 'border-indigo-400 text-indigo-300' : 'border-transparent rm-text-muted hover:rm-text'">
              ✨ {{ $t('AGX AI 繁中速讀') }}
            </button>
            <button @click="switchDrawerTab('readme')"
              class="px-3 py-2 text-xs font-semibold border-b-2 transition"
              :class="drawerTab === 'readme' ? 'border-sky-400 text-sky-400' : 'border-transparent rm-text-muted hover:rm-text'">
              📖 {{ $t('README 原文預覽') }}
            </button>
          </div>
          <div v-if="drawerTab === 'ai'" class="pb-1.5 flex items-center gap-1.5">
            <button v-if="drawerSummary" @click="copyText(drawerSummary.summary_md, $t('已複製 AI 速讀內容'))"
              class="px-2 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px]">
              📋 {{ $t('複製') }}
            </button>
            <button @click="runAiSummary(true)" :disabled="aiSummaryBusy"
              class="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-[11px] font-semibold">
              {{ aiSummaryBusy ? $t('⏳ 推論中...') : $t('↻ 重新速讀') }}
            </button>
          </div>
        </div>

        <!-- 抽屜內容區 -->
        <div class="flex-1 overflow-y-auto p-5 space-y-4">
          <div v-if="drawerLoading" class="py-12 text-center text-xs rm-text-muted space-y-2">
            <div class="w-5 h-5 mx-auto rounded-full border-2 border-sky-400 border-t-transparent animate-spin"></div>
            <div>{{ $t('正在從 GitHub 讀取專案詳情與 README...') }}</div>
          </div>

          <!-- Tab 1: AI 繁中速讀 -->
          <template v-else-if="drawerTab === 'ai'">
            <div v-if="aiSummaryBusy" class="py-12 text-center space-y-2">
              <div class="w-6 h-6 mx-auto rounded-full border-2 border-indigo-400 border-t-transparent animate-spin"></div>
              <div class="text-xs font-semibold text-indigo-300">{{ $t('機櫃本地 AGX AI 正在閱讀 README 並整理繁中重點...') }}</div>
              <div class="text-[11px] rm-text-muted">{{ $t('完成後會自動快取 7 天，下次點開秒出結果') }}</div>
            </div>

            <div v-else-if="drawerSummary" class="space-y-3">
              <div class="flex items-center justify-between gap-2 text-[11px] font-mono rm-text-muted">
                <span>
                  {{ drawerSummary.engine === 'ollama' ? '🤖 ' + drawerSummary.model_name : $t('📄 結構化離線保底速讀') }}
                </span>
                <span v-if="drawerSummary.cached" class="text-emerald-400">⚡ {{ $t('命中本地快取') }}</span>
              </div>
              <pre class="rm-inset border border-rack-border rounded-xl p-4 text-xs sm:text-sm rm-text whitespace-pre-wrap font-sans leading-relaxed">{{ drawerSummary.summary_md }}</pre>
            </div>

            <div v-else class="py-10 text-center space-y-3">
              <div class="text-xs rm-text-secondary">{{ $t('點擊下方按鈕，讓機櫃本地 AI 幫您 30 秒看懂這個開源專案！') }}</div>
              <button @click="runAiSummary(false)"
                class="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow">
                ✨ {{ $t('立即生成 AI 繁中速讀') }}
              </button>
            </div>
          </template>

          <!-- Tab 2: README 原文安全預覽 -->
          <template v-else>
            <div v-if="drawerDetail?.topics?.length" class="flex flex-wrap gap-1.5">
              <span v-for="tp in drawerDetail.topics" :key="tp"
                class="px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-400 border border-sky-500/25 text-[11px] font-mono">
                #{{ tp }}
              </span>
            </div>
            <div v-if="drawerDetail?.readme_md"
              class="rm-inset border border-rack-border rounded-xl p-4 overflow-x-auto">
              <pre class="text-xs rm-text whitespace-pre-wrap font-mono leading-relaxed break-words">{{ drawerDetail.readme_md }}</pre>
            </div>
            <div v-else class="py-10 text-center text-xs rm-text-muted">
              {{ drawerDetail?.api_error ? $t('暫時無法載入 README ({err})', { err: drawerDetail.api_error }) : $t('此專案沒有可預覽的 README 檔案') }}
            </div>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const loading = ref(false)
const syncing = ref(false)
const digestBusy = ref(false)
const showSettings = ref(false)
const savingSettings = ref(false)
const digestExpanded = ref(true)

const activePeriod = ref('weekly')
const activeLang = ref('')
const extraLangSelect = ref('')
const searchQuery = ref('')
const sortBy = ref('trending')
const bookmarkedOnly = ref(false)
const viewMode = ref('grid')

const repos = ref([])
const languages = ref([])
const digests = ref([])
const selectedDigestIdx = ref(0)
const bookmarkCount = ref(0)
const sourceEngine = ref('trending_html')
const fetchedTs = ref(0)
const warningMsg = ref('')

const settingsForm = reactive({
  auto_sync_hours: 6,
  ai_model: '',
  weekly_digest_enabled: false,
  weekly_digest_day: 6,
  weekly_digest_time: '20:00',
  has_github_token: false,
  github_token: '',
})

// 側邊抽屜狀態
const drawerOpen = ref(false)
const drawerTab = ref('readme')
const drawerRepo = ref(null)
const drawerDetail = ref(null)
const drawerSummary = ref(null)
const drawerLoading = ref(false)
const aiSummaryBusy = ref(false)
const bookmarkNoteDraft = ref('')

const periodTabs = computed(() => [
  { id: 'weekly', label: t('🔥 本週熱門') },
  { id: 'daily', label: t('⚡ 今日飆升') },
  { id: 'monthly', label: t('📅 本月精選') },
  { id: 'new_repos', label: t('🌱 本週新秀') },
])

const quickLanguages = computed(() => (languages.value || []).slice(0, 10))
const moreLanguages = computed(() => (languages.value || []).slice(10))

const activeDigest = computed(() => (digests.value || [])[selectedDigestIdx.value] || null)

const engineBadge = computed(() => {
  if (sourceEngine.value === 'trending_html') return t('GitHub 官方 Trending')
  if (sourceEngine.value === 'search_api') return 'GitHub Search API'
  if (sourceEngine.value === 'bookmarks') return t('個人收藏庫')
  return 'GitHub Radar'
})

const fetchedLabel = computed(() => {
  if (!fetchedTs.value) return ''
  try {
    return new Date(fetchedTs.value * 1000).toLocaleString('zh-TW', {
      month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false
    })
  } catch {
    return ''
  }
})

const periodSuffix = computed(() => {
  if (activePeriod.value === 'daily') return t(' / 日')
  if (activePeriod.value === 'monthly') return t(' / 月')
  if (activePeriod.value === 'new_repos') return t(' (新秀)')
  return t(' / 週')
})

const filteredRepos = computed(() => {
  const q = (searchQuery.value || '').trim().toLowerCase()
  if (!q) return repos.value
  return repos.value.filter((it) => {
    const hay = [
      it.full_name,
      it.description,
      it.language,
      ...(it.topics || []),
      it.bookmark_note || ''
    ].join(' ').toLowerCase()
    return hay.includes(q)
  })
})

function formatNum(n) {
  const val = Number(n || 0)
  if (val >= 1000000) return `${(val / 1000000).toFixed(1)}M`
  if (val >= 1000) return `${(val / 1000).toFixed(1)}k`
  return String(val)
}

function rankBadgeClass(rank) {
  if (rank === 1) return 'bg-amber-500/20 text-amber-300 border-amber-400/50'
  if (rank === 2) return 'bg-slate-400/20 text-slate-200 border-slate-400/40'
  if (rank === 3) return 'bg-orange-500/20 text-orange-300 border-orange-400/40'
  return 'rm-inset rm-text-muted border-rack-border'
}

function applySettings(st) {
  if (!st) return
  settingsForm.auto_sync_hours = Number(st.auto_sync_hours || 6)
  settingsForm.ai_model = st.ai_model || ''
  settingsForm.weekly_digest_enabled = Boolean(st.weekly_digest_enabled)
  settingsForm.weekly_digest_day = Number(st.weekly_digest_day ?? 6)
  settingsForm.weekly_digest_time = st.weekly_digest_time || '20:00'
  settingsForm.has_github_token = Boolean(st.has_github_token)
  settingsForm.github_token = ''
}

async function fetchRepos(force = false) {
  loading.value = true
  try {
    const qs = new URLSearchParams({
      period: activePeriod.value,
      language: activeLang.value,
      sort: sortBy.value,
      bookmarked_only: String(bookmarkedOnly.value),
      force: String(force),
    })
    const res = await apiFetch(`/api/github-trending/repos?${qs.toString()}`)
    repos.value = res.repos || []
    languages.value = res.languages || languages.value
    digests.value = res.digests || []
    bookmarkCount.value = Number(res.bookmark_count || 0)
    sourceEngine.value = res.source_engine || 'trending_html'
    fetchedTs.value = Number(res.fetched_ts || 0)
    warningMsg.value = res.warning || ''
    applySettings(res.settings)
  } catch (e) {
    emit('toast', { msg: e.message || t('讀取 GitHub 熱門專案失敗'), type: 'error' })
  } finally {
    loading.value = false
  }
}

async function syncNow() {
  syncing.value = true
  try {
    const res = await apiFetch('/api/github-trending/sync', {
      method: 'POST',
      body: JSON.stringify({ period: activePeriod.value, language: activeLang.value }),
    })
    const ov = res.overview || {}
    repos.value = ov.repos || []
    bookmarkCount.value = Number(ov.bookmark_count || 0)
    sourceEngine.value = ov.source_engine || 'trending_html'
    fetchedTs.value = Number(ov.fetched_ts || 0)
    warningMsg.value = res.sync?.warning || ov.warning || ''
    emit('toast', { msg: t('已同步 {n} 個熱門專案', { n: repos.value.length }) })
  } catch (e) {
    emit('toast', { msg: e.message || t('同步失敗'), type: 'error' })
  } finally {
    syncing.value = false
  }
}

function selectPeriod(p) {
  bookmarkedOnly.value = false
  activePeriod.value = p
  fetchRepos(false)
}

function selectLanguage(langId) {
  activeLang.value = langId
  extraLangSelect.value = ''
  fetchRepos(false)
}

function onExtraLangChange() {
  if (extraLangSelect.value) {
    activeLang.value = extraLangSelect.value
    fetchRepos(false)
  }
}

function toggleBookmarkedOnly() {
  bookmarkedOnly.value = !bookmarkedOnly.value
  fetchRepos(false)
}

async function toggleBookmark(item) {
  if (!item) return
  try {
    if (item.bookmarked) {
      await apiFetch(`/api/github-trending/bookmarks/${encodeURIComponent(item.owner)}/${encodeURIComponent(item.repo)}`, {
        method: 'DELETE',
      })
      item.bookmarked = false
      item.bookmark_note = ''
      bookmarkCount.value = Math.max(0, bookmarkCount.value - 1)
      emit('toast', { msg: t('已取消收藏 {name}', { name: item.full_name }) })
      if (bookmarkedOnly.value) {
        repos.value = repos.value.filter(r => r.full_name !== item.full_name)
      }
    } else {
      await apiFetch('/api/github-trending/bookmarks', {
        method: 'POST',
        body: JSON.stringify({
          full_name: item.full_name,
          owner: item.owner,
          repo: item.repo,
          description: item.description,
          language: item.language,
          stars: item.stars,
          stars_period: item.stars_period,
          note: bookmarkNoteDraft.value || '',
        }),
      })
      item.bookmarked = true
      bookmarkCount.value += 1
      emit('toast', { msg: t('已收藏 {name}', { name: item.full_name }) })
    }
  } catch (e) {
    emit('toast', { msg: e.message || t('收藏操作失敗'), type: 'error' })
  }
}

async function saveBookmarkNote() {
  const item = drawerRepo.value
  if (!item) return
  try {
    await apiFetch('/api/github-trending/bookmarks', {
      method: 'POST',
      body: JSON.stringify({
        full_name: item.full_name,
        owner: item.owner,
        repo: item.repo,
        description: item.description,
        language: item.language,
        stars: item.stars,
        stars_period: item.stars_period,
        note: bookmarkNoteDraft.value,
      }),
    })
    item.bookmark_note = bookmarkNoteDraft.value
    emit('toast', { msg: t('已儲存收藏備註') })
  } catch (e) {
    emit('toast', { msg: e.message || t('備註儲存失敗'), type: 'error' })
  }
}

async function openDrawer(item, tab = 'readme') {
  drawerRepo.value = item
  drawerTab.value = tab
  drawerOpen.value = true
  drawerDetail.value = null
  drawerSummary.value = null
  bookmarkNoteDraft.value = item.bookmark_note || ''
  drawerLoading.value = true

  try {
    const det = await apiFetch(`/api/github-trending/repo/${encodeURIComponent(item.owner)}/${encodeURIComponent(item.repo)}`)
    drawerDetail.value = det
    if (det.ai_summary) {
      drawerSummary.value = { ...det.ai_summary, cached: true }
    }
  } catch (e) {
    emit('toast', { msg: e.message || t('讀取專案詳情失敗'), type: 'error' })
  } finally {
    drawerLoading.value = false
  }

  if (tab === 'ai' && !drawerSummary.value) {
    await runAiSummary(false)
  }
}

function closeDrawer() {
  drawerOpen.value = false
}

function switchDrawerTab(tab) {
  drawerTab.value = tab
  if (tab === 'ai' && !drawerSummary.value && !aiSummaryBusy.value) {
    runAiSummary(false)
  }
}

async function runAiSummary(force = false) {
  const item = drawerRepo.value
  if (!item) return
  aiSummaryBusy.value = true
  try {
    const res = await apiFetch(
      `/api/github-trending/repo/${encodeURIComponent(item.owner)}/${encodeURIComponent(item.repo)}/ai-summary`,
      { method: 'POST', body: JSON.stringify({ force }) }
    )
    drawerSummary.value = res
    item.has_ai_summary = true
    emit('toast', { msg: res.cached ? t('已載入快取 AI 速讀') : t('AI 繁中速讀完成！') })
  } catch (e) {
    emit('toast', { msg: e.message || t('AI 速讀生成失敗'), type: 'error' })
  } finally {
    aiSummaryBusy.value = false
  }
}

async function generateDigest() {
  digestBusy.value = true
  try {
    const res = await apiFetch('/api/github-trending/digests', {
      method: 'POST',
      body: JSON.stringify({ period: activePeriod.value, language: activeLang.value }),
    })
    digests.value = res.digests || digests.value
    selectedDigestIdx.value = 0
    digestExpanded.value = true
    emit('toast', { msg: t('已生成本週 GitHub AI 趨勢週報！') })
  } catch (e) {
    emit('toast', { msg: e.message || t('趨勢週報生成失敗'), type: 'error' })
  } finally {
    digestBusy.value = false
  }
}

async function saveSettings() {
  savingSettings.value = true
  try {
    const body = {
      auto_sync_hours: settingsForm.auto_sync_hours,
      ai_model: settingsForm.ai_model,
      weekly_digest_enabled: settingsForm.weekly_digest_enabled,
      weekly_digest_day: settingsForm.weekly_digest_day,
      weekly_digest_time: settingsForm.weekly_digest_time,
    }
    if (settingsForm.github_token.trim()) {
      body.github_token = settingsForm.github_token.trim()
    }
    const res = await apiFetch('/api/github-trending/settings', {
      method: 'PUT',
      body: JSON.stringify(body),
    })
    applySettings(res)
    emit('toast', { msg: t('已儲存 GitHub 熱門專案排程與設定') })
  } catch (e) {
    emit('toast', { msg: e.message || t('儲存設定失敗'), type: 'error' })
  } finally {
    savingSettings.value = false
  }
}

async function clearToken() {
  savingSettings.value = true
  try {
    const res = await apiFetch('/api/github-trending/settings', {
      method: 'PUT',
      body: JSON.stringify({ clear_github_token: true }),
    })
    applySettings(res)
    emit('toast', { msg: t('已清除 GitHub Token') })
  } catch (e) {
    emit('toast', { msg: e.message || t('清除失敗'), type: 'error' })
  } finally {
    savingSettings.value = false
  }
}

async function copyText(txt, msg) {
  try {
    await navigator.clipboard.writeText(txt || '')
    emit('toast', { msg })
  } catch {
    emit('toast', { msg: t('複製失敗，請手動選取'), type: 'error' })
  }
}

function copyCloneCmd() {
  const url = drawerDetail.value?.clone_url || `${drawerRepo.value?.url}.git`
  copyText(`git clone ${url}`, t('已複製 git clone 指令'))
}

onMounted(() => {
  fetchRepos(false)
})
</script>
