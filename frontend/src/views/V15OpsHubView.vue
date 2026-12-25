<template>
  <section class="space-y-6 text-[#111827]">
    <!-- 頂部標題與分頁導覽 -->
    <header class="bg-white border border-[#E5E7EB] rounded-lg p-5 flex flex-wrap items-center justify-between gap-4">
      <div class="space-y-1">
        <div class="flex items-center gap-2">
          <span class="w-2 h-2 rounded-full bg-[#10B981]"></span>
          <h2 class="text-base font-semibold tracking-tight text-[#111827]">Rack Master v15 智慧維運中控</h2>
          <span class="text-[10px] font-mono px-2 py-0.5 rounded bg-[#F8F9FA] border border-[#E5E7EB] text-[#6B7280]">
            AIOps · AirPlay · 剪貼簿 · RAG · 風控回測
          </span>
        </div>
        <p class="text-xs text-[#6B7280]">
          集中管理主動告警自癒、Nest Mini AirPlay 延遲微調、跨裝置剪貼簿快傳、本地文件知識庫與 OKX 網格回測。
        </p>
      </div>

      <nav class="flex flex-wrap items-center gap-1.5">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          @click="activeSub = tab.id"
          class="px-3 py-1.5 text-xs font-medium rounded border transition duration-150"
          :class="activeSub === tab.id ? 'bg-[#111827] text-white border-[#111827]' : 'bg-white text-[#374151] border-[#E5E7EB] hover:bg-[#F3F4F6]'"
        >
          {{ tab.label }}
        </button>
      </nav>
    </header>

    <!-- 1. 主動告警與 AIOps 自癒 -->
    <div v-if="activeSub === 'alerts'" class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4">
        <div class="flex items-center justify-between pb-3 border-b border-[#E5E7EB]">
          <div>
            <h3 class="text-sm font-semibold text-[#111827]">多通道主動告警與自動修復</h3>
            <p class="text-xs text-[#6B7280]">支援 Discord Webhook、Telegram Bot 與家中 Nest Mini 語音推播</p>
          </div>
          <div class="flex items-center gap-2">
            <button type="button" @click="runAutoHeal" :disabled="healBusy"
              class="px-3 py-1.5 text-xs font-medium rounded border border-[#E5E7EB] bg-white text-[#111827] hover:bg-[#F3F4F6] transition duration-150">
              {{ healBusy ? '巡檢中...' : '立即執行自癒巡檢' }}
            </button>
            <button type="button" @click="testAlert" :disabled="alertBusy"
              class="px-3 py-1.5 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
              發送測試告警
            </button>
          </div>
        </div>

        <div class="space-y-3 text-xs">
          <label class="block space-y-1">
            <span class="font-medium text-[#374151]">Discord Webhook URL</span>
            <input v-model="alertCfg.discord_webhook" type="text" placeholder="https://discord.com/api/webhooks/..."
              class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827]" />
          </label>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label class="block space-y-1">
              <span class="font-medium text-[#374151]">Telegram Bot Token</span>
              <input v-model="alertCfg.telegram_bot_token" type="text" placeholder="123456:ABC-..."
                class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827]" />
            </label>
            <label class="block space-y-1">
              <span class="font-medium text-[#374151]">Telegram Chat ID</span>
              <input v-model="alertCfg.telegram_chat_id" type="text" placeholder="例如 123456789"
                class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827]" />
            </label>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <label class="block space-y-1">
              <span class="font-medium text-[#374151]">GPU 過熱門檻 (°C)</span>
              <input v-model.number="alertCfg.gpu_temp_threshold" type="number" min="60" max="98"
                class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827] font-mono tabular-nums" />
            </label>
            <label class="block space-y-1">
              <span class="font-medium text-[#374151]">磁碟空間門檻 (%)</span>
              <input v-model.number="alertCfg.disk_pct_threshold" type="number" min="70" max="98"
                class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827] font-mono tabular-nums" />
            </label>
          </div>

          <div class="flex flex-wrap items-center gap-4 pt-1">
            <label class="inline-flex items-center gap-2 cursor-pointer">
              <input v-model="alertCfg.nest_mini_tts" type="checkbox" class="accent-[#111827]" />
              <span>Nest Mini 語音播報</span>
            </label>
            <label class="inline-flex items-center gap-2 cursor-pointer">
              <input v-model="alertCfg.auto_heal_aircast" type="checkbox" class="accent-[#111827]" />
              <span>AirPlay 異常自動重啟</span>
            </label>
            <label class="inline-flex items-center gap-2 cursor-pointer">
              <input v-model="alertCfg.auto_heal_discord_bot" type="checkbox" class="accent-[#111827]" />
              <span>學校 Discord 機器人監看</span>
            </label>
          </div>

          <div class="pt-2">
            <button type="button" @click="saveAlertCfg"
              class="px-4 py-2 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
              儲存告警設定
            </button>
          </div>
        </div>
      </div>

      <div class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-3">
        <div class="flex items-center justify-between pb-3 border-b border-[#E5E7EB]">
          <h3 class="text-sm font-semibold text-[#111827]">告警與自癒事件紀錄</h3>
          <button type="button" @click="loadAlerts" class="text-xs text-[#6B7280] hover:text-[#111827]">重新整理</button>
        </div>
        <div v-if="!alertLogs.length" class="py-10 text-center text-xs text-[#6B7280]">
          尚無告警或自癒事件，可點左側「發送測試告警」驗證推播通道。
        </div>
        <div v-else class="divide-y divide-[#E5E7EB] max-h-[360px] overflow-y-auto">
          <div v-for="item in alertLogs" :key="item.id" class="py-2.5 space-y-1">
            <div class="flex items-center justify-between text-xs">
              <span class="font-medium text-[#111827]">{{ item.title }}</span>
              <span class="font-mono tabular-nums text-[11px] text-[#6B7280]">{{ fmtTs(item.ts) }}</span>
            </div>
            <p class="text-xs text-[#6B7280] leading-relaxed">{{ item.message }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- 2. AirPlay 延遲熱微調 -->
    <div v-else-if="activeSub === 'airplay'" class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-5 max-w-3xl">
      <div class="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[#E5E7EB]">
        <div>
          <div class="flex items-center gap-2">
            <span class="w-2 h-2 rounded-full" :class="airplay.service_active ? 'bg-[#10B981]' : 'bg-[#9CA3AF]'"></span>
            <h3 class="text-sm font-semibold text-[#111827]">Google Nest Mini AirPlay 延遲與影音同步微調</h3>
          </div>
          <p class="text-xs text-[#6B7280] mt-0.5">
            看影片時若聲音比嘴型慢，請調高 HTTP 補償毫秒；若聲音比嘴型早，請調低毫秒，套用後免重開機立即生效。
          </p>
        </div>
        <span class="text-xs font-mono tabular-nums px-2.5 py-1 rounded bg-[#F8F9FA] border border-[#E5E7EB] text-[#374151]">
          總延遲回報：{{ airplay.rtp_ms + airplay.http_ms }} ms
        </span>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
        <label class="bg-[#F8F9FA] border border-[#E5E7EB] rounded p-3 space-y-1.5 block">
          <span class="font-medium text-[#374151]">音訊編碼（建議 WAV 零轉碼）</span>
          <select v-model="airplay.codec" class="w-full px-2.5 py-1.5 rounded border border-[#E5E7EB] bg-white text-[#111827]">
            <option value="wav">WAV 無壓縮直通（最低延遲）</option>
            <option value="flac">FLAC 無損壓縮</option>
            <option value="mp3:320">MP3 320kbps</option>
          </select>
        </label>

        <div class="bg-[#F8F9FA] border border-[#E5E7EB] rounded p-3 space-y-1.5">
          <div class="flex justify-between">
            <span class="font-medium text-[#374151]">RTP 緩衝 (ms)</span>
            <span class="font-mono tabular-nums font-semibold">{{ airplay.rtp_ms }} ms</span>
          </div>
          <input v-model.number="airplay.rtp_ms" type="range" min="150" max="800" step="25" class="w-full accent-[#111827]" />
          <div class="text-[10px] text-[#6B7280]">建議 200–300 ms，偶爾卡頓可微調至 350</div>
        </div>

        <div class="bg-[#F8F9FA] border border-[#E5E7EB] rounded p-3 space-y-1.5">
          <div class="flex justify-between">
            <span class="font-medium text-[#374151]">HTTP 影音同步補償 (ms)</span>
            <span class="font-mono tabular-nums font-semibold">{{ airplay.http_ms }} ms</span>
          </div>
          <input v-model.number="airplay.http_ms" type="range" min="300" max="2000" step="50" class="w-full accent-[#111827]" />
          <div class="text-[10px] text-[#6B7280]">聲音慢於畫面 → 調高；聲音快於畫面 → 調低</div>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 pt-1">
        <label class="inline-flex items-center gap-2 text-xs cursor-pointer">
          <input v-model="airplay.drift" type="checkbox" class="accent-[#111827]" />
          <span>啟用時鐘漂移補償 (-r，減少爆音與斷續)</span>
        </label>
        <button type="button" @click="saveAirplay" :disabled="airplayBusy"
          class="px-4 py-2 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
          {{ airplayBusy ? '套用並重啟中...' : '套用並熱重載 AirPlay' }}
        </button>
      </div>
    </div>

    <!-- 3. 跨裝置剪貼簿與檔案快傳 -->
    <div v-else-if="activeSub === 'clipboard'" class="grid grid-cols-1 lg:grid-cols-5 gap-5">
      <div class="lg:col-span-2 bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-3">
        <h3 class="text-sm font-semibold text-[#111827] pb-2 border-b border-[#E5E7EB]">新增跨裝置剪貼／快傳</h3>
        <div class="space-y-3 text-xs">
          <label class="block space-y-1">
            <span class="font-medium text-[#374151]">來源裝置名稱</span>
            <input v-model="clipForm.device" type="text" placeholder="4070 / 學校電腦 / iPad / iPhone"
              class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827]" />
          </label>
          <label class="block space-y-1">
            <span class="font-medium text-[#374151]">文字、程式碼或網址</span>
            <textarea v-model="clipForm.text" rows="5" placeholder="貼上文字或程式碼，其他裝置打開機櫃即可一鍵複製..."
              class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827] font-mono text-xs"></textarea>
          </label>
          <label class="block space-y-1">
            <span class="font-medium text-[#374151]">或附帶小檔案快傳（上限 4 MB）</span>
            <input type="file" @change="onClipFile" class="w-full text-xs text-[#6B7280]" />
          </label>
          <button type="button" @click="submitClip" :disabled="clipBusy"
            class="w-full py-2 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
            {{ clipBusy ? '上傳中...' : '同步至跨裝置剪貼簿' }}
          </button>
        </div>
      </div>

      <div class="lg:col-span-3 bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-3">
        <div class="flex items-center justify-between pb-2 border-b border-[#E5E7EB]">
          <h3 class="text-sm font-semibold text-[#111827]">最新同步項目（共 {{ clips.length }} 筆）</h3>
          <button type="button" @click="loadClips" class="text-xs text-[#6B7280] hover:text-[#111827]">重新整理</button>
        </div>
        <div v-if="!clips.length" class="py-12 text-center text-xs text-[#6B7280]">
          目前剪貼簿為空。在 4070、學校電腦或手機貼上文字與檔案即可跨裝置秒傳。
        </div>
        <div v-else class="divide-y divide-[#E5E7EB] max-h-[420px] overflow-y-auto">
          <div v-for="c in clips" :key="c.id" class="py-3 space-y-2">
            <div class="flex items-center justify-between gap-2 text-[11px]">
              <div class="flex items-center gap-2">
                <span class="px-1.5 py-0.5 rounded bg-[#F8F9FA] border border-[#E5E7EB] font-medium text-[#374151]">{{ c.device }}</span>
                <span class="font-mono tabular-nums text-[#6B7280]">{{ fmtTs(c.ts) }}</span>
              </div>
              <div class="flex items-center gap-2">
                <button v-if="c.text" type="button" @click="copyText(c.text)" class="px-2 py-0.5 rounded border border-[#E5E7EB] hover:bg-[#F3F4F6]">複製文字</button>
                <button v-if="c.file_b64" type="button" @click="downloadClipFile(c)" class="px-2 py-0.5 rounded border border-[#111827] bg-[#111827] text-white">下載 {{ c.file_name }}</button>
                <button type="button" @click="deleteClip(c.id)" class="text-[#6B7280] hover:text-[#DC2626]">刪除</button>
              </div>
            </div>
            <pre v-if="c.text" class="text-xs bg-[#F8F9FA] border border-[#E5E7EB] rounded p-2.5 whitespace-pre-wrap break-all font-mono text-[#111827] max-h-32 overflow-y-auto">{{ c.text }}</pre>
          </div>
        </div>
      </div>
    </div>

    <!-- 4. 本地文件 RAG 知識庫 -->
    <div v-else-if="activeSub === 'rag'" class="grid grid-cols-1 lg:grid-cols-5 gap-5">
      <div class="lg:col-span-2 bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4">
        <h3 class="text-sm font-semibold text-[#111827] pb-2 border-b border-[#E5E7EB]">匯入本地文件／課程筆記</h3>
        <div class="space-y-3 text-xs">
          <input v-model="ragForm.title" type="text" placeholder="文件標題（例如：作業系統期中筆記）"
            class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827]" />
          <textarea v-model="ragForm.content" rows="5" placeholder="貼上文字或 Markdown 內容，系統會自動切片建立本地檢索索引..."
            class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827]"></textarea>
          <input type="file" accept=".txt,.md,.csv,.json,.py,.log" @change="onRagFile" class="w-full text-xs text-[#6B7280]" />
          <button type="button" @click="addRagDoc" :disabled="ragBusy"
            class="w-full py-2 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
            建立本地索引
          </button>
        </div>

        <div class="pt-2 border-t border-[#E5E7EB] space-y-2">
          <div class="text-xs font-medium text-[#374151]">已索引文件（{{ ragDocs.length }} 份）</div>
          <div v-if="!ragDocs.length" class="text-xs text-[#6B7280]">尚未匯入任何文件</div>
          <div v-else class="divide-y divide-[#E5E7EB] max-h-44 overflow-y-auto">
            <div v-for="d in ragDocs" :key="d.id" class="py-2 flex items-center justify-between text-xs">
              <div class="truncate pr-2">
                <div class="font-medium text-[#111827] truncate">{{ d.title }}</div>
                <div class="text-[11px] font-mono tabular-nums text-[#6B7280]">{{ d.chunks }} 段 · {{ d.chars }} 字</div>
              </div>
              <button type="button" @click="deleteRagDoc(d.id)" class="text-[11px] text-[#6B7280] hover:text-[#DC2626] shrink-0">移除</button>
            </div>
          </div>
        </div>
      </div>

      <div class="lg:col-span-3 bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4">
        <h3 class="text-sm font-semibold text-[#111827] pb-2 border-b border-[#E5E7EB]">離線知識庫問答（使用機櫃本地算力）</h3>
        <div class="flex gap-2">
          <input v-model="ragQuestion" @keydown.enter="askRag" type="text" placeholder="輸入你想查詢的筆記重點或問題..."
            class="flex-1 px-3 py-2 text-xs rounded border border-[#E5E7EB] bg-[#F8F9FA] text-[#111827]" />
          <button type="button" @click="askRag" :disabled="ragAsking"
            class="px-4 py-2 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
            {{ ragAsking ? '檢索回答中...' : '查詢' }}
          </button>
        </div>

        <div v-if="ragAnswer" class="space-y-3">
          <div class="bg-[#F8F9FA] border border-[#E5E7EB] rounded p-4 text-xs leading-relaxed whitespace-pre-wrap text-[#111827]">
            {{ ragAnswer.answer }}
          </div>
          <div v-if="ragAnswer.sources?.length" class="space-y-1.5">
            <div class="text-[11px] font-medium text-[#6B7280]">引用來源（引擎：{{ ragAnswer.used_model }}）</div>
            <div v-for="(s, idx) in ragAnswer.sources" :key="idx" class="px-3 py-2 rounded border border-[#E5E7EB] text-[11px] text-[#374151]">
              <span class="font-semibold">{{ s.title }}</span>
              <span class="ml-2 font-mono tabular-nums text-[#6B7280]">相關度 {{ Math.round(s.score * 100) }}%</span>
              <div class="text-[#6B7280] mt-0.5 truncate">{{ s.excerpt }}</div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 5. OKX 量化風控熔斷與 30 天快速回測 -->
    <div v-else-if="activeSub === 'quant_v2'" class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4">
        <h3 class="text-sm font-semibold text-[#111827] pb-2 border-b border-[#E5E7EB]">實盤風控熔斷與每日戰報</h3>
        <div class="space-y-3 text-xs">
          <label class="inline-flex items-center gap-2 cursor-pointer">
            <input v-model="quantGuard.enabled" type="checkbox" class="accent-[#111827]" />
            <span class="font-medium">啟用單日虧損風控守衛</span>
          </label>
          <div class="grid grid-cols-2 gap-3">
            <label class="block space-y-1">
              <span class="font-medium text-[#374151]">單日最大虧損熔斷 (%)</span>
              <input v-model.number="quantGuard.daily_max_loss_pct" type="number" step="0.5" min="0.5" max="25"
                class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] font-mono tabular-nums text-[#111827]" />
            </label>
            <label class="block space-y-1">
              <span class="font-medium text-[#374151]">每日戰報推送時間</span>
              <input v-model="quantGuard.daily_report_hour" type="text" placeholder="08:30"
                class="w-full px-3 py-2 rounded border border-[#E5E7EB] bg-[#F8F9FA] font-mono tabular-nums text-[#111827]" />
            </label>
          </div>
          <label class="inline-flex items-center gap-2 cursor-pointer">
            <input v-model="quantGuard.auto_pause_on_breach" type="checkbox" class="accent-[#111827]" />
            <span>觸發熔斷時自動暫停下單並發送緊急推播</span>
          </label>
          <div class="pt-1">
            <button type="button" @click="saveQuantGuard"
              class="px-4 py-2 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
              儲存風控規則
            </button>
          </div>
        </div>
      </div>

      <div class="bg-white border border-[#E5E7EB] rounded-lg p-5 space-y-4">
        <h3 class="text-sm font-semibold text-[#111827] pb-2 border-b border-[#E5E7EB]">OKX 真實歷史 K 線動態網格回測</h3>
        <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
          <label class="space-y-1 block">
            <span class="text-[11px] text-[#6B7280]">交易對</span>
            <input v-model="btForm.symbol" type="text" class="w-full px-2.5 py-1.5 rounded border border-[#E5E7EB] bg-[#F8F9FA] font-mono text-[#111827]" />
          </label>
          <label class="space-y-1 block">
            <span class="text-[11px] text-[#6B7280]">天數 (3-12)</span>
            <input v-model.number="btForm.days" type="number" min="3" max="12" class="w-full px-2.5 py-1.5 rounded border border-[#E5E7EB] bg-[#F8F9FA] font-mono tabular-nums text-[#111827]" />
          </label>
          <label class="space-y-1 block">
            <span class="text-[11px] text-[#6B7280]">網格數</span>
            <input v-model.number="btForm.grids" type="number" min="4" max="60" class="w-full px-2.5 py-1.5 rounded border border-[#E5E7EB] bg-[#F8F9FA] font-mono tabular-nums text-[#111827]" />
          </label>
          <label class="space-y-1 block">
            <span class="text-[11px] text-[#6B7280]">上下區間 (±%)</span>
            <input v-model.number="btForm.range_pct" type="number" min="2" max="40" class="w-full px-2.5 py-1.5 rounded border border-[#E5E7EB] bg-[#F8F9FA] font-mono tabular-nums text-[#111827]" />
          </label>
        </div>

        <button type="button" @click="runBacktest" :disabled="btBusy"
          class="px-4 py-2 text-xs font-medium rounded border border-[#111827] bg-[#111827] text-white hover:bg-[#1F2937] transition duration-150">
          {{ btBusy ? '拉取 OKX K 線回測中...' : '執行即時網格回測' }}
        </button>

        <div v-if="btRes" class="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2 border-t border-[#E5E7EB] text-xs">
          <div>
            <div class="text-[11px] text-[#6B7280]">網格報酬率</div>
            <div class="text-base font-semibold font-mono tabular-nums" :class="btRes.return_pct >= 0 ? 'text-[#059669]' : 'text-[#DC2626]'">
              {{ btRes.return_pct >= 0 ? '+' : '' }}{{ btRes.return_pct }}%
            </div>
          </div>
          <div>
            <div class="text-[11px] text-[#6B7280]">年化估算</div>
            <div class="text-base font-semibold font-mono tabular-nums text-[#111827]">{{ btRes.annualized_pct }}%</div>
          </div>
          <div>
            <div class="text-[11px] text-[#6B7280]">最大回撤</div>
            <div class="text-base font-semibold font-mono tabular-nums text-[#111827]">-{{ btRes.max_drawdown_pct }}%</div>
          </div>
          <div>
            <div class="text-[11px] text-[#6B7280]">成交次數 / 現貨持有</div>
            <div class="text-sm font-semibold font-mono tabular-nums text-[#111827]">{{ btRes.grid_trades }} 次 / {{ btRes.buy_hold_pct }}%</div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { apiFetch } from '../api'

const emit = defineEmits(['toast'])

const tabs = [
  { id: 'alerts', label: '主動告警與自癒' },
  { id: 'airplay', label: 'AirPlay 延遲微調' },
  { id: 'clipboard', label: '跨裝置剪貼簿' },
  { id: 'rag', label: '本地 RAG 知識庫' },
  { id: 'quant_v2', label: 'OKX 風控與回測' },
]
const activeSub = ref('alerts')

const alertCfg = reactive({
  discord_webhook: '',
  telegram_bot_token: '',
  telegram_chat_id: '',
  nest_mini_tts: true,
  gpu_temp_threshold: 85,
  disk_pct_threshold: 90,
  auto_heal_aircast: true,
  auto_heal_discord_bot: true,
})
const alertLogs = ref([])
const alertBusy = ref(false)
const healBusy = ref(false)

const airplay = reactive({ codec: 'wav', rtp_ms: 250, http_ms: 750, drift: true, service_active: false })
const airplayBusy = ref(false)

const clips = ref([])
const clipBusy = ref(false)
const clipForm = reactive({ device: /Android|iPhone|iPad/i.test(navigator.userAgent || '') ? '手機／平板' : '4070 主機', text: '', file_name: '', file_mime: '', file_b64: '' })

const ragDocs = ref([])
const ragBusy = ref(false)
const ragForm = reactive({ title: '', content: '' })
const ragQuestion = ref('')
const ragAsking = ref(false)
const ragAnswer = ref(null)

const quantGuard = reactive({ enabled: true, daily_max_loss_pct: 3.0, auto_pause_on_breach: true, daily_report_hour: '08:30' })
const btForm = reactive({ symbol: 'BTC-USDT', days: 10, grids: 16, range_pct: 8, capital_usdt: 1000 })
const btBusy = ref(false)
const btRes = ref(null)

function fmtTs(ts) {
  if (!ts) return ''
  try { return new Date(ts * 1000).toLocaleString('zh-TW', { hour12: false }) } catch { return '' }
}

async function loadAlerts() {
  try {
    const [cfg, hist] = await Promise.all([apiFetch('/api/v15/alerts/config'), apiFetch('/api/v15/alerts/history')])
    Object.assign(alertCfg, cfg)
    alertLogs.value = hist.items || []
  } catch {}
}

async function saveAlertCfg() {
  try {
    await apiFetch('/api/v15/alerts/config', { method: 'POST', body: { ...alertCfg } })
    emit('toast', '告警與自癒設定已儲存', 'success')
  } catch (e) { emit('toast', e.message || '儲存失敗', 'error') }
}

async function testAlert() {
  alertBusy.value = true
  try {
    await apiFetch('/api/v15/alerts/test', { method: 'POST' })
    await loadAlerts()
    emit('toast', '已發送測試告警至已啟用通道', 'success')
  } catch (e) { emit('toast', e.message || '發送失敗', 'error') } finally { alertBusy.value = false }
}

async function runAutoHeal() {
  healBusy.value = true
  try {
    const r = await apiFetch('/api/v15/auto-heal/run', { method: 'POST' })
    await loadAlerts()
    emit('toast', `巡檢完成：檢查 ${r.checked_nodes} 節點，修復 ${r.actions?.length || 0} 項，異常 ${r.issues?.length || 0} 項`, 'success')
  } catch (e) { emit('toast', e.message || '巡檢失敗', 'error') } finally { healBusy.value = false }
}

async function loadAirplay() {
  try { Object.assign(airplay, await apiFetch('/api/v15/airplay/latency')) } catch {}
}

async function saveAirplay() {
  airplayBusy.value = true
  try {
    const r = await apiFetch('/api/v15/airplay/latency', { method: 'POST', body: { ...airplay } })
    Object.assign(airplay, r)
    emit('toast', `AirPlay 已套用 ${r.codec} (${r.rtp_ms}:${r.http_ms} ms) 並重載`, 'success')
  } catch (e) { emit('toast', e.message || '套用失敗', 'error') } finally { airplayBusy.value = false }
}

async function loadClips() {
  try { const r = await apiFetch('/api/v15/clipboard'); clips.value = r.items || [] } catch {}
}

function onClipFile(ev) {
  const f = ev.target?.files?.[0]
  if (!f) return
  if (f.size > 4 * 1024 * 1024) { emit('toast', '單檔快傳上限為 4 MB', 'error'); return }
  const reader = new FileReader()
  reader.onload = () => {
    const s = String(reader.result || '')
    clipForm.file_name = f.name
    clipForm.file_mime = f.type || 'application/octet-stream'
    clipForm.file_b64 = s.includes(',') ? s.split(',')[1] : s
  }
  reader.readAsDataURL(f)
}

async function submitClip() {
  clipBusy.value = true
  try {
    await apiFetch('/api/v15/clipboard', { method: 'POST', body: { ...clipForm } })
    clipForm.text = ''; clipForm.file_name = ''; clipForm.file_b64 = ''
    await loadClips()
    emit('toast', '已同步至跨裝置剪貼簿', 'success')
  } catch (e) { emit('toast', e.message || '上傳失敗', 'error') } finally { clipBusy.value = false }
}

async function copyText(txt) {
  try { await navigator.clipboard.writeText(txt); emit('toast', '已複製到本機剪貼簿', 'success') } catch { emit('toast', '複製失敗', 'error') }
}

function downloadClipFile(c) {
  const a = document.createElement('a')
  a.href = `data:${c.file_mime || 'application/octet-stream'};base64,${c.file_b64}`
  a.download = c.file_name || 'clip.bin'
  a.click()
}

async function deleteClip(id) {
  try { await apiFetch(`/api/v15/clipboard/${id}`, { method: 'DELETE' }); await loadClips() } catch {}
}

async function loadRag() {
  try { const r = await apiFetch('/api/v15/rag/docs'); ragDocs.value = r.docs || [] } catch {}
}

function onRagFile(ev) {
  const f = ev.target?.files?.[0]
  if (!f) return
  if (!ragForm.title) ragForm.title = f.name
  const reader = new FileReader()
  reader.onload = () => { ragForm.content = String(reader.result || '') }
  reader.readAsText(f)
}

async function addRagDoc() {
  ragBusy.value = true
  try {
    await apiFetch('/api/v15/rag/docs', { method: 'POST', body: { ...ragForm } })
    ragForm.title = ''; ragForm.content = ''
    await loadRag()
    emit('toast', '文件已完成切片並建立本地索引', 'success')
  } catch (e) { emit('toast', e.message || '匯入失敗', 'error') } finally { ragBusy.value = false }
}

async function deleteRagDoc(id) {
  try { await apiFetch(`/api/v15/rag/docs/${id}`, { method: 'DELETE' }); await loadRag() } catch {}
}

async function askRag() {
  if (!ragQuestion.value.trim()) return
  ragAsking.value = true
  try {
    ragAnswer.value = await apiFetch('/api/v15/rag/ask', { method: 'POST', body: { question: ragQuestion.value } })
  } catch (e) { emit('toast', e.message || '查詢失敗', 'error') } finally { ragAsking.value = false }
}

async function loadQuantGuard() {
  try { Object.assign(quantGuard, await apiFetch('/api/v15/quant/risk-guard')) } catch {}
}

async function saveQuantGuard() {
  try {
    await apiFetch('/api/v15/quant/risk-guard', { method: 'POST', body: { ...quantGuard } })
    emit('toast', 'OKX 風控守衛設定已儲存', 'success')
  } catch (e) { emit('toast', e.message || '儲存失敗', 'error') }
}

async function runBacktest() {
  btBusy.value = true
  try {
    btRes.value = await apiFetch('/api/v15/quant/backtest', { method: 'POST', body: { ...btForm } })
  } catch (e) { emit('toast', e.message || '回測失敗', 'error') } finally { btBusy.value = false }
}

onMounted(() => {
  loadAlerts()
  loadAirplay()
  loadClips()
  loadRag()
  loadQuantGuard()
})
</script>
