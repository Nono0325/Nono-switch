<template>
  <div class="space-y-5">
    <!-- 頂部：多模態創作模式切換與引擎狀態 -->
    <section class="rm-card p-5 space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div class="space-y-1">
          <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Rack Creative Studio · Multi-Modal AI Factory</p>
          <h3 class="text-base sm:text-lg font-semibold rm-text">{{ $t('AI 多模態創作工廠：漫畫 · 圖片 · 有聲短片 · 語音 · 分鏡腳本') }}</h3>
          <p class="text-xs rm-text-muted">
            {{ $t('由 RTX 4070 / Xavier 算力池自動編劇分鏡，整合 AI 繪圖、四格繁中氣泡排版、神經語音配音與 ffmpeg MP4 影片封裝') }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2 text-[11px] font-mono">
          <span v-for="sn in sdNodes" :key="sn.url" class="px-2 py-1 rounded-md border"
            :class="sn.online ? 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10' : 'border-rack-border rm-text-muted'">
            {{ sn.label }}: {{ sn.online ? $t('生圖就緒') : $t('待命') }}
          </span>
          <span class="px-2 py-1 rounded-md border"
            :class="caps.ffmpeg ? 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10' : 'border-amber-500/40 text-amber-400'">
            ffmpeg: {{ caps.ffmpeg ? 'OK' : 'N/A' }}
          </span>
          <button @click="showEngineCfg = !showEngineCfg" class="px-3 py-1 rounded-lg rm-btn-ghost border border-rack-border font-sans">
            {{ $t('繪圖與語音引擎設定') }} {{ showEngineCfg ? '▲' : '▼' }}
          </button>
        </div>
      </div>

      <!-- 選配外掛引擎設定（RTX 4070 主力 + AGX Xavier 24/7 備援 + 選配雲端 API） -->
      <div v-if="showEngineCfg" class="rm-inset p-4 space-y-3 text-xs">
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          <label class="space-y-1">
            <span class="rm-text-muted">{{ $t('主力生圖節點 (RTX 4070)') }}</span>
            <input v-model="cfgForm.sd_webui_url" placeholder="http://192.168.50.59:7860"
              class="w-full bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          </label>
          <label class="space-y-1">
            <span class="rm-text-muted">{{ $t('常駐備援節點 (AGX Xavier)') }}</span>
            <input v-model="cfgForm.sd_fallback_url" placeholder="http://192.168.50.253:7860"
              class="w-full bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          </label>
          <label class="space-y-1">
            <span class="rm-text-muted">{{ $t('雲端繪圖 API Base（選填）') }}</span>
            <input v-model="cfgForm.image_api_base" placeholder="https://api.openai.com/v1"
              class="w-full bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          </label>
          <label class="space-y-1">
            <span class="rm-text-muted">{{ $t('雲端繪圖模型') }}</span>
            <input v-model="cfgForm.image_model" placeholder="dall-e-3"
              class="w-full bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          </label>
          <label class="space-y-1">
            <span class="rm-text-muted">{{ $t('雲端繪圖 API Key（選填）') }}</span>
            <input v-model="cfgForm.image_api_key" type="password" placeholder="sk-..."
              class="w-full bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          </label>
        </div>
        <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
          <label class="inline-flex items-center gap-2 cursor-pointer rm-text-secondary">
            <input type="checkbox" v-model="cfgForm.allow_free_pollinations" />
            <span>{{ $t('啟用免金鑰 AI Diffusion (Flux) 繪圖（離線時自動無縫降級為本地插畫引擎）') }}</span>
          </label>
          <button @click="saveEngineConfig" :disabled="busy" class="px-4 py-1.5 rounded-lg rm-btn-primary font-semibold transition">
            {{ $t('儲存引擎設定') }}
          </button>
        </div>
      </div>

      <!-- 5 大創作模式選擇器 -->
      <div class="grid grid-cols-2 sm:grid-cols-5 gap-2">
        <button v-for="m in modes" :key="m.id" @click="form.kind = m.id"
          class="p-3 rounded-xl border text-left transition space-y-0.5"
          :class="form.kind === m.id ? 'rm-btn-primary border-transparent shadow-sm' : 'rm-inset border-rack-border hover:border-sky-400/60'">
          <div class="text-xs font-semibold">{{ m.label }}</div>
          <div class="text-[10px] opacity-80 truncate">{{ m.hint }}</div>
        </button>
      </div>

      <!-- 參數列（依創作模式動態呈現） -->
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
        <label v-if="['comic', 'image', 'video'].includes(form.kind)" class="space-y-1">
          <span class="rm-text-muted">{{ $t('視覺畫風') }}</span>
          <select v-model="form.style" class="w-full rm-inset px-3 py-2 rm-text outline-none">
            <option v-for="s in styles" :key="s.id" :value="s.id">{{ $td(s.name) }}</option>
          </select>
        </label>

        <label v-if="['comic', 'image', 'video'].includes(form.kind)" class="space-y-1">
          <span class="rm-text-muted">{{ $t('本地高畫質生圖模型') }}</span>
          <select v-model="form.sd_model" class="w-full rm-inset px-3 py-2 rm-text outline-none">
            <option v-for="m in sdModels" :key="m.id" :value="m.id">{{ $td(m.name) }}</option>
          </select>
        </label>

        <label v-if="['image', 'video'].includes(form.kind)" class="space-y-1">
          <span class="rm-text-muted">{{ $t('畫面比例') }}</span>
          <select v-model="form.aspect" class="w-full rm-inset px-3 py-2 font-mono rm-text outline-none">
            <option value="1:1">1:1 (1024×1024)</option>
            <option value="16:9">16:9 (1280×720 {{ $t('橫式影片') }})</option>
            <option value="9:16">9:16 (720×1280 Shorts/Reels)</option>
          </select>
        </label>

        <label v-if="['voice', 'video'].includes(form.kind)" class="space-y-1">
          <span class="rm-text-muted">{{ $t('神經配音聲線') }}</span>
          <select v-model="form.voice" class="w-full rm-inset px-3 py-2 rm-text outline-none">
            <option v-for="v in voices" :key="v.id" :value="v.id">{{ $td(v.label) }}</option>
          </select>
        </label>

        <label v-if="form.kind === 'voice'" class="space-y-1">
          <span class="rm-text-muted">{{ $t('語速微調') }}</span>
          <select v-model="form.rate" class="w-full rm-inset px-3 py-2 font-mono rm-text outline-none">
            <option value="-15%">-15% ({{ $t('慢速清晰') }})</option>
            <option value="+0%">+0% ({{ $t('標準') }})</option>
            <option value="+15%">+15% ({{ $t('輕快') }})</option>
            <option value="+25%">+25% ({{ $t('快節奏') }})</option>
          </select>
        </label>

        <label v-if="form.kind === 'script'" class="space-y-1">
          <span class="rm-text-muted">{{ $t('腳本格式') }}</span>
          <select v-model="form.script_format" class="w-full rm-inset px-3 py-2 rm-text outline-none">
            <option value="short_video">{{ $t('短影片分鏡腳本 (4 幕)') }}</option>
            <option value="comic_4">{{ $t('四格漫畫分鏡與對白') }}</option>
            <option value="anime_ep">{{ $t('動漫影集分鏡腳本 (6 幕)') }}</option>
          </select>
        </label>

        <div v-if="form.kind === 'voice'" class="flex items-end pb-1.5">
          <label class="inline-flex items-center gap-2 cursor-pointer rm-text-secondary">
            <input type="checkbox" v-model="form.expand_script" />
            <span>{{ $t('先由 AI 擴寫成專業口播稿再配音') }}</span>
          </label>
        </div>
      </div>

      <!-- 靈感輸入與快速範例 -->
      <div class="space-y-2.5">
        <textarea v-model="form.prompt" rows="3"
          :placeholder="promptPlaceholder"
          class="w-full rm-inset p-3 text-sm rm-text outline-none resize-y"></textarea>

        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span class="rm-text-muted">{{ $t('創作靈感範例：') }}</span>
            <button @click="applySample" class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border transition">
              {{ $t('帶入本模式推薦範例') }}
            </button>
          </div>

          <button @click="launchCreation" :disabled="busy || !form.prompt.trim()"
            class="px-5 py-2.5 rounded-xl rm-btn-primary text-xs sm:text-sm font-semibold disabled:opacity-45 transition">
            {{ busy ? $t('建立任務中...') : $t('開始 AI 生成創作') }}
          </button>
        </div>
      </div>
    </section>

    <!-- 成品展示與即時進度區 -->
    <section v-if="activeJob" class="rm-card p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-rack-border pb-3">
        <div class="space-y-0.5">
          <div class="flex items-center gap-2 flex-wrap">
            <span class="text-sm sm:text-base font-semibold rm-text">{{ activeJob.title || activeJob.job_id }}</span>
            <span class="text-[10px] font-mono px-2 py-0.5 rounded-full border uppercase"
              :class="activeJob.status === 'completed' ? 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10' : (activeJob.status === 'failed' ? 'border-rose-500/40 text-rose-400 bg-rose-500/10' : 'border-sky-500/40 text-sky-400 bg-sky-500/10')">
              {{ activeJob.kind }} · {{ activeJob.status }}
            </span>
          </div>
          <div class="text-[11px] font-mono rm-text-muted">
            {{ activeJob.stage_text }} <span v-if="activeJob.engine">· {{ activeJob.engine }}</span>
          </div>
        </div>
        <button @click="deleteJob(activeJob.job_id)" class="px-2.5 py-1 rounded-lg text-xs border border-rose-500/40 text-rose-400 hover:bg-rose-500/10 transition">
          {{ $t('刪除作品') }}
        </button>
      </div>

      <!-- 生成進度條 -->
      <div v-if="activeJob.status === 'running' || activeJob.status === 'queued'" class="space-y-2 py-4">
        <div class="w-full h-2 rounded-full bg-rack-elevated overflow-hidden">
          <div class="h-full bg-sky-500 transition-all duration-500" :style="{ width: (activeJob.progress_pct || 10) + '%' }"></div>
        </div>
        <div class="text-xs font-mono text-sky-400 text-center">{{ activeJob.progress_pct }}% · {{ activeJob.stage_text }}</div>
      </div>

      <div v-else-if="activeJob.status === 'failed'" class="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300 font-mono">
        {{ activeJob.error_text || activeJob.stage_text }}
      </div>

      <!-- 1. 四格漫畫成品 -->
      <div v-else-if="activeJob.kind === 'comic' && activeJob.outputs?.comic_file" class="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div class="lg:col-span-7 space-y-2">
          <img :src="fileUrl(activeJob.job_id, activeJob.outputs.comic_file)" alt="Comic Page"
            class="w-full rounded-xl border border-rack-border bg-white shadow-lg" />
          <div class="flex flex-wrap gap-2">
            <a :href="fileUrl(activeJob.job_id, activeJob.outputs.comic_file)" download
              class="px-3.5 py-1.5 rounded-lg rm-btn-primary text-xs font-medium">{{ $t('下載高解析漫畫 PNG') }}</a>
            <button @click="handoffFromJob(activeJob, 'video')"
              class="px-3.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs">{{ $t('以此劇本製作有聲短片 →') }}</button>
          </div>
        </div>
        <div class="lg:col-span-5 space-y-2.5 text-xs">
          <div class="font-semibold rm-text">{{ $t('四格分鏡與對白腳本') }}</div>
          <div v-for="(p, i) in activeJob.script?.panels || []" :key="i" class="rm-inset p-3 space-y-1">
            <div class="flex items-center justify-between">
              <span class="font-mono font-semibold text-sky-400">#{{ i + 1 }} {{ p.shot }}</span>
              <span v-if="p.sfx" class="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300">{{ p.sfx }}</span>
            </div>
            <div class="rm-text">{{ p.dialogue }}</div>
            <div class="text-[10px] font-mono rm-text-muted">{{ p.visual_en }}</div>
          </div>
        </div>
      </div>

      <!-- 2. AI 圖片成品 -->
      <div v-else-if="activeJob.kind === 'image' && activeJob.outputs?.image_file" class="space-y-3">
        <img :src="fileUrl(activeJob.job_id, activeJob.outputs.image_file)" alt="Generated Image"
          class="max-h-[540px] mx-auto rounded-xl border border-rack-border shadow-lg object-contain" />
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span class="font-mono rm-text-muted truncate max-w-2xl">Prompt(EN): {{ activeJob.outputs.visual_en }}</span>
          <a :href="fileUrl(activeJob.job_id, activeJob.outputs.image_file)" download
            class="px-4 py-1.5 rounded-lg rm-btn-primary font-medium">{{ $t('下載圖片 PNG') }}</a>
        </div>
      </div>

      <!-- 3. AI 語音配音成品 -->
      <div v-else-if="activeJob.kind === 'voice' && activeJob.outputs?.audio_file" class="space-y-3">
        <div class="rm-inset p-4 space-y-3">
          <audio controls :src="fileUrl(activeJob.job_id, activeJob.outputs.audio_file)" class="w-full"></audio>
          <div class="text-xs rm-text leading-relaxed whitespace-pre-wrap">{{ activeJob.outputs.spoken_text }}</div>
          <div class="flex justify-end">
            <a :href="fileUrl(activeJob.job_id, activeJob.outputs.audio_file)" download
              class="px-4 py-1.5 rounded-lg rm-btn-primary text-xs font-medium">{{ $t('下載語音檔') }}</a>
          </div>
        </div>
      </div>

      <!-- 4. AI 有聲短片成品 -->
      <div v-else-if="activeJob.kind === 'video' && activeJob.outputs?.video_file" class="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div class="lg:col-span-8 space-y-2.5">
          <video controls playsinline
            :poster="activeJob.outputs.poster_file ? fileUrl(activeJob.job_id, activeJob.outputs.poster_file) : ''"
            :src="fileUrl(activeJob.job_id, activeJob.outputs.video_file)"
            class="w-full max-h-[520px] rounded-xl border border-rack-border bg-black shadow-lg"></video>
          <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span class="font-mono rm-text-muted">{{ activeJob.outputs.width }}×{{ activeJob.outputs.height }} · H.264 MP4 · {{ activeJob.outputs.duration_secs }}s</span>
            <a :href="fileUrl(activeJob.job_id, activeJob.outputs.video_file)" download
              class="px-4 py-1.5 rounded-lg rm-btn-primary font-medium">{{ $t('下載有聲短片 MP4') }}</a>
          </div>
        </div>
        <div class="lg:col-span-4 space-y-2 text-xs">
          <div class="font-semibold rm-text">{{ $t('各幕字幕與旁白') }}</div>
          <div v-for="(p, i) in activeJob.script?.panels || []" :key="i" class="rm-inset p-3 space-y-1">
            <div class="font-mono text-sky-400">Scene {{ i + 1 }}</div>
            <div class="rm-text">{{ p.dialogue }}</div>
          </div>
        </div>
      </div>

      <!-- 5. 分鏡腳本成品 + 一鍵接續生成 -->
      <div v-else-if="activeJob.kind === 'script'" class="space-y-3">
        <div class="flex flex-wrap gap-2 text-xs">
          <button @click="handoffFromJob(activeJob, 'comic')" class="px-3.5 py-1.5 rounded-lg rm-btn-primary font-medium">{{ $t('一鍵轉成四格漫畫') }}</button>
          <button @click="handoffFromJob(activeJob, 'video')" class="px-3.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border">{{ $t('一鍵轉成有聲短片') }}</button>
          <button @click="handoffFromJob(activeJob, 'voice')" class="px-3.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border">{{ $t('一鍵合成旁白語音') }}</button>
          <a v-if="activeJob.outputs?.download_file" :href="fileUrl(activeJob.job_id, activeJob.outputs.download_file)" download
            class="px-3.5 py-1.5 rounded-lg rm-btn-ghost border border-rack-border ml-auto">{{ $t('下載腳本 Markdown') }}</a>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <div v-for="(p, i) in activeJob.script?.panels || []" :key="i" class="rm-inset p-3.5 space-y-1.5">
            <div class="flex items-center justify-between">
              <span class="font-mono font-semibold text-sky-400">Scene {{ i + 1 }} · {{ p.shot }}</span>
              <span v-if="p.sfx" class="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300">{{ p.sfx }}</span>
            </div>
            <div class="rm-text">{{ p.dialogue }}</div>
            <div class="text-[10px] font-mono rm-text-muted">{{ p.visual_en }}</div>
          </div>
        </div>
      </div>
    </section>

    <!-- 歷史創作作品庫 -->
    <section v-if="jobs.length" class="rm-card p-5 space-y-3">
      <div class="flex items-center justify-between">
        <h4 class="text-sm font-semibold rm-text">{{ $t('最近多模態創作作品 ({n})', { n: jobs.length }) }}</h4>
        <button @click="loadOverview" class="text-xs rm-text-muted hover:rm-text">{{ $t('重新整理') }}</button>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 text-xs">
        <button v-for="j in jobs" :key="j.job_id" @click="activeJob = j"
          class="rm-inset p-3 text-left transition border hover:border-sky-400/60 space-y-1"
          :class="activeJob?.job_id === j.job_id ? 'border-sky-400' : 'border-rack-border'">
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold rm-text truncate">{{ j.title || j.job_id }}</span>
            <span class="font-mono text-[10px] uppercase shrink-0"
              :class="j.status === 'completed' ? 'text-emerald-400' : (j.status === 'failed' ? 'text-rose-400' : 'text-sky-400')">
              {{ j.kind }}
            </span>
          </div>
          <div class="text-[11px] rm-text-muted truncate">{{ j.stage_text }}</div>
        </button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch, getAuthToken } from '../api'
