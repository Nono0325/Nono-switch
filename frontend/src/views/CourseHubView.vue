<template>
  <div class="space-y-5 relative"
    @dragenter.prevent="onDragEnter"
    @dragover.prevent="onDragOver"
    @dragleave.prevent="onDragLeave"
    @drop.prevent="onDropFiles">
    <!-- 全頁拖曳覆蓋提示層 -->
    <div v-if="isDragging"
      class="fixed inset-0 z-50 bg-indigo-950/80 backdrop-blur-sm border-4 border-dashed border-indigo-400 flex flex-col items-center justify-center gap-3 pointer-events-none">
      <div class="text-5xl">📂</div>
      <div class="text-xl font-bold text-white">{{ $t('放開滑鼠即可上傳整個資料夾或多個講義檔案') }}</div>
      <div class="text-xs text-indigo-200">{{ $t('自動保留資料夾科目分類並即時建立 .pptx / .pdf / .docx / .md / .ipynb 全文索引') }}</div>
    </div>

    <!-- 頂部：課程講義庫統計 + 一鍵掃描 + 上傳 -->
    <div class="bg-gradient-to-r from-indigo-950/60 via-rack-panel to-sky-950/50 border border-indigo-500/35 rounded-2xl p-5 space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div class="space-y-1">
          <div class="flex items-center gap-2 flex-wrap">
            <h2 class="text-lg font-bold text-white">{{ $t('🎓 課程 PPT / PDF / 講義智慧整理與 AI 秒查中樞') }}</h2>
            <span class="text-[11px] font-mono px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/40">
              NAS: Courses (AGX SSD)
            </span>
          </div>
          <p class="text-xs text-slate-300">
            {{ $t('自動逐頁解析 .pptx（含講者備忘錄）、.pdf、.docx、.md 與 .ipynb；支援毫秒級全文秒查、AI 三分鐘考前重點與跨講義 RAG 問答。') }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button @click="runAutoOrganize" :disabled="organizing || syncing"
            class="px-3 py-2 rounded-xl bg-emerald-600/25 hover:bg-emerald-600/40 border border-emerald-500/40 text-emerald-200 text-xs font-bold transition">
            {{ organizing ? $t('自動分類整理中...') : $t('✨ AI 自動分類整理') }}
          </button>
          <button @click="openLibDuplicates" :disabled="dupLoading"
            class="px-3 py-2 rounded-xl bg-amber-600/20 hover:bg-amber-600/35 border border-amber-500/40 text-amber-200 text-xs font-semibold transition">
            {{ dupLoading ? $t('掃描重複中...') : $t('🧹 檢查重複檔') }}
          </button>
          <button @click="syncCourses" :disabled="syncing"
            class="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition">
            {{ syncing ? $t('掃描解析中...') : $t('🔄 掃描 AGX 課程資料夾') }}
          </button>
          <button @click="folderInput?.click()" :disabled="uploading"
            class="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow transition">
            {{ $t('📂 選擇整個資料夾上傳') }}
          </button>
        </div>
      </div>

      <!-- 3 大統計指標 -->
      <div class="grid grid-cols-3 gap-3">
        <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
          <div class="text-[11px] text-slate-400">{{ $t('已整理科目數') }}</div>
          <div class="text-xl font-bold font-mono text-indigo-300">{{ overview.total_courses || 0 }}</div>
        </div>
        <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
          <div class="text-[11px] text-slate-400">{{ $t('已索引講義檔案') }}</div>
          <div class="text-xl font-bold font-mono text-sky-300">{{ overview.total_docs || 0 }}</div>
        </div>
        <div class="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
          <div class="text-[11px] text-slate-400">{{ $t('可秒查投影片 / 總頁數') }}</div>
          <div class="text-xl font-bold font-mono text-emerald-300">{{ overview.total_pages || 0 }}</div>
        </div>
      </div>

      <!-- 拖曳資料夾／檔案上傳區（隨時可直接拖入，也可點擊選擇檔案或整個資料夾） -->
      <div class="p-4 rounded-xl bg-slate-950/75 border-2 border-dashed transition space-y-3"
        :class="isDragging ? 'border-indigo-400 bg-indigo-950/40' : 'border-indigo-500/35 hover:border-indigo-400/60'">
        <div class="flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div class="flex items-center gap-3 min-w-0">
            <span class="text-2xl shrink-0">📥</span>
            <div class="min-w-0">
              <div class="text-xs font-bold text-white">{{ $t('直接將「整個課程資料夾」或「多個 PPT / PDF 檔案」拖曳到此處即可自動上傳與秒建索引') }}</div>
              <div class="text-[11px] text-slate-400">
                {{ $t('拖入資料夾會自動以資料夾名稱作為科目分類並保留巢狀子目錄（支援 .pptx / .pdf / .docx / .md / .txt / .ipynb）') }}
              </div>
            </div>
          </div>
          <div class="flex flex-wrap items-center gap-2 shrink-0">
            <label class="flex items-center gap-1.5 text-[11px] text-emerald-300 cursor-pointer px-2 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/30">
              <input type="checkbox" v-model="autoClassifyOnUpload" class="accent-emerald-500 w-3.5 h-3.5" />
              <span>{{ $t('✨ 自動分類科目') }}</span>
            </label>
            <input v-model="uploadCourse" list="course-name-list" :placeholder="$t('指定科目名稱（留空自動分類）')"
              class="w-48 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white" />
            <datalist id="course-name-list">
              <option v-for="c in (overview.courses || [])" :key="c.name" :value="c.name" />
            </datalist>
            <input ref="fileInput" type="file" multiple accept=".pptx,.pdf,.docx,.md,.txt,.csv,.py,.ipynb" @change="onFilesPicked" class="hidden" />
            <input ref="folderInput" type="file" webkitdirectory directory multiple @change="onFolderPicked" class="hidden" />
            <button @click="fileInput?.click()" :disabled="uploading"
              class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-100 text-xs font-semibold">
              {{ $t('📄 選擇檔案') }}
            </button>
            <button @click="folderInput?.click()" :disabled="uploading"
              class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold">
              {{ $t('📂 選擇資料夾') }}
            </button>
          </div>
        </div>

        <!-- 上傳進度條與預估時間 -->
        <div v-if="uploading" class="p-3 rounded-xl bg-slate-900/90 border border-indigo-500/40 space-y-2 text-xs">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="font-mono text-indigo-200 truncate">
              {{ $t('正在上傳並索引 ({cur}/{tot})：{name}', { cur: uploadProgress.cur, tot: uploadProgress.tot, name: uploadProgress.currentName }) }}
            </span>
            <div class="flex items-center gap-3 shrink-0 font-mono text-[11px]">
              <span class="text-sky-300">{{ uploadProgress.pct }}%</span>
              <span class="text-amber-300">{{ $t('預估剩餘：{eta}', { eta: uploadProgress.etaLabel }) }}</span>
              <button @click="cancelUpload" class="px-2 py-0.5 rounded bg-rose-600/30 hover:bg-rose-600/50 text-rose-200">
                {{ $t('取消') }}
              </button>
            </div>
          </div>
          <div class="w-full h-2 rounded-full bg-slate-800 overflow-hidden">
            <div class="h-full bg-gradient-to-r from-indigo-500 to-emerald-400 transition-all duration-200" :style="{ width: uploadProgress.pct + '%' }"></div>
          </div>
        </div>
      </div>
    </div>

    <!-- 核心搜尋列：毫秒級頁級全文秒查 -->
    <div class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-3.5">
      <div class="flex flex-col sm:flex-row gap-2.5">
        <input v-model="searchQuery" @keyup.enter="runSearch"
          :placeholder="$t('輸入任何關鍵字秒查講義頁碼（例如：Deadlock、梯度下降、期中考、TCP 擁塞控制）...')"
          class="flex-1 bg-slate-950 border border-slate-700 focus:border-indigo-400 rounded-xl px-4 py-2.5 text-sm text-white outline-none" />
        <select v-model="filterCourse" @change="searchQuery && runSearch()"
          class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200">
          <option value="">{{ $t('全部科目') }}</option>
          <option v-for="c in (overview.courses || [])" :key="c.name" :value="c.name">{{ c.name }} ({{ c.doc_count }})</option>
        </select>
        <select v-model="filterExt" @change="searchQuery && runSearch()"
          class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200">
          <option value="">{{ $t('全部格式') }}</option>
          <option value=".pptx">PPTX</option>
          <option value=".pdf">PDF</option>
          <option value=".docx">DOCX</option>
          <option value=".md">Markdown</option>
          <option value=".ipynb">Jupyter</option>
        </select>
        <button @click="runSearch" :disabled="searching"
          class="px-5 py-2.5 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold shrink-0">
          {{ searching ? $t('搜尋中...') : $t('🔍 全文秒查') }}
        </button>
      </div>

      <!-- 搜尋命中結果 -->
      <div v-if="searchResult" class="space-y-2.5 pt-2 border-t border-slate-800">
        <div class="flex items-center justify-between text-xs text-slate-400">
          <span>{{ $t('命中 {n} 筆相關頁面（耗時 {ms} ms）', { n: searchResult.total, ms: searchResult.took_ms }) }}</span>
          <button @click="searchResult = null; searchQuery = ''" class="text-slate-400 hover:text-white">{{ $t('清除搜尋結果') }}</button>
        </div>
        <div v-if="!searchResult.hits.length" class="text-xs text-slate-500 py-4 text-center">
          {{ $t('找不到符合條件的頁面，請嘗試縮短關鍵字或切換「全部科目」。') }}
        </div>
        <div v-else class="space-y-2 max-h-96 overflow-y-auto">
          <div v-for="(h, idx) in searchResult.hits" :key="h.doc_id + '-' + h.page_num + '-' + idx"
            class="p-3.5 rounded-xl bg-slate-900/90 border border-slate-800 hover:border-indigo-500/50 transition space-y-1.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2 flex-wrap text-xs">
                <span class="px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-semibold">{{ h.course_name }}</span>
                <span class="font-bold text-white">{{ h.filename }}</span>
                <span class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 font-mono font-bold">{{ $t('第 {p} 頁', { p: h.page_num }) }}</span>
              </div>
              <div class="flex items-center gap-1.5 text-[11px]">
                <button @click="openQuickPreview(h.doc_id, h.page_num)"
                  class="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-semibold">
                  {{ $t('👁️ 快速瀏覽') }}
                </button>
                <button @click="openDoc(h.doc_id, h.page_num)"
                  class="px-2.5 py-1 rounded-lg bg-sky-600/25 hover:bg-sky-600/40 text-sky-300 border border-sky-500/30">
                  {{ $t('📖 查看該頁') }}
                </button>
                <a :href="`/api/v80/courses/docs/${encodeURIComponent(h.doc_id)}/download`"
                  class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700">
                  {{ $t('⬇ 下載原檔') }}
                </a>
              </div>
            </div>
            <p class="text-xs text-slate-300 leading-relaxed">{{ h.snippet }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- 主分頁：課程講義庫 vs 跨講義 AI 考前問答 -->
    <div class="flex items-center gap-2">
      <button @click="mode = 'library'" class="px-4 py-2 rounded-xl text-xs font-bold border transition"
        :class="mode === 'library' ? 'bg-indigo-600 text-white border-indigo-400' : 'bg-rack-panel text-slate-300 border-rack-border'">
        {{ $t('📚 課程檔案庫與 AI 重點筆記') }}
      </button>
      <button @click="mode = 'rag'" class="px-4 py-2 rounded-xl text-xs font-bold border transition"
        :class="mode === 'rag' ? 'bg-indigo-600 text-white border-indigo-400' : 'bg-rack-panel text-slate-300 border-rack-border'">
        {{ $t('🤖 跨講義 AI 考前問答 (Course RAG)') }}
      </button>
    </div>

    <!-- 分頁 A：課程檔案庫 + 投影片閱讀器 + AI 重點筆記 -->
    <div v-if="mode === 'library'" class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div class="lg:col-span-5 bg-rack-panel border border-rack-border rounded-2xl p-4 space-y-3">
        <div class="flex flex-wrap gap-1.5">
          <button @click="selectedCourse = ''" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border"
            :class="selectedCourse === '' ? 'bg-sky-600 text-white border-sky-400' : 'bg-slate-900 text-slate-300 border-slate-700'">
            {{ $t('全部科目') }} ({{ overview.total_docs || 0 }})
          </button>
          <button v-for="c in (overview.courses || [])" :key="c.name" @click="selectedCourse = c.name"
            class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border"
            :class="selectedCourse === c.name ? 'bg-sky-600 text-white border-sky-400' : 'bg-slate-900 text-slate-300 border-slate-700'">
            {{ c.name }} ({{ c.doc_count }})
          </button>
        </div>

        <div v-if="!filteredDocs.length" class="text-xs text-slate-400 py-10 text-center space-y-2">
          <div>{{ $t('尚未有任何課程講義檔案。') }}</div>
          <div>{{ $t('點擊上方「📤 上傳課程 PPT / PDF」或從 nas.nono.me.uk 上傳至 Courses 共享資料夾後點「掃描」即可！') }}</div>
        </div>

        <div v-else class="space-y-2 max-h-[540px] overflow-y-auto pr-1">
          <div v-for="d in filteredDocs" :key="d.id" @click="openDoc(d.id, 1)"
            class="p-3 rounded-xl border cursor-pointer transition space-y-1.5"
            :class="activeDoc?.id === d.id ? 'bg-indigo-950/50 border-indigo-400' : 'bg-slate-900/70 border-slate-800 hover:border-slate-600'">
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0">
                <div class="text-xs font-bold text-white truncate">{{ d.filename }}</div>
                <div class="text-[11px] text-slate-400 font-mono">
                  {{ d.course_name }} · {{ d.ext.toUpperCase().replace('.', '') }} · {{ $t('{n} 頁', { n: d.page_count }) }} · {{ fmtSize(d.size_bytes) }}
                </div>
              </div>
              <div class="flex items-center gap-1 shrink-0">
                <button @click.stop="openQuickPreview(d.id, 1)" :title="$t('👁️ 快速瀏覽')"
                  class="text-[10px] px-2 py-0.5 rounded bg-indigo-600/30 hover:bg-indigo-600 text-indigo-200 border border-indigo-500/40 font-semibold">
                  {{ $t('👁️ 預覽') }}
                </button>
                <span v-if="d.has_ai_summary" class="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                  ✨ AI
                </span>
              </div>
            </div>
            <div v-if="(d.tags || []).length" class="flex flex-wrap gap-1">
              <span v-for="tg in d.tags" :key="tg" class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-sky-300">#{{ tg }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- 右側：講義詳情 / 逐頁內容 / AI 重點筆記 -->
      <div class="lg:col-span-7 bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
        <div v-if="!activeDoc" class="py-16 text-center text-xs text-slate-400">
          {{ $t('請從左側點選一份課程 PPT 或 PDF，即可檢視逐頁解析文字或一鍵生成 AI 考前重點與模擬考題。') }}
        </div>

        <template v-else>
          <div class="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-3">
            <div class="space-y-1 min-w-0">
              <div class="text-sm font-bold text-white break-all">{{ activeDoc.filename }}</div>
              <div class="text-[11px] text-slate-400 font-mono">
                {{ activeDoc.course_name }} · {{ $t('共 {n} 頁', { n: activeDoc.page_count }) }} · {{ fmtSize(activeDoc.size_bytes) }}
              </div>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <LocalModelSelect v-model="selectedAiModel" :compact="true" />
              <button @click="openQuickPreview(activeDoc.id, focusPage)"
                class="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold">
                {{ $t('👁️ 快速瀏覽') }}
              </button>
              <button @click="generateAiNotes" :disabled="aiBusy"
                class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold">
                {{ aiBusy ? $t('AI 整理中...') : $t('✨ 一鍵生成 AI 重點與考題') }}
              </button>
              <a :href="`/api/v80/courses/docs/${encodeURIComponent(activeDoc.id)}/download`"
                class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs">
                {{ $t('⬇ 下載原檔') }}
              </a>
              <button @click="removeDoc(activeDoc.id)" class="px-2.5 py-1.5 rounded-lg bg-rose-600/20 hover:bg-rose-600/40 text-rose-300 text-xs">
                {{ $t('移除索引') }}
              </button>
            </div>
          </div>

          <!-- 快速改科目分類並實體搬移資料夾 -->
          <div class="flex flex-wrap items-center gap-2 text-xs bg-slate-900/70 border border-slate-800 rounded-xl px-3 py-2">
            <span class="text-slate-400">{{ $t('📂 所屬科目：') }}</span>
            <input v-model="moveCourseInput" list="course-name-list"
              class="w-40 bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1 text-xs text-white" />
            <button @click="moveActiveDocCourse" :disabled="!moveCourseInput.trim() || moveCourseInput.trim() === activeDoc.course_name"
              class="px-2.5 py-1 rounded-lg bg-emerald-600/30 hover:bg-emerald-600/50 disabled:opacity-40 text-emerald-200 border border-emerald-500/40 font-semibold">
              {{ $t('套用並搬移檔案') }}
            </button>
          </div>

          <!-- 切換：AI 考前筆記 vs 逐頁原文 -->
          <div class="flex items-center gap-2 text-xs">
            <button @click="docSubTab = 'pages'" class="px-3 py-1 rounded-lg font-semibold"
              :class="docSubTab === 'pages' ? 'bg-sky-600 text-white' : 'bg-slate-900 text-slate-400'">
              {{ $t('📄 逐頁投影片 / 原文 ({n})', { n: (activeDoc.pages || []).length }) }}
            </button>
            <button @click="docSubTab = 'ai'" class="px-3 py-1 rounded-lg font-semibold"
              :class="docSubTab === 'ai' ? 'bg-emerald-600 text-white' : 'bg-slate-900 text-slate-400'">
              {{ $t('✨ AI 考前重點與模擬題') }}
            </button>
          </div>

          <div v-if="docSubTab === 'ai'" class="p-4 rounded-xl bg-slate-950/80 border border-slate-800 max-h-[460px] overflow-y-auto">
            <pre v-if="activeDoc.ai_summary_md" class="whitespace-pre-wrap text-xs text-slate-200 font-sans leading-relaxed">{{ activeDoc.ai_summary_md }}</pre>
            <div v-else class="text-xs text-slate-400 py-8 text-center">
              {{ $t('尚未生成 AI 重點筆記，請點擊右上角「✨ 一鍵生成 AI 重點與考題」，系統將由機櫃本地 Ollama 模型為您製作重點大綱、公式表與 5 題模擬考。') }}
            </div>
          </div>

          <div v-else class="space-y-2.5 max-h-[460px] overflow-y-auto pr-1">
            <div v-for="p in (activeDoc.pages || [])" :key="p.page_num"
              :id="'course-page-' + p.page_num"
              class="p-3.5 rounded-xl border space-y-1.5"
              :class="focusPage === p.page_num ? 'bg-amber-950/35 border-amber-400/60' : 'bg-slate-950/70 border-slate-800'">
              <div class="flex items-center justify-between text-xs">
                <span class="font-bold text-amber-300 font-mono">{{ $t('第 {p} 頁', { p: p.page_num }) }}</span>
                <span class="text-slate-300 font-semibold truncate max-w-[75%]">{{ p.page_title }}</span>
              </div>
              <p class="text-xs text-slate-300 whitespace-pre-wrap leading-relaxed">{{ p.content || $t('（本頁無可擷取文字）') }}</p>
              <div v-if="p.notes" class="p-2 rounded bg-indigo-950/40 border border-indigo-500/30 text-[11px] text-indigo-200">
                <strong>{{ $t('講者備忘錄：') }}</strong>{{ p.notes }}
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- 分頁 B：跨講義 AI 考前問答 (Course RAG) -->
    <div v-else class="bg-rack-panel border border-rack-border rounded-2xl p-5 space-y-4">
      <div class="space-y-1">
        <h3 class="text-sm font-bold text-white">{{ $t('🤖 跨講義 AI 考前問答（嚴格標註來源頁碼，絕不胡謅）') }}</h3>
        <p class="text-xs text-slate-400">{{ $t('自動從您上傳的課程 PPT/PDF 中檢索最相關頁面，交由本地 AGX / RTX 4070 Ollama 統整回答並附頁碼出處。') }}</p>
      </div>
      <div class="flex flex-col sm:flex-row gap-2.5">
        <select v-model="ragCourse" class="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200">
          <option value="">{{ $t('全部課程講義') }}</option>
          <option v-for="c in (overview.courses || [])" :key="c.name" :value="c.name">{{ c.name }}</option>
        </select>
        <LocalModelSelect v-model="selectedAiModel" />
        <input v-model="ragQuestion" @keyup.enter="askRag"
          :placeholder="$t('輸入想複習的問題，例如：請比較 Deadlock 的四個必要條件與銀行家演算法，並標註講義頁碼...')"
          class="flex-1 bg-slate-950 border border-slate-700 focus:border-indigo-400 rounded-xl px-4 py-2.5 text-sm text-white outline-none" />
        <button @click="askRag" :disabled="ragBusy || !ragQuestion.trim()"
          class="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white text-xs font-bold shrink-0">
          {{ ragBusy ? $t('AI 檢索推論中...') : $t('🚀 提問') }}
        </button>
      </div>

      <div v-if="ragResult" class="space-y-3 pt-2 border-t border-slate-800">
        <div class="p-4 rounded-xl bg-slate-950/80 border border-indigo-500/40 space-y-2">
          <div class="flex items-center justify-between text-[11px] font-mono text-indigo-300">
            <span>{{ $t('AI 講義助教回答') }} ({{ ragResult.course_name }})</span>
            <span>Model: {{ ragResult.model }}</span>
          </div>
          <pre class="whitespace-pre-wrap text-xs text-slate-100 font-sans leading-relaxed">{{ ragResult.answer }}</pre>
        </div>

        <div class="space-y-1.5">
          <div class="text-xs font-semibold text-slate-400">{{ $t('📎 引用之講義原文頁碼（點擊直接跳轉原文）') }}</div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2">
            <div v-for="cit in (ragResult.citations || [])" :key="cit.index"
              @click="mode = 'library'; openDoc(cit.doc_id, cit.page_num)"
              class="p-3 rounded-xl bg-slate-900 border border-slate-800 hover:border-amber-400/50 cursor-pointer space-y-1 text-xs">
              <div class="flex items-center justify-between gap-2">
                <span class="font-bold text-amber-300 truncate">[{{ cit.index }}] {{ cit.filename }}</span>
                <span class="font-mono text-[11px] text-sky-300 shrink-0">{{ $t('第 {p} 頁', { p: cit.page_num }) }}</span>
              </div>
              <p class="text-[11px] text-slate-400 line-clamp-2">{{ cit.excerpt }}</p>
            </div>
          </div>
        </div>
      </div>
    </div>
    <!-- ⚠️ 上傳重複檔案互動決策視窗 -->
    <div v-if="conflictModalOpen" class="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
      <div class="w-full max-w-3xl bg-rack-panel border border-amber-500/50 rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[85vh]">
        <div class="px-5 py-4 border-b border-rack-border flex items-center justify-between gap-2 bg-amber-950/30">
          <div>
            <h3 class="text-sm font-bold text-amber-300">{{ $t('⚠️ 發現 {n} 個重複講義，請選擇處理方式', { n: conflictItems.length }) }}</h3>
            <p class="text-[11px] text-slate-400 mt-0.5">{{ $t('可針對單一檔案選擇取代、保留兩者改名、略過或改存其他科目，或點擊下方一鍵全部套用。') }}</p>
          </div>
          <button @click="cancelConflictModal" class="text-slate-400 hover:text-white text-sm">✕</button>
        </div>

        <div class="px-5 py-2.5 border-b border-rack-border flex flex-wrap items-center gap-2 text-xs bg-slate-950/60">
          <span class="text-slate-400">{{ $t('全部套用：') }}</span>
          <button @click="applyAllConflicts('overwrite')" class="px-2.5 py-1 rounded-lg bg-amber-600/25 hover:bg-amber-600/45 text-amber-200 border border-amber-500/40 font-semibold">
            {{ $t('🔄 全部取代舊檔') }}
          </button>
          <button @click="applyAllConflicts('keep_both')" class="px-2.5 py-1 rounded-lg bg-sky-600/25 hover:bg-sky-600/45 text-sky-200 border border-sky-500/40 font-semibold">
            {{ $t('📑 全部保留並改名') }}
          </button>
          <button @click="applyAllConflicts('skip')" class="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 font-semibold">
            {{ $t('⏭️ 全部略過') }}
          </button>
        </div>

        <div class="flex-1 overflow-y-auto p-4 space-y-2.5 text-xs">
          <div v-for="cf in conflictItems" :key="cf.client_id"
            class="p-3.5 rounded-xl bg-slate-900/90 border border-slate-800 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                <span class="text-[10px] font-bold px-2 py-0.5 rounded-full shrink-0"
                  :class="cf.match_type === 'exact_content' ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40' : 'bg-amber-500/20 text-amber-300 border border-amber-500/40'">
                  {{ cf.match_type === 'exact_content' ? $t('內容完全相同 (SHA-256)') : $t('檔名重複 (可能為新版)') }}
                </span>
                <span class="font-bold text-white truncate">{{ cf.incoming.filename }}</span>
              </div>
              <span class="font-mono text-[11px] text-slate-400">
                {{ $t('新檔 {sz1} · 舊檔 {sz2}', { sz1: fmtSize(cf.incoming.size_bytes), sz2: fmtSize(cf.existing.size_bytes) }) }}
              </span>
            </div>
            <div class="text-[11px] text-slate-400 font-mono">
              {{ $t('庫內既有：') }} {{ cf.existing.course_name }} / {{ cf.existing.filename }} ({{ $t('{n} 頁', { n: cf.existing.page_count }) }})
            </div>
            <div class="flex flex-wrap items-center gap-2 pt-1">
              <select v-model="cf.decision" class="bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white">
                <option value="overwrite">{{ $t('🔄 取代舊檔') }}</option>
                <option value="keep_both">{{ $t('📑 保留兩者（自動改名）') }}</option>
                <option value="skip">{{ $t('⏭️ 略過不上傳') }}</option>
                <option value="change_course">{{ $t('📂 改存到其他科目') }}</option>
              </select>
              <input v-if="cf.decision === 'change_course'" v-model="cf.altCourse" list="course-name-list"
                :placeholder="$t('輸入新的科目名稱...')"
                class="w-48 bg-slate-950 border border-indigo-500/50 rounded-lg px-2.5 py-1.5 text-xs text-white" />
            </div>
          </div>
        </div>

        <div class="px-5 py-3 border-t border-rack-border flex items-center justify-end gap-2 bg-rack-dark/60">
          <button @click="cancelConflictModal" class="px-3.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs">
            {{ $t('取消整批上傳') }}
          </button>
          <button @click="confirmConflictUpload" class="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold">
            {{ $t('✅ 確認並開始上傳') }}
          </button>
        </div>
      </div>
    </div>

    <!-- 🧹 庫內重複檔案清理視窗 -->
    <div v-if="libDupModalOpen" @click.self="libDupModalOpen = false"
      class="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
      <div class="w-full max-w-3xl bg-rack-panel border border-rack-border rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[82vh]">
        <div class="px-5 py-4 border-b border-rack-border flex items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-bold rm-text">{{ $t('🧹 課程庫重複檔案檢查 ({n} 組重複)', { n: libDupGroups.length }) }}</h3>
            <p class="text-[11px] rm-text-muted">{{ $t('自動比對內容 SHA-256 指紋與相同檔名，可快速預覽並清理多餘重複複本。') }}</p>
          </div>
          <button @click="libDupModalOpen = false" class="rm-text-muted hover:rm-text">✕</button>
        </div>
        <div class="flex-1 overflow-y-auto p-4 space-y-3 text-xs">
          <div v-if="!libDupGroups.length" class="py-12 text-center text-emerald-400 font-semibold">
            {{ $t('🎉 太棒了！您的課程庫非常整齊，目前沒有任何重複講義。') }}
          </div>
          <div v-for="(g, gi) in libDupGroups" :key="g.key + gi" class="p-3.5 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2">
            <div class="flex items-center gap-2">
              <span class="text-[10px] font-bold px-2 py-0.5 rounded-full"
                :class="g.kind === 'exact_content' ? 'bg-rose-500/20 text-rose-300' : 'bg-amber-500/20 text-amber-300'">
                {{ g.kind === 'exact_content' ? $t('內容 100% 相同') : $t('檔名重複') }}
              </span>
              <span class="font-mono text-[11px] text-slate-400">{{ $t('共 {n} 份', { n: g.count }) }}</span>
            </div>
            <div v-for="d in g.docs" :key="d.id" class="flex flex-wrap items-center justify-between gap-2 p-2 rounded-lg bg-slate-950/70 border border-slate-800">
              <div class="min-w-0 font-mono">
                <span class="text-indigo-300">{{ d.course_name }}</span> / <span class="text-white">{{ d.filename }}</span>
                <span class="text-slate-400 ml-2">{{ fmtSize(d.size_bytes) }} · {{ $t('{n} 頁', { n: d.page_count }) }}</span>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <button @click="openQuickPreview(d.id, 1)" class="px-2 py-1 rounded bg-indigo-600/30 text-indigo-200 text-[11px]">{{ $t('👁️ 預覽') }}</button>
                <button @click="deleteDuplicateDoc(d.id)" class="px-2 py-1 rounded bg-rose-600/30 hover:bg-rose-600 text-rose-200 text-[11px]">{{ $t('🗑️ 刪除此重複檔') }}</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 👁️ 投影片／PDF 快速瀏覽彈窗 -->
    <CourseQuickPreviewModal
      :open="previewOpen"
      :doc="previewDoc"
      :initial-page="previewPage"
      @close="previewOpen = false"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, nextTick } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import { collectDroppedEntries, collectInputEntries, formatDuration } from '../utils/dropUpload'
import CourseQuickPreviewModal from '../components/CourseQuickPreviewModal.vue'
import LocalModelSelect from '../components/LocalModelSelect.vue'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const SUPPORTED_EXTS = new Set(['.pptx', '.pdf', '.docx', '.md', '.txt', '.csv', '.py', '.ipynb'])

const overview = ref({ courses: [], docs: [] })
const syncing = ref(false)
const organizing = ref(false)
const dupLoading = ref(false)
const uploadCourse = ref('')
const autoClassifyOnUpload = ref(true)
const uploading = ref(false)
const uploadCancelled = ref(false)
const isDragging = ref(false)
let dragDepth = 0
const uploadProgress = reactive({ cur: 0, tot: 0, pct: 0, currentName: '', etaLabel: '--' })
const fileInput = ref(null)
const folderInput = ref(null)

// 重複預檢決策與庫內重複清理
const conflictModalOpen = ref(false)
const conflictItems = ref([])
let pendingUploadPlan = null
const libDupModalOpen = ref(false)
const libDupGroups = ref([])

// 快速瀏覽彈窗 & 手動搬移科目
const previewOpen = ref(false)
const previewDoc = ref(null)
const previewPage = ref(1)
const moveCourseInput = ref('')

const searchQuery = ref('')
const filterCourse = ref('')
const filterExt = ref('')
const searching = ref(false)
const searchResult = ref(null)

const mode = ref('library')
const selectedCourse = ref('')
const activeDoc = ref(null)
const focusPage = ref(1)
const docSubTab = ref('pages')
const aiBusy = ref(false)
const selectedAiModel = ref('')

const ragCourse = ref('')
const ragQuestion = ref('')
const ragBusy = ref(false)
const ragResult = ref(null)

const filteredDocs = computed(() => {
  const docs = overview.value?.docs || []
  if (!selectedCourse.value) return docs
  return docs.filter(d => d.course_name === selectedCourse.value)
})

function fmtSize(b) {
  const n = Number(b || 0)
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(2)} MB`
}

async function loadOverview() {
  try {
    overview.value = await apiFetch('/api/v80/courses/overview')
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function syncCourses() {
  syncing.value = true
  try {
    const res = await apiFetch('/api/v80/courses/sync', { method: 'POST' })
    emit('toast', t('課程庫掃描完成：新增/更新 {idx} 份，跳過未變更 {skip} 份', { idx: res.indexed || 0, skip: res.skipped || 0 }))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    syncing.value = false
  }
}

function filterLectureEntries(entries) {
  const valid = []
  let skipped = 0
  for (const item of entries) {
    const name = (item.file?.name || '').trim()
    if (!name || name.startsWith('.') || name.startsWith('~$')) {
      skipped += 1
      continue
    }
    const dot = name.lastIndexOf('.')
    const ext = dot >= 0 ? name.slice(dot).toLowerCase() : ''
    if (!SUPPORTED_EXTS.has(ext)) {
      skipped += 1
      continue
    }
    valid.push(item)
  }
  return { valid, skipped }
}

function onDragEnter() {
  dragDepth += 1
  isDragging.value = true
}

function onDragOver() {
  isDragging.value = true
}

function onDragLeave() {
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) isDragging.value = false
}

async function onDropFiles(ev) {
  dragDepth = 0
  isDragging.value = false
  if (uploading.value) return
  const entries = await collectDroppedEntries(ev.dataTransfer)
  await uploadCourseEntries(entries)
}

async function onFilesPicked(ev) {
  const entries = collectInputEntries(ev.target.files)
  if (fileInput.value) fileInput.value.value = ''
  await uploadCourseEntries(entries)
}

async function onFolderPicked(ev) {
  const entries = collectInputEntries(ev.target.files)
  if (folderInput.value) folderInput.value.value = ''
  await uploadCourseEntries(entries)
}

function cancelUpload() {
  uploadCancelled.value = true
}

async function computeSha256Prefix(file) {
  try {
    if (!file || file.size > 64 * 1024 * 1024 || !crypto?.subtle) return ''
    const buf = await file.arrayBuffer()
    const hashBuf = await crypto.subtle.digest('SHA-256', buf)
    return Array.from(new Uint8Array(hashBuf)).map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 16)
  } catch {
    return ''
  }
}

async function uploadCourseEntries(rawEntries) {
  const { valid, skipped } = filterLectureEntries(rawEntries || [])
  if (!valid.length) {
    emit('toast', t('未偵測到支援的講義格式（支援 .pptx / .pdf / .docx / .md / .txt / .ipynb）'), 'error')
    return
  }

  // 1. 解析每個檔案的目標科目與 SHA-256 指紋，先做重複預檢
  const prepared = []
  for (let i = 0; i < valid.length; i += 1) {
    const item = valid[i]
    const relParts = (item.relPath || item.file.name).replace(/\\/g, '/').split('/').filter(Boolean)
    let courseName = uploadCourse.value.trim()
    let subPath = ''
    if (relParts.length >= 2) {
      if (!courseName) courseName = relParts[0]
      if (relParts.length > 2) subPath = relParts.slice(1, -1).join('/')
    } else if (!courseName) {
      courseName = '未分類課程'
    }
    const sha256 = await computeSha256Prefix(item.file)
    prepared.push({
      client_id: String(i),
      file: item.file,
      relPath: item.relPath || item.file.name,
      course_name: courseName,
      rel_subpath: subPath,
      filename: item.file.name,
      size_bytes: item.file.size || 0,
      sha256,
      conflict_action: 'overwrite',
    })
  }

  try {
    const chk = await apiFetch('/api/v80/courses/check-duplicates', {
      method: 'POST',
      body: {
        items: prepared.map(p => ({
          client_id: p.client_id,
          course_name: p.course_name,
          rel_subpath: p.rel_subpath,
          filename: p.filename,
          size_bytes: p.size_bytes,
          sha256: p.sha256,
        }))
      }
    })
    if (chk && chk.conflict_count > 0) {
      pendingUploadPlan = { prepared, skipped }
      conflictItems.value = chk.conflicts.map(c => ({
        ...c,
        decision: c.match_type === 'exact_content' ? 'skip' : 'overwrite',
        altCourse: ''
      }))
      conflictModalOpen.value = true
      return
    }
  } catch {
    // 若預檢異常則維持正常上傳流程
  }

  await executeUploadPlan(prepared, skipped)
}

function applyAllConflicts(decision) {
  for (const cf of conflictItems.value) {
    cf.decision = decision
  }
}

function cancelConflictModal() {
  conflictModalOpen.value = false
  conflictItems.value = []
  pendingUploadPlan = null
}

async function confirmConflictUpload() {
  if (!pendingUploadPlan) return
  const plan = pendingUploadPlan
  const byId = Object.fromEntries(conflictItems.value.map(c => [c.client_id, c]))
  for (const p of plan.prepared) {
    const cf = byId[p.client_id]
    if (!cf) continue
    if (cf.decision === 'change_course' && cf.altCourse.trim()) {
      p.course_name = cf.altCourse.trim()
      p.conflict_action = 'keep_both'
    } else {
      p.conflict_action = cf.decision || 'overwrite'
    }
  }
  conflictModalOpen.value = false
  conflictItems.value = []
  pendingUploadPlan = null
  await executeUploadPlan(plan.prepared, plan.skipped)
}

async function executeUploadPlan(prepared, skipped = 0) {
  uploading.value = true
  uploadCancelled.value = false
  uploadProgress.cur = 0
  uploadProgress.tot = prepared.length
  uploadProgress.pct = 0
  uploadProgress.etaLabel = '--'
  const totalBytes = prepared.reduce((acc, it) => acc + (it.size_bytes || 0), 0)
  let doneBytes = 0
  const startTs = performance.now()
  let okCount = 0
  let skipDupCount = 0
  let failCount = 0

  try {
    for (const item of prepared) {
      if (uploadCancelled.value) break
      uploadProgress.cur += 1
      uploadProgress.currentName = item.relPath

      if (item.conflict_action === 'skip') {
        skipDupCount += 1
      } else {
        const fd = new FormData()
        fd.append('course_name', item.course_name)
        fd.append('rel_subpath', item.rel_subpath)
        fd.append('conflict_action', item.conflict_action || 'overwrite')
        fd.append('auto_classify', autoClassifyOnUpload.value ? 'true' : 'false')
        fd.append('file', item.file)

        try {
          const resp = await fetch('/api/v80/courses/upload', { method: 'POST', body: fd, credentials: 'same-origin' })
          if (!resp.ok) {
            failCount += 1
          } else {
            const data = await resp.json().catch(() => ({}))
            if (data.status === 'skipped') skipDupCount += 1
            else okCount += 1
          }
        } catch {
          failCount += 1
        }
      }

      doneBytes += item.size_bytes || 0
      const elapsed = Math.max(0.2, (performance.now() - startTs) / 1000)
      const frac = totalBytes > 0 ? doneBytes / totalBytes : uploadProgress.cur / uploadProgress.tot
      uploadProgress.pct = Math.min(100, Math.round(frac * 100))
      if (frac > 0.02 && uploadProgress.cur < uploadProgress.tot) {
        uploadProgress.etaLabel = formatDuration((elapsed / frac) * (1 - frac))
      } else {
        uploadProgress.etaLabel = '0s'
      }
    }

    if (uploadCancelled.value) {
      emit('toast', t('已取消上傳（已完成 {ok} 份講義索引）', { ok: okCount }))
    } else if (failCount > 0) {
      emit('toast', t('上傳完成：成功 {ok} 份、失敗 {fail} 份', { ok: okCount, fail: failCount }), 'error')
    } else if (skipDupCount > 0) {
      emit('toast', t('上傳完成：新增/更新 {ok} 份，略過重複 {dup} 份', { ok: okCount, dup: skipDupCount }))
    } else if (skipped > 0) {
      emit('toast', t('已成功上傳並完成 {n} 份講義索引（自動略過 {skip} 個非講義檔案）', { n: okCount, skip: skipped }))
    } else {
      emit('toast', t('已成功上傳並完成 {n} 份講義全文索引！', { n: okCount }))
    }
    await loadOverview()
  } finally {
    uploading.value = false
    uploadCancelled.value = false
  }
}

async function runAutoOrganize() {
  organizing.value = true
  try {
    const res = await apiFetch('/api/v80/courses/auto-organize', {
      method: 'POST',
      body: { only_uncategorized: false, use_ai: true }
    })
    emit('toast', t('AI 自動分類整理完成：已歸類 {n} 份，其餘 {u} 份分類正確', { n: res.organized_count || 0, u: res.unchanged_count || 0 }))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    organizing.value = false
  }
}

async function openLibDuplicates() {
  dupLoading.value = true
  try {
    const res = await apiFetch('/api/v80/courses/duplicates')
    libDupGroups.value = res.groups || []
    libDupModalOpen.value = true
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    dupLoading.value = false
  }
}

async function deleteDuplicateDoc(docId) {
  if (!confirm(t('確定刪除此重複講義（同時移除 AGX 硬碟上的重複複本）？'))) return
  try {
    await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(docId)}?delete_file=true`, { method: 'DELETE' })
    emit('toast', t('已清理重複講義'))
    await loadOverview()
    const res = await apiFetch('/api/v80/courses/duplicates')
    libDupGroups.value = res.groups || []
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function openQuickPreview(docId, pageNum = 1) {
  try {
    const detail = (activeDoc.value && activeDoc.value.id === docId)
      ? activeDoc.value
      : await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(docId)}`)
    previewDoc.value = detail
    previewPage.value = Number(pageNum || 1)
    previewOpen.value = true
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function moveActiveDocCourse() {
  if (!activeDoc.value || !moveCourseInput.value.trim()) return
  try {
    const updated = await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(activeDoc.value.id)}/move`, {
      method: 'POST',
      body: { course_name: moveCourseInput.value.trim() }
    })
    activeDoc.value = updated
    emit('toast', t('已歸類並搬移至「{course}」', { course: updated.course_name }))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function runSearch() {
  if (!searchQuery.value.trim()) return
  searching.value = true
  try {
    const qs = new URLSearchParams({
      q: searchQuery.value.trim(),
      course: filterCourse.value,
      ext: filterExt.value
    })
    searchResult.value = await apiFetch(`/api/v80/courses/search?${qs.toString()}`)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    searching.value = false
  }
}

