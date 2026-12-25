<template>
  <section class="ytm-shell relative rounded-lg overflow-hidden border border-[#E5E7EB] bg-white text-[#111827] min-h-[78vh] flex flex-col">
    <!-- YouTube Music 頂部導覽列（極簡編輯風） -->
    <header class="relative z-10 flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 border-b border-[#E5E7EB] bg-white">
      <div class="flex items-center gap-2.5 shrink-0">
        <span class="w-8 h-8 rounded-md bg-[#111827] text-white flex items-center justify-center text-xs font-bold">
          <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 4 20 12 6 20 6 4" /></svg>
        </span>
        <div class="leading-tight">
          <div class="flex items-center gap-2">
            <span class="font-semibold text-[15px] tracking-tight text-[#111827]">YouTube Music</span>
            <span class="text-[10px] font-mono font-semibold px-2 py-0.5 rounded bg-[#F3F4F6] border border-[#E5E7EB] text-[#374151]">
              IMMERSION
            </span>
          </div>
          <div class="text-[11px] text-[#6B7280]">
            {{ ytmStatus.linked ? ($t('已同步 Google 帳號：') + (ytmStatus.account_name || 'YouTube Music')) : $t('尚未綁定 Google 帳號 · 仍可搜尋播放') }}
          </div>
        </div>
      </div>

      <!-- 搜尋列 -->
      <div class="flex-1 min-w-[220px] max-w-xl flex items-center gap-2">
        <div class="flex-1 flex items-center gap-2 px-3 py-2 rounded-md bg-[#F8F9FA] border border-[#E5E7EB] focus-within:border-[#111827] focus-within:bg-white transition duration-150">
          <svg class="w-3.5 h-3.5 text-[#6B7280] shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" /></svg>
          <input
            v-model="searchQuery"
            @keydown.enter="runSearch"
            type="text"
            :placeholder="$t('搜尋歌曲、歌手，或貼上 YouTube Music 單曲／歌單網址...')"
            class="w-full bg-transparent text-xs text-[#111827] placeholder-[#9CA3AF] outline-none"
          />
          <button v-if="searchQuery" @click="searchQuery = ''" class="text-[#6B7280] hover:text-[#111827] text-xs">清除</button>
        </div>
        <button @click="runSearch" :disabled="searching || !searchQuery.trim()"
          class="px-4 py-2 rounded-md bg-[#111827] text-white hover:bg-[#1F2937] disabled:opacity-40 text-xs font-medium shrink-0 transition duration-150">
          {{ searching ? $t('搜尋中...') : $t('搜尋') }}
        </button>
      </div>

      <!-- 右上角一鍵進入 DSP 音效與同步歌詞 -->
      <div class="flex items-center gap-2">
        <button @click="dspOpen = !dspOpen"
          class="px-3.5 py-1.5 rounded-md text-xs font-medium border transition duration-150"
          :class="dspOpen ? 'bg-[#111827] text-white border-[#111827]' : 'bg-white text-[#111827] border-[#E5E7EB] hover:bg-[#F3F4F6]'">
          {{ $t('DSP 音效') }}
        </button>
        <button v-if="currentTrack" @click="openImmersion"
          class="px-3.5 py-1.5 rounded-md bg-[#111827] text-white text-xs font-medium hover:bg-[#1F2937] transition duration-150">
          {{ $t('同步歌詞') }}
        </button>
      </div>
    </header>

    <!-- 頂部分類頁籤列 -->
    <nav class="relative z-10 flex items-center gap-2 px-5 py-2.5 overflow-x-auto border-b border-[#E5E7EB] bg-[#F8F9FA]">
      <button v-for="tab in subTabs" :key="tab.id" @click="switchSubTab(tab.id)"
        class="px-3.5 py-1.5 rounded-md text-xs font-medium whitespace-nowrap transition duration-150 border"
        :class="activeSub === tab.id ? 'bg-[#111827] text-white border-[#111827]' : 'bg-white text-[#374151] border-[#E5E7EB] hover:bg-[#F3F4F6]'">
        {{ tab.label }}
      </button>
      <button v-if="activeSub === 'home' && ytmStatus.linked" @click="loadHome(true)" :disabled="loadingFeed"
        class="ml-auto px-3 py-1.5 rounded-md bg-white hover:bg-[#F3F4F6] border border-[#E5E7EB] text-xs text-[#374151] shrink-0 transition duration-150">
        {{ loadingFeed ? $t('刷新中...') : $t('換一批推薦') }}
      </button>
    </nav>

    <!-- 主內容捲動區 -->
    <div class="relative z-10 flex-1 overflow-y-auto px-5 py-5 pb-28 space-y-6">
      <FxAudioDspPanel v-if="dspOpen" :dsp="audioDsp" />
      <!-- 1. 首頁 (YouTube Music 快速選歌 + 橫向合輯架) -->
      <template v-if="activeSub === 'home'">
        <div v-if="!ytmStatus.linked" class="rounded-2xl border border-white/10 bg-white/[0.04] p-6 text-center space-y-3">
          <div class="text-2xl">🎧</div>
          <div class="text-sm font-bold text-white">{{ $t('尚未連結你的 Google YouTube Music 帳號') }}</div>
          <p class="text-xs text-zinc-400 max-w-md mx-auto">
            {{ $t('綁定後即可同步首頁個人推薦、喜歡的音樂與所有歌單（你也可以直接用上方搜尋欄點歌）。') }}
          </p>
          <button @click="activeSub = 'account'" class="px-4 py-2 rounded-full bg-white text-black text-xs font-bold hover:bg-zinc-200 transition">
            {{ $t('前往 30 秒綁定 Google 帳號 →') }}
          </button>
        </div>

        <div v-else-if="loadingFeed && !homeData.shelves?.length && !homeData.tracks?.length" class="py-16 text-center text-xs text-[#6B7280]">
          {{ $t('正在從你的 YouTube Music 載入專屬首頁推薦...') }}
        </div>

        <div v-else-if="homeData.auth_expired || (!homeShelves.length && !loadingFeed)" class="rounded-lg border border-[#E5E7EB] bg-[#F8F9FA] p-6 text-center space-y-3">
          <div class="text-sm font-semibold text-[#111827]">
            {{ homeData.auth_expired ? 'Google 登入憑證已過期' : '目前尚無首頁個人推薦資料' }}
          </div>
          <p class="text-xs text-[#6B7280] max-w-lg mx-auto leading-relaxed">
            {{ homeData.notice || '請前往「Google 帳號」分頁以 Google OAuth 2.0 重新登入（自動續期、不再過期），或直接使用上方搜尋列點歌播放。' }}
          </p>
          <div class="flex flex-wrap items-center justify-center gap-2 pt-1">
            <button @click="activeSub = 'account'" class="px-4 py-2 rounded-md bg-[#111827] text-white text-xs font-medium hover:bg-[#1F2937] transition duration-150">
              前往 Google OAuth 登入
            </button>
            <button @click="activeSub = 'search'" class="px-4 py-2 rounded-md bg-white text-[#111827] border border-[#E5E7EB] text-xs font-medium hover:bg-[#F3F4F6] transition duration-150">
              直接搜尋播放
            </button>
          </div>
        </div>

        <template v-else>
          <!-- 依真實 YouTube Music Shelf 分區渲染 -->
          <div v-for="(shelf, sIdx) in homeShelves" :key="shelf.title + sIdx" class="space-y-3">
            <div class="flex items-center justify-between gap-2">
              <h2 class="text-lg font-extrabold tracking-tight text-white">{{ shelf.title }}</h2>
              <button v-if="shelf.kind === 'tracks' && shelf.items.length" @click="playList(shelf.items, 0)"
                class="px-3 py-1 rounded-full border border-white/20 hover:bg-white/10 text-[11px] font-semibold text-zinc-200 transition">
                {{ $t('▶ 全部播放') }}
              </button>
            </div>

            <!-- YouTube Music 風格：快速選歌 2~3 欄精巧列表 -->
            <div v-if="shelf.kind === 'tracks'" class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2">
              <div v-for="(tr, tIdx) in shelf.items" :key="tr.id + '_' + tIdx"
                @click="playList(shelf.items, tIdx)"
                class="group flex items-center gap-3 p-2 rounded-xl cursor-pointer transition border"
                :class="isTrackActive(tr) ? 'bg-white/[0.14] border-fuchsia-400/50' : 'bg-white/[0.03] border-transparent hover:bg-white/[0.09]'">
                <div class="relative w-12 h-12 rounded-lg overflow-hidden bg-zinc-900 shrink-0">
                  <img :src="trackThumb(tr)" alt="" class="w-full h-full object-cover" loading="lazy" />
                  <div class="absolute inset-0 flex items-center justify-center transition"
                    :class="isTrackActive(tr) ? 'bg-black/55 opacity-100' : 'bg-black/50 opacity-0 group-hover:opacity-100'">
                    <span class="text-sm font-black text-white">{{ isTrackActive(tr) && isPlaying ? '❚❚' : '▶' }}</span>
                  </div>
                </div>
                <div class="min-w-0 flex-1">
                  <div class="text-xs font-bold truncate" :class="isTrackActive(tr) ? 'text-fuchsia-300' : 'text-white'">{{ tr.title }}</div>
                  <div class="text-[11px] text-zinc-400 truncate mt-0.5">
                    {{ tr.artist }}<span v-if="tr.duration_str"> · {{ tr.duration_str }}</span>
                  </div>
                </div>
                <button @click.stop="toggleFav(tr)" class="px-2 py-1 text-sm text-zinc-400 hover:text-amber-400 transition">
                  {{ isFav(tr.id) ? '★' : '☆' }}
                </button>
              </div>
            </div>

            <!-- YouTube Music 風格：橫向捲動合輯／歌單大封面卡片 -->
            <div v-else class="flex gap-4 overflow-x-auto pb-2">
              <div v-for="pl in shelf.items" :key="pl.playlist_id"
                @click="openPlaylist(pl)"
                class="group w-40 shrink-0 cursor-pointer space-y-2">
                <div class="relative w-40 h-40 rounded-xl overflow-hidden bg-zinc-900 border border-white/10 shadow-lg">
                  <img v-if="pl.thumb" :src="pl.thumb" alt="" class="w-full h-full object-cover group-hover:scale-105 transition duration-300" loading="lazy" />
                  <div v-else class="w-full h-full flex items-center justify-center text-3xl bg-gradient-to-br from-rose-900/50 to-indigo-900/50">📀</div>
                  <div class="absolute right-2.5 bottom-2.5 w-10 h-10 rounded-full bg-black/75 group-hover:bg-[#ff0033] text-white flex items-center justify-center shadow-xl transition">
                    ▶
                  </div>
                </div>
                <div>
                  <div class="text-xs font-bold text-white truncate">{{ pl.title }}</div>
                  <div class="text-[11px] text-zinc-400 truncate">{{ pl.sub }}</div>
                </div>
              </div>
            </div>
          </div>
        </template>
      </template>

      <!-- 2. 喜歡的音樂 / 搜尋結果 / 展開歌單 / 收藏清單 共用高質感曲目表 -->
      <template v-else-if="activeSub === 'liked' || activeSub === 'search' || activeSub === 'favorites'">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 class="text-xl font-extrabold text-white">{{ activeListTitle }}</h2>
            <p class="text-xs text-zinc-400 mt-0.5">{{ $t('共 {n} 首曲目 · 點擊任一首即可無廣告播放並開啟同步歌詞', { n: activeListTracks.length }) }}</p>
          </div>
          <button v-if="activeListTracks.length" @click="playList(activeListTracks, 0)"
            class="px-4 py-2 rounded-full bg-[#ff0033] hover:bg-[#ff1f4c] text-white text-xs font-bold shadow-lg shadow-rose-600/30 transition">
            {{ $t('▶ 全部連播') }}
          </button>
        </div>

        <div v-if="loadingFeed" class="py-12 text-center text-xs text-zinc-400">{{ $t('⏳ 載入曲目中...') }}</div>
        <div v-else-if="!activeListTracks.length" class="py-14 text-center text-xs text-zinc-400 border border-dashed border-white/10 rounded-2xl">
          {{ $t('目前清單尚無曲目，可於上方搜尋歌名或貼上 YouTube Music 網址。') }}
        </div>
        <div v-else class="divide-y divide-white/[0.06] rounded-2xl border border-white/10 bg-white/[0.02] overflow-hidden">
          <div v-for="(tr, idx) in activeListTracks" :key="tr.id + '_' + idx"
            @click="playList(activeListTracks, idx)"
            class="group flex items-center gap-3 px-3.5 py-2.5 cursor-pointer transition"
            :class="isTrackActive(tr) ? 'bg-white/[0.12]' : 'hover:bg-white/[0.06]'">
            <div class="w-5 text-center text-[11px] font-mono text-zinc-500 shrink-0">
              <span v-if="isTrackActive(tr)" class="text-fuchsia-400 font-bold">{{ isPlaying ? '🔊' : '⏸' }}</span>
              <span v-else>{{ idx + 1 }}</span>
            </div>
            <div class="relative w-11 h-11 rounded-lg overflow-hidden bg-zinc-900 shrink-0">
              <img :src="trackThumb(tr)" alt="" class="w-full h-full object-cover" loading="lazy" />
              <div class="absolute inset-0 bg-black/45 flex items-center justify-center opacity-0 group-hover:opacity-100 transition">
                <span class="text-xs font-bold text-white">▶</span>
              </div>
            </div>
            <div class="min-w-0 flex-1">
              <div class="text-xs font-bold truncate" :class="isTrackActive(tr) ? 'text-fuchsia-300' : 'text-white'">{{ tr.title }}</div>
              <div class="text-[11px] text-zinc-400 truncate">{{ tr.artist }}</div>
            </div>
            <span v-if="tr.cached" class="hidden sm:inline-block text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
              {{ $t('⚡ 快取') }}
            </span>
            <span class="text-[11px] font-mono text-zinc-400 w-11 text-right shrink-0">{{ tr.duration_str || '--:--' }}</span>
            <button @click.stop="toggleFav(tr)" class="px-2 py-1 text-sm text-zinc-400 hover:text-amber-400 transition">
              {{ isFav(tr.id) ? '★' : '☆' }}
            </button>
          </div>
        </div>
      </template>

      <!-- 3. 我的歌單格狀大封面檢視 -->
      <template v-else-if="activeSub === 'playlists'">
        <div class="flex items-center justify-between">
          <h2 class="text-xl font-extrabold text-white">{{ $t('📂 我的 YouTube Music 播放清單') }}</h2>
          <button @click="loadPlaylists" class="px-3 py-1 rounded-full border border-white/15 text-xs text-zinc-300 hover:bg-white/10">
            {{ $t('↻ 重新整理') }}
          </button>
        </div>
        <div v-if="loadingFeed" class="py-12 text-center text-xs text-zinc-400">{{ $t('⏳ 讀取個人歌單中...') }}</div>
        <div v-else class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
          <div v-for="pl in libraryPlaylists" :key="pl.playlist_id"
            @click="openPlaylist(pl)"
            class="group cursor-pointer space-y-2">
            <div class="relative aspect-square rounded-xl overflow-hidden bg-zinc-900 border border-white/10 shadow-lg">
              <img v-if="pl.thumb" :src="pl.thumb" alt="" class="w-full h-full object-cover group-hover:scale-105 transition duration-300" loading="lazy" />
              <div v-else class="w-full h-full flex items-center justify-center text-4xl bg-gradient-to-br from-rose-900/40 to-indigo-900/40">🎵</div>
              <div class="absolute right-2.5 bottom-2.5 w-10 h-10 rounded-full bg-black/75 group-hover:bg-[#ff0033] text-white flex items-center justify-center shadow-xl transition">
                ▶
              </div>
            </div>
            <div class="text-xs font-bold text-white truncate">{{ pl.title }}</div>
            <div class="text-[11px] text-zinc-400 truncate">{{ pl.sub }}</div>
          </div>
        </div>
      </template>

      <!-- 4. Google 帳號 OAuth 2.0 官方登入與備用綁定頁 -->
      <template v-else-if="activeSub === 'account'">
        <div class="max-w-2xl space-y-5">
          <!-- 帳號狀態列 -->
          <div class="rounded-lg border border-white/15 bg-[#121216] p-5 flex flex-wrap items-center justify-between gap-3">
            <div class="space-y-1">
              <div class="flex items-center gap-2">
                <span class="w-2 h-2 rounded-full" :class="ytmStatus.linked ? 'bg-emerald-500' : 'bg-zinc-500'"></span>
                <h3 class="text-sm font-semibold text-white">{{ $t('Google YouTube Music 帳號授權') }}</h3>
                <span v-if="ytmStatus.linked" class="text-[10px] font-mono px-2 py-0.5 rounded-full border border-white/15 text-zinc-300">
                  {{ ytmStatus.auth_mode === 'oauth' ? $t('OAuth 自動續期') : $t('Cookie 綁定') }}
                </span>
              </div>
              <p class="text-xs text-zinc-400">
                {{ ytmStatus.linked ? ($t('目前已綁定帳號：') + ytmStatus.account_name + (ytmStatus.channel_handle ? ` (${ytmStatus.channel_handle})` : '')) : $t('尚未綁定帳號') }}
              </p>
            </div>
            <button v-if="ytmStatus.linked" @click="unlinkYtm" :disabled="authBusy"
              class="px-3 py-1.5 rounded-md border border-rose-500/40 text-rose-400 hover:bg-rose-500/10 text-xs transition-colors duration-150">
              {{ $t('解除綁定') }}
            </button>
          </div>

          <!-- 主要登入方式：Google 官方 OAuth 2.0 裝置授權（登入一次自動續期） -->
          <div class="rounded-lg border border-white/15 bg-[#121216] p-5 space-y-4">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <div class="space-y-1">
                <h4 class="text-sm font-semibold text-white">{{ $t('使用 Google 帳號官方登入 (OAuth 2.0)') }}</h4>
                <p class="text-xs text-zinc-400 leading-relaxed">
                  {{ $t('授權一次後由 Pi 4 自動加密保存並續期 Refresh Token，iPhone 6 與網頁端長期同步個人推薦、喜歡的音樂與歌單，不再頻繁掉線。') }}
                </p>
              </div>
              <button @click="showOauthGuide = !showOauthGuide"
                class="text-[11px] text-zinc-300 underline underline-offset-4 hover:text-white shrink-0">
                {{ showOauthGuide ? $t('收合申請教學') : $t('如何取得 Client ID？') }}
              </button>
            </div>

            <!-- 3 步驟精簡指引（首次設定一次即可） -->
            <div v-if="showOauthGuide" class="rounded-md border border-white/10 bg-black/50 p-3.5 text-xs text-zinc-300 leading-relaxed space-y-1.5">
              <div>1. {{ $t('前往 Google Cloud Console 啟用 YouTube Data API v3：') }}
                <a href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" target="_blank" rel="noopener" class="text-white underline underline-offset-2">console.cloud.google.com</a>
              </div>
              <div>2. {{ $t('前往「憑證 → 建立憑證 → OAuth 用戶端 ID」，應用程式類型選擇「電視和輸入受限裝置」：') }}
                <a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noopener" class="text-white underline underline-offset-2">Credentials</a>
              </div>
              <div>3. {{ $t('若 OAuth 同意畫面處於「測試中」，請在「測試使用者」加入你的 Gmail，將 Client ID 與 Client Secret 貼入下方即可永久使用。') }}</div>
            </div>

            <!-- 進行中的授權碼畫面 -->
            <div v-if="oauthSession" class="rounded-md border border-white/25 bg-black/60 p-4 space-y-4">
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-semibold text-white">{{ $t('請前往 Google 完成授權') }}</span>
                <span class="text-[11px] font-mono tabular-nums text-zinc-400">{{ $t('自動偵測授權狀態中...') }}</span>
              </div>
              <div class="flex flex-wrap items-center justify-between gap-3 rounded-md border border-white/15 bg-[#18181c] px-4 py-3">
                <div>
                  <div class="text-[11px] text-zinc-400">{{ $t('一次性驗證碼') }}</div>
                  <div class="text-2xl font-mono font-bold tracking-[0.18em] text-white tabular-nums mt-0.5">{{ oauthSession.user_code }}</div>
                </div>
                <button @click="copyOauthCode" class="px-3 py-1.5 rounded-md border border-white/20 text-xs text-white hover:bg-white/10 transition-colors duration-150">
                  {{ $t('複製驗證碼') }}
                </button>
              </div>
              <div class="flex flex-wrap items-center gap-2.5">
                <a :href="oauthSession.verification_url_complete" target="_blank" rel="noopener"
                  class="px-4 py-2 rounded-md bg-white text-black hover:bg-zinc-200 text-xs font-semibold transition-colors duration-150">
                  {{ $t('開啟 Google 官方授權頁面') }}
                </a>
                <button @click="pollOauthNow" class="px-3.5 py-2 rounded-md border border-white/20 text-xs text-white hover:bg-white/10 transition-colors duration-150">
                  {{ $t('我已完成授權，立即確認') }}
                </button>
                <button @click="cancelOauthLogin" class="px-3 py-2 rounded-md text-xs text-zinc-400 hover:text-white">
                  {{ $t('取消') }}
                </button>
              </div>
            </div>

            <!-- Client ID / Secret 表單與登入按鈕 -->
            <div v-else class="space-y-3">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div class="space-y-1">
                  <label class="block text-[11px] text-zinc-400">OAuth Client ID</label>
                  <input v-model="oauthClientId" type="text" autocomplete="off"
                    :placeholder="$t('例如：123456789-xxxx.apps.googleusercontent.com')"
                    class="w-full px-3 py-2 rounded-md bg-black/70 border border-white/15 text-xs font-mono text-white outline-none focus:border-white/40" />
                </div>
                <div class="space-y-1">
                  <label class="block text-[11px] text-zinc-400">OAuth Client Secret</label>
                  <input v-model="oauthClientSecret" type="password" autocomplete="off"
                    :placeholder="ytmStatus.oauth_client_configured ? $t('已加密保存，留空沿用原 Secret') : $t('例如：GOCSPX-xxxxxxxx')"
                    class="w-full px-3 py-2 rounded-md bg-black/70 border border-white/15 text-xs font-mono text-white outline-none focus:border-white/40" />
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-3">
                <button @click="startOauthLogin" :disabled="oauthBusy"
                  class="inline-flex items-center gap-2 px-4 py-2 rounded-md bg-white text-black hover:bg-zinc-200 disabled:opacity-40 text-xs font-semibold transition-colors duration-150">
                  <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
                    <path fill="#4285F4" d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17z"/>
                    <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24z"/>
                    <path fill="#FBBC05" d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14z"/>
                    <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96z"/>
                  </svg>
                  <span>{{ oauthBusy ? $t('產生驗證碼中...') : $t('使用 Google 帳號登入') }}</span>
                </button>
                <span v-if="ytmStatus.oauth_client_configured" class="text-[11px] text-zinc-400">
                  {{ $t('已儲存 OAuth 憑證，點擊按鈕即可直接登入') }}
                </span>
              </div>
            </div>
          </div>

          <!-- 備用方式：免建立 Google Cloud，改用無痕視窗 cURL 綁定（可收折） -->
          <div class="rounded-lg border border-white/10 bg-[#121216] p-4 space-y-3">
            <button @click="showCurlFallback = !showCurlFallback"
              class="w-full flex items-center justify-between text-xs font-medium text-zinc-300 hover:text-white">
              <span>{{ $t('備用方式：免設定 Google Cloud，貼上無痕視窗 cURL') }}</span>
              <span class="text-[11px] text-zinc-400">{{ showCurlFallback ? $t('收合') : $t('展開') }}</span>
            </button>
            <template v-if="showCurlFallback">
              <div class="text-[11px] text-zinc-400 leading-relaxed bg-black/50 rounded-md p-3 border border-white/10">
                {{ $t('請開啟 Chrome 無痕視窗登入 music.youtube.com → F12 網路分頁篩選 browse → 複製為 cURL 貼入下方，完成後「直接關閉無痕視窗、不要按登出」即可維持 1–2 年。') }}
              </div>
              <textarea v-model="authRawInput" rows="3"
                :placeholder="$t('貼上從 music.youtube.com 複製的 cURL 或 Request Headers...')"
                class="w-full px-3 py-2 rounded-md bg-black/70 border border-white/15 text-xs font-mono text-white outline-none"></textarea>
              <button @click="bindYtm" :disabled="authBusy || !authRawInput.trim()"
                class="px-4 py-1.5 rounded-md border border-white/20 text-white hover:bg-white/10 disabled:opacity-40 text-xs font-medium transition-colors duration-150">
                {{ authBusy ? $t('驗證中...') : $t('儲存並驗證 cURL') }}
              </button>
            </template>
          </div>
        </div>
      </template>
    </div>

    <!-- YouTube Music 底部固定播放列 -->
    <footer v-if="currentTrack" class="sticky bottom-0 z-20 bg-[#181818]/95 backdrop-blur-2xl border-t border-white/10">
      <!-- 頂緣全寬紅粉進度條 -->
      <div @click="seekByClick" class="relative h-1.5 w-full bg-white/15 cursor-pointer group">
        <div class="h-full bg-gradient-to-r from-[#ff0033] via-[#ff3366] to-[#a855f7] transition-all duration-150"
          :style="{ width: progressPct + '%' }"></div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
        <!-- 左側播放控制 -->
        <div class="flex items-center gap-2">
          <button @click="playPrev" class="w-8 h-8 rounded-full hover:bg-white/10 flex items-center justify-center text-sm">⏮</button>
          <button @click="togglePlayPause"
            class="w-10 h-10 rounded-full bg-white text-black hover:scale-105 flex items-center justify-center text-base font-black transition shadow-md">
            {{ preparing ? '⏳' : (isPlaying ? '❚❚' : '▶') }}
          </button>
          <button @click="playNext" class="w-8 h-8 rounded-full hover:bg-white/10 flex items-center justify-center text-sm">⏭</button>
          <span class="hidden sm:inline-block text-[11px] font-mono text-zinc-400 ml-1">
            {{ fmtTime(currentTime) }} / {{ fmtTime(duration) }}
          </span>
        </div>

        <!-- 中間歌曲封面＋資訊（點擊直接進 Immersion 全螢幕） -->
        <div @click="openImmersion" class="flex items-center gap-3 min-w-0 flex-1 max-w-md cursor-pointer group">
          <img :src="trackThumb(currentTrack)" alt="" class="w-11 h-11 rounded-lg object-cover border border-white/15 shrink-0 shadow" />
          <div class="min-w-0 flex-1">
            <div class="text-xs font-bold text-white truncate group-hover:text-fuchsia-300 transition">{{ currentTrack.title }}</div>
            <div class="text-[11px] text-zinc-400 truncate">{{ currentTrack.artist }}</div>
          </div>
          <button @click.stop="toggleFav(currentTrack)" class="px-1.5 text-base text-zinc-300 hover:text-amber-400">
            {{ isFav(currentTrack.id) ? '★' : '☆' }}
          </button>
        </div>

        <!-- 右側音量、循環、音箱投放與 IMMERSION 按鈕 -->
        <div class="relative flex items-center gap-2">
          <input type="range" min="0" max="1" step="0.05" v-model.number="volume" @input="applyVolume"
            class="hidden md:block w-20 accent-[#ff0033] cursor-pointer" />
          <button @click="loopOne = !loopOne"
            class="px-2.5 py-1.5 rounded-lg text-xs border transition"
            :class="loopOne ? 'border-fuchsia-400 text-fuchsia-300 bg-fuchsia-500/15' : 'border-white/10 text-zinc-400 hover:text-white'">
            🔁
          </button>
          <button v-if="speakers.length" @click="speakerMenuOpen = !speakerMenuOpen; loadSpeakers()"
            class="px-3 py-1.5 rounded-lg text-xs font-semibold border transition"
            :class="speakerMenuOpen ? 'border-emerald-400 bg-emerald-500/20 text-emerald-200' : 'border-white/15 bg-white/[0.06] text-zinc-200 hover:bg-white/15'">
            {{ $t('📡 音箱') }}
          </button>
          <button @click="openImmersion"
            class="px-3.5 py-1.5 rounded-full bg-gradient-to-r from-[#ff2e63] via-[#a855f7] to-[#3b82f6] text-white text-xs font-bold shadow-lg shadow-fuchsia-500/25 hover:brightness-110 transition">
            ✨ IMMERSION
          </button>

          <!-- Google Nest Mini 音箱遙控與 Wi-Fi 投放浮動面板 -->
          <div v-if="speakerMenuOpen && speakers.length"
            class="absolute right-0 bottom-12 w-72 rounded-2xl bg-[#141418]/95 backdrop-blur-2xl border border-white/15 shadow-2xl p-3.5 space-y-3 z-40">
            <div class="flex items-center justify-between">
              <div class="text-xs font-bold text-white">{{ $t('🔊 機櫃智慧音箱遙控') }}</div>
              <span v-if="airconnectActive" class="text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/35">
                AirPlay ON
              </span>
            </div>
            <div v-for="sp in speakers" :key="sp.entity_id" class="rounded-xl bg-white/[0.05] border border-white/10 p-2.5 space-y-2">
              <div class="flex items-center justify-between text-xs">
                <span class="font-bold text-white truncate">{{ sp.name }}</span>
                <span class="font-mono text-[11px] text-zinc-400">{{ sp.volume_pct != null ? (sp.volume_pct + '%') : sp.state }}</span>
              </div>
              <div class="flex items-center gap-1.5">
                <button @click="ctrlSpeaker(sp, 'volume_down')" class="flex-1 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-xs">🔉 -</button>
                <button @click="ctrlSpeaker(sp, 'volume_up')" class="flex-1 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-xs">🔊 +</button>
                <button @click="ctrlSpeaker(sp, 'play_pause')" class="flex-1 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-xs">⏯</button>
                <button @click="ctrlSpeaker(sp, 'stop')" class="flex-1 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-xs">⏹</button>
              </div>
              <button @click="castToSpeaker(sp)" :disabled="castingBusy"
                class="w-full py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-bold transition">
                {{ castingBusy ? $t('⏳ 投放串流中...') : $t('📡 Wi-Fi 投放此曲到「{name}」', { name: sp.name }) }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </footer>

    <!-- 隱藏原生 Audio 引擎 -->
    <audio ref="audioEl" crossorigin="anonymous" @timeupdate="onTimeUpdate" @loadedmetadata="onMetaLoaded" @play="onAudioPlay" @pause="isPlaying = false" @ended="onEnded"></audio>

    <!-- ====================================================================== -->
    <!-- ✨ YTM-IMMERSION 全螢幕沉浸同步歌詞模式 (Apple Music × Glassmorphism) -->
    <!-- ====================================================================== -->
    <Teleport to="body">
      <div v-if="immersionOpen && currentTrack" class="fixed inset-0 z-[90] bg-[#06060a] text-white overflow-hidden flex flex-col">
        <!-- 動態封面模糊光暈背景 -->
        <div class="pointer-events-none absolute inset-0 overflow-hidden">
          <img :src="trackThumb(currentTrack)" alt=""
            class="w-full h-full object-cover scale-[1.7] blur-[76px] saturate-[1.85] brightness-[0.38] ytm-ambient-float" />
          <div class="absolute inset-0 bg-gradient-to-br from-black/35 via-transparent to-black/65"></div>
        </div>

        <!-- 頂部工具列 -->
        <div class="relative z-10 flex items-center justify-between px-6 py-4">
          <div class="flex items-center gap-2.5">
            <span class="px-2.5 py-1 rounded-full bg-white/10 backdrop-blur-md border border-white/15 text-[11px] font-mono font-bold tracking-wider">
              ✨ YTM-IMMERSION
            </span>
            <span v-if="lyrics.source" class="text-[11px] text-white/60 font-mono">
              {{ lyrics.synced ? ($t('逐行同步 · ') + lyrics.source) : ($t('純文字歌詞 · ') + lyrics.source) }}
            </span>
          </div>
          <div class="flex items-center gap-2">
            <!-- 歌詞時間微調 (同 YTM-Immersion) -->
            <div v-if="lyrics.synced" class="hidden sm:flex items-center gap-1 px-2.5 py-1 rounded-full bg-white/10 border border-white/15 text-[11px] font-mono">
              <button @click="lyricsOffset = Number((lyricsOffset - 0.5).toFixed(1))" class="px-1.5 hover:text-fuchsia-300">-0.5s</button>
              <span class="text-white/75 px-1">{{ lyricsOffset >= 0 ? '+' : '' }}{{ lyricsOffset.toFixed(1) }}s</span>
              <button @click="lyricsOffset = Number((lyricsOffset + 0.5).toFixed(1))" class="px-1.5 hover:text-fuchsia-300">+0.5s</button>
            </div>
            <button @click="immersionOpen = false"
              class="px-3.5 py-1.5 rounded-full bg-white/15 hover:bg-white/25 backdrop-blur-md border border-white/20 text-xs font-bold transition">
              {{ $t('✕ 退出沉浸 (Esc)') }}
            </button>
          </div>
        </div>

        <!-- 雙欄主視覺：左側大專輯封面＋控制 / 右側 Apple Music 同步歌詞與待播佇列 -->
        <div class="relative z-10 flex-1 grid grid-cols-1 lg:grid-cols-12 gap-8 px-6 md:px-12 pb-8 overflow-hidden items-center">
          <!-- 左側專輯封面與控制 -->
          <div class="lg:col-span-5 flex flex-col items-center justify-center space-y-5 max-w-md mx-auto w-full">
            <div class="relative w-60 h-60 sm:w-72 sm:h-72 md:w-80 md:h-80 rounded-3xl overflow-hidden shadow-[0_28px_80px_rgba(0,0,0,0.65)] border border-white/15 transition-transform duration-500"
              :class="isPlaying ? 'scale-100' : 'scale-95 opacity-85'">
              <img :src="trackThumb(currentTrack)" alt="" class="w-full h-full object-cover" />
            </div>

            <div class="w-full text-center space-y-1">
              <div class="text-xl font-extrabold tracking-tight text-white line-clamp-2">{{ currentTrack.title }}</div>
              <div class="text-sm text-white/65 font-medium">{{ currentTrack.artist }}</div>
            </div>

            <!-- 玻璃擬真進度條 -->
            <div class="w-full space-y-1.5">
              <div @click="seekByClick" class="h-2 rounded-full bg-white/20 overflow-hidden cursor-pointer backdrop-blur">
                <div class="h-full rounded-full bg-white transition-all duration-150" :style="{ width: progressPct + '%' }"></div>
              </div>
              <div class="flex justify-between text-[11px] font-mono text-white/60">
                <span>{{ fmtTime(currentTime) }}</span>
                <span>{{ fmtTime(duration) }}</span>
              </div>
            </div>

            <!-- 播放按鈕列 -->
            <div class="flex items-center justify-center gap-5">
              <button @click="loopOne = !loopOne" class="w-10 h-10 rounded-full flex items-center justify-center text-sm transition"
                :class="loopOne ? 'bg-white/25 text-white' : 'text-white/60 hover:text-white'">🔁</button>
              <button @click="playPrev" class="w-11 h-11 rounded-full bg-white/10 hover:bg-white/20 flex items-center justify-center text-lg transition">⏮</button>
              <button @click="togglePlayPause"
                class="w-16 h-16 rounded-full bg-white text-black hover:scale-105 flex items-center justify-center text-2xl font-black shadow-2xl transition">
                {{ preparing ? '⏳' : (isPlaying ? '❚❚' : '▶') }}
              </button>
              <button @click="playNext" class="w-11 h-11 rounded-full bg-white/10 hover:bg-white/20 flex items-center justify-center text-lg transition">⏭</button>
              <button @click="toggleFav(currentTrack)" class="w-10 h-10 rounded-full flex items-center justify-center text-lg transition"
                :class="isFav(currentTrack.id) ? 'text-amber-400' : 'text-white/60 hover:text-white'">
                {{ isFav(currentTrack.id) ? '★' : '☆' }}
              </button>
            </div>
          </div>

          <!-- 右側同步歌詞 / Up Next 待播佇列 -->
          <div class="lg:col-span-7 flex flex-col h-full max-h-[74vh] overflow-hidden">
            <div class="flex items-center gap-2 mb-4">
              <button @click="immersionPanel = 'lyrics'"
                class="px-4 py-1.5 rounded-full text-xs font-bold transition"
                :class="immersionPanel === 'lyrics' ? 'bg-white text-black' : 'bg-white/10 text-white/75 hover:bg-white/20'">
                {{ $t('🎤 同步歌詞') }}
              </button>
              <button @click="immersionPanel = 'queue'"
                class="px-4 py-1.5 rounded-full text-xs font-bold transition"
                :class="immersionPanel === 'queue' ? 'bg-white text-black' : 'bg-white/10 text-white/75 hover:bg-white/20'">
                {{ $t('📋 待播清單 ({n})', { n: queue.length }) }}
              </button>
            </div>

            <!-- 同步歌詞滾動區 -->
            <div v-if="immersionPanel === 'lyrics'" ref="lyricsBox" class="flex-1 overflow-y-auto pr-3 space-y-5 ytm-no-scrollbar py-24">
              <div v-if="lyricsLoading" class="text-center text-white/60 text-sm py-12">{{ $t('⏳ 正在搜尋同步歌詞 (LRCLIB / YouTube Music)...') }}</div>
              <template v-else-if="lyrics.synced && lyrics.lines.length">
                <div
                  v-for="(line, lIdx) in lyrics.lines"
                  :key="lIdx"
                  :data-lidx="lIdx"
                  @click="seekToSeconds(line.time)"
                  class="cursor-pointer transition-all duration-300 leading-snug origin-left select-none"
                  :class="lIdx === activeLyricIdx
                    ? 'text-2xl sm:text-3xl font-extrabold text-white drop-shadow-[0_0_24px_rgba(255,255,255,0.45)] scale-[1.03]'
                    : (lIdx < activeLyricIdx ? 'text-xl sm:text-2xl font-bold text-white/30 hover:text-white/75' : 'text-xl sm:text-2xl font-bold text-white/40 hover:text-white/85 blur-[0.4px] hover:blur-none')"
                >
                  {{ line.text }}
                </div>
              </template>
              <pre v-else-if="lyrics.plain" class="whitespace-pre-wrap font-sans text-lg leading-loose text-white/85">{{ lyrics.plain }}</pre>
              <div v-else class="text-center text-white/55 text-sm py-16">
                {{ $t('這首曲目目前找不到同步歌詞（純音樂或尚未收錄）。') }}
              </div>
            </div>

            <!-- Up Next 待播清單 -->
            <div v-else class="flex-1 overflow-y-auto pr-2 space-y-2">
              <div v-for="(tr, qIdx) in queue" :key="tr.id + '_q_' + qIdx"
                @click="playFromQueue(qIdx)"
                class="flex items-center gap-3 p-2.5 rounded-xl cursor-pointer transition"
                :class="isTrackActive(tr) ? 'bg-white/20 border border-white/25' : 'bg-white/[0.06] hover:bg-white/[0.14]'">
                <img :src="trackThumb(tr)" alt="" class="w-11 h-11 rounded-lg object-cover shrink-0" />
                <div class="min-w-0 flex-1">
                  <div class="text-xs font-bold text-white truncate">{{ tr.title }}</div>
                  <div class="text-[11px] text-white/60 truncate">{{ tr.artist }}</div>
                </div>
                <span class="text-xs font-mono text-white/60">{{ isTrackActive(tr) ? (isPlaying ? '🔊' : '⏸') : (tr.duration_str || '') }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
  </section>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n/index.js'
import FxAudioDspPanel from '../components/FxAudioDspPanel.vue'
import { RackAudioDsp } from '../utils/rackAudioDsp'

const emit = defineEmits(['toast'])
const { t } = useI18n()

const ytmStatus = ref({ linked: false, account_name: '', channel_handle: '' })
const activeSub = ref('home')
const loadingFeed = ref(false)
const searching = ref(false)
const searchQuery = ref('')

const homeData = ref({ tracks: [], playlists: [], shelves: [] })
const likedTracks = ref([])
const libraryPlaylists = ref([])
const searchTracks = ref([])
const searchListTitle = ref('')
const favorites = ref([])

const queue = ref([])
const currentIdx = ref(-1)
const currentTrack = ref(null)
const preparing = ref(false)
const isPlaying = ref(false)
const currentTime = ref(0)
const duration = ref(0)
const volume = ref(0.85)
const loopOne = ref(false)
const audioEl = ref(null)
const dspOpen = ref(false)
const audioDsp = new RackAudioDsp()

function onAudioPlay() {
  isPlaying.value = true
  if (audioEl.value) {
    audioDsp.attach(audioEl.value)
    audioDsp.resume()
  }
}

const immersionOpen = ref(false)
const immersionPanel = ref('lyrics')
const lyricsLoading = ref(false)
const lyrics = ref({ synced: false, source: '', lines: [], plain: '' })
const lyricsOffset = ref(0)
const lyricsBox = ref(null)

const authRawInput = ref('')
const authBusy = ref(false)
const oauthClientId = ref('')
const oauthClientSecret = ref('')
const oauthBusy = ref(false)
const oauthSession = ref(null)
const showOauthGuide = ref(false)
const showCurlFallback = ref(false)
let oauthPollTimer = null
const speakers = ref([])
const airconnectActive = ref(false)
const speakerMenuOpen = ref(false)
const castingBusy = ref(false)

const subTabs = computed(() => [
  { id: 'home', label: t('🏠 首頁推薦') },
  { id: 'liked', label: t('❤️ 喜歡的音樂') },
  { id: 'playlists', label: t('📂 我的歌單') },
  { id: 'search', label: t('🔍 搜尋與待播') },
  { id: 'favorites', label: t('⭐ 機櫃收藏 ({n})', { n: favorites.value.length }) },
  { id: 'account', label: t('⚙️ Google 帳號') }
])

const homeShelves = computed(() => {
  if (homeData.value.shelves && homeData.value.shelves.length) return homeData.value.shelves
  const out = []
  if (homeData.value.tracks?.length) out.push({ title: t('快速選歌'), kind: 'tracks', items: homeData.value.tracks })
  if (homeData.value.playlists?.length) out.push({ title: t('為你推薦的合輯'), kind: 'playlists', items: homeData.value.playlists })
  return out
})

const activeListTitle = computed(() => {
  if (activeSub.value === 'liked') return t('❤️ 我喜歡的音樂')
  if (activeSub.value === 'favorites') return t('⭐ 機櫃永久收藏歌單')
  return searchListTitle.value || t('🔍 搜尋結果 / 播放清單')
})

const activeListTracks = computed(() => {
  if (activeSub.value === 'liked') return likedTracks.value
  if (activeSub.value === 'favorites') return favorites.value
  return searchTracks.value
})

const progressPct = computed(() => {
  if (!duration.value || duration.value <= 0) return 0
  return Math.min(100, Math.max(0, (currentTime.value / duration.value) * 100))
})

const activeLyricIdx = computed(() => {
  if (!lyrics.value.synced || !lyrics.value.lines?.length) return -1
  const cur = currentTime.value + lyricsOffset.value
  let idx = -1
  for (let i = 0; i < lyrics.value.lines.length; i++) {
    if (lyrics.value.lines[i].time <= cur + 0.12) idx = i
    else break
  }
  return idx
})

watch(activeLyricIdx, async (newIdx) => {
  if (!immersionOpen.value || immersionPanel.value !== 'lyrics' || newIdx < 0) return
  await nextTick()
  const box = lyricsBox.value
  if (!box) return
  const el = box.querySelector(`[data-lidx="${newIdx}"]`)
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
})

function trackThumb(tr) {
  if (tr?.thumb) return tr.thumb
  if (tr?.id) return `https://i.ytimg.com/vi/${encodeURIComponent(tr.id)}/mqdefault.jpg`
  return ''
}

function isTrackActive(tr) {
  return !!(currentTrack.value && tr && currentTrack.value.id === tr.id)
}

function isFav(vid) {
  return favorites.value.some(f => f.id === vid)
}

function fmtTime(sec) {
  const s = Math.max(0, Math.floor(sec || 0))
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${m}:${r < 10 ? '0' : ''}${r}`
}

async function loadStatus() {
  try {
    ytmStatus.value = await apiFetch('/api/kiosk/music/ytm/status')
    if (ytmStatus.value.oauth_client_id && !oauthClientId.value) {
      oauthClientId.value = ytmStatus.value.oauth_client_id
    }
    if (ytmStatus.value.linked) await loadHome(false)
  } catch {}
}

function stopOauthPolling() {
  if (oauthPollTimer) {
    clearTimeout(oauthPollTimer)
    oauthPollTimer = null
  }
}

async function startOauthLogin() {
  oauthBusy.value = true
  stopOauthPolling()
  try {
    const res = await apiFetch('/api/kiosk/music/ytm/oauth/start', {
      method: 'POST',
      body: {
        client_id: oauthClientId.value.trim(),
        client_secret: oauthClientSecret.value.trim()
      }
    })
    oauthSession.value = res
    oauthClientSecret.value = ''
    scheduleOauthPoll((res.interval || 5) * 1000)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    oauthBusy.value = false
  }
}

function scheduleOauthPoll(ms) {
  stopOauthPolling()
  if (!oauthSession.value?.session_id) return
  oauthPollTimer = setTimeout(() => pollOauthNow(true), Math.max(3000, ms || 5000))
}

async function pollOauthNow(isAuto = false) {
  const sid = oauthSession.value?.session_id
  if (!sid) return
  try {
    const res = await apiFetch('/api/kiosk/music/ytm/oauth/poll', {
      method: 'POST',
      body: { session_id: sid }
    })
    if (res.status === 'linked') {
      stopOauthPolling()
      oauthSession.value = null
      ytmStatus.value = res
      emit('toast', t('已完成 Google OAuth 登入，系統將自動續期並同步個人音樂'))
      activeSub.value = 'home'
      await loadHome(true)
      return
    }
    if (res.status === 'pending') {
      if (!isAuto) emit('toast', t('尚未偵測到授權完成，請先在 Google 頁面點擊允許'))
      scheduleOauthPoll((res.interval || 5) * 1000)
      return
    }
    stopOauthPolling()
    oauthSession.value = null
    emit('toast', res.detail || t('Google 授權失敗，請重試'), 'error')
  } catch (e) {
    if (!isAuto) emit('toast', e.message, 'error')
    else scheduleOauthPoll(6000)
  }
}

function cancelOauthLogin() {
  stopOauthPolling()
  oauthSession.value = null
}

async function copyOauthCode() {
  const code = oauthSession.value?.user_code
  if (!code) return
  try {
    await navigator.clipboard.writeText(code)
    emit('toast', t('已複製驗證碼：{code}', { code }))
  } catch {
    emit('toast', code)
  }
}

async function loadFavorites() {
  try {
    const res = await apiFetch('/api/kiosk/music/favorites')
    favorites.value = res.favorites || []
  } catch {}
}

async function loadSpeakers() {
  try {
    const res = await apiFetch('/api/kiosk/speakers')
    speakers.value = res.speakers || []
    airconnectActive.value = !!res.airconnect_active
  } catch {}
}

async function ctrlSpeaker(sp, action) {
  try {
    const res = await apiFetch('/api/kiosk/speakers/control', {
      method: 'POST',
      body: { entity_id: sp.entity_id, action }
    })
    if (typeof res.volume_pct === 'number') sp.volume_pct = res.volume_pct
    emit('toast', t('✓ 已送出「{name}」音箱指令', { name: sp.name }))
    setTimeout(loadSpeakers, 600)
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function castToSpeaker(sp) {
  if (!currentTrack.value?.id) return
  castingBusy.value = true
  try {
    if (audioEl.value && !audioEl.value.paused) audioEl.value.pause()
    await apiFetch('/api/kiosk/speakers/control', {
      method: 'POST',
      body: {
        entity_id: sp.entity_id,
        action: 'cast_track',
        video_id: currentTrack.value.id,
        title: currentTrack.value.title || '',
        artist: currentTrack.value.artist || '',
        thumb: trackThumb(currentTrack.value)
      }
    })
    emit('toast', t('✓ 已透過 Wi-Fi 投放至「{name}」音箱播放！', { name: sp.name }))
    speakerMenuOpen.value = false
    setTimeout(loadSpeakers, 800)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    castingBusy.value = false
  }
}

async function loadHome(force = false) {
  loadingFeed.value = true
  try {
    homeData.value = await apiFetch(`/api/kiosk/music/ytm/home${force ? '?force=true' : ''}`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loadingFeed.value = false
  }
}

async function loadLiked() {
  if (!ytmStatus.value.linked) { activeSub.value = 'account'; return }
  loadingFeed.value = true
  try {
    const res = await apiFetch('/api/kiosk/music/ytm/liked')
    likedTracks.value = res.tracks || []
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loadingFeed.value = false
  }
}

async function loadPlaylists() {
  if (!ytmStatus.value.linked) { activeSub.value = 'account'; return }
  loadingFeed.value = true
  try {
    const res = await apiFetch('/api/kiosk/music/ytm/playlists')
    libraryPlaylists.value = res.playlists || []
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loadingFeed.value = false
  }
}

function switchSubTab(id) {
  activeSub.value = id
  if (id === 'home' && ytmStatus.value.linked && !homeData.value.tracks?.length) loadHome(false)
  if (id === 'liked' && !likedTracks.value.length) loadLiked()
  if (id === 'playlists' && !libraryPlaylists.value.length) loadPlaylists()
  if (id === 'favorites') loadFavorites()
}

async function runSearch() {
  const q = searchQuery.value.trim()
  if (!q) return
  searching.value = true
  try {
    const res = await apiFetch('/api/kiosk/music/search', { method: 'POST', body: { query: q, limit: 12 } })
    searchTracks.value = res.tracks || []
    searchListTitle.value = res.playlist_title || t('🔍 搜尋：{q}', { q })
    activeSub.value = 'search'
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    searching.value = false
  }
}

async function openPlaylist(pl) {
  loadingFeed.value = true
  try {
    const res = await apiFetch(`/api/kiosk/music/ytm/playlist/${encodeURIComponent(pl.playlist_id)}`)
    searchTracks.value = res.tracks || []
    searchListTitle.value = `📀 ${res.title || pl.title}`
    activeSub.value = 'search'
    if (searchTracks.value.length) {
      await playList(searchTracks.value, 0)
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    loadingFeed.value = false
  }
}

async function playList(list, idx) {
  if (!list || !list.length) return
  const target = list[idx]
  if (isTrackActive(target) && audioEl.value?.src) {
    togglePlayPause()
    return
  }
  queue.value = list.slice()
  currentIdx.value = idx
  await startTrack(target)
}

async function playFromQueue(idx) {
  if (idx < 0 || idx >= queue.value.length) return
  currentIdx.value = idx
  await startTrack(queue.value[idx])
}

async function startTrack(track) {
  if (!track?.id) return
  currentTrack.value = track
  preparing.value = true
  currentTime.value = 0
  duration.value = 0
  lyricsOffset.value = 0
  fetchLyrics(track)
  try {
    const res = await apiFetch('/api/kiosk/music/prepare', { method: 'POST', body: { video_id: track.id } })
    track.cached = true
    const au = audioEl.value
    if (au) {
      au.src = res.stream_url
      au.volume = volume.value
      await au.play().catch(() => {})
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    preparing.value = false
  }
}

async function fetchLyrics(track) {
  lyricsLoading.value = true
  lyrics.value = { synced: false, source: '', lines: [], plain: '' }
  try {
    const qs = new URLSearchParams({
      title: track.title || '',
      artist: track.artist || '',
      duration: String(track.duration || 0)
    })
    const res = await apiFetch(`/api/kiosk/music/lyrics/${encodeURIComponent(track.id)}?${qs.toString()}`)
    if (currentTrack.value?.id === track.id) {
      lyrics.value = res
    }
  } catch {} finally {
    lyricsLoading.value = false
  }
}

function togglePlayPause() {
  const au = audioEl.value
  if (!au || !au.src) return
  if (au.paused) au.play().catch(() => {})
  else au.pause()
}

function playNext() {
  if (!queue.value.length) return
  playFromQueue((currentIdx.value + 1) % queue.value.length)
}

function playPrev() {
  if (!queue.value.length) return
  playFromQueue((currentIdx.value - 1 + queue.value.length) % queue.value.length)
}

function onTimeUpdate() {
  if (audioEl.value) currentTime.value = audioEl.value.currentTime || 0
}

function onMetaLoaded() {
  if (audioEl.value) duration.value = audioEl.value.duration || 0
}

function onEnded() {
  if (loopOne.value && audioEl.value) {
    audioEl.value.currentTime = 0
    audioEl.value.play().catch(() => {})
  } else {
    playNext()
  }
}

function seekByClick(ev) {
  if (!audioEl.value || !duration.value) return
  const rect = ev.currentTarget.getBoundingClientRect()
  const frac = Math.min(1, Math.max(0, (ev.clientX - rect.left) / rect.width))
  audioEl.value.currentTime = frac * duration.value
}

function seekToSeconds(sec) {
  if (!audioEl.value) return
  audioEl.value.currentTime = Math.max(0, sec - lyricsOffset.value)
  if (audioEl.value.paused) audioEl.value.play().catch(() => {})
}

function applyVolume() {
  if (audioEl.value) audioEl.value.volume = volume.value
}

function openImmersion() {
  if (!currentTrack.value) return
  immersionOpen.value = true
}

async function toggleFav(tr) {
  if (!tr?.id) return
  try {
    if (isFav(tr.id)) {
      const res = await apiFetch(`/api/kiosk/music/favorites/${encodeURIComponent(tr.id)}`, { method: 'DELETE' })
      favorites.value = res.favorites || []
    } else {
      const res = await apiFetch('/api/kiosk/music/favorites', { method: 'POST', body: tr })
      favorites.value = res.favorites || []
      emit('toast', t('✓ 已加入機櫃收藏歌單'))
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function bindYtm() {
  if (!authRawInput.value.trim()) return
  authBusy.value = true
  try {
    ytmStatus.value = await apiFetch('/api/kiosk/music/ytm/auth', { method: 'POST', body: { raw_input: authRawInput.value } })
    authRawInput.value = ''
    emit('toast', t('✓ 已加密綁定 YouTube Music 帳號：{name}，iPhone 6 即可同步個人推薦！', { name: ytmStatus.value.account_name || 'YouTube Music' }))
    activeSub.value = 'home'
    await loadHome(true)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    authBusy.value = false
  }
}

async function unlinkYtm() {
  if (!window.confirm(t('確定解除 YouTube Music 帳號綁定並清除加密憑證？'))) return
  authBusy.value = true
  try {
    ytmStatus.value = await apiFetch('/api/kiosk/music/ytm/auth', { method: 'DELETE' })
    homeData.value = { tracks: [], playlists: [], shelves: [] }
    emit('toast', t('✓ 已解除 YouTube Music 帳號綁定'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    authBusy.value = false
  }
}

function onKeyDown(e) {
  if (e.key === 'Escape' && immersionOpen.value) {
    immersionOpen.value = false
  } else if (e.altKey && e.shiftKey && e.key.toLowerCase() === 'i' && currentTrack.value) {
    immersionOpen.value = !immersionOpen.value
  }
}

onMounted(() => {
  loadStatus()
  loadFavorites()
  loadSpeakers()
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  stopOauthPolling()
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<style scoped>
.ytm-no-scrollbar::-webkit-scrollbar { display: none; }
.ytm-no-scrollbar { -ms-overflow-style: none; scrollbar-width: none; }
.ytm-shell {
  background-color: var(--rm-surface);
  color: var(--rm-text);
  border-color: var(--rm-border);
}
.ytm-shell :deep([class*="bg-[#030303]"]),
.ytm-shell :deep([class*="bg-black"]),
.ytm-shell :deep([class*="bg-zinc-900"]),
.ytm-shell :deep([class*="bg-white/["]) {
  background-color: var(--rm-surface-2);
  color: var(--rm-text);
}
.ytm-shell :deep([class*="border-white/"]) {
  border-color: var(--rm-border);
}
.ytm-shell :deep(input),
.ytm-shell :deep(textarea) {
  background-color: var(--rm-surface);
  color: var(--rm-text);
  border-color: var(--rm-border);
}
.ytm-shell :deep(button.bg-\[\#111827\]),
.ytm-shell :deep(span.bg-\[\#111827\]) {
  background-color: var(--rm-accent);
  color: var(--rm-accent-fg);
}
</style>