import { useI18n } from '../i18n'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const busy = ref(false)
const showEngineCfg = ref(false)
const caps = ref({ ffmpeg: true, edge_tts: true, cjk_font: true, pillow: true })
const sdNodes = ref([])
const sdModels = ref([])
const styles = ref([])
const voices = ref([])
const jobs = ref([])
const activeJob = ref(null)
let pollTimer = null

const cfgForm = reactive({
  sd_webui_url: '',
  sd_fallback_url: 'http://192.168.50.253:7860',
  image_api_base: '',
  image_model: 'dall-e-3',
  image_api_key: '',
  allow_free_pollinations: false,
  default_voice: 'zh-TW-HsiaoChenNeural',
})

const form = reactive({
  kind: 'comic',
  prompt: '',
  style: 'anime',
  sd_model: 'auto',
  aspect: '16:9',
  voice: 'zh-TW-HsiaoChenNeural',
  rate: '+0%',
  script_format: 'short_video',
  expand_script: false,
})

const modes = computed(() => [
  { id: 'comic', label: t('📖 四格漫畫'), hint: t('自動分鏡＋繪圖＋氣泡排版') },
  { id: 'image', label: t('🎨 AI 圖片'), hint: t('多風格高解析度插畫/攝影') },
  { id: 'video', label: t('🎬 有聲短片'), hint: t('多幕繪圖＋旁白＋MP4 封裝') },
  { id: 'voice', label: t('🎙️ 語音配音'), hint: t('台灣繁中神經語音合成 MP3') },
  { id: 'script', label: t('📝 分鏡腳本'), hint: t('影視/漫畫結構化分鏡與對白') },
])