async function openDoc(docId, pageNum = 1) {
  try {
    activeDoc.value = await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(docId)}`)
    moveCourseInput.value = activeDoc.value?.course_name || ''
    focusPage.value = pageNum
    docSubTab.value = 'pages'
    await nextTick()
    const el = document.getElementById(`course-page-${pageNum}`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function generateAiNotes() {
  if (!activeDoc.value) return
  aiBusy.value = true
  try {
    const res = await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(activeDoc.value.id)}/ai-summarize`, {
      method: 'POST',
      body: { model: selectedAiModel.value }
    })
    activeDoc.value.ai_summary_md = res.ai_summary_md
    activeDoc.value.tags = res.tags
    docSubTab.value = 'ai'
    emit('toast', t('AI 重點筆記與模擬考題生成完成！'))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    aiBusy.value = false
  }
}

async function removeDoc(docId) {
  if (!confirm(t('確定從課程索引中移除此檔案？（原檔案仍會保留在 AGX NAS 硬碟中）'))) return
  try {
    await apiFetch(`/api/v80/courses/docs/${encodeURIComponent(docId)}`, { method: 'DELETE' })
    activeDoc.value = null
    emit('toast', t('已移除課程索引'))
    await loadOverview()
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function askRag() {
  if (!ragQuestion.value.trim()) return
  ragBusy.value = true
  try {
    ragResult.value = await apiFetch('/api/v80/courses/ai-ask', {
      method: 'POST',
      body: { question: ragQuestion.value.trim(), course_name: ragCourse.value, model: selectedAiModel.value }
    })
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    ragBusy.value = false
  }
}

onMounted(() => loadOverview())
</script>
