<template>
  <div class="space-y-5">
    <!-- 頂部橫幅與服務即時控制 -->
    <div class="rm-card p-5 border-rose-500/30 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-3 min-w-0">
          <div class="w-11 h-11 rounded-2xl bg-rose-500/15 border border-rose-500/40 flex items-center justify-center text-2xl shrink-0">
            🍷
          </div>
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="text-base font-bold rm-text truncate">{{ $t('Femme Soule 病嬌酒鬼女神 · Discord AI 陪聊控制中心') }}</h2>
              <span class="px-2 py-0.5 rounded-full text-[11px] font-mono font-semibold border"
                :class="service.active
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
                  : 'bg-rose-500/15 text-rose-300 border-rose-500/40'">
                {{ service.active ? $t('🟢 運行中') : $t('🔴 已停止') }}
              </span>
            </div>
            <p class="text-xs rm-text-muted mt-0.5">
              {{ $t('集中設定法姆・蘇爾人設微調（熱更新免重啟）、機櫃本地 Ollama 模型、雲端金鑰、群魔殿常客好感度與即時服務日誌。') }}
            </p>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button type="button" @click="controlService('start')" :disabled="busySvc || service.active"
            class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold disabled:opacity-40 transition">
            ▶️ {{ $t('啟動') }}
          </button>
          <button type="button" @click="controlService('restart')" :disabled="busySvc"
            class="px-3 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold disabled:opacity-40 transition">
            🔄 {{ $t('重啟套用') }}
          </button>
          <button type="button" @click="controlService('stop')" :disabled="busySvc || !service.active"
            class="px-3 py-1.5 rounded-lg bg-rose-600/80 hover:bg-rose-500 text-white text-xs font-semibold disabled:opacity-40 transition">
            ⏹️ {{ $t('停止') }}
          </button>
          <button type="button" @click="fetchAll" :disabled="loading"
            class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs transition">
            ↻ {{ $t('重新整理') }}
          </button>
        </div>
      </div>

      <!-- 4 格狀態指標 -->
      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[10px] rm-text-muted">{{ $t('Discord 機器人身分') }}</div>
          <div class="font-bold rm-text mt-0.5 font-mono truncate">{{ service.bot_identity || '--' }}</div>
        </div>
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[10px] rm-text-muted">{{ $t('訊息內容意圖 / 記憶體') }}</div>
          <div class="font-bold mt-0.5 font-mono"
            :class="service.message_content_enabled ? 'text-emerald-400' : 'text-amber-400'">
            {{ service.message_content_enabled ? $t('✅ 免@頻道已開通') : $t('⚠️ 僅@與斜線') }} · {{ service.memory_mb || 0 }}MB
          </div>
        </div>
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[10px] rm-text-muted">{{ $t('群魔殿常客 / 對話次數') }}</div>
          <div class="font-bold text-sky-400 mt-0.5 font-mono">
            {{ stats.total_users || 0 }} / {{ stats.total_messages || 0 }}
          </div>
        </div>
        <div class="rm-inset p-3 rounded-xl">
          <div class="text-[10px] rm-text-muted">{{ $t('累計請酒杯數 / 專屬頻道') }}</div>
          <div class="font-bold text-rose-400 mt-0.5 font-mono">
            {{ stats.total_drinks || 0 }} / {{ channels.length }}
          </div>
        </div>
      </div>
    </div>

    <!-- 主設定雙欄：左人設熱更新 / 右 AI 模型與金鑰 -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <!-- 卡片 1：法姆・蘇爾人設與行為熱更新 -->
      <div class="rm-card p-5 space-y-4">
        <div class="flex items-center justify-between gap-2">
          <div>
            <h3 class="text-sm font-bold rm-text">🖤 {{ $t('法姆・蘇爾角色人設與陪聊微調') }}</h3>
            <p class="text-[11px] rm-text-muted mt-0.5">{{ $t('儲存後立即熱更新生效，無須中斷 Discord 連線。') }}</p>
          </div>
          <span class="px-2 py-0.5 rounded-md bg-rose-500/15 text-rose-300 text-[10px] font-mono">HOT RELOAD</span>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <label class="space-y-1">
            <span class="text-[11px] rm-text-secondary">{{ $t('稱呼使用者方式') }}</span>
            <input v-model="rtForm.call_user_as" type="text" maxlength="20"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs rm-text" />
          </label>
          <label class="space-y-1">
            <span class="text-[11px] rm-text-secondary">{{ $t('回覆長度風格') }}</span>
            <select v-model="rtForm.reply_length"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs rm-text">
              <option value="short">{{ $t('簡短即時 (1~3 句)') }}</option>
              <option value="medium">{{ $t('自然適中 (2~5 句)') }}</option>
              <option value="long">{{ $t('豐富描寫 (4~8 句)') }}</option>
            </select>
          </label>
        </div>

        <!-- 自動配圖開關 -->
        <label class="flex items-center justify-between gap-3 rm-inset px-3.5 py-2.5 rounded-xl cursor-pointer">
          <div>
            <div class="text-xs font-semibold rm-text">🖼️ {{ $t('一段文字自動配一張符合情緒的 Femme Soule 圖片') }}</div>
            <div class="text-[11px] rm-text-muted">{{ $t('開啟後每次回覆會依文字情緒自動附上對應法姆立繪（零延遲熱切換）。') }}</div>
          </div>
          <input v-model="rtForm.send_images" type="checkbox" class="w-4 h-4 accent-rose-500 cursor-pointer shrink-0" />
        </label>

        <!-- 病嬌濃度滑桿 -->
        <div class="space-y-1.5">
          <div class="flex items-center justify-between text-xs">
            <span class="text-[11px] rm-text-secondary">{{ $t('病嬌佔有欲濃度') }}</span>
            <span class="font-mono font-bold text-rose-400">Lv.{{ rtForm.yandere_level }} / 5 · {{ yandereLabel }}</span>
          </div>
          <input v-model.number="rtForm.yandere_level" type="range" min="1" max="5" step="1"
            class="w-full accent-rose-500 cursor-pointer" />
        </div>

        <!-- 溫度、冷卻、記憶、醒酒速度 -->
        <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
          <label class="space-y-1">
            <span class="text-[10px] rm-text-muted">{{ $t('創意度 Temp') }}</span>
            <input v-model.number="rtForm.temperature" type="number" min="0.1" max="1.3" step="0.05"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 text-xs font-mono rm-text" />
          </label>
          <label class="space-y-1">
            <span class="text-[10px] rm-text-muted">{{ $t('冷卻秒數') }}</span>
            <input v-model.number="rtForm.cooldown_sec" type="number" min="1" max="60" step="1"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 text-xs font-mono rm-text" />
          </label>
          <label class="space-y-1">
            <span class="text-[10px] rm-text-muted">{{ $t('記憶輪數') }}</span>
            <input v-model.number="rtForm.max_history_turns" type="number" min="4" max="30" step="1"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 text-xs font-mono rm-text" />
          </label>
          <label class="space-y-1">
            <span class="text-[10px] rm-text-muted">{{ $t('每時醒酒%') }}</span>
            <input v-model.number="rtForm.tipsiness_decay_per_hour" type="number" min="0" max="50" step="1"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-2.5 py-1.5 text-xs font-mono rm-text" />
          </label>
        </div>

        <label class="block space-y-1 text-xs">
          <span class="text-[11px] rm-text-secondary">{{ $t('Discord 狀態列文字（修改後會自動重啟更新）') }}</span>
          <input v-model="rtForm.status_text" type="text" maxlength="120"
            class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs rm-text" />
        </label>

        <label class="block space-y-1 text-xs">
          <span class="text-[11px] rm-text-secondary">{{ $t('額外自訂補充人設 / 興趣偏好（選填）') }}</span>
          <textarea v-model="rtForm.custom_prompt" rows="3" maxlength="1200"
            :placeholder="$t('例如：對威士忌與資工寫程式很感興趣、偶爾會穿插日文語助詞、最喜歡在深夜陪達令聊天...')"
            class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-2 text-xs rm-text resize-y"></textarea>
        </label>
      </div>

      <!-- 卡片 2：AI 混合大腦、機櫃模型與金鑰 -->
      <div class="rm-card p-5 space-y-4">
        <div>
          <h3 class="text-sm font-bold rm-text">🧠 {{ $t('AI 大腦路由、本地模型與雲端備援') }}</h3>
          <p class="text-[11px] rm-text-muted mt-0.5">{{ $t('自動搜尋機櫃 RTX 4070 / AGX 本地模型；金鑰留空或維持星號代表不更動。') }}</p>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <label class="space-y-1">
            <span class="text-[11px] rm-text-secondary">{{ $t('AI 路由模式') }}</span>
            <select v-model="envForm.AI_PROVIDER"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs rm-text">
              <option value="auto">{{ $t('auto（優先免費機櫃 Ollama → 雲端備援）') }}</option>
              <option value="ollama">{{ $t('ollama（僅使用本地機櫃免費算力）') }}</option>
              <option value="gemini">{{ $t('gemini（優先 Gemini → 本地備援）') }}</option>
              <option value="openai">{{ $t('openai（優先 OpenAI 相容 → 本地備援）') }}</option>
            </select>
          </label>
          <div class="space-y-1">
            <span class="text-[11px] rm-text-secondary block">{{ $t('主力本地 Ollama 模型') }}</span>
            <LocalModelSelect v-model="envForm.OLLAMA_MODEL" value-mode="name" :allow-auto="false" block />
          </div>
        </div>

        <label class="block space-y-1 text-xs">
          <span class="text-[11px] rm-text-secondary">{{ $t('本地備援模型清單（逗號分隔，主力離線自動接手）') }}</span>
          <input v-model="envForm.OLLAMA_FALLBACK_MODELS" type="text"
            class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs font-mono rm-text" />
        </label>

        <label class="block space-y-1 text-xs">
          <span class="text-[11px] rm-text-secondary">{{ $t('Ollama 端點清單（預設走機櫃彈性算力池）') }}</span>
          <input v-model="envForm.OLLAMA_ENDPOINTS" type="text"
            class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs font-mono rm-text" />
        </label>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-1 border-t border-rack-border">
          <label class="space-y-1">
            <span class="text-[11px] rm-text-secondary">{{ $t('Discord Bot Token（遮罩保護）') }}</span>
            <input v-model="envForm.DISCORD_BOT_TOKEN" type="password" autocomplete="off"
              :placeholder="envMeta.DISCORD_BOT_TOKEN_SET ? '********' : $t('貼上 Discord Bot Token')"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs font-mono rm-text" />
          </label>
          <label class="space-y-1">
            <span class="text-[11px] rm-text-secondary">{{ $t('Gemini API Key（選配）') }}</span>
            <input v-model="envForm.GEMINI_API_KEY" type="password" autocomplete="off"
              :placeholder="envMeta.GEMINI_API_KEY_SET ? '********' : $t('未設定（選填）')"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs font-mono rm-text" />
          </label>
          <label class="space-y-1">
            <span class="text-[11px] rm-text-secondary">{{ $t('OpenAI 相容 API Key（選配）') }}</span>
            <input v-model="envForm.OPENAI_API_KEY" type="password" autocomplete="off"
              :placeholder="envMeta.OPENAI_API_KEY_SET ? '********' : $t('未設定（選填）')"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs font-mono rm-text" />
          </label>
          <label class="space-y-1">
            <span class="text-[11px] rm-text-secondary">{{ $t('Gemini / OpenAI 模型名稱') }}</span>
            <input v-model="envForm.GEMINI_MODEL" type="text"
              class="w-full bg-rack-dark border border-rack-border rounded-lg px-3 py-1.5 text-xs font-mono rm-text" />
          </label>
        </div>

        <div class="flex flex-wrap items-center justify-end gap-2 pt-2">
          <button type="button" @click="saveAll(false)" :disabled="saving"
            class="px-4 py-2 rounded-xl rm-btn-primary text-xs font-semibold disabled:opacity-50 transition">
            {{ saving ? $t('儲存套用中...') : $t('💾 儲存全部設定') }}
          </button>
        </div>
      </div>
    </div>

    <!-- 🖼️ 8 款情緒立繪圖庫管理（支援預覽與自訂上傳替換） -->
    <div class="rm-card p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-bold rm-text">🖼️ {{ $t('Femme Soule 情緒立繪圖庫（一段文字自動配圖）') }}</h3>
          <p class="text-[11px] rm-text-muted mt-0.5">
            {{ $t('系統會依據每次對話的語氣與醉意自動挑選最貼合的表情立繪；您也可以隨時上傳替換自己的二創圖。') }}
          </p>
        </div>
        <span class="text-[11px] font-mono rm-text-muted">
          {{ totalStickerCount }} {{ $t('張貼圖') }} · {{ moods.filter(m => m.available).length }}/{{ moods.length }}
        </span>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div v-for="m in moods" :key="m.id" class="rm-inset rounded-xl overflow-hidden border border-rack-border flex flex-col">
          <div class="aspect-video bg-black/60 relative overflow-hidden flex items-center justify-center">
            <img v-if="activeVariant(m)" :src="activeVariant(m).image_url" :alt="m.id"
              class="w-full h-full object-contain" loading="lazy" />
            <span v-else class="text-2xl opacity-50">{{ m.emoji }}</span>
            <span v-if="m.count > 1"
              class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-black/75 border border-rack-border text-[10px] font-mono text-sky-300">
              {{ (moodPreviewIdx[m.id] || 0) + 1 }}/{{ m.count }}
            </span>
            <span v-if="activeVariant(m)?.is_custom"
              class="absolute top-1.5 right-1.5 px-1.5 py-0.5 rounded bg-rose-600/90 text-[10px] font-mono text-white">
              CUSTOM
            </span>
          </div>
          <div class="p-2.5 space-y-2 flex-1 flex flex-col justify-between">
            <div>
              <div class="text-xs font-semibold rm-text truncate">{{ m.emoji }} {{ td(m.label) }}</div>
              <div class="text-[10px] font-mono rm-text-muted truncate">
                {{ activeVariant(m)?.filename || m.id }} · {{ activeVariant(m)?.size_kb || 0 }}KB
              </div>
            </div>
            <div class="flex items-center gap-1.5">
              <button v-if="m.count > 1" type="button" @click="cycleMoodPreview(m)"
                class="px-2 py-1 rounded-md rm-btn-ghost border border-rack-border text-[11px] hover:border-sky-500/50 transition"
                :title="$t('預覽此情緒的下一張貼圖')">
                🔀
              </button>
              <label class="flex-1 text-center px-2 py-1 rounded-md rm-btn-ghost border border-rack-border text-[11px] cursor-pointer hover:border-rose-500/50 transition">
                {{ uploadingMood === m.id ? $t('上傳中...') : $t('替換圖片') }}
                <input type="file" accept="image/gif,image/png,image/jpeg,image/webp" class="hidden"
                  :disabled="uploadingMood === m.id" @change="(e) => onUploadMood(m.id, e)" />
              </label>
              <button v-if="m.is_custom" type="button" @click="resetMood(m.id)"
                class="px-2 py-1 rounded-md bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 text-[11px]">
                {{ $t('還原') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 群魔殿常客好感／醉意管理 + 專屬吧台頻道 -->
    <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
      <div class="rm-card p-5 lg:col-span-2 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold rm-text">🥂 {{ $t('群魔殿常客好感度與醉意管理') }}</h3>
          <span class="text-[11px] font-mono rm-text-muted">{{ users.length }} {{ $t('位常客') }}</span>
        </div>
        <div v-if="users.length" class="overflow-x-auto">
          <table class="w-full text-xs text-left">
            <thead class="text-[10px] uppercase rm-text-muted border-b border-rack-border">
              <tr>
                <th class="py-2 pr-3">{{ $t('使用者') }}</th>
                <th class="py-2 pr-3">{{ $t('好感度') }}</th>
                <th class="py-2 pr-3">{{ $t('目前醉意%') }}</th>
                <th class="py-2 pr-3">{{ $t('請酒 / 對話') }}</th>
                <th class="py-2 text-right">{{ $t('操作') }}</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-rack-border/60">
              <tr v-for="u in users" :key="u.user_id">
                <td class="py-2 pr-3 font-medium rm-text">
                  <div>{{ u.display_name }}</div>
                  <div class="text-[10px] font-mono rm-text-muted">{{ u.user_id }}</div>
                </td>
                <td class="py-2 pr-3">
                  <input v-model.number="u.affection" type="number" min="0" max="99999"
                    class="w-20 bg-rack-dark border border-rack-border rounded-md px-2 py-1 text-xs font-mono rm-text" />
                </td>
                <td class="py-2 pr-3">
                  <input v-model.number="u.tipsiness" type="number" min="0" max="100" step="1"
                    class="w-16 bg-rack-dark border border-rack-border rounded-md px-2 py-1 text-xs font-mono rm-text" />
                </td>
                <td class="py-2 pr-3 font-mono rm-text-secondary">
                  {{ u.drinks_offered }} / {{ u.total_messages }}
                </td>
                <td class="py-2 text-right space-x-1.5 whitespace-nowrap">
                  <button type="button" @click="saveUser(u)"
                    class="px-2.5 py-1 rounded-md rm-btn-primary text-[11px] font-semibold">
                    {{ $t('套用') }}
                  </button>
                  <button type="button" @click="clearMemory(u)"
                    class="px-2.5 py-1 rounded-md rm-btn-ghost border border-rack-border text-[11px]">
                    {{ $t('清除記憶') }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="text-xs rm-text-muted py-4 text-center">
          {{ $t('目前尚無對話紀錄，到 Discord 跟法姆聊天後就會出現在這裡。') }}
        </div>
      </div>

      <div class="rm-card p-5 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold rm-text">📌 {{ $t('專屬吧台免 @ 頻道') }}</h3>
          <span class="text-[11px] font-mono rm-text-muted">{{ channels.length }}</span>
        </div>
        <div v-if="channels.length" class="space-y-2">
          <div v-for="ch in channels" :key="ch.channel_id"
            class="rm-inset px-3 py-2 rounded-lg flex items-center justify-between gap-2 text-xs">
            <div class="min-w-0 font-mono">
              <div class="rm-text truncate">#{{ ch.channel_id }}</div>
              <div class="text-[10px] rm-text-muted truncate">Guild: {{ ch.guild_id }}</div>
            </div>
            <button type="button" @click="removeChannel(ch.channel_id)"
              class="px-2 py-1 rounded-md bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 text-[11px]">
              {{ $t('移除') }}
            </button>
          </div>
        </div>
        <div v-else class="text-xs rm-text-muted py-4 text-center">
          {{ $t('尚未綁定專屬頻道（在 Discord 頻道輸入 /set-channel 即可加入）。') }}
        </div>
      </div>
    </div>

    <!-- 即時服務日誌 -->
    <div class="rm-card p-5 space-y-3">
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-sm font-bold rm-text">📜 {{ $t('Femme Soule 即時服務日誌 (pandemonium-bot)') }}</h3>
        <button type="button" @click="fetchLogs" :disabled="loadingLogs"
          class="px-3 py-1 rounded-lg rm-btn-ghost border border-rack-border text-xs">
          {{ loadingLogs ? $t('讀取中...') : $t('🔄 刷新日誌') }}
        </button>
      </div>
      <div class="bg-black/80 border border-rack-border rounded-xl p-3 max-h-64 overflow-y-auto font-mono text-[11px] text-slate-200 space-y-0.5">
        <div v-for="(ln, idx) in logs" :key="idx" class="break-all"
          :class="ln.toLowerCase().includes('error') ? 'text-rose-300' : (ln.toLowerCase().includes('warn') ? 'text-amber-300' : '')">
          {{ ln }}
        </div>
        <div v-if="!logs.length" class="rm-text-muted text-center py-2">{{ $t('尚無日誌資料') }}</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import LocalModelSelect from '../components/LocalModelSelect.vue'

const emit = defineEmits(['toast'])
const { t, td } = useI18n()

const loading = ref(false)
const saving = ref(false)
const busySvc = ref(false)
const loadingLogs = ref(false)
const uploadingMood = ref('')

const service = ref({})
const stats = ref({})
const users = ref([])
const channels = ref([])
const moods = ref([])
const moodPreviewIdx = reactive({})
const logs = ref([])

const totalStickerCount = computed(() => moods.value.reduce((acc, m) => acc + Number(m.count || (m.available ? 1 : 0)), 0))

function activeVariant(m) {
  const vars = m.variants || []
  if (!vars.length) return m.available ? { image_url: m.image_url, filename: m.id, size_kb: m.size_kb, is_custom: m.is_custom } : null
  const idx = (moodPreviewIdx[m.id] || 0) % vars.length
  return vars[idx]
}

function cycleMoodPreview(m) {
  const n = (m.variants || []).length
  if (n <= 1) return
  moodPreviewIdx[m.id] = ((moodPreviewIdx[m.id] || 0) + 1) % n
}
const envMeta = ref({})

const rtForm = reactive({
  call_user_as: '達令',
  yandere_level: 3,
  reply_length: 'medium',
  send_images: true,
  custom_prompt: '',
  temperature: 0.85,
  cooldown_sec: 2.5,
  max_history_turns: 10,
  tipsiness_decay_per_hour: 8.0,
  status_text: '群魔殿的微醺夜話 | /chat',
})

const envForm = reactive({
  AI_PROVIDER: 'auto',
  OLLAMA_ENDPOINTS: 'http://127.0.0.1:8080/api/ollama-pool,http://127.0.0.1:11434',
  OLLAMA_MODEL: 'qwen2.5:14b',
  OLLAMA_FALLBACK_MODELS: 'qwen3:8b,qwen2.5:7b,gemma3:4b',
  DISCORD_BOT_TOKEN: '',
  GEMINI_API_KEY: '',
  GEMINI_MODEL: 'gemini-2.5-flash',
  OPENAI_API_KEY: '',
})

const yandereLabel = computed(() => {
  const map = {
    1: t('溫柔微醺'),
    2: t('微甜微黏'),
    3: t('經典原味'),
    4: t('強烈偏執'),
    5: t('極致狂愛'),
  }
  return map[rtForm.yandere_level] || map[3]
})

function applyOverview(res) {
  service.value = res.service || {}
  stats.value = res.stats || {}
  users.value = (res.users || []).map((u) => ({ ...u }))
  channels.value = res.channels || []
  moods.value = res.moods || []
  const env = res.env || {}
  envMeta.value = env
  envForm.AI_PROVIDER = env.AI_PROVIDER || 'auto'
  envForm.OLLAMA_ENDPOINTS = env.OLLAMA_ENDPOINTS || ''
  envForm.OLLAMA_MODEL = env.OLLAMA_MODEL || 'qwen2.5:14b'
  envForm.OLLAMA_FALLBACK_MODELS = env.OLLAMA_FALLBACK_MODELS || ''
  envForm.GEMINI_MODEL = env.GEMINI_MODEL || 'gemini-2.5-flash'
  envForm.DISCORD_BOT_TOKEN = env.DISCORD_BOT_TOKEN_SET ? '********' : ''
  envForm.GEMINI_API_KEY = env.GEMINI_API_KEY_SET ? '********' : ''
  envForm.OPENAI_API_KEY = env.OPENAI_API_KEY_SET ? '********' : ''

  const rt = res.runtime || {}
  rtForm.call_user_as = rt.call_user_as || '達令'
  rtForm.yandere_level = Number(rt.yandere_level || 3)
  rtForm.reply_length = rt.reply_length || 'medium'
  rtForm.send_images = rt.send_images !== false
  rtForm.custom_prompt = rt.custom_prompt || ''
  rtForm.temperature = Number(rt.temperature ?? 0.85)
  rtForm.cooldown_sec = Number(rt.cooldown_sec ?? 6.0)
  rtForm.max_history_turns = Number(rt.max_history_turns ?? 12)
  rtForm.tipsiness_decay_per_hour = Number(rt.tipsiness_decay_per_hour ?? 8.0)
  rtForm.status_text = rt.status_text || '群魔殿的微醺夜話 | /chat'
}

async function fetchOverview() {
  loading.value = true
  try {
    const res = await apiFetch('/api/femme-bot/overview')
    applyOverview(res)
  } catch (e) {
    emit('toast', e.message || t('載入 Femme Soule 設定失敗'), 'error')
  } finally {
    loading.value = false
  }
}

async function fetchLogs() {
  loadingLogs.value = true
  try {
    const res = await apiFetch('/api/femme-bot/logs?lines=50')
    logs.value = res.lines || []
  } catch (e) {
    emit('toast', e.message || t('讀取機器人日誌失敗'), 'error')
  } finally {
    loadingLogs.value = false
  }
}

async function fetchAll() {
  await Promise.all([fetchOverview(), fetchLogs()])
}

async function saveAll(forceRestart = false) {
  saving.value = true
  try {
    const res = await apiFetch('/api/femme-bot/config', {
      method: 'PUT',
      body: {
        env: { ...envForm },
        runtime: { ...rtForm },
        restart_bot: forceRestart,
      },
    })
    if (res.overview) applyOverview(res.overview)
    if (res.restarted) {
      emit('toast', t('設定已儲存並自動重啟 Femme Soule 套用生效'), 'success')
      setTimeout(fetchLogs, 2000)
    } else {
      emit('toast', t('人設與陪聊參數已熱更新生效！'), 'success')
    }
  } catch (e) {
    emit('toast', e.message || t('儲存設定失敗'), 'error')
  } finally {
    saving.value = false
  }
}

async function controlService(action) {
  busySvc.value = true
  try {
    const res = await apiFetch(`/api/femme-bot/service/${action}`, { method: 'POST' })
    if (res.service) service.value = res.service
    emit('toast', t('機器人服務指令已執行'), 'success')
    setTimeout(fetchAll, 1800)
  } catch (e) {
    emit('toast', e.message || t('控制機器人服務失敗'), 'error')
  } finally {
    busySvc.value = false
  }
}

async function saveUser(u) {
  try {
    await apiFetch(`/api/femme-bot/users/${encodeURIComponent(u.user_id)}/update`, {
      method: 'POST',
      body: { affection: u.affection, tipsiness: u.tipsiness },
    })
    emit('toast', t('已更新常客好感度與醉意狀態'), 'success')
  } catch (e) {
    emit('toast', e.message || t('更新使用者狀態失敗'), 'error')
  }
}

async function clearMemory(u) {
  try {
    await apiFetch(`/api/femme-bot/users/${encodeURIComponent(u.user_id)}/memory`, { method: 'DELETE' })
    emit('toast', t('已清除該使用者的短期對話記憶'), 'success')
  } catch (e) {
    emit('toast', e.message || t('清除記憶失敗'), 'error')
  }
}

async function removeChannel(channelId) {
  try {
    await apiFetch(`/api/femme-bot/channels/${encodeURIComponent(channelId)}`, { method: 'DELETE' })
    channels.value = channels.value.filter((c) => c.channel_id !== channelId)
    emit('toast', t('已移除該專屬吧台頻道'), 'success')
  } catch (e) {
    emit('toast', e.message || t('移除頻道失敗'), 'error')
  }
}

async function onUploadMood(moodId, event) {
  const file = event?.target?.files?.[0]
  if (!file) return
  uploadingMood.value = moodId
  try {
    const fd = new FormData()
    fd.append('file', file)
    const res = await apiFetch(`/api/femme-bot/moods/${encodeURIComponent(moodId)}/upload`, {
      method: 'POST',
      body: fd,
    })
    if (res.moods) moods.value = res.moods
    emit('toast', t('已更新法姆立繪圖片（下次對話立即生效）'), 'success')
  } catch (e) {
    emit('toast', e.message || t('上傳立繪失敗'), 'error')
  } finally {
    uploadingMood.value = ''
    if (event?.target) event.target.value = ''
  }
}

async function resetMood(moodId) {
  try {
    const res = await apiFetch(`/api/femme-bot/moods/${encodeURIComponent(moodId)}/custom`, { method: 'DELETE' })
    if (res.moods) moods.value = res.moods
    emit('toast', t('已還原預設法姆立繪'), 'success')
  } catch (e) {
    emit('toast', e.message || t('還原立繪失敗'), 'error')
  }
}

onMounted(fetchAll)
</script>