const promptPlaceholder = computed(() => {
  if (form.kind === 'comic') return t('輸入故事梗概，例如：「半夜機櫃風扇突然狂轉，管理員以為電腦偷跑遊戲，結果是 RTX 4070 在幫論文跑強化學習訓練」...')
  if (form.kind === 'image') return t('輸入畫面描述，例如：「賽博龐克風格的家用 AI 伺服器機櫃，藍色霓虹燈與全息儀表板，日系細膩光影」...')
  if (form.kind === 'video') return t('輸入短片主題，例如：「30 秒介紹家用樹莓派與 RTX 4070 打造的隱私優先去中心化 AI 機櫃」...')
  if (form.kind === 'voice') return t('輸入要朗讀的繁體中文配音文案，或勾選「AI 擴寫口播稿」只輸入簡短主題...')
  return t('輸入故事或企劃主題，AI 將產出完整場次、畫面 Prompt、繁中對白與音效分鏡表...')
})

const SAMPLES = {
  comic: '半夜機櫃風扇突然狂轉，管理員起床檢查，以為 RTX 4070 在偷跑遊戲，結果是在幫論文跑 Dueling DDQN 強化學習訓練！',
  image: '賽博龐克風格的家用智慧 AI 伺服器機櫃實驗室，深藍與青色霓虹光暈，玻璃側板透出 GPU 散熱光線，精緻日系動漫插畫',
  video: '介紹由樹莓派與 RTX 4070 組成的去中心化家用 AI 機櫃，兼顧零隱私外洩與極速本地推論的未來生活。',
  voice: '各位好！歡迎來到 Rack Master 智慧機櫃 AI 創作工廠。現在系統已整合多模態漫畫、圖片、語音與短影片自動化生成流水線，祝您創作愉快！',
  script: '一名熱愛硬體的工程師打造了全離線家用 AI 機櫃管家，在斷網危機中成功守護全家資料隱私的熱血短片。',
}

