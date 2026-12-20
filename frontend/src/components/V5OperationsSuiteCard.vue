<template>
  <section class="rm-card p-6 space-y-6">
    <div v-if="section === 'all' || section === 'tft_ops'" class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Rack Master v6.1 · 2.8" TFT · Maintenance</p>
        <h3 class="text-base font-semibold rm-text">{{ $t('2.8 吋實體螢幕控制台與系統維運快捷') }}</h3>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <button @click="runMorningBriefing" :disabled="busy" class="px-3 py-1.5 rounded-lg rm-btn-ghost transition">
          {{ $t('發送每日綜合晨報') }}
        </button>
        <button @click="runDbPrune" :disabled="busy" class="px-3 py-1.5 rounded-lg rm-btn-ghost transition">
          {{ $t('SQLite SD 卡瘦身清理') }}
        </button>
        <button @click="logoutAllDevices" :disabled="busy" class="px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-400 hover:bg-rose-500/10 transition">
          {{ $t('登出全部裝置') }}
        </button>
      </div>
    </div>

    <!-- 2.8 吋 ILI9341 方案 D 雙態觸控螢幕即時預覽與實體遠端控制台 (320×240) -->
    <div v-if="section === 'all' || section === 'tft_ops'" class="rm-inset p-4 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 flex-wrap">
          <div class="text-xs font-semibold rm-text">{{ $t('2.8 吋 320×240 SPI 觸控螢幕即時預覽（方案 D 雙態旗艦版）') }}</div>
          <span class="text-[10px] px-2 py-0.5 rounded-full font-mono border"
            :class="tftService.active ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35' : 'bg-zinc-500/15 rm-text-muted border-rack-border'">
            {{ tftService.active ? $t('● 實體螢幕服務運行中') : ('○ ' + (tftService.state || 'standby')) }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
          <button @click="wakeTftNow" :disabled="tftBusy"
            class="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold transition">
            {{ $t('💡 喚醒亮屏') }}
          </button>
          <button @click="restartTftDriver" :disabled="tftBusy"
            class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border font-semibold transition">
            {{ $t('🔄 重啟螢幕驅動') }}
          </button>
        </div>
      </div>

      <!-- 畫面即時切換（點擊同步預覽並推送到實體 2.8 吋螢幕） -->
      <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
        <span class="rm-text-muted mr-1">{{ $t('切換畫面：') }}</span>
        <button v-for="s in tftScreens" :key="s.id" @click="selectTftScreen(s.id, true)"
          class="px-2.5 py-1 rounded-md border transition"
          :class="tftScreen === s.id ? 'rm-btn-primary border-transparent' : 'rm-btn-ghost border-rack-border'">
          {{ s.label }}
        </button>
      </div>

      <div class="flex flex-col lg:flex-row items-start gap-5">
        <div class="space-y-2 shrink-0">
          <img :src="tftPreviewUrl" alt="TFT 320x240 Preview"
            class="w-[320px] h-[240px] rounded-xl border-2 border-rack-border bg-black object-contain" />
          <div class="flex items-center justify-between gap-2 text-[11px]">
            <span class="font-mono rm-text-muted">ILI9341 SPI0 + XPT2046 SPI1</span>
            <button @click="refreshTft" class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border">{{ $t('刷新螢幕預覽') }}</button>
          </div>
        </div>

        <!-- 實體 2.8 吋螢幕硬體控制選項（亮度 / 待機風格 / 主題 / 自動息屏） -->
        <div class="flex-1 w-full space-y-3 text-xs">
          <!-- 背光亮度 -->
          <div class="space-y-1.5">
            <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('🔆 背光亮度控制') }}</div>
            <div class="flex flex-wrap gap-1.5">
              <button v-for="b in brightnessOpts" :key="String(b.val)" @click="applyTftControl({ brightness: b.val })" :disabled="tftBusy"
                class="px-2.5 py-1 rounded-lg border text-[11px] font-medium transition"
                :class="tftCtrl.brightness === b.val ? 'bg-amber-500/20 text-amber-300 border-amber-400/50' : 'rm-btn-ghost border-rack-border'">
                {{ b.label }}
              </button>
            </div>
          </div>

          <!-- 待機看板風格 -->
          <div class="space-y-1.5">
            <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('🎨 待機畫面風格') }}</div>
            <div class="flex flex-wrap gap-1.5">
              <button v-for="st in standbyStyleOpts" :key="st.val" @click="applyTftControl({ standby_style: st.val, screen: 'standby' })" :disabled="tftBusy"
                class="px-2.5 py-1 rounded-lg border text-[11px] font-medium transition"
                :class="tftCtrl.standby_style === st.val ? 'bg-sky-500/20 text-sky-400 border-sky-400/50' : 'rm-btn-ghost border-rack-border'">
                {{ st.label }}
              </button>
            </div>
          </div>

          <!-- 主題與自動息屏 -->
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
            <div class="space-y-1.5">
              <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('🌓 螢幕顯示主題') }}</div>
              <div class="flex gap-1.5">
                <button @click="applyTftControl({ theme: 'dark' })" :disabled="tftBusy"
                  class="flex-1 px-2.5 py-1.5 rounded-lg border text-[11px] font-medium transition"
                  :class="tftCtrl.theme === 'dark' ? 'bg-sky-500/20 text-sky-400 border-sky-400/50' : 'rm-btn-ghost border-rack-border'">
                  {{ $t('🌙 極簡曜石黑') }}
                </button>
                <button @click="applyTftControl({ theme: 'light' })" :disabled="tftBusy"
                  class="flex-1 px-2.5 py-1.5 rounded-lg border text-[11px] font-medium transition"
                  :class="tftCtrl.theme === 'light' ? 'bg-sky-500/20 text-sky-400 border-sky-400/50' : 'rm-btn-ghost border-rack-border'">
                  {{ $t('☀️ 瑞士極簡白') }}
                </button>
              </div>
            </div>

            <div class="space-y-1.5">
              <div class="text-[11px] font-semibold rm-text-secondary">{{ $t('⏱️ 閒置自動息屏時間') }}</div>
              <select :value="tftCtrl.idle_sleep_secs" @change="applyTftControl({ idle_sleep_secs: Number($event.target.value) })" :disabled="tftBusy"
                class="w-full px-2.5 py-1.5 rounded-lg bg-rack-dark border border-rack-border text-xs rm-text outline-none">
                <option :value="0">{{ $t('永不息屏 (保持常亮)') }}</option>
                <option :value="60">{{ $t('閒置 1 分鐘息屏') }}</option>
                <option :value="300">{{ $t('閒置 5 分鐘息屏 (預設)') }}</option>
                <option :value="900">{{ $t('閒置 15 分鐘息屏') }}</option>
              </select>
            </div>
          </div>

          <div class="text-[11px] rm-text-muted font-mono pt-1 border-t border-rack-border/60">
            LCD(SPI0): CS=8 SDI=10 SDO=9 SCK=11 DC=24 RST=25 LED=12 · Touch(SPI1): T_CS=18 T_DO=19 T_DIN=20 T_CLK=21 T_IRQ=23
          </div>
        </div>
      </div>
    </div>

    <!-- iPhone 6 (iOS 12.5.7 / checkra1n) 4.7 吋高清觸控副屏與電池膨脹防護控制台 -->
    <div v-if="section === 'all' || section === 'tft_ops'" class="rm-inset p-4 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 flex-wrap">
          <div class="text-xs font-semibold rm-text">{{ $t('📱 iPhone 6 4.7 吋高清副屏與越獄控制 (iOS 12 Kiosk)') }}</div>
          <span class="text-[10px] px-2 py-0.5 rounded-full font-mono border"
            :class="iphone.usb?.connected ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35' : 'bg-zinc-500/15 rm-text-muted border-rack-border'">
            {{ iphone.usb?.connected ? $t('● USB 已連接') : $t('○ USB 未連接') }}
          </span>
          <span class="text-[10px] px-2 py-0.5 rounded-full font-mono border"
            :class="iphone.ssh?.reachable ? 'bg-sky-500/15 text-sky-400 border-sky-500/35' : 'bg-zinc-500/15 rm-text-muted border-rack-border'">
            {{ iphone.ssh?.reachable ? $t('● 越獄 SSH 在線') : $t('○ SSH 未連線') }}
          </span>
          <span v-if="typeof iphone.battery_pct === 'number'" class="text-[10px] px-2 py-0.5 rounded-full font-mono border bg-amber-500/15 text-amber-300 border-amber-500/35">
            {{ iphone.charging ? '⚡' : '🔋' }} {{ iphone.battery_pct }}%
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
          <button @click="loadIphoneStatus(true)" :disabled="iphoneBusy"
            class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border transition">
            {{ $t('🔍 偵測裝置') }}
          </button>
          <button @click="issueKioskPairUrl" :disabled="iphoneBusy"
            class="px-2.5 py-1 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold transition">
            {{ $t('🔗 複製 365 天副屏配對網址') }}
          </button>
        </div>
      </div>

      <!-- 主控工具鏈 & 裝置資訊列 -->
      <div class="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
        <div class="p-3 rounded-xl bg-rack-panel border border-rack-border space-y-1">
          <div class="text-[11px] rm-text-muted">{{ $t('Pi 4 越獄與 USB 工具鏈') }}</div>
          <div class="flex flex-wrap gap-1.5 font-mono text-[10px]">
            <span class="px-1.5 py-0.5 rounded border" :class="iphone.toolchain?.usbmuxd ? 'border-emerald-500/40 text-emerald-400' : 'border-rack-border rm-text-muted'">usbmuxd</span>
            <span class="px-1.5 py-0.5 rounded border" :class="iphone.toolchain?.ideviceinfo ? 'border-emerald-500/40 text-emerald-400' : 'border-rack-border rm-text-muted'">libimobiledevice</span>
            <span class="px-1.5 py-0.5 rounded border" :class="iphone.toolchain?.checkra1n ? 'border-emerald-500/40 text-emerald-400' : 'border-rack-border rm-text-muted'">checkra1n</span>
            <span class="px-1.5 py-0.5 rounded border" :class="iphone.toolchain?.iproxy ? 'border-emerald-500/40 text-emerald-400' : 'border-rack-border rm-text-muted'">iproxy</span>
          </div>
          <div class="text-[11px] rm-text-muted pt-0.5">
            {{ iphone.usb?.connected ? `${iphone.usb.device_name || iphone.usb.product_type || 'iPhone'} · iOS ${iphone.usb.ios_version || '--'}` : $t('請以 Lightning 線接上 Pi 4 USB 並點選「信任此電腦」') }}
          </div>
        </div>

        <div class="p-3 rounded-xl bg-rack-panel border border-rack-border space-y-1">
          <div class="text-[11px] rm-text-muted">{{ $t('iOS 12 專屬副屏入口') }}</div>
          <div class="font-mono text-[11px] text-sky-400 break-all">{{ iphone.config?.kiosk_url || '/kiosk' }}</div>
          <div class="text-[10px] rm-text-muted">{{ $t('純 ES5 語法 · 1 GB RAM 零當機 · 可加入主畫面全螢幕') }}</div>
        </div>

        <div class="p-3 rounded-xl bg-rack-panel border border-rack-border space-y-1.5">
          <div class="text-[11px] rm-text-muted">{{ $t('越獄後遠端快控 (OpenSSH)') }}</div>
          <div class="flex flex-wrap gap-1.5 text-[11px]">
            <button @click="runIphoneCmd('open_kiosk')" :disabled="iphoneBusy" class="px-2 py-1 rounded-md rm-btn-ghost border border-rack-border">{{ $t('開啟副屏') }}</button>
            <button @click="runIphoneCmd('alert_beep')" :disabled="iphoneBusy" class="px-2 py-1 rounded-md rm-btn-ghost border border-rack-border">{{ $t('警報響鈴') }}</button>
            <button @click="runIphoneCmd('usb_tunnel')" :disabled="iphoneBusy" class="px-2 py-1 rounded-md rm-btn-ghost border border-rack-border">{{ $t('USB 隧道') }}</button>
            <button @click="runIphoneCmd('respring')" :disabled="iphoneBusy" class="px-2 py-1 rounded-md rm-btn-ghost border border-rack-border">{{ $t('重載桌面') }}</button>
          </div>
        </div>
      </div>

      <!-- SSH 連線設定與 40%–75% 電池膨脹防護 -->
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs pt-1">
        <div class="p-3 rounded-xl bg-rack-panel border border-rack-border space-y-2">
          <div class="font-semibold rm-text">{{ $t('🔐 越獄 SSH 連線設定（加密保存）') }}</div>
          <div class="grid grid-cols-3 gap-2">
            <select v-model="iphoneForm.connection_mode" class="px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text outline-none">
              <option value="usb">{{ $t('USB 隧道') }}</option>
              <option value="wifi">Wi-Fi</option>
            </select>
            <input v-model="iphoneForm.host" type="text" placeholder="127.0.0.1"
              class="px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono outline-none" />
            <input v-model.number="iphoneForm.port" type="number" placeholder="2222"
              class="px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono outline-none" />
          </div>
          <div class="grid grid-cols-2 gap-2">
            <input v-model="iphoneForm.username" type="text" placeholder="root"
              class="px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono outline-none" />
            <input v-model="iphoneForm.ssh_password" type="password"
              :placeholder="iphone.config?.has_ssh_password ? $t('已加密保存（留空不改）') : $t('輸入越獄 SSH 密碼')"
              class="px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text outline-none" />
          </div>
        </div>

        <div class="p-3 rounded-xl bg-rack-panel border border-rack-border space-y-2">
          <div class="flex items-center justify-between gap-2">
            <div class="font-semibold rm-text">{{ $t('🔋 電池防膨脹保護（40%–75% 循環充電）') }}</div>
            <label class="flex items-center gap-1.5 text-[11px] rm-text-secondary cursor-pointer">
              <input v-model="iphoneForm.battery_guard_enabled" type="checkbox" class="rounded" />
              <span>{{ $t('啟用自動斷復電') }}</span>
            </label>
          </div>
          <div class="grid grid-cols-3 gap-2">
            <input v-model="iphoneForm.ha_charger_entity" type="text" placeholder="switch.iphone_charger"
              class="col-span-3 sm:col-span-1 px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono outline-none" />
            <input v-model.number="iphoneForm.battery_min" type="number" min="15" max="70"
              class="px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono outline-none" />
            <input v-model.number="iphoneForm.battery_max" type="number" min="50" max="95"
              class="px-2 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono outline-none" />
          </div>
          <div class="flex flex-wrap items-center justify-between gap-2 pt-0.5">
            <label class="flex items-center gap-1.5 text-[11px] rm-text-muted cursor-pointer">
              <input v-model="iphoneForm.auto_night_dim" type="checkbox" class="rounded" />
              <span>{{ $t('跟隨機櫃夜間模式自動黑屏時鐘') }}</span>
            </label>
            <div class="flex items-center gap-1.5">
              <button @click="runIphoneGuardCheck" :disabled="iphoneBusy"
                class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border text-[11px]">
                {{ $t('立即巡檢保護') }}
              </button>
              <button @click="saveIphoneConfig" :disabled="iphoneBusy"
                class="px-3 py-1 rounded-lg rm-btn-primary text-[11px] font-semibold">
                {{ $t('儲存副屏設定') }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- Google 帳號 YouTube Music 個人化推薦綁定（加密保存於 SQLite Vault） -->
      <div class="p-3 rounded-xl bg-rack-panel border border-rack-border space-y-2.5 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 flex-wrap">
            <div class="font-semibold rm-text">{{ $t('🎧 Google YouTube Music 個人化推薦綁定（同步至 iPhone 6 音樂點歌台）') }}</div>
            <span class="text-[10px] px-2 py-0.5 rounded-full font-mono border"
              :class="ytm.linked ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35' : 'bg-zinc-500/15 rm-text-muted border-rack-border'">
              {{ ytm.linked ? ($t('● 已綁定：') + (ytm.account_name || 'YouTube Music')) : $t('○ 尚未綁定') }}
            </span>
          </div>
          <button v-if="ytm.linked" @click="unlinkYtm" :disabled="ytmBusy"
            class="px-2.5 py-1 rounded-lg border border-rose-500/40 text-rose-400 hover:bg-rose-500/10 text-[11px] transition">
            {{ $t('解除綁定') }}
          </button>
        </div>
        <div class="text-[11px] rm-text-muted leading-relaxed">
          {{ $t('步驟：1) 在瀏覽器開啟 music.youtube.com（確認已登入 Google）→ 2) 按 F12 切到「網路 (Network)」篩選輸入 browse 並點頁面上的「媒體庫」→ 3) 對任一筆 browse 按右鍵「複製為 cURL」貼到下方送出即可（憑證全程以 AES-GCM 加密存於本機，絕不外傳）。') }}
        </div>
        <div class="flex flex-col sm:flex-row gap-2">
          <textarea v-model="ytmRawInput" rows="2"
            :placeholder="$t('貼上從 music.youtube.com 複製的 cURL 或 Request Headers...')"
            class="flex-1 px-2.5 py-1.5 rounded-lg bg-rack-dark border border-rack-border rm-text font-mono text-[11px] outline-none resize-y"></textarea>
          <button @click="bindYtmAccount" :disabled="ytmBusy || !ytmRawInput.trim()"
            class="px-3.5 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white font-semibold text-xs shrink-0 self-end sm:self-stretch transition">
            {{ ytmBusy ? $t('⏳ 驗證中...') : $t('🔗 驗證並加密綁定') }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="section !== 'tft_ops'" class="grid grid-cols-1 gap-4 text-xs" :class="section === 'all' ? 'lg:grid-cols-2' : ''">
      <!-- v4.3 區網裝置盤點與陌生裝置偵測 -->
      <div v-if="section === 'all' || section === 'lan'" class="rm-inset p-4 space-y-3">
        <div class="flex items-center justify-between gap-2">
          <div>
            <div class="font-semibold rm-text">{{ $t('區網裝置盤點與陌生裝置偵測') }}</div>
            <div class="text-[11px] rm-text-muted">
              {{ $t('總裝置 {total} 台 · 陌生未登記 {unk} 台', { total: lan.total || 0, unk: lan.unknown_count || 0 }) }}
            </div>
          </div>
          <button @click="loadLan(true)" class="px-2.5 py-1 rounded-md rm-btn-ghost text-[11px]">{{ $t('立即掃描') }}</button>
        </div>
        <div class="space-y-1.5 max-h-48 overflow-y-auto">
          <div v-for="d in (lan.devices || []).slice(0, 12)" :key="d.mac + d.ip"
            class="px-3 py-2 rounded-lg bg-rack-panel border border-rack-border flex items-center justify-between gap-2">
            <div class="min-w-0">
              <div class="font-mono rm-text truncate">{{ d.ip }} · {{ d.label }}</div>
              <div class="text-[10px] font-mono rm-text-muted">{{ d.mac }} · {{ d.vendor }}</div>
            </div>
            <button v-if="!d.trusted" @click="trustDevice(d.mac)"
              class="px-2 py-0.5 rounded border border-amber-500/40 text-amber-400 text-[10px] shrink-0">
              {{ $t('設為信任') }}
            </button>
            <span v-else class="text-[10px] text-emerald-400 font-mono shrink-0">{{ $t('已信任') }}</span>
          </div>
          <div v-if="!(lan.devices || []).length" class="text-center py-4 rm-text-muted">{{ $t('尚無區網裝置紀錄') }}</div>
        </div>
      </div>

      <!-- v4.3 UPS 不斷電監控與停電安全關機 -->
      <div v-if="section === 'all' || section === 'ups' || section === 'nas_files'" class="rm-inset p-4 space-y-3">
        <template v-if="section === 'all' || section === 'ups'">
        <div class="flex items-center justify-between gap-2">
          <div>
            <div class="font-semibold rm-text">{{ $t('UPS 不斷電系統與停電安全關機') }}</div>
            <div class="text-[11px] rm-text-muted">{{ ups.note || '--' }}</div>
          </div>
          <button @click="testUpsPlan" class="px-2.5 py-1 rounded-md rm-btn-ghost text-[11px]">{{ $t('乾跑關機演練') }}</button>
        </div>
        <div class="grid grid-cols-3 gap-2">
          <div class="p-2.5 rounded-lg bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('電量') }}</div>
            <div class="text-sm font-semibold font-mono rm-text mt-0.5">{{ ups.battery_pct ?? 100 }}%</div>
          </div>
          <div class="p-2.5 rounded-lg bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('負載 / 電壓') }}</div>
            <div class="text-sm font-semibold font-mono rm-text mt-0.5">{{ ups.load_pct ?? 0 }}% · {{ ups.input_voltage ?? 110 }}V</div>
          </div>
          <div class="p-2.5 rounded-lg bg-rack-panel border border-rack-border">
            <div class="text-[10px] rm-text-muted">{{ $t('自動關機門檻') }}</div>
            <div class="text-sm font-semibold font-mono text-amber-400 mt-0.5">{{ ups.config?.shutdown_battery_pct ?? 25 }}%</div>
          </div>
        </div>
        </template>
        <!-- v5.0 沙盒 NAS 網頁檔案總管（v8.5 支援拖曳資料夾／多檔上傳與預估時間） -->
        <div v-if="section === 'all' || section === 'nas_files'"
          :class="[section === 'all' ? 'pt-2 border-t border-rack-border' : '', nasDragging ? 'ring-2 ring-sky-400 rounded-xl p-2 bg-sky-500/10' : '']"
          class="space-y-2.5 transition"
          @dragenter.prevent="nasDragging = true"
          @dragover.prevent="nasDragging = true"
          @dragleave.prevent="nasDragging = false"
          @drop.prevent="onNasDrop">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <span class="font-semibold rm-text">{{ $t('NAS 共享檔案總管') }} ({{ nasFiles.current_path || '/' }})</span>
              <button v-if="nasFiles.current_path" @click="goNasParent"
                class="px-2 py-0.5 rounded border border-rack-border rm-btn-ghost text-[11px]">
                {{ $t('⬆ 上一層') }}
              </button>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <input ref="nasFileInput" type="file" multiple @change="onNasFilesPicked" class="hidden" />
              <input ref="nasFolderInput" type="file" webkitdirectory directory multiple @change="onNasFolderPicked" class="hidden" />
              <button @click="nasFileInput?.click()" :disabled="nasUploading" class="px-2.5 py-1 rounded border border-rack-border rm-btn-ghost text-[11px]">
                {{ $t('📄 上傳檔案') }}
              </button>
              <button @click="nasFolderInput?.click()" :disabled="nasUploading" class="px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-semibold">
                {{ $t('📂 上傳資料夾') }}
              </button>
              <input v-model="newFolderName" type="text" :placeholder="$t('新資料夾名稱')"
                class="w-28 rounded border border-rack-border bg-rack-panel px-2 py-1 text-[11px]" />
              <button @click="mkdirNas" :disabled="!newFolderName" class="px-2.5 py-1 rounded rm-btn-primary text-[11px]">{{ $t('建立') }}</button>
            </div>
          </div>

          <!-- 拖曳提示區 -->
          <div class="px-3 py-2 rounded-lg border border-dashed text-[11px] flex items-center justify-between gap-2 transition"
            :class="nasDragging ? 'border-sky-400 bg-sky-500/15 text-sky-300' : 'border-rack-border rm-text-muted'">
            <span>{{ nasDragging ? $t('放開滑鼠立即上傳至目前目錄！') : $t('💡 可直接將電腦上的檔案或整個資料夾拖曳至此區上傳（自動建立子資料夾）') }}</span>
          </div>

          <!-- NAS 上傳進度與 ETA -->
          <div v-if="nasUploading" class="p-2.5 rounded-lg bg-rack-panel border border-sky-500/40 space-y-1.5 text-[11px]">
            <div class="flex items-center justify-between gap-2 font-mono">
              <span class="truncate rm-text">{{ $t('上傳中 ({cur}/{tot})：{name}', { cur: nasUpProg.cur, tot: nasUpProg.tot, name: nasUpProg.name }) }}</span>
              <div class="flex items-center gap-2 shrink-0">
                <span class="text-sky-400">{{ nasUpProg.pct }}%</span>
                <span class="text-amber-400">{{ $t('剩餘 {eta}', { eta: nasUpProg.eta }) }}</span>
                <button @click="nasUploadCancelled = true" class="text-rose-400 hover:underline">{{ $t('取消') }}</button>
              </div>
            </div>
            <div class="w-full h-1.5 rounded-full bg-slate-800 overflow-hidden">
              <div class="h-full bg-sky-500 transition-all" :style="{ width: nasUpProg.pct + '%' }"></div>
            </div>
          </div>

          <div class="space-y-1 max-h-56 overflow-y-auto">
            <div v-for="f in (nasFiles.entries || [])" :key="f.path"
              class="px-2.5 py-1.5 rounded bg-rack-panel border border-rack-border flex items-center justify-between gap-2 text-[11px]">
              <button @click="f.is_dir ? loadNasFiles(f.path) : null" class="font-mono rm-text truncate text-left">
                {{ f.is_dir ? '📁' : '📄' }} {{ f.name }}
              </button>
              <div class="flex items-center gap-1.5 shrink-0">
                <a v-if="!f.is_dir" :href="nasDownloadUrl(f.path)" class="text-sky-400">{{ $t('下載') }}</a>
                <button @click="deleteNasItem(f.path)" class="text-rose-400">{{ $t('刪除') }}</button>
              </div>
            </div>
            <div v-if="!(nasFiles.entries || []).length" class="text-center py-2 rm-text-muted text-[11px]">{{ $t('共享目錄目前為空') }}</div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import { collectDroppedEntries, collectInputEntries, formatDuration } from '../utils/dropUpload'

const { t } = useI18n()
const props = defineProps({
  section: { type: String, default: 'all' } // 'all' | 'tft_ops' | 'lan' | 'ups' | 'nas_files'
})
const emit = defineEmits(['toast'])

const busy = ref(false)
const lan = ref({ devices: [], total: 0, unknown_count: 0 })
const ups = ref({ battery_pct: 100, load_pct: 0, input_voltage: 110, config: {} })
const nasFiles = ref({ current_path: '', entries: [] })
const newFolderName = ref('')
const nasDragging = ref(false)
const nasUploading = ref(false)
const nasUploadCancelled = ref(false)
const nasFileInput = ref(null)
const nasFolderInput = ref(null)
const nasUpProg = reactive({ cur: 0, tot: 0, pct: 0, name: '', eta: '--' })
const tftScreen = ref('standby')
const tftNonce = ref(Date.now())
const tftBusy = ref(false)
const tftService = ref({ active: false, state: '' })
const tftCtrl = reactive({
  screen: 'standby',
  theme: 'dark',
  standby_style: 0,
  brightness: null,
  idle_standby_secs: 30,
  idle_sleep_secs: 300,
})

const tftScreens = computed(() => [
  { id: 'standby', label: t('待機看板') },
  { id: 'overview', label: t('總覽') },
  { id: 'nodes', label: t('節點') },
  { id: 'quant', label: t('量化') },
  { id: 'quick', label: t('巨型快控') },
  { id: 'quick2', label: t('快控第 2 頁') },
  { id: 'qr', label: t('掃碼直連') },
  { id: 'settings', label: t('螢幕設定') }
])

const brightnessOpts = computed(() => [
  { val: null, label: t('✨ 自動調光') },
  { val: 0, label: t('🌑 息屏 0%') },
  { val: 15, label: t('🌙 微亮 15%') },
  { val: 50, label: t('🌤️ 舒適 50%') },
  { val: 100, label: t('☀️ 全亮 100%') },
])

const standbyStyleOpts = computed(() => [
  { val: 0, label: t('綜合看板') },
  { val: 1, label: t('翻頁大鐘') },
  { val: 2, label: t('量化行情') },
  { val: 3, label: t('功耗波形') },
])

const tftPreviewUrl = computed(() => {
  return `/api/tft/preview.png?screen=${tftScreen.value}&theme=${tftCtrl.theme}&style=${tftCtrl.standby_style}&_t=${tftNonce.value}`
})

async function loadTftControl() {
  try {
    const res = await apiFetch('/api/tft/control')
    if (res.service) tftService.value = res.service
    if (res.control) {
      tftCtrl.screen = res.control.screen || 'standby'
      tftCtrl.theme = res.control.theme || 'dark'
      tftCtrl.standby_style = Number(res.control.standby_style || 0)
      tftCtrl.brightness = res.control.brightness === undefined ? null : res.control.brightness
      tftCtrl.idle_standby_secs = Number(res.control.idle_standby_secs ?? 30)
      tftCtrl.idle_sleep_secs = Number(res.control.idle_sleep_secs ?? 300)
      tftScreen.value = tftCtrl.screen
    }
  } catch {}
}

const iphoneBusy = ref(false)
const iphone = ref({ config: {}, toolchain: {}, usb: {}, ssh: {}, battery_pct: null, charging: null })
const iphoneForm = reactive({
  connection_mode: 'usb',
  host: '127.0.0.1',
  port: 2222,
  username: 'root',
  ssh_password: '',
  ha_charger_entity: '',
  battery_min: 40,
  battery_max: 75,
  battery_guard_enabled: false,
  auto_night_dim: true,
})

async function loadIphoneStatus(force = false) {
  iphoneBusy.value = true
  try {
    const res = await apiFetch(`/api/kiosk/iphone/status?force=${force ? 'true' : 'false'}`)
    iphone.value = res
    if (res.config) {
      iphoneForm.connection_mode = res.config.connection_mode || 'usb'
      iphoneForm.host = res.config.host || '127.0.0.1'
      iphoneForm.port = Number(res.config.port || 2222)
      iphoneForm.username = res.config.username || 'root'
      iphoneForm.ha_charger_entity = res.config.ha_charger_entity || ''
      iphoneForm.battery_min = Number(res.config.battery_min || 40)
      iphoneForm.battery_max = Number(res.config.battery_max || 75)
      iphoneForm.battery_guard_enabled = !!res.config.battery_guard_enabled
      iphoneForm.auto_night_dim = res.config.auto_night_dim !== false
    }
  } catch {} finally {
    iphoneBusy.value = false
  }
}

async function saveIphoneConfig() {
  iphoneBusy.value = true
  try {
    const body = { ...iphoneForm }
    if (!body.ssh_password) delete body.ssh_password
    await apiFetch('/api/kiosk/iphone/config', { method: 'POST', body })
    iphoneForm.ssh_password = ''
    emit('toast', t('✓ 已儲存 iPhone 6 副屏與電池保護設定'))
    await loadIphoneStatus(true)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    iphoneBusy.value = false
  }
}

async function issueKioskPairUrl() {
  iphoneBusy.value = true
  try {
    const res = await apiFetch('/api/kiosk/issue-token', { method: 'POST', body: {} })
    const pairUrl = `${res.kiosk_url}#ktoken=${encodeURIComponent(res.token)}`
    try {
      await navigator.clipboard.writeText(pairUrl)
      emit('toast', t('✓ 已複製 365 天免登入副屏配對網址！直接在 iPhone 6 Safari 開啟即可'))
    } catch {
      window.prompt(t('請複製此配對網址於 iPhone 6 Safari 開啟：'), pairUrl)
    }
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    iphoneBusy.value = false
  }
}

async function runIphoneCmd(action) {
  iphoneBusy.value = true
  try {
    await apiFetch('/api/kiosk/iphone/command', { method: 'POST', body: { action } })
    emit('toast', t('✓ 已送出 iPhone 6 遠端指令：{act}', { act: action }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    iphoneBusy.value = false
  }
}

async function runIphoneGuardCheck() {
  iphoneBusy.value = true
  try {
    const res = await apiFetch('/api/kiosk/iphone/guard-check', { method: 'POST', body: {} })
    emit('toast', res.status === 'ok'
      ? t('✓ 電池保護巡檢完成：目前 {pct}%（動作：{act}）', { pct: res.battery_pct, act: res.action })
      : (res.reason || res.status))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    iphoneBusy.value = false
  }
}

const ytmBusy = ref(false)
const ytm = ref({ linked: false, account_name: '', channel_handle: '' })
const ytmRawInput = ref('')

async function loadYtmStatus() {
  try {
    ytm.value = await apiFetch('/api/kiosk/music/ytm/status')
  } catch {}
}

async function bindYtmAccount() {
  if (!ytmRawInput.value.trim()) return
  ytmBusy.value = true
  try {
    const res = await apiFetch('/api/kiosk/music/ytm/auth', {
      method: 'POST',
      body: { raw_input: ytmRawInput.value }
    })
    ytm.value = res
    ytmRawInput.value = ''
    emit('toast', t('✓ 已加密綁定 YouTube Music 帳號：{name}，iPhone 6 即可同步個人推薦！', { name: res.account_name || 'YouTube Music' }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    ytmBusy.value = false
  }
}

async function unlinkYtm() {
  if (!window.confirm(t('確定解除 YouTube Music 帳號綁定並清除加密憑證？'))) return
  ytmBusy.value = true
  try {
    ytm.value = await apiFetch('/api/kiosk/music/ytm/auth', { method: 'DELETE' })
    emit('toast', t('✓ 已解除 YouTube Music 帳號綁定'))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    ytmBusy.value = false
  }
}

async function applyTftControl(patch) {
  tftBusy.value = true
  try {
    const res = await apiFetch('/api/tft/control', { method: 'POST', body: patch })
    if (res.service) tftService.value = res.service
    if (res.control) {
      tftCtrl.screen = res.control.screen || tftCtrl.screen
      tftCtrl.theme = res.control.theme || tftCtrl.theme
      tftCtrl.standby_style = Number(res.control.standby_style || 0)
      tftCtrl.brightness = res.control.brightness === undefined ? null : res.control.brightness
      tftCtrl.idle_sleep_secs = Number(res.control.idle_sleep_secs ?? 300)
      tftScreen.value = tftCtrl.screen
    }
    tftNonce.value = Date.now()
    emit('toast', t('✓ 已即時同步設定至 2.8 吋實體螢幕'))
  } catch (e) {
    emit('toast', e.message || t('螢幕設定失敗'), 'error')
  } finally {
    tftBusy.value = false
  }
}

function selectTftScreen(id, syncHardware = false) {
  tftScreen.value = id
  tftNonce.value = Date.now()
  if (syncHardware) {
    applyTftControl({ screen: id })
  }
}

async function wakeTftNow() {
  await applyTftControl({ brightness: tftCtrl.brightness === 0 ? 100 : tftCtrl.brightness, screen: tftScreen.value })
}

async function restartTftDriver() {
  tftBusy.value = true
  try {
    const res = await apiFetch('/api/tft/restart', { method: 'POST', body: {} })
    if (res.service) tftService.value = res.service
    emit('toast', res.message || t('已重啟 2.8 吋實體螢幕驅動'), res.ok ? 'info' : 'error')
  } catch (e) {
    emit('toast', e.message || t('重啟失敗'), 'error')
  } finally {
    tftBusy.value = false
  }
}

function refreshTft() {
  tftNonce.value = Date.now()
  loadTftControl()
}

async function loadLan(refresh = false) {
  try {
    lan.value = await apiFetch(`/api/lan/devices?refresh=${refresh ? 'true' : 'false'}`)
  } catch {}
}

async function trustDevice(mac) {
  try {
    const res = await apiFetch('/api/lan/trust', { method: 'POST', body: { mac, label: '已信任區網裝置', trusted: true } })
    lan.value = res.overview || lan.value
    emit('toast', t('已將 {mac} 加入區網信任名單', { mac }))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function loadUps() {
  try {
    ups.value = await apiFetch('/api/ups/status')
  } catch {}
}

async function testUpsPlan() {
  try {
    const res = await apiFetch('/api/ups/test-sequence', { method: 'POST' })
    emit('toast', t('UPS 停電安全關機乾跑演練通過（共 {n} 道步驟）', { n: (res.steps || []).length }))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function loadNasFiles(path = '') {
  try {
    nasFiles.value = await apiFetch(`/api/nas/files?path=${encodeURIComponent(path)}`)
  } catch {}
}

async function mkdirNas() {
  const base = nasFiles.value.current_path ? `${nasFiles.value.current_path}/` : ''
  try {
    const res = await apiFetch('/api/nas/files/mkdir', { method: 'POST', body: { path: base + newFolderName.value } })
    nasFiles.value = res.listing || nasFiles.value
    newFolderName.value = ''
    emit('toast', t('已建立共享資料夾'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

async function deleteNasItem(p) {
  try {
    await apiFetch(`/api/nas/files?path=${encodeURIComponent(p)}`, { method: 'DELETE' })
    await loadNasFiles(nasFiles.value.current_path || '')
    emit('toast', t('已刪除指定項目'))
  } catch (e) {
    emit('toast', e.message, 'error')
  }
}

function nasDownloadUrl(p) {
  return `/api/nas/files/download?path=${encodeURIComponent(p)}`
}

function goNasParent() {
  const cur = (nasFiles.value.current_path || '').replace(/^\/+|\/+$/g, '')
  if (!cur) return
  const parts = cur.split('/')
  parts.pop()
  loadNasFiles(parts.join('/'))
}

async function onNasDrop(ev) {
  nasDragging.value = false
  if (nasUploading.value) return
  const entries = await collectDroppedEntries(ev.dataTransfer)
  await uploadNasEntries(entries)
}

async function onNasFilesPicked(ev) {
  const entries = collectInputEntries(ev.target.files)
  if (nasFileInput.value) nasFileInput.value.value = ''
  await uploadNasEntries(entries)
}

async function onNasFolderPicked(ev) {
  const entries = collectInputEntries(ev.target.files)
  if (nasFolderInput.value) nasFolderInput.value.value = ''
  await uploadNasEntries(entries)
}

async function uploadNasEntries(entries) {
  if (!entries || !entries.length) return
  nasUploading.value = true
  nasUploadCancelled.value = false
  nasUpProg.cur = 0
  nasUpProg.tot = entries.length
  nasUpProg.pct = 0
  nasUpProg.eta = '--'
  const base = (nasFiles.value.current_path || '').replace(/^\/+|\/+$/g, '')
  const totalBytes = entries.reduce((a, it) => a + (it.file?.size || 0), 0)
  let doneBytes = 0
  const startTs = performance.now()
  let okCount = 0

  try {
    for (const it of entries) {
      if (nasUploadCancelled.value) break
      nasUpProg.cur += 1
      const cleanRel = (it.relPath || it.file.name).replace(/\\/g, '/').replace(/^\/+/, '')
      const targetPath = base ? `${base}/${cleanRel}` : cleanRel
      nasUpProg.name = cleanRel
      try {
        const resp = await fetch(`/api/nas/files/upload?path=${encodeURIComponent(targetPath)}`, {
          method: 'POST',
          body: it.file,
          credentials: 'same-origin'
        })
        if (resp.ok) okCount += 1
      } catch {}
      doneBytes += it.file?.size || 0
      const elapsed = Math.max(0.2, (performance.now() - startTs) / 1000)
      const frac = totalBytes > 0 ? doneBytes / totalBytes : nasUpProg.cur / nasUpProg.tot
      nasUpProg.pct = Math.min(100, Math.round(frac * 100))
      nasUpProg.eta = (frac > 0.02 && nasUpProg.cur < nasUpProg.tot) ? formatDuration((elapsed / frac) * (1 - frac)) : '0s'
    }
    emit('toast', nasUploadCancelled.value
      ? t('已取消上傳（已完成 {n} 個檔案）', { n: okCount })
      : t('已成功上傳 {n} 個檔案至 NAS！', { n: okCount }))
    await loadNasFiles(nasFiles.value.current_path || '')
  } finally {
    nasUploading.value = false
    nasUploadCancelled.value = false
  }
}

async function runMorningBriefing() {
  busy.value = true
  try {
    const res = await apiFetch('/api/system/morning-briefing?push_alert=true', { method: 'POST' })
    emit('toast', t('綜合晨報已生成（同步推播 {n} 個通道）', { n: res.pushed_channels || 0 }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function runDbPrune() {
  busy.value = true
  try {
    const res = await apiFetch('/api/system/maintenance/prune', { method: 'POST', body: {} })
    emit('toast', t('SQLite SD 卡瘦身完成（清理 {n} 筆舊紀錄）', { n: res.total_removed || 0 }))
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

async function logoutAllDevices() {
  if (!window.confirm(t('確定撤銷此帳號所有裝置的登入狀態？本機亦須重新登入。'))) return
  busy.value = true
  try {
    await apiFetch('/api/auth/logout-all', { method: 'POST' })
    emit('toast', t('已撤銷所有裝置憑證'))
    setTimeout(() => window.location.reload(), 800)
  } catch (e) {
    emit('toast', e.message, 'error')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (props.section === 'all' || props.section === 'tft_ops') {
    loadTftControl()
    loadIphoneStatus(false)
    loadYtmStatus()
  }
  if (props.section === 'all' || props.section === 'lan') loadLan(false)
  if (props.section === 'all' || props.section === 'ups') loadUps()
  if (props.section === 'all' || props.section === 'nas_files') loadNasFiles('')
})
</script>
