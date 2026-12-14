<template>
  <div class="space-y-5">
    <!-- AI 開發與創作工廠頂部雙模式切換 -->
    <div class="rm-card p-3 flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-1.5">
        <button type="button" @click="studioMode = 'creative'"
          class="px-4 py-2 rounded-lg text-xs font-semibold transition border"
          :class="studioMode === 'creative' ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
          {{ $t('🎨 多模態創作（漫畫 · 圖片 · 影片 · 語音 · 分鏡）') }}
        </button>
        <button type="button" @click="studioMode = 'code'"
          class="px-4 py-2 rounded-lg text-xs font-semibold transition border"
          :class="studioMode === 'code' ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
          {{ $t('💻 程式與自動化腳本開發（安檢 · 沙盒 · GitHub）') }}
        </button>
      </div>
      <span class="text-[11px] font-mono rm-text-muted hidden sm:inline">RTX 4070 + Xavier · ffmpeg · Neural TTS</span>
    </div>

    <CreativeStudioPanel v-if="studioMode === 'creative'" @toast="(m, tp) => $emit('toast', m, tp)" />

    <template v-else>
    <div class="bg-gradient-to-r from-sky-950/60 via-rack-panel to-indigo-950/60 border border-sky-500/35 rounded-2xl p-4 sm:p-5 shadow-lg space-y-4">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div>
          <div class="flex items-center gap-2 flex-wrap">
            <h2 class="text-base sm:text-lg font-bold text-white">{{ $t('🛠️ Rack Dev Studio · AI 自動開發、安檢與 GitHub 工廠') }}</h2>
            <span class="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-semibold">
              {{ $t('AST 靜態安檢 · 隔離沙盒測試 · 保護分支推送') }}
            </span>
          </div>
          <p class="text-xs text-slate-300 mt-1">
            {{ $t('輸入自然語言需求 → AI 自動撰寫程式與單元測試 → 靜態安全掃描（攔截危險呼叫與密鑰外洩）→ 隔離沙盒自動測試與最多 3 輪失敗自癒 → 一鍵安全保存至 GitHub。') }}
          </p>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <button @click="pullCoderModel" :disabled="busy"
            class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-300 text-xs font-semibold transition">
            {{ $t('⬇️ 拉取 qwen2.5-coder:7b') }}
          </button>
          <button @click="showSettings = !showSettings"
            class="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-slate-200 text-xs font-semibold transition">
            {{ $t('🔐 GitHub 與模型設定') }} {{ showSettings ? '▲' : '▼' }}
          </button>
        </div>
      </div>

      <div v-if="showSettings" class="bg-slate-950/80 border border-slate-800 rounded-xl p-4 space-y-3 text-xs">
        <div class="flex items-center justify-between">
          <span class="font-bold text-sky-300">{{ $t('🔐 GitHub 憑證與模型設定（全敏感 Token 採 AES-GCM 密文存入 SQLite）') }}</span>
          <span class="text-[11px] font-mono" :class="overview.has_github_token ? 'text-emerald-400' : 'text-amber-300'">
            {{ overview.has_github_token ? $t('✓ GitHub Token 已加密就緒') : $t('⚠️ 尚未填寫 GitHub Token (仍可先生成與測試)') }}
          </span>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('GitHub 帳號 (Owner)') }}</span>
            <input v-model="cfgForm.github_owner" type="text" placeholder="Nono0325"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('保存策略 (絕不覆寫 main)') }}</span>
            <select v-model="cfgForm.github_mode" class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none">
              <option value="branch_in_existing_repo">{{ $t('既有 Repo 開獨立 ai-dev/* 分支') }}</option>
              <option value="new_private_repo">{{ $t('每個專案自動建全新 Private 私有庫') }}</option>
            </select>
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('目標 Repo 名稱 (既有分支模式)') }}</span>
            <input v-model="cfgForm.github_repo" type="text" placeholder="Nono-switch"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">GitHub Personal Access Token</span>
            <input v-model="cfgForm.github_token" type="password" placeholder="ghp_... / github_pat_..."
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-1 border-t border-slate-800/80">
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('選配雲端 LLM API Base URL (OpenAI 相容)') }}</span>
            <input v-model="cfgForm.cloud_llm_base_url" type="text" placeholder="https://api.openai.com/v1"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('選配雲端模型名稱') }}</span>
            <input v-model="cfgForm.cloud_llm_model" type="text" placeholder="gpt-4o-mini"
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
          <label class="space-y-1">
            <span class="text-slate-400">{{ $t('選配雲端 API Key (選填)') }}</span>
            <input v-model="cfgForm.cloud_llm_api_key" type="password" placeholder="sk-..."
              class="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-slate-200 outline-none font-mono" />
          </label>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div class="flex flex-wrap items-center gap-4">
            <label class="flex items-center gap-1.5 cursor-pointer text-slate-300">
              <input type="checkbox" v-model="cfgForm.github_open_pr" class="accent-sky-500" />
              <span>{{ $t('推送後自動建立 Pull Request (附完整驗證報告)') }}</span>
            </label>
            <label class="flex items-center gap-1.5 cursor-pointer text-slate-300">
              <input type="checkbox" v-model="cfgForm.auto_push_on_pass" class="accent-emerald-500" />
              <span>{{ $t('安檢綠燈且測試 100% 通過時自動推送 GitHub') }}</span>
            </label>
          </div>
          <div class="flex items-center gap-2">
            <button @click="testGitHub" :disabled="busy" class="px-3 py-1.5 rounded-lg bg-emerald-700/80 hover:bg-emerald-600 text-white font-semibold transition">
              {{ $t('🛡️ 測試 GitHub 連線') }}
            </button>
            <button @click="saveSettings" :disabled="busy" class="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
              {{ $t('💾 加密儲存設定') }}
            </button>
          </div>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
        <label class="space-y-1">
          <span class="text-slate-400">{{ $t('專案英文代號 (Slug)') }}</span>
          <input v-model="jobForm.project_name" type="text" :placeholder="$t('例：expense-tracker 或 password-checker')"
            class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-slate-100 outline-none font-mono focus:border-sky-400" />
        </label>
        <label class="space-y-1">
          <span class="text-slate-400">{{ $t('專案模板') }}</span>
          <select v-model="jobForm.template" class="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-slate-200 outline-none">
            <option value="python_cli">{{ $t('Python 自動化工具 / 演算法模組') }}</option>
            <option value="data_processor">{{ $t('資料處理 / 報表統計分析腳本') }}</option>
            <option value="fastapi_service">{{ $t('FastAPI 輕量後端 API 微服務') }}</option>
            <option value="web_widget">{{ $t('純前端單頁互動工具 (HTML/JS)') }}</option>
            <option value="automation_script">{{ $t('系統維運 / 爬蟲 / 自動化腳本 (Python/Shell)') }}</option>
          </select>
        </label>
        <div class="space-y-1">
          <div class="flex items-center justify-between gap-2">
            <span class="text-slate-400">{{ $t('AI 生成模型引擎 (自動搜尋本地模型)') }}</span>
            <label class="inline-flex items-center gap-1 text-[11px] text-sky-300 cursor-pointer">
              <input v-model="jobForm.use_cloud" type="checkbox" class="accent-sky-400" />
              <span>{{ $t('改用雲端 API') }}</span>
            </label>
          </div>
          <LocalModelSelect v-if="!jobForm.use_cloud" v-model="jobForm.model_choice" :block="true" />
          <div v-else class="px-3 py-2 rounded-xl bg-slate-900 border border-sky-500/40 text-sky-300 text-xs font-mono">
            ☁️ {{ cfgForm.cloud_llm_model || 'gpt-4o-mini' }}
          </div>
        </div>
      </div>

      <div class="space-y-2">
        <textarea v-model="jobForm.prompt" rows="3"
          :placeholder="$t('請用自然語言描述您想做的程式，例如：「幫我寫一個密碼強度分析與安全密碼產生器模組，提供分數計算(0-100)、弱點提示與亂數密碼生成，並附完整邊界單元測試」...')"
          class="w-full bg-slate-950/90 border border-slate-700 focus:border-sky-400 rounded-xl p-3 text-sm text-slate-100 outline-none resize-y"></textarea>

        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span class="text-slate-400">{{ $t('快速範例：') }}</span>
            <button @click="useSample('password-guard', 'Build a password strength scorer (0-100) and secure random password generator module with weakness hints and full boundary unit tests.')"
              class="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-sky-300">{{ $t('🔐 密碼安全檢測工具') }}</button>
            <button @click="useSample('electricity-calc', 'Build a tiered electricity bill calculator module accepting kWh usage and summer flag, returning total cost and tier breakdown with unit tests.')"
              class="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-emerald-300">{{ $t('⚡ 台電累進電費試算器') }}</button>
            <button @click="useSample('log-analyzer', 'Build a server log analyzer parsing multi-line logs to count INFO/WARNING/ERROR levels and top-N anomalous IPs with unit tests.')"
              class="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-amber-300">{{ $t('📊 伺服器日誌統計器') }}</button>
          </div>

          <button @click="startNewJob" :disabled="busy || !jobForm.prompt.trim()"
            class="px-5 py-2.5 rounded-xl bg-sky-600 hover:bg-sky-500 disabled:opacity-40 text-white text-xs sm:text-sm font-bold shadow-lg shadow-sky-900/40 transition">
            {{ $t('🚀 開始自動生成、安檢與沙盒測試') }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="activeJob" class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
        <div class="space-y-1">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-base font-bold text-white font-mono">{{ activeJob.project_slug }}</span>
            <span class="text-[11px] px-2.5 py-0.5 rounded-full border font-bold" :class="statusBadgeClass(activeJob.status)">
              {{ statusLabel(activeJob.status) }}
            </span>
            <span class="text-[11px] font-mono text-slate-400">
              {{ $t('第 {iter} / {max} 輪 · 模型 {model}', { iter: activeJob.iteration, max: activeJob.max_iterations, model: activeJob.llm_model }) }}
            </span>
          </div>
          <p class="text-xs text-slate-400">{{ activeJob.prompt }}</p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <a v-if="activeJob.github_pr_url || activeJob.github_repo_url"
            :href="activeJob.github_pr_url || activeJob.github_repo_url" target="_blank"
            class="px-3.5 py-2 rounded-xl bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-emerald-300 text-xs font-bold transition">
            {{ activeJob.github_pr_url ? $t('🔗 查看 GitHub Pull Request ↗') : $t('🔗 查看 GitHub 分支 ↗') }}
          </a>
          <button @click="publishActiveJob"
            :disabled="busy || !canPublishActive"
            class="px-4 py-2 rounded-xl text-xs font-bold transition shadow"
            :class="canPublishActive ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'bg-slate-800 text-slate-500 cursor-not-allowed'">
            {{ $t('🚀 一鍵安全保存至 GitHub') }}
          </button>
        </div>
      </div>

      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
        <div class="p-2.5 rounded-xl border" :class="Object.keys(activeJob.files || {}).length ? 'bg-emerald-950/35 border-emerald-500/35 text-emerald-300' : 'bg-slate-900 border-slate-800 text-slate-400'">
          {{ $t('1. AI 生成程式碼 ({count} 檔)', { count: Object.keys(activeJob.files || {}).length }) }}
        </div>
        <div class="p-2.5 rounded-xl border" :class="activeJob.security_report?.passed ? 'bg-emerald-950/35 border-emerald-500/35 text-emerald-300' : (activeJob.security_report?.status === 'BLOCKED' ? 'bg-rose-950/50 border-rose-500/40 text-rose-300' : 'bg-slate-900 border-slate-800 text-slate-400')">
          {{ $t('2. 靜態安全檢測 ({grade})', { grade: activeJob.security_report?.grade || $t('待檢') }) }}
        </div>
        <div class="p-2.5 rounded-xl border" :class="activeJob.test_report?.passed ? 'bg-emerald-950/35 border-emerald-500/35 text-emerald-300' : (activeJob.test_report?.stderr ? 'bg-amber-950/40 border-amber-500/40 text-amber-300' : 'bg-slate-900 border-slate-800 text-slate-400')">
          {{ $t('3. 隔離沙盒測試 ({count} 案例)', { count: activeJob.test_report?.tests_run || 0 }) }}
        </div>
        <div class="p-2.5 rounded-xl border" :class="activeJob.status === 'published' ? 'bg-emerald-950/35 border-emerald-500/35 text-emerald-300' : 'bg-slate-900 border-slate-800 text-slate-400'">
          {{ $t('4. GitHub 保存 ({branch})', { branch: activeJob.github_branch || $t('待核准推送') }) }}
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div class="lg:col-span-7 bg-slate-950/90 border border-slate-800 rounded-xl flex flex-col overflow-hidden">
          <div class="flex items-center justify-between gap-2 px-3 py-2 bg-slate-900 border-b border-slate-800 overflow-x-auto">
            <div class="flex items-center gap-1.5">
              <button v-for="fname in fileNames" :key="fname" @click="selectedFile = fname"
                class="px-2.5 py-1 rounded-lg text-xs font-mono transition shrink-0"
                :class="selectedFile === fname ? 'bg-sky-600 text-white font-semibold' : 'bg-slate-800 text-slate-300 hover:text-white'">
                {{ fname }}
              </button>
            </div>
            <div class="flex items-center gap-1.5 shrink-0">
              <button v-if="hasPrevDiff" @click="showDiff = !showDiff"
                class="px-2.5 py-1 rounded-lg text-[11px] font-mono border transition"
                :class="showDiff ? 'rm-btn-primary' : 'rm-btn-ghost'">
                {{ showDiff ? $t('返回編輯器') : $t('檢視修復 Diff') }}
              </button>
              <button v-if="fileNames.length" @click="reverifyEditedFiles" :disabled="busy"
                class="px-2.5 py-1 rounded-lg bg-indigo-600/80 hover:bg-indigo-500 text-white text-[11px] font-semibold transition">
                {{ $t('🔄 修改後重新安檢與測試') }}
              </button>
            </div>
          </div>
          <div v-if="selectedFile && showDiff && hasPrevDiff"
            class="flex-1 bg-slate-950 font-mono text-xs p-3.5 overflow-auto max-h-[360px] space-y-0.5 leading-relaxed">
            <div v-for="(line, idx) in diffLines" :key="idx" class="px-2 rounded-sm whitespace-pre-wrap"
              :class="line.type === 'add' ? 'bg-emerald-500/15 text-emerald-400' : (line.type === 'del' ? 'bg-rose-500/15 text-rose-400' : 'rm-text-muted')">
              {{ line.type === 'add' ? '+ ' : (line.type === 'del' ? '- ' : '  ') }}{{ line.text }}
            </div>
          </div>
          <textarea v-else-if="selectedFile" v-model="editableFiles[selectedFile]" rows="16" spellcheck="false"
            class="w-full flex-1 bg-slate-950 text-slate-200 font-mono text-xs p-3.5 outline-none resize-y leading-relaxed"></textarea>
          <div v-else class="py-16 text-center text-xs text-slate-500">
            {{ isJobRunning(activeJob) ? $t('⏳ AI 正在 Jetson Xavier 撰寫程式碼與單元測試中，請稍候...') : $t('尚無產出檔案') }}
          </div>
        </div>

        <div class="lg:col-span-5 space-y-3">
          <div class="bg-slate-900/90 border rounded-xl p-3.5 space-y-2"
            :class="activeJob.security_report?.passed ? 'border-emerald-500/35' : (activeJob.security_report?.status === 'BLOCKED' ? 'border-rose-500/50' : 'border-slate-800')">
            <div class="flex items-center justify-between text-xs">
              <span class="font-bold text-white">{{ $t('🛡️ 靜態安全檢測 (CodeSecurityGate)') }}</span>
              <span class="px-2 py-0.5 rounded font-mono font-bold"
                :class="activeJob.security_report?.passed ? 'bg-emerald-500/20 text-emerald-300' : 'bg-rose-500/20 text-rose-300'">
                {{ $t('評級 {grade}', { grade: activeJob.security_report?.grade || '--' }) }}
              </span>
            </div>
            <div v-if="(activeJob.security_report?.findings || []).length" class="space-y-1 max-h-28 overflow-y-auto text-[11px]">
              <div v-for="(f, idx) in activeJob.security_report.findings" :key="idx"
                class="px-2 py-1 rounded bg-slate-950/80 border border-slate-800"
                :class="f.severity === 'CRITICAL' ? 'text-rose-300' : 'text-amber-300'">
                [{{ f.severity }}] {{ f.file }}:{{ f.line }} — {{ f.message }}
              </div>
            </div>
            <div v-else-if="activeJob.security_report?.passed" class="text-[11px] text-emerald-300">
              {{ $t('✅ 零高危函式呼叫、零路徑穿越、零機密 Token 外洩，安全放行！') }}
            </div>
          </div>

          <div class="bg-slate-900/90 border rounded-xl p-3.5 space-y-2"
            :class="activeJob.test_report?.passed ? 'border-emerald-500/35' : 'border-slate-800'">
            <div class="flex items-center justify-between text-xs">
              <span class="font-bold text-white">{{ $t('🧪 隔離沙盒自動測試報告') }}</span>
              <span class="font-mono text-[11px]" :class="activeJob.test_report?.passed ? 'text-emerald-400 font-bold' : 'text-amber-300'">
                {{ activeJob.test_report?.passed ? $t('✅ {count} 項全過 ({sec}s)', { count: activeJob.test_report.tests_run, sec: activeJob.test_report.elapsed_secs }) : (activeJob.test_report?.stderr ? $t('❌ 未通過') : $t('等待執行')) }}
              </span>
            </div>
            <pre class="text-[11px] font-mono text-slate-300 bg-slate-950/80 border border-slate-800 rounded-lg p-2.5 max-h-32 overflow-auto whitespace-pre-wrap">{{ activeJob.test_report?.stdout || activeJob.test_report?.stderr || $t('尚無測試輸出') }}</pre>
          </div>

          <div class="bg-slate-900/90 border border-slate-800 rounded-xl p-3.5 space-y-1.5">
            <div class="text-xs font-bold text-slate-300">{{ $t('📋 開發工廠流水線日誌') }}</div>
            <pre class="text-[10px] font-mono text-slate-400 bg-slate-950/80 border border-slate-800 rounded-lg p-2.5 max-h-32 overflow-auto whitespace-pre-wrap">{{ activeJob.logs || '' }}</pre>
          </div>
        </div>
      </div>
    </div>

    <div class="bg-rack-panel border border-rack-border rounded-2xl p-4 sm:p-5 space-y-3">
      <div class="flex items-center justify-between">
        <h3 class="text-sm font-bold text-white">{{ $t('🗂️ 歷史 AI 開發任務紀錄 ({count} 筆)', { count: (overview.jobs || []).length }) }}</h3>
        <button @click="fetchOverview()" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300">{{ $t('🔄 重新整理') }}</button>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
        <button v-for="j in (overview.jobs || [])" :key="j.job_id" @click="selectJob(j)"
          class="text-left p-3 rounded-xl border transition space-y-1"
          :class="activeJob?.job_id === j.job_id ? 'bg-sky-950/40 border-sky-400/60' : 'bg-slate-900/80 border-slate-800 hover:border-slate-600'">
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-bold text-white font-mono truncate">{{ j.project_slug }}</span>
            <span class="text-[10px] px-2 py-0.5 rounded-full border font-bold shrink-0" :class="statusBadgeClass(j.status)">
              {{ statusLabel(j.status) }}
            </span>
          </div>
          <div class="text-[11px] text-slate-400 truncate">{{ j.prompt }}</div>
          <div class="text-[10px] font-mono text-slate-500 flex items-center justify-between">
            <span>{{ $t('安檢 {grade} · 測試 {count} 項', { grade: j.security_report?.grade || '--', count: j.test_report?.tests_run || 0 }) }}</span>
            <span>{{ formatTime(j.created_at) }}</span>
          </div>
        </button>
      </div>
      <div v-if="!(overview.jobs || []).length" class="py-8 text-center text-xs text-slate-500">
        {{ $t('尚未建立過 AI 開發任務，試試點擊上方的快速範例或輸入任何想法！') }}
      </div>
    </div>
    </template>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import CreativeStudioPanel from '../components/CreativeStudioPanel.vue'
import LocalModelSelect from '../components/LocalModelSelect.vue'

const { t, locale } = useI18n()
const emit = defineEmits(['toast'])

const studioMode = ref('creative')

const overview = ref({})
const activeJob = ref(null)
const editableFiles = reactive({})
const selectedFile = ref('')
const showSettings = ref(false)
const showDiff = ref(false)
const busy = ref(false)
let pollTimer = null

const jobForm = reactive({
  project_name: '',
  template: 'python_cli',
  model_choice: '',
  use_cloud: false,
  prompt: ''
})

const cfgForm = reactive({
  github_owner: 'Nono0325',
  github_mode: 'branch_in_existing_repo',
  github_repo: 'Nono-switch',
  github_token: '',
  github_open_pr: true,
  auto_push_on_pass: false,
  cloud_llm_base_url: 'https://api.openai.com/v1',
  cloud_llm_model: 'gpt-4o-mini',
  cloud_llm_api_key: ''
})

const fileNames = computed(() => Object.keys(editableFiles))

const hasPrevDiff = computed(() => {
  const prev = activeJob.value?.prev_files || {}
  return Boolean(selectedFile.value && prev[selectedFile.value] !== undefined)
})

const diffLines = computed(() => {
  const f = selectedFile.value
  const oldLines = String(activeJob.value?.prev_files?.[f] || '').split('\n')
  const newLines = String(editableFiles[f] || '').split('\n')
  const oldSet = new Set(oldLines)
  const newSet = new Set(newLines)
  const out = []
  for (const l of oldLines) {
    if (!newSet.has(l)) out.push({ type: 'del', text: l })
  }
  for (const l of newLines) {
    out.push({ type: oldSet.has(l) ? 'same' : 'add', text: l })
  }
  return out
})

const canPublishActive = computed(() => {
  const j = activeJob.value
  if (!j) return false
  return Boolean(j.security_report?.can_publish_github && j.test_report?.passed && !isJobRunning(j))
})

function isJobRunning(j) {
  return j && ['queued', 'generating', 'fixing'].includes(j.status)
}

function statusLabel(s) {
  const map = {
    queued: t('排隊中'),
    generating: t('⏳ AI 生成中'),
    fixing: t('🔧 自動修復中'),
    verified: t('✅ 驗證通過 (可保存)'),
    published: t('🚀 已保存 GitHub'),
    blocked: t('🛑 安全攔截'),
    failed: t('❌ 測試未通過')
  }
  return map[s] || s
}

function statusBadgeClass(s) {
  if (s === 'verified' || s === 'published') return 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
  if (s === 'generating' || s === 'fixing') return 'bg-sky-500/20 text-sky-300 border-sky-400/40'
  if (s === 'blocked') return 'bg-rose-500/25 text-rose-300 border-rose-500/50'
  return 'bg-amber-500/20 text-amber-300 border-amber-500/40'
}

function formatTime(ts) {
  if (!ts) return '--'
  return new Date(ts * 1000).toLocaleString(locale.value || 'zh-TW', { hour12: false, month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function useSample(slug, prompt) {
  jobForm.project_name = slug
  jobForm.prompt = prompt
}

function syncEditableFiles(job) {
  for (const k of Object.keys(editableFiles)) delete editableFiles[k]
  const files = job?.files || {}
  for (const [k, v] of Object.entries(files)) editableFiles[k] = v
  const keys = Object.keys(files)
  if (!keys.includes(selectedFile.value)) {
    selectedFile.value = keys.includes('app.py') ? 'app.py' : (keys[0] || '')
  }
}

function selectJob(j) {
  activeJob.value = j
  syncEditableFiles(j)
}

async function fetchOverview(initCfg = false) {
  try {
    const data = await apiFetch('/api/dev-studio/overview')
    overview.value = data
    if (initCfg) {
      const s = data.settings || {}
      cfgForm.github_owner = s.github_owner || 'Nono0325'
      cfgForm.github_mode = s.github_mode || 'branch_in_existing_repo'
      cfgForm.github_repo = s.github_repo || 'Nono-switch'
      cfgForm.github_open_pr = s.github_open_pr !== false
      cfgForm.auto_push_on_pass = Boolean(s.auto_push_on_pass)
      cfgForm.cloud_llm_base_url = s.cloud_llm_base_url || 'https://api.openai.com/v1'
      cfgForm.cloud_llm_model = s.cloud_llm_model || 'gpt-4o-mini'
      cfgForm.github_token = data.secrets_masked?.github_token || ''
      cfgForm.cloud_llm_api_key = data.secrets_masked?.cloud_llm_api_key || ''
    }
    if (!activeJob.value && data.jobs?.length) {
      selectJob(data.jobs[0])
    } else if (activeJob.value) {
      const updated = (data.jobs || []).find(x => x.job_id === activeJob.value.job_id)
      if (updated && (isJobRunning(activeJob.value) || updated.updated_at > activeJob.value.updated_at)) {
        selectJob(updated)
      }
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function startNewJob() {
  busy.value = true
  try {
    const isCloud = Boolean(jobForm.use_cloud || (jobForm.model_choice || '').startsWith('cloud:'))
    const provider = isCloud ? 'openai_compatible' : 'xavier_ollama'
    const model = isCloud ? cfgForm.cloud_llm_model : (jobForm.model_choice || '').replace('xavier:', '')
    const res = await apiFetch('/api/dev-studio/jobs', {
      method: 'POST',
      body: {
        prompt: jobForm.prompt,
        project_name: jobForm.project_name,
        template: jobForm.template,
        llm_provider: provider,
        llm_model: model
      }
    })
    overview.value = res.overview || overview.value
    selectJob(res.job)
    emit('toast', t('🚀 AI 開發工廠已啟動！正在自動生成程式碼、安全檢測與隔離沙盒驗證...'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function reverifyEditedFiles() {
  if (!activeJob.value) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/dev-studio/jobs/${activeJob.value.job_id}/reverify`, {
      method: 'POST',
      body: { files: { ...editableFiles } }
    })
    overview.value = res.overview || overview.value
    selectJob(res.job)
    emit('toast', res.status === 'verified' ? t('✅ 重新安檢與沙盒測試全數通過！') : t('⚠️ 重新驗證未通過，請查看右側報告'), res.status === 'verified' ? 'info' : 'error')
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function publishActiveJob() {
  if (!activeJob.value) return
  busy.value = true
  try {
    const res = await apiFetch(`/api/dev-studio/jobs/${activeJob.value.job_id}/publish`, {
      method: 'POST',
      body: {}
    })
    overview.value = res.overview || overview.value
    selectJob(res.job)
    emit('toast', t('🚀 已安全推送至 GitHub 分支 {branch}！', { branch: res.github?.branch }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function saveSettings() {
  busy.value = true
  try {
    overview.value = await apiFetch('/api/dev-studio/settings', {
      method: 'POST',
      body: { ...cfgForm }
    })
    emit('toast', t('✓ 已透過 AES-GCM 加密儲存 GitHub 與模型設定'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function testGitHub() {
  busy.value = true
  try {
    const res = await apiFetch('/api/dev-studio/test-github', { method: 'POST' })
    emit('toast', t('✓ GitHub 驗證成功！帳號：{login} (權限: {scopes})', { login: res.login, scopes: (res.scopes || []).join(', ') || 'fine-grained' }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function pullCoderModel() {
  busy.value = true
  try {
    await apiFetch('/api/ai/pull', { method: 'POST', body: { name: 'qwen2.5-coder:7b' } })
    emit('toast', t('⬇️ 已開始在 Jetson AGX Xavier 背景下載 qwen2.5-coder:7b，完成後即可選用！'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  fetchOverview(true)
  pollTimer = setInterval(() => {
    if (activeJob.value && isJobRunning(activeJob.value)) {
      fetchOverview(false)
    }
  }, 3000)
})

onBeforeUnmount(() => {
  clearInterval(pollTimer)
})
</script>