function applySample() {
  form.prompt = SAMPLES[form.kind] || SAMPLES.comic
}

function fileUrl(jobId, filename) {
  const tok = encodeURIComponent(getAuthToken() || '')
  return `/api/creative/files/${encodeURIComponent(jobId)}/${encodeURIComponent(filename)}?token=${tok}`
}

async function loadOverview() {
  try {
    const res = await apiFetch('/api/creative/overview')
    caps.value = res.capabilities || caps.value
    sdNodes.value = res.sd_nodes || []
    sdModels.value = res.sd_models || []
    styles.value = res.styles || []
    voices.value = res.voices || []
    jobs.value = res.jobs || []
    if (res.config) {
      cfgForm.sd_webui_url = res.config.sd_webui_url || ''
      cfgForm.sd_fallback_url = res.config.sd_fallback_url || 'http://192.168.50.253:7860'
      cfgForm.image_api_base = res.config.image_api_base || ''
      cfgForm.image_model = res.config.image_model || 'dall-e-3'
      cfgForm.allow_free_pollinations = Boolean(res.config.allow_free_pollinations)
      cfgForm.default_voice = res.config.default_voice || 'zh-TW-HsiaoChenNeural'
    }
    if (activeJob.value) {
      const updated = jobs.value.find(j => j.job_id === activeJob.value.job_id)
      if (updated) activeJob.value = updated
    } else if (jobs.value.length) {
      activeJob.value = jobs.value[0]
    }
  } catch {}
}

