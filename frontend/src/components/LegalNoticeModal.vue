<template>
  <div v-if="open" @click.self="$emit('close')"
    class="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
    <div class="w-full max-w-2xl max-h-[85vh] rm-card flex flex-col overflow-hidden shadow-2xl">
      <div class="px-6 py-4 border-b border-rack-border flex items-center justify-between gap-3">
        <div>
          <p class="text-[10px] font-mono uppercase tracking-[0.16em] rm-text-muted">Legal Notice · MIT License · v{{ legalStatus?.version || '1.0' }}</p>
          <h2 class="text-base font-semibold rm-text mt-0.5">{{ $t('法律聲明、免責條款與使用者同意書') }}</h2>
        </div>
        <button @click="$emit('close')" class="px-2.5 py-1 rounded-md text-xs font-mono rm-btn-ghost">{{ $t('關閉') }}</button>
      </div>

      <div class="flex-1 overflow-y-auto px-6 py-5 space-y-4 text-xs leading-relaxed rm-text-secondary">
        <div class="rm-inset p-4 space-y-1.5">
          <div class="font-semibold rm-text">{{ $t('1. 軟體「現況提供」（AS-IS）與 MIT 開源授權') }}</div>
          <p>{{ $t('本軟體依 MIT License 提供，按「現況」釋出且不附帶任何明示或默示保證。作者與貢獻者對任何資料遺失、服務中斷、資金損失或硬體損壞概不承擔賠償責任。') }}</p>
        </div>

        <div class="rm-inset p-4 space-y-1.5 border-amber-500/30">
          <div class="font-semibold rm-text">{{ $t('2. 金融與加密貨幣量化交易風險揭露（非投資建議）') }}</div>
          <p>{{ $t('量化模組（Rack Quant）僅供個人技術研究、演算法學習與模擬盤（Paper / OKX Demo）演練用途，絕不構成任何投資建議、財務顧問、代客操作或收益保證。歷史回測與模擬績效不代表未來真實市場表現；使用者若自行解除實盤限制或串接交易所 API，一切盈虧、稅務申報與所在地法規遵循責任由使用者自行承擔。請嚴格停用 API 提幣權限。') }}</p>
        </div>

        <div class="rm-inset p-4 space-y-1.5">
          <div class="font-semibold rm-text">{{ $t('3. 硬體電源控制（GPIO / WoL / 智慧插座）安全聲明') }}</div>
          <p>{{ $t('遠端強制斷電、重啟或休眠指令可能導致檔案系統毀損或未存檔資料遺失。操作前請確認電氣接線安全並妥善驗證異地備份。') }}</p>
        </div>

        <div class="rm-inset p-4 space-y-1.5">
          <div class="font-semibold rm-text">{{ $t('4. AI 生成程式碼與資安掃描聲明（AI Dev Studio）') }}</div>
          <p>{{ $t('由大型語言模型生成之程式碼、測試與報告僅供開發輔助參考。內建 AST 掃描與隔離沙盒為基礎防護，無法保證零漏洞或無著作權衝突；部署或公開推送至 GitHub 前須由使用者自行人工審查。') }}</p>
        </div>

        <div class="rm-inset p-4 space-y-1.5">
          <div class="font-semibold rm-text">{{ $t('5. 國際新聞 RSS 聚合與第三方版權聲明') }}</div>
          <p>{{ $t('新聞中心僅擷取各媒體公開 RSS/Atom 標題、簡短摘要與原始連結，所有內容著作權均歸原出版機構（BBC、NPR、CNA、CNBC、CoinDesk、Ars Technica、Hacker News 等）所有，僅限個人內網非商業閱讀，嚴禁未經授權轉載。') }}</p>
        </div>

        <div class="rm-inset p-4 space-y-1.5">
          <div class="font-semibold rm-text">{{ $t('6. 防火牆、合法授權使用與本地優先隱私聲明') }}</div>
          <p>{{ $t('網路探索與防火牆封鎖功能僅限使用於您合法擁有或獲授權之網段設備。本系統採 100% 本地優先架構，所有憑證與資料庫皆存放於您自有硬體，開發者不會收集任何個人資料或 API 金鑰；僅在您主動啟用外部整合時直接連線對應第三方服務。') }}</p>
        </div>

        <div class="rm-inset p-4 space-y-1.5">
          <div class="font-semibold rm-text">{{ $t('7. 第三方商標非隸屬聲明') }}</div>
          <p>{{ $t('介面所提及之 OKX、NVIDIA、Jetson、Raspberry Pi、Home Assistant、Google Home、Matter、Tailscale、Pi-hole、GitHub、Docker、ASUS、UGREEN 等商標均屬其各自權利人所有，本專案為獨立開源工具，與上述公司無任何官方合作或背書關係。') }}</p>
        </div>
      </div>

      <div class="px-6 py-4 border-t border-rack-border flex flex-wrap items-center justify-between gap-3">
        <div class="text-[11px] font-mono rm-text-muted">
          <template v-if="legalStatus?.accepted">
            {{ $t('已簽署同意 v{version} · {at}', { version: legalStatus.version, at: legalStatus.accepted_at }) }}
          </template>
          <template v-else>
            {{ $t('尚未記錄本版本（v{version}）之同意時間戳', { version: legalStatus?.version || '1.0' }) }}
          </template>
        </div>
        <div class="flex items-center gap-2">
          <button v-if="canAccept" @click="$emit('accept')" :disabled="accepting"
            class="px-4 py-2 rounded-lg text-xs font-medium rm-btn-primary disabled:opacity-50 transition">
            {{ accepting ? $t('記錄中...') : (legalStatus?.accepted ? $t('再次確認同意') : $t('我已閱讀並同意上述條款')) }}
          </button>
          <button v-else @click="$emit('close')" class="px-4 py-2 rounded-lg text-xs font-medium rm-btn-primary transition">
            {{ $t('我知道了') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
defineProps({
  open: { type: Boolean, default: false },
  legalStatus: { type: Object, default: () => ({}) },
  canAccept: { type: Boolean, default: false },
  accepting: { type: Boolean, default: false }
})
defineEmits(['close', 'accept'])
</script>
