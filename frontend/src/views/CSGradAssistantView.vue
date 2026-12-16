<template>
  <div class="space-y-4">
    <!-- 頂部標題與三頁籤切換 -->
    <div class="rm-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div class="flex items-center gap-2">
            <span class="text-xl">🎓</span>
            <h2 class="text-base font-bold rm-text">{{ $t('資工碩班二階報名雷達與 AI 書審顧問') }}</h2>
            <span class="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
              {{ $t('100% 本地離線 AI · 個資零外洩') }}
            </span>
          </div>
          <p class="text-xs rm-text-muted mt-1">
            {{ $t('即時搜尋台灣 20+ 所大學資工所二階報名／複試簡章，集中整理書審、一鍵合併各校 PDF，並由本地 Ollama 以審查委員視角提供 6 維度批改與口試模擬。') }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button type="button" @click="subTab = 'radar'"
            class="px-3 py-1.5 rounded-lg text-xs font-semibold transition"
            :class="subTab === 'radar' ? 'rm-btn-primary' : 'rm-btn-ghost border border-rack-border'">
            📡 {{ $t('二階報名雷達') }}
          </button>
          <button type="button" @click="subTab = 'portfolio'"
            class="px-3 py-1.5 rounded-lg text-xs font-semibold transition"
            :class="subTab === 'portfolio' ? 'rm-btn-primary' : 'rm-btn-ghost border border-rack-border'">
            📂 {{ $t('書審整理與打包') }}
          </button>
          <button type="button" @click="subTab = 'advisor'"
            class="px-3 py-1.5 rounded-lg text-xs font-semibold transition"
            :class="subTab === 'advisor' ? 'rm-btn-primary' : 'rm-btn-ghost border border-rack-border'">
            🧠 {{ $t('AI 審查建議與口試') }}
          </button>
        </div>
      </div>

      <!-- 四大核心 KPI -->
      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[11px] rm-text-muted">{{ $t('監測資工所 / 我的志願') }}</div>
          <div class="text-lg font-bold rm-text mt-0.5 font-mono">
            {{ stats.total_programs || 0 }} <span class="text-xs text-sky-400">/ ⭐ {{ stats.tracked_count || 0 }}</span>
          </div>
        </div>
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[11px] rm-text-muted">{{ $t('二階報名中 / 72h 緊急') }}</div>
          <div class="text-lg font-bold mt-0.5 font-mono" :class="(stats.urgent_count || 0) > 0 ? 'text-rose-400' : 'text-emerald-400'">
            {{ stats.open_now_count || 0 }} <span class="text-xs text-rose-400">/ 🔴 {{ stats.urgent_count || 0 }}</span>
          </div>
        </div>
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[11px] rm-text-muted">{{ $t('最近二階截止倒數') }}</div>
          <div class="text-xs font-semibold rm-text mt-1 truncate" v-if="stats.nearest_deadline">
            {{ stats.nearest_deadline.university }} ·
            <span class="text-amber-400 font-mono">{{ stats.nearest_deadline.phase2_deadline }} ({{ stats.nearest_deadline.days_left }}d)</span>
          </div>
          <div class="text-xs rm-text-muted mt-1" v-else>{{ $t('尚未設定截止日期') }}</div>
        </div>
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[11px] rm-text-muted">{{ $t('核心書審完成度') }}</div>
          <div class="flex items-center gap-2 mt-1">
            <div class="flex-1 h-2 rounded-full bg-rack-dark overflow-hidden">
              <div class="h-full bg-gradient-to-r from-sky-500 to-emerald-400 transition-all" :style="{ width: `${stats.portfolio_readiness_pct || 0}%` }"></div>
            </div>
            <span class="text-xs font-bold font-mono rm-text">{{ stats.portfolio_readiness_pct || 0 }}%</span>
          </div>
          <div class="text-[10px] rm-text-muted mt-0.5">{{ $t('已上傳檔案') }}: {{ stats.documents_count || 0 }}</div>
        </div>
      </div>
    </div>

    <!-- =================================================================== -->
    <!-- 頁籤 1：全台資工所二階報名雷達 & 志願看板 -->
    <!-- =================================================================== -->
    <div v-if="subTab === 'radar'" class="space-y-4">
      <div class="rm-card p-4 space-y-3">
        <div class="flex flex-wrap items-center gap-2 justify-between">
          <div class="flex flex-wrap items-center gap-2">
            <input v-model="searchQuery" type="text"
              :placeholder="$t('搜尋大學、系所組別或研究領域...')"
              class="bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs rm-text outline-none focus:border-sky-500 w-56" />
            <select v-model="tierFilter"
              class="bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 text-xs rm-text outline-none">
              <option value="all">{{ $t('全部梯次層級') }}</option>
              <option v-for="tr in tierOptions" :key="tr" :value="tr">{{ $t(tr) }}</option>
            </select>
            <button v-for="sf in statusFilterOptions" :key="sf.id" type="button"
              @click="statusFilter = sf.id"
              class="px-2.5 py-1 rounded-full text-[11px] font-medium border transition"
              :class="statusFilter === sf.id ? 'bg-sky-500/20 text-sky-300 border-sky-500/50' : 'border-rack-border rm-text-muted hover:rm-text'">
              {{ $t(sf.label) }}
            </button>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <label class="inline-flex items-center gap-1.5 text-[11px] rm-text-muted cursor-pointer">
              <input type="checkbox" v-model="scanWithAi" class="rounded" />
              {{ $t('附帶 AI 簡章摘要') }}
            </label>
            <button type="button" @click="runRadarScan" :disabled="scanning"
              class="px-3 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold inline-flex items-center gap-1.5">
              <span :class="scanning ? 'animate-spin inline-block' : ''">🔎</span>
              {{ scanning ? $t('掃描全台招生頁中...') : $t('立即掃描全台二階報名') }}
            </button>
            <button type="button" @click="showImportPanel = !showImportPanel"
              class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs font-semibold">
              ➕ {{ $t('匯入簡章 / 新增學校') }}
            </button>
          </div>
        </div>

        <!-- 匯入簡章網址 / 手動新增或編輯學校表單 -->
        <div v-if="showImportPanel" class="rm-inset p-4 rounded-xl space-y-3 border border-sky-500/30">
          <div class="flex flex-wrap items-center gap-2">
            <input v-model="brochureUrl" type="url"
              :placeholder="$t('貼上任一大學資工所簡章網頁或 PDF 連結 (https://...edu.tw/...) 自動解析日期')"
              class="flex-1 min-w-[260px] bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs rm-text outline-none" />
            <button type="button" @click="parseBrochureUrl" :disabled="parsingUrl"
              class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold">
              {{ parsingUrl ? $t('解析中...') : $t('✨ AI 解析簡章連結') }}
            </button>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
            <input v-model="editForm.university" :placeholder="$t('學校名稱 (例：國立臺灣大學)')"
              class="bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            <input v-model="editForm.department" :placeholder="$t('系所組別 (例：資訊工程學系碩士班)')"
              class="bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            <input v-model="editForm.track" :placeholder="$t('入學管道 (例：考試二階書審口試)')"
              class="bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            <div>
              <label class="block text-[10px] rm-text-muted mb-0.5">{{ $t('二階開始日') }}</label>
              <input v-model="editForm.phase2_start" type="date"
                class="w-full bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            </div>
            <div>
              <label class="block text-[10px] rm-text-muted mb-0.5">{{ $t('書審／報名截止日') }}</label>
              <input v-model="editForm.phase2_deadline" type="date"
                class="w-full bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            </div>
            <div>
              <label class="block text-[10px] rm-text-muted mb-0.5">{{ $t('二階口試日期') }}</label>
              <input v-model="editForm.interview_date" type="date"
                class="w-full bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            </div>
            <input v-model="editForm.admission_url" :placeholder="$t('招生公告網址 (https://...)')"
              class="md:col-span-2 bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            <input v-model.number="editForm.max_pdf_mb" type="number" min="1" max="100"
              :placeholder="$t('PDF 大小上限 (MB)')"
              class="bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
            <input v-model="editForm.notes" :placeholder="$t('審查注意事項或備註...')"
              class="md:col-span-3 bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 rm-text" />
          </div>
          <div class="flex items-center justify-end gap-2">
            <button type="button" @click="resetEditForm" class="px-3 py-1.5 rounded-lg rm-btn-ghost text-xs">{{ $t('取消') }}</button>
            <button type="button" @click="saveProgramForm" class="px-3 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold">
              💾 {{ editForm.id ? $t('更新學校資訊') : $t('儲存並加入追蹤') }}
            </button>
          </div>
        </div>

        <!-- 雷達 AI 重點速報 -->
        <div v-if="radarAiDigest" class="rm-inset p-3.5 rounded-xl border border-indigo-500/30 space-y-1">
          <div class="text-xs font-bold text-indigo-300">✨ {{ $t('本地 AI 二階招生速報') }}</div>
          <pre class="text-xs rm-text whitespace-pre-wrap font-sans leading-relaxed">{{ radarAiDigest }}</pre>
        </div>

        <!-- 即時招生情報 RSS -->
        <div v-if="bulletins.length" class="rm-inset p-3 rounded-xl space-y-1.5">
          <div class="text-[11px] font-semibold text-sky-400">🗞️ {{ $t('最新公開招生情報快訊') }} ({{ bulletins.length }})</div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-1.5">
            <a v-for="(b, idx) in bulletins.slice(0, 6)" :key="idx" :href="b.url" target="_blank" rel="noopener"
              class="text-xs rm-text hover:text-sky-400 truncate block">
              ↗ {{ b.title }}
            </a>
          </div>
        </div>
      </div>

      <!-- 全台資工所卡片清單 -->
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div v-for="prog in filteredPrograms" :key="prog.id"
          class="rm-card p-4 space-y-2.5 transition hover:border-sky-500/40"
          :class="prog.tracked ? 'border-sky-500/40' : ''">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-slate-500/20 rm-text-muted">{{ prog.tier }}</span>
                <h3 class="text-sm font-bold rm-text truncate">{{ prog.university }}</h3>
                <span class="px-2 py-0.5 rounded-full text-[10px] font-semibold" :class="statusBadgeClass(prog.status)">
                  {{ prog.status_label }}
                </span>
              </div>
              <div class="text-xs rm-text-muted mt-0.5">{{ prog.department }} · {{ prog.track }}</div>
            </div>
            <button type="button" @click="toggleTrack(prog)"
              class="shrink-0 px-2.5 py-1 rounded-lg text-xs font-semibold border transition"
              :class="prog.tracked ? 'bg-amber-500/20 text-amber-300 border-amber-500/40' : 'border-rack-border rm-text-muted hover:rm-text'">
              {{ prog.tracked ? '⭐' : '☆' }} {{ prog.tracked ? $t('已追蹤') : $t('追蹤') }}
            </button>
          </div>

          <!-- 日期資訊列 -->
          <div class="grid grid-cols-3 gap-2 text-[11px] rm-inset p-2 rounded-lg font-mono">
            <div>
              <div class="text-[10px] rm-text-muted">{{ $t('二階開始') }}</div>
              <div class="rm-text">{{ prog.phase2_start || '--' }}</div>
            </div>
            <div>
              <div class="text-[10px] rm-text-muted">{{ $t('書審截止') }}</div>
              <div :class="prog.urgent ? 'text-rose-400 font-bold' : 'rm-text'">{{ prog.phase2_deadline || '--' }}</div>
            </div>
            <div>
              <div class="text-[10px] rm-text-muted">{{ $t('口試日期') }}</div>
              <div class="rm-text">{{ prog.interview_date || '--' }}</div>
            </div>
          </div>

          <!-- 研究領域標籤 -->
          <div class="flex flex-wrap gap-1">
            <span v-for="rf in (prog.research_focus || []).slice(0, 4)" :key="rf"
              class="px-2 py-0.5 rounded-md text-[10px] bg-sky-500/10 text-sky-300 border border-sky-500/20">
              {{ rf }}
            </span>
            <span class="px-2 py-0.5 rounded-md text-[10px] bg-purple-500/10 text-purple-300 border border-purple-500/20 font-mono">
              PDF ≤ {{ prog.max_pdf_mb }}MB
            </span>
          </div>

          <p v-if="prog.notes" class="text-[11px] rm-text-muted leading-relaxed">{{ prog.notes }}</p>

          <!-- 雷達最新偵測公告連結 -->
          <div v-if="prog.latest_matches && prog.latest_matches.length" class="space-y-1 pt-1 border-t border-rack-border/50">
            <div class="text-[10px] text-emerald-400 font-semibold">🔔 {{ $t('最新偵測招生公告') }}</div>
            <a v-for="(lk, idx) in prog.latest_matches.slice(0, 3)" :key="idx"
              :href="lk.url" target="_blank" rel="noopener"
              class="block text-[11px] text-sky-400 hover:underline truncate">
              ↗ {{ lk.title }}
            </a>
          </div>

          <!-- 快捷操作 -->
          <div class="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-rack-border/50">
            <div class="flex items-center gap-2 text-[11px]">
              <a v-if="prog.admission_url" :href="prog.admission_url" target="_blank" rel="noopener" class="text-sky-400 hover:underline">
                🔗 {{ $t('招生組') }}
              </a>
              <a v-if="prog.official_url" :href="prog.official_url" target="_blank" rel="noopener" class="text-sky-400 hover:underline">
                🏫 {{ $t('系網') }}
              </a>
            </div>
            <div class="flex items-center gap-1.5">
              <button type="button" @click="openEditProgram(prog)"
                class="px-2 py-1 rounded-md rm-btn-ghost border border-rack-border text-[11px]">
                ✏️ {{ $t('編輯日期') }}
              </button>
              <button type="button" @click="jumpToPack(prog.id)"
                class="px-2 py-1 rounded-md bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 text-[11px] font-medium">
                📦 {{ $t('書審打包') }}
              </button>
              <button type="button" @click="jumpToAdvisor(prog.id)"
                class="px-2 py-1 rounded-md bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 text-[11px] font-medium">
                🧠 {{ $t('AI 診斷') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- =================================================================== -->
    <!-- 頁籤 2：書審資料整理 & 各校一鍵合併打包 -->
    <!-- =================================================================== -->
    <div v-else-if="subTab === 'portfolio'" class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <!-- 左側：書審文件庫 + 拖曳上傳 -->
      <div class="lg:col-span-7 space-y-4">
        <div class="rm-card p-4 space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-sm font-bold rm-text">📂 {{ $t('我的書審文件庫 (7 大標準分類)') }}</h3>
            <div class="flex items-center gap-2">
              <select v-model="uploadCategory"
                class="bg-rack-dark border border-rack-border rounded-lg px-2 py-1 text-xs rm-text">
                <option value="">{{ $t('自動智慧分類 (01–07)') }}</option>
                <option v-for="c in categories" :key="c.id" :value="c.id">{{ c.label }}</option>
              </select>
              <label class="px-3 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold cursor-pointer">
                ⬆️ {{ uploading ? $t('上傳解析中...') : $t('選擇檔案上傳') }}
                <input type="file" multiple accept=".pdf,.docx,.pptx,.md,.txt,.png,.jpg,.jpeg" class="hidden" @change="onFilePick" />
              </label>
            </div>
          </div>

          <!-- 拖曳上傳區 -->
          <div
            @dragover.prevent="isDragging = true"
            @dragleave.prevent="isDragging = false"
            @drop.prevent="onDropFiles"
            class="rounded-xl border-2 border-dashed p-5 text-center transition cursor-pointer"
            :class="isDragging ? 'border-sky-400 bg-sky-500/10' : 'border-rack-border rm-inset'">
            <div class="text-2xl">📥</div>
            <div class="text-xs font-semibold rm-text mt-1">{{ $t('直接拖曳單檔或整個書審資料夾到此處') }}</div>
            <div class="text-[11px] rm-text-muted mt-0.5">
              {{ $t('支援 PDF / DOCX / PPTX / MD / TXT / PNG / JPG（單檔 ≤ 30MB），自動抽字、計算頁數並歸類至 01–07 區') }}
            </div>
          </div>

          <!-- 分類篩選 -->
          <div class="flex flex-wrap gap-1.5">
            <button type="button" @click="docCatFilter = 'all'"
              class="px-2.5 py-1 rounded-full text-[11px] border"
              :class="docCatFilter === 'all' ? 'bg-sky-500/20 text-sky-300 border-sky-500/40' : 'border-rack-border rm-text-muted'">
              {{ $t('全部') }} ({{ documents.length }})
            </button>
            <button v-for="c in categories" :key="c.id" type="button" @click="docCatFilter = c.id"
              class="px-2.5 py-1 rounded-full text-[11px] border"
              :class="docCatFilter === c.id ? 'bg-sky-500/20 text-sky-300 border-sky-500/40' : 'border-rack-border rm-text-muted'">
              {{ c.code }} {{ c.short }} ({{ docCountByCat(c.id) }})
            </button>
          </div>

          <!-- 文件列表 -->
          <div v-if="!filteredDocuments.length" class="rm-inset p-6 rounded-xl text-center text-xs rm-text-muted">
            {{ $t('尚未上傳書審檔案，請先拖曳成績單、自傳、研究計畫或專題作品至上方區塊。') }}
          </div>
          <div v-else class="space-y-2 max-h-[520px] overflow-y-auto pr-1">
            <div v-for="doc in filteredDocuments" :key="doc.id"
              class="rm-inset p-3 rounded-xl flex flex-wrap items-center justify-between gap-2">
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2">
                  <span class="text-xs font-bold rm-text truncate">{{ doc.filename }}</span>
                  <span class="text-[10px] font-mono rm-text-muted">{{ doc.page_count }}p · {{ doc.size_mb }}MB · {{ doc.word_count }}w</span>
                </div>
                <p v-if="doc.summary_hint" class="text-[11px] rm-text-muted truncate mt-0.5">{{ doc.summary_hint }}</p>
              </div>
              <div class="flex items-center gap-1.5">
                <select :value="doc.category" @change="changeDocCategory(doc, $event.target.value)"
                  class="bg-rack-dark border border-rack-border rounded-md px-2 py-1 text-[11px] rm-text">
                  <option v-for="c in categories" :key="c.id" :value="c.id">{{ c.code }} {{ c.short }}</option>
                </select>
                <button type="button" @click="toggleDocInPack(doc.id)"
                  class="px-2 py-1 rounded-md text-[11px] border"
                  :class="packDocIds.includes(doc.id) ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40' : 'border-rack-border rm-text-muted'">
                  {{ packDocIds.includes(doc.id) ? '✓' : '+' }} {{ $t('納入') }}
                </button>
                <button type="button" @click="removeDoc(doc.id)"
                  class="px-2 py-1 rounded-md text-[11px] text-rose-400 hover:bg-rose-500/10">
                  🗑️
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 右側：各校專屬核對表 & 一鍵合併 PDF -->
      <div class="lg:col-span-5 space-y-4">
        <div class="rm-card p-4 space-y-3">
          <div class="flex items-center justify-between gap-2">
            <h3 class="text-sm font-bold rm-text">📦 {{ $t('各校專屬核對表與 PDF 打包') }}</h3>
            <span v-if="activePack" class="text-xs font-mono font-bold text-emerald-400">{{ activePack.readiness_pct }}%</span>
          </div>

          <select v-model="selectedPackProgramId" @change="loadSchoolPack"
            class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-2 text-xs rm-text">
            <option v-for="p in programs" :key="p.id" :value="p.id">
              {{ p.tracked ? '⭐ ' : '' }}{{ p.university }} · {{ p.department }}
            </option>
          </select>

          <div v-if="activePack" class="space-y-3">
            <!-- 缺件核對清單 -->
            <div class="rm-inset p-3 rounded-xl space-y-1.5">
              <div class="text-[11px] font-semibold rm-text">{{ $t('該校必交項目檢查') }}</div>
              <div v-for="ck in activePack.checklist" :key="ck.category"
                class="flex items-center justify-between text-xs">
                <span class="rm-text-muted">{{ ck.label }}</span>
                <span :class="ck.ready ? 'text-emerald-400 font-semibold' : 'text-rose-400 font-semibold'">
                  {{ ck.ready ? $t('✅ 已備齊') : $t('⚠️ 缺件') }}
                </span>
              </div>
            </div>

            <!-- 大小與頁數監控 -->
            <div class="flex items-center justify-between text-xs rm-inset p-2.5 rounded-lg font-mono">
              <span class="rm-text-muted">{{ $t('預估頁數 / 大小') }}</span>
              <span :class="activePack.size_exceeds_limit ? 'text-rose-400 font-bold' : 'text-emerald-400'">
                {{ activePack.total_pages }}p · {{ activePack.total_size_mb }} / {{ activePack.max_mb }} MB
              </span>
            </div>

            <!-- 合併順序調整 -->
            <div class="space-y-1.5">
              <div class="flex items-center justify-between">
                <span class="text-[11px] font-semibold rm-text">{{ $t('PDF 合併順序') }} ({{ packDocIds.length }})</span>
                <label class="inline-flex items-center gap-1.5 text-[11px] rm-text-muted">
                  <input type="checkbox" v-model="packIncludeCover" @change="saveSchoolPack" />
                  {{ $t('自動產生封面與目錄') }}
                </label>
              </div>
              <div v-if="!packOrderedDocs.length" class="text-[11px] rm-text-muted rm-inset p-3 rounded-lg text-center">
                {{ $t('請從左側文件庫點擊「+ 納入」加入欲合併檔案') }}
              </div>
              <div v-for="(d, idx) in packOrderedDocs" :key="d.id"
                class="rm-inset px-2.5 py-1.5 rounded-lg flex items-center justify-between gap-2 text-xs">
                <span class="truncate rm-text">{{ idx + 1 }}. {{ d.filename }}</span>
                <div class="flex items-center gap-1 shrink-0">
                  <button type="button" @click="movePackDoc(idx, -1)" :disabled="idx === 0" class="px-1.5 py-0.5 rounded rm-btn-ghost text-[10px]">↑</button>
                  <button type="button" @click="movePackDoc(idx, 1)" :disabled="idx === packOrderedDocs.length - 1" class="px-1.5 py-0.5 rounded rm-btn-ghost text-[10px]">↓</button>
                  <button type="button" @click="toggleDocInPack(d.id)" class="px-1.5 py-0.5 rounded text-rose-400 text-[10px]">✕</button>
                </div>
              </div>
            </div>

            <!-- 推薦信追蹤 -->
            <div class="rm-inset p-3 rounded-xl space-y-2">
              <div class="flex items-center justify-between">
                <span class="text-[11px] font-semibold rm-text">✉️ {{ $t('推薦信進度追蹤') }}</span>
                <button type="button" @click="addRecommendation" class="text-[11px] text-sky-400 hover:underline">
                  + {{ $t('新增推薦人') }}
                </button>
              </div>
              <div v-for="(rec, ridx) in packRecommendations" :key="ridx" class="grid grid-cols-12 gap-1.5 items-center text-[11px]">
                <input v-model="rec.professor" @blur="saveSchoolPack" :placeholder="$t('教授姓名')"
                  class="col-span-5 bg-rack-dark border border-rack-border rounded px-2 py-1 rm-text" />
                <select v-model="rec.status" @change="saveSchoolPack"
                  class="col-span-4 bg-rack-dark border border-rack-border rounded px-1.5 py-1 rm-text">
                  <option value="pending">{{ $t('待邀請') }}</option>
                  <option value="requested">{{ $t('已寄信') }}</option>
                  <option value="submitted">{{ $t('已上傳') }}</option>
                </select>
                <button type="button" @click="removeRecommendation(ridx)" class="col-span-3 text-rose-400 text-right">✕</button>
              </div>
            </div>

            <button type="button" @click="exportSchoolPdf" :disabled="exportingPdf || !packDocIds.length"
              class="w-full py-2.5 rounded-xl rm-btn-primary text-xs font-bold">
              {{ exportingPdf ? $t('本機離線合併 PDF 中...') : $t('📦 一鍵離線合併並下載該校書審 PDF') }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- =================================================================== -->
    <!-- 頁籤 3：本地 AI 審查委員診斷 & 二階口試模擬 -->
    <!-- =================================================================== -->
    <div v-else class="space-y-4">
      <div class="rm-card p-5 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 class="text-sm font-bold rm-text">🧠 {{ $t('本地 AI 審查委員視角診斷 & 二階口試模擬') }}</h3>
            <p class="text-xs rm-text-muted mt-0.5">{{ $t('全程於您自家 RTX 4070 / AGX Xavier 推論，保護成績單與專題機密。') }}</p>
          </div>
          <LocalModelSelect v-model="selectedModel" />
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <div>
            <label class="block text-[11px] rm-text-muted mb-1">{{ $t('目標學校與系所') }}</label>
            <select v-model="advisorProgramId"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-2 rm-text">
              <option value="">{{ $t('台灣指標資工所（通用綜合評審）') }}</option>
              <option v-for="p in programs" :key="p.id" :value="p.id">
                {{ p.university }} · {{ p.department }}
              </option>
            </select>
          </div>
          <div>
            <label class="block text-[11px] rm-text-muted mb-1">{{ $t('鎖定研究組別／領域') }}</label>
            <input v-model="advisorTrackFocus" type="text"
              :placeholder="$t('例：系統架構 / 邊緣 AI / 資訊安全 / 網路工程')"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-2 rm-text" />
          </div>
        </div>

        <div>
          <label class="block text-[11px] rm-text-muted mb-1">{{ $t('補充個人背景（選填：學校科系、GPA/排名、專題亮點、GitHub、擔心弱點）') }}</label>
          <textarea v-model="advisorExtraContext" rows="3"
            :placeholder="$t('例：國立大學資工系排名 25%，實作過多節點異質邊緣機櫃與雙層 LDP/DRL 排程，想申請系統組或資安組，擔心大一微積分偏低...')"
            class="w-full bg-rack-dark border border-rack-border rounded-xl p-3 text-xs rm-text outline-none focus:border-sky-500"></textarea>
        </div>

        <div class="flex flex-wrap items-center gap-2.5">
          <button type="button" @click="runAiReview" :disabled="runningAi"
            class="px-4 py-2 rounded-xl rm-btn-primary text-xs font-bold">
            {{ runningAi === 'review' ? $t('AI 審查委員批改中...') : $t('🧪 執行審查委員 6 維度書審診斷') }}
          </button>
          <button type="button" @click="runMockInterview" :disabled="runningAi"
            class="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold">
            {{ runningAi === 'interview' ? $t('生成 10 題口試題庫中...') : $t('🎤 生成二階口試 10 題深挖題庫') }}
          </button>
          <button v-if="latestReview || latestInterview" type="button" @click="downloadAdviceMd"
            class="px-3 py-2 rounded-xl rm-btn-ghost border border-rack-border text-xs">
            ⬇️ {{ $t('匯出 Markdown 報告') }}
          </button>
        </div>
      </div>

      <!-- 6 維度評分卡與紅筆建議結果 -->
      <div v-if="latestReview" class="rm-card p-5 space-y-4 border border-emerald-500/30">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h4 class="text-sm font-bold rm-text">📊 {{ latestReview.target_label }} · {{ $t('審查委員評分卡') }}</h4>
            <div class="text-[11px] rm-text-muted font-mono">{{ $t('使用模型') }}: {{ latestReview.ai_model }}</div>
          </div>
          <div class="px-3.5 py-1.5 rounded-xl bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 font-mono text-lg font-extrabold">
            {{ latestReview.overall_score }} / 100
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
          <div v-for="dim in scoreDimensions" :key="dim.key" class="rm-inset p-3 rounded-xl space-y-1">
            <div class="flex items-center justify-between text-xs">
              <span class="rm-text">{{ $t(dim.label) }}</span>
              <span class="font-mono font-bold text-sky-400">{{ (latestReview.scores || {})[dim.key] ?? 0 }}</span>
            </div>
            <div class="h-2 rounded-full bg-rack-dark overflow-hidden">
              <div class="h-full bg-gradient-to-r from-sky-500 to-emerald-400" :style="{ width: `${(latestReview.scores || {})[dim.key] ?? 0}%` }"></div>
            </div>
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <div class="rm-inset p-3.5 rounded-xl space-y-1.5">
            <div class="font-bold text-emerald-400">✅ {{ $t('核心優勢') }}</div>
            <ul class="list-disc pl-4 space-y-1 rm-text">
              <li v-for="(s, i) in (latestReview.strengths || [])" :key="i">{{ s }}</li>
            </ul>
          </div>
          <div class="rm-inset p-3.5 rounded-xl space-y-1.5">
            <div class="font-bold text-rose-400">⚠️ {{ $t('關鍵扣分點與風險') }}</div>
            <ul class="list-disc pl-4 space-y-1 rm-text">
              <li v-for="(w, i) in (latestReview.weaknesses || [])" :key="i">{{ w }}</li>
            </ul>
          </div>
        </div>

        <div v-if="latestReview.school_strategy" class="rm-inset p-3.5 rounded-xl space-y-1 text-xs">
          <div class="font-bold text-sky-400">🎯 {{ $t('目標校所客製化策略') }}</div>
          <p class="rm-text leading-relaxed">{{ latestReview.school_strategy }}</p>
        </div>

        <div v-if="latestReview.rewrite_examples && latestReview.rewrite_examples.length" class="space-y-2">
          <div class="text-xs font-bold text-amber-300">✍️ {{ $t('紅筆逐段量化改寫範例 (STAR + 數據)') }}</div>
          <div v-for="(rw, i) in latestReview.rewrite_examples" :key="i" class="rm-inset p-3.5 rounded-xl space-y-1.5 text-xs">
            <div class="text-rose-300"><span class="font-bold">Before:</span> {{ rw.before }}</div>
            <div class="text-emerald-300"><span class="font-bold">After:</span> {{ rw.after }}</div>
            <div v-if="rw.why" class="text-[11px] rm-text-muted">💡 {{ rw.why }}</div>
          </div>
        </div>

        <div v-if="latestReview.result_md" class="rm-inset p-3.5 rounded-xl">
          <pre class="text-xs rm-text whitespace-pre-wrap font-sans leading-relaxed">{{ latestReview.result_md }}</pre>
        </div>
      </div>

      <!-- 二階口試 10 題深挖題庫 -->
      <div v-if="latestInterview && latestInterview.questions" class="rm-card p-5 space-y-3 border border-indigo-500/30">
        <div class="flex items-center justify-between">
          <h4 class="text-sm font-bold rm-text">🎤 {{ latestInterview.target_label }} · {{ $t('二階口試 10 大技術深挖模擬題') }}</h4>
          <span class="text-[11px] font-mono rm-text-muted">{{ latestInterview.ai_model }}</span>
        </div>
        <div class="space-y-2">
          <div v-for="(q, idx) in latestInterview.questions" :key="idx" class="rm-inset p-3.5 rounded-xl space-y-1 text-xs">
            <div class="flex items-center gap-2">
              <span class="px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 text-[10px] font-semibold">Q{{ idx + 1 }} · {{ q.category }}</span>
              <span class="font-bold rm-text">{{ q.question }}</span>
            </div>
            <div class="text-[11px] text-amber-300">{{ $t('教授看重點') }}: {{ q.professor_intent }}</div>
            <div class="text-[11px] text-emerald-300">{{ $t('高分回答架構') }}: {{ q.answer_framework }}</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import LocalModelSelect from '../components/LocalModelSelect.vue'
import { collectDroppedEntries } from '../utils/dropUpload'

const emit = defineEmits(['toast'])
const { t } = useI18n()

const subTab = ref('radar')
const stats = ref({})
const categories = ref([])
const programs = ref([])
const documents = ref([])
const bulletins = ref([])
const recentReviews = ref([])

// Radar state
const searchQuery = ref('')
const tierFilter = ref('all')
const statusFilter = ref('all')
const scanWithAi = ref(false)
const scanning = ref(false)
const radarAiDigest = ref('')
const showImportPanel = ref(false)
const brochureUrl = ref('')
const parsingUrl = ref(false)
const editForm = ref({
  id: '',
  university: '',
  department: '資訊工程學系碩士班',
  tier: '自訂',
  track: '考試二階書審口試',
  admission_url: '',
  phase2_start: '',
  phase2_deadline: '',
  interview_date: '',
  max_pdf_mb: 10,
  notes: '',
  tracked: true,
})

const tierOptions = ['頂大', '中字輩', '兩科與國立', '指標私立', '自訂']

const statusFilterOptions = [
  { id: 'all', label: '全部狀態' },
  { id: 'open', label: '🟢 報名中' },
  { id: 'urgent', label: '🔴 72h 緊急' },
  { id: 'tracked', label: '⭐ 我的志願' },
]

// Portfolio state
const uploadCategory = ref('')
const docCatFilter = ref('all')
const uploading = ref(false)
const isDragging = ref(false)
const selectedPackProgramId = ref('')
const activePack = ref(null)
const packDocIds = ref([])
const packIncludeCover = ref(true)
const packRecommendations = ref([])
const exportingPdf = ref(false)

// Advisor state
const selectedModel = ref('auto:deep')
const advisorProgramId = ref('')
const advisorTrackFocus = ref('系統架構 / 邊緣 AI / 資訊安全')
const advisorExtraContext = ref('')
const runningAi = ref('')
const latestReview = ref(null)
const latestInterview = ref(null)

const scoreDimensions = [
  { key: 'cs_fundamentals', label: '資工核心基礎' },
  { key: 'engineering_depth', label: '系統與程式實作深度' },
  { key: 'research_potential', label: '研究潛力與問題意識' },
  { key: 'school_fit', label: '目標校所契合度' },
  { key: 'readability', label: '結構與閱讀效率' },
  { key: 'differentiation', label: '差異化競爭亮點' },
]

const filteredPrograms = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return programs.value.filter((p) => {
    if (tierFilter.value !== 'all' && p.tier !== tierFilter.value) return false
    if (statusFilter.value === 'tracked' && !p.tracked) return false
    if (statusFilter.value === 'open' && !['open', 'urgent'].includes(p.status)) return false
    if (statusFilter.value === 'urgent' && p.status !== 'urgent') return false
    if (q) {
      const hay = `${p.university} ${p.department} ${p.track} ${(p.research_focus || []).join(' ')} ${p.notes}`.toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

const filteredDocuments = computed(() => {
  if (docCatFilter.value === 'all') return documents.value
  return documents.value.filter((d) => d.category === docCatFilter.value)
})

const packOrderedDocs = computed(() => {
  const map = Object.fromEntries(documents.value.map((d) => [d.id, d]))
  return packDocIds.value.map((id) => map[id]).filter(Boolean)
})

function docCountByCat(catId) {
  return documents.value.filter((d) => d.category === catId).length
}

function statusBadgeClass(st) {
  if (st === 'urgent') return 'bg-rose-500/20 text-rose-300 border border-rose-500/40'
  if (st === 'open') return 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
  if (st === 'upcoming') return 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
  if (st === 'closed') return 'bg-slate-500/20 text-slate-400 border border-slate-500/30'
  return 'bg-sky-500/15 text-sky-300 border border-sky-500/30'
}

async function fetchOverview() {
  try {
    const data = await apiFetch('/api/cs-grad/overview')
    stats.value = data.stats || {}
    categories.value = data.categories || []
    programs.value = data.programs || []
    documents.value = data.documents || []
    bulletins.value = data.bulletins || []
    recentReviews.value = data.recent_reviews || []
    if (!selectedPackProgramId.value && programs.value.length) {
      selectedPackProgramId.value = programs.value[0].id
      await loadSchoolPack()
    }
    if (!latestReview.value) {
      const rev = recentReviews.value.find((r) => r.kind === 'review')
      if (rev) latestReview.value = rev
    }
    if (!latestInterview.value) {
      const iv = recentReviews.value.find((r) => r.kind === 'interview')
      if (iv) latestInterview.value = iv
    }
  } catch (e) {
    emit('toast', e.message || t('載入資工碩班資料失敗'), 'error')
  }
}

async function runRadarScan() {
  scanning.value = true
  try {
    const res = await apiFetch('/api/cs-grad/programs/scan', {
      method: 'POST',
      body: JSON.stringify({ use_ai: scanWithAi.value, model: selectedModel.value }),
    })
    programs.value = res.programs || programs.value
    bulletins.value = res.bulletins || []
    radarAiDigest.value = res.ai_digest || ''
    await fetchOverview()
    emit('toast', `${t('掃描完成')} (${res.reachable}/${res.scanned_total})`, 'success')
  } catch (e) {
    emit('toast', e.message || t('掃描失敗'), 'error')
  } finally {
    scanning.value = false
  }
}

async function parseBrochureUrl() {
  if (!brochureUrl.value.trim()) return
  parsingUrl.value = true
  try {
    const res = await apiFetch('/api/cs-grad/programs/parse-url', {
      method: 'POST',
      body: JSON.stringify({ url: brochureUrl.value.trim(), model: selectedModel.value }),
    })
    const p = res.parsed || {}
    editForm.value = {
      ...editForm.value,
      university: p.university || editForm.value.university,
      department: p.department || editForm.value.department,
      track: p.track || editForm.value.track,
      admission_url: brochureUrl.value.trim(),
      phase2_start: p.phase2_start || '',
      phase2_deadline: p.phase2_deadline || '',
      interview_date: p.interview_date || '',
      max_pdf_mb: p.max_pdf_mb || 10,
      notes: p.notes || '',
    }
    emit('toast', t('簡章連結解析完成，請確認日期後儲存'), 'success')
  } catch (e) {
    emit('toast', e.message || t('簡章解析失敗'), 'error')
  } finally {
    parsingUrl.value = false
  }
}

function openEditProgram(prog) {
  editForm.value = {
    id: prog.id,
    university: prog.university,
    department: prog.department,
    tier: prog.tier,
    track: prog.track,
    admission_url: prog.admission_url,
    phase2_start: prog.phase2_start || '',
    phase2_deadline: prog.phase2_deadline || '',
    interview_date: prog.interview_date || '',
    max_pdf_mb: prog.max_pdf_mb || 10,
    notes: prog.notes || '',
    tracked: prog.tracked,
  }
  showImportPanel.value = true
}

function resetEditForm() {
  editForm.value = {
    id: '',
    university: '',
    department: '資訊工程學系碩士班',
    tier: '自訂',
    track: '考試二階書審口試',
    admission_url: '',
    phase2_start: '',
    phase2_deadline: '',
    interview_date: '',
    max_pdf_mb: 10,
    notes: '',
    tracked: true,
  }
  brochureUrl.value = ''
  showImportPanel.value = false
}

async function saveProgramForm() {
  try {
    await apiFetch('/api/cs-grad/programs', {
      method: 'POST',
      body: JSON.stringify(editForm.value),
    })
    resetEditForm()
    await fetchOverview()
    emit('toast', t('學校招生資訊已儲存'), 'success')
  } catch (e) {
    emit('toast', e.message || t('儲存失敗'), 'error')
  }
}

async function toggleTrack(prog) {
  try {
    await apiFetch('/api/cs-grad/programs', {
      method: 'POST',
      body: JSON.stringify({ id: prog.id, tracked: !prog.tracked }),
    })
    await fetchOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

function jumpToPack(programId) {
  selectedPackProgramId.value = programId
  subTab.value = 'portfolio'
  loadSchoolPack()
}

function jumpToAdvisor(programId) {
  advisorProgramId.value = programId
  subTab.value = 'advisor'
}

async function uploadFiles(files) {
  if (!files || !files.length) return
  uploading.value = true
  let okCnt = 0
  try {
    for (const file of files) {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('category', uploadCategory.value || '')
      await apiFetch('/api/cs-grad/documents/upload', { method: 'POST', body: fd })
      okCnt++
    }
    await fetchOverview()
    if (selectedPackProgramId.value) await loadSchoolPack()
    emit('toast', `${t('已上傳並分類')} ${okCnt}`, 'success')
  } catch (e) {
    emit('toast', e.message || t('上傳失敗'), 'error')
  } finally {
    uploading.value = false
  }
}

function onFilePick(ev) {
  const files = Array.from(ev.target?.files || [])
  ev.target.value = ''
  uploadFiles(files)
}

async function onDropFiles(ev) {
  isDragging.value = false
  const entries = await collectDroppedEntries(ev.dataTransfer)
  const files = entries.map((e) => e.file).filter(Boolean)
  await uploadFiles(files)
}

async function changeDocCategory(doc, newCat) {
  try {
    await apiFetch(`/api/cs-grad/documents/${doc.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ category: newCat }),
    })
    await fetchOverview()
    if (selectedPackProgramId.value) await loadSchoolPack()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function removeDoc(docId) {
  try {
    await apiFetch(`/api/cs-grad/documents/${docId}`, { method: 'DELETE' })
    await fetchOverview()
    if (selectedPackProgramId.value) await loadSchoolPack()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function loadSchoolPack() {
  if (!selectedPackProgramId.value) return
  try {
    const data = await apiFetch(`/api/cs-grad/packs/${selectedPackProgramId.value}`)
    activePack.value = data
    packDocIds.value = [...(data.doc_ids || [])]
    packIncludeCover.value = !!data.include_cover
    packRecommendations.value = JSON.parse(JSON.stringify(data.recommendations || []))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function saveSchoolPack() {
  if (!selectedPackProgramId.value) return
  try {
    const data = await apiFetch(`/api/cs-grad/packs/${selectedPackProgramId.value}`, {
      method: 'PUT',
      body: JSON.stringify({
        doc_ids: packDocIds.value,
        include_cover: packIncludeCover.value,
        recommendations: packRecommendations.value,
      }),
    })
    activePack.value = data
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function toggleDocInPack(docId) {
  if (packDocIds.value.includes(docId)) {
    packDocIds.value = packDocIds.value.filter((id) => id !== docId)
  } else {
    packDocIds.value = [...packDocIds.value, docId]
  }
  await saveSchoolPack()
}

async function movePackDoc(idx, delta) {
  const target = idx + delta
  if (target < 0 || target >= packDocIds.value.length) return
  const arr = [...packDocIds.value]
  const tmp = arr[idx]
  arr[idx] = arr[target]
  arr[target] = tmp
  packDocIds.value = arr
  await saveSchoolPack()
}

function addRecommendation() {
  packRecommendations.value.push({ professor: '', status: 'pending', due_date: '' })
}

async function removeRecommendation(idx) {
  packRecommendations.value.splice(idx, 1)
  await saveSchoolPack()
}

async function exportSchoolPdf() {
  if (!selectedPackProgramId.value || !packDocIds.value.length) return
  exportingPdf.value = true
  try {
    const resp = await fetch(`/api/cs-grad/packs/${selectedPackProgramId.value}/export-pdf`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ doc_ids: packDocIds.value, include_cover: packIncludeCover.value }),
    })
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}))
      throw new Error(err.detail || `HTTP ${resp.status}`)
    }
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `CSGrad_${selectedPackProgramId.value}.pdf`
    a.click()
    URL.revokeObjectURL(url)
    emit('toast', t('書審合併 PDF 已產生並開始下載'), 'success')
  } catch (e) {
    emit('toast', e.message || t('PDF 合併失敗'), 'error')
  } finally {
    exportingPdf.value = false
  }
}

async function runAiReview() {
  runningAi.value = 'review'
  try {
    const res = await apiFetch('/api/cs-grad/ai/review', {
      method: 'POST',
      body: JSON.stringify({
        program_id: advisorProgramId.value,
        track_focus: advisorTrackFocus.value,
        extra_context: advisorExtraContext.value,
        model: selectedModel.value,
      }),
    })
    latestReview.value = res.review
    emit('toast', t('本地 AI 審查委員診斷完成'), 'success')
  } catch (e) {
    emit('toast', e.message || t('AI 診斷失敗'), 'error')
  } finally {
    runningAi.value = ''
  }
}

async function runMockInterview() {
  runningAi.value = 'interview'
  try {
    const res = await apiFetch('/api/cs-grad/ai/mock-interview', {
      method: 'POST',
      body: JSON.stringify({
        program_id: advisorProgramId.value,
        track_focus: advisorTrackFocus.value,
        extra_context: advisorExtraContext.value,
        model: selectedModel.value,
      }),
    })
    latestInterview.value = res.interview
    emit('toast', t('二階口試 10 題深挖題庫生成完成'), 'success')
  } catch (e) {
    emit('toast', e.message || t('口試題庫生成失敗'), 'error')
  } finally {
    runningAi.value = ''
  }
}

function downloadAdviceMd() {
  const parts = []
  if (latestReview.value?.result_md) parts.push(latestReview.value.result_md)
  if (latestInterview.value?.result_md) parts.push(latestInterview.value.result_md)
  const blob = new Blob([parts.join('\n\n---\n\n')], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `CSGrad_AI_Advice_${new Date().toISOString().slice(0, 10)}.md`
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(fetchOverview)
</script>