async function saveEngineConfig() {
  busy.value = true
  try {
    await apiFetch('/api/creative/settings', { method: 'POST', body: { ...cfgForm } })
    emit('toast', t('已儲存多模態繪圖與語音引擎設定'))
    showEngineCfg.value = false
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function launchCreation() {
  if (!form.prompt.trim() || busy.value) return
  busy.value = true
  try {
    const res = await apiFetch('/api/creative/jobs', { method: 'POST', body: { ...form } })
    activeJob.value = res.job
    jobs.value = [res.job, ...jobs.value.filter(x => x.job_id !== res.job.job_id)]
    emit('toast', t('已啟動 AI 多模態創作任務，背景產製中...'))
    startPolling(res.job.job_id)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

function handoffFromJob(job, targetKind) {
  form.kind = targetKind
  if (targetKind === 'voice') {
    const lines = (job.script?.panels || []).map(p => p.dialogue).filter(Boolean)
    form.prompt = lines.length ? lines.join('。') : job.prompt
    form.expand_script = false
  } else {
    form.prompt = job.script?.logline || job.prompt
  }
  launchCreation()
}

function startPolling(jobId) {
  clearInterval(pollTimer)
  pollTimer = setInterval(async () => {
    try {
      const res = await apiFetch(`/api/creative/jobs/${jobId}`)
      const j = res.job
      if (j) {
        activeJob.value = j
        const idx = jobs.value.findIndex(x => x.job_id === j.job_id)
        if (idx >= 0) jobs.value[idx] = j
        if (j.status === 'completed' || j.status === 'failed') {
          clearInterval(pollTimer)
          pollTimer = null
          emit('toast', j.status === 'completed' ? t('AI 創作作品已完成！') : `${t('生成失敗')}: ${j.error_text}`, j.status === 'completed' ? 'info' : 'error')
        }
      }
    } catch {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }, 1800)
}

async function deleteJob(jobId) {
  try {
    await apiFetch(`/api/creative/jobs/${jobId}`, { method: 'DELETE' })
    jobs.value = jobs.value.filter(x => x.job_id !== jobId)
    activeJob.value = jobs.value[0] || null
    emit('toast', t('已刪除創作作品'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

onMounted(loadOverview)
onBeforeUnmount(() => clearInterval(pollTimer))
</script>
