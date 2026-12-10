<template>
  <section class="rm-card p-6 space-y-5">
    <!-- 頂部：獨立 NAS 網頁快捷與關鍵指標 -->
    <div class="flex flex-wrap items-start justify-between gap-4 border-b border-rack-border pb-4">
      <div class="space-y-1">
        <p class="text-[11px] font-mono uppercase tracking-[0.16em] rm-text-muted">Rack Cloud NAS Control Center · v7.0</p>
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="text-lg font-semibold rm-text">{{ $t('獨立 NAS 雲端系統、帳號權限與全機櫃磁碟掛載中心') }}</h2>
          <span class="text-[11px] font-mono px-2 py-0.5 rounded-full border"
            :class="settings.enabled ? 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10' : 'border-rose-500/40 text-rose-400 bg-rose-500/10'">
            {{ settings.enabled ? $t('NAS 網頁運行中') : $t('NAS 網頁已暫停') }} :{{ settings.port || 8090 }}
          </span>
          <span v-if="pendingCount > 0" class="text-[11px] font-mono px-2 py-0.5 rounded-full border border-amber-500/40 text-amber-400 bg-amber-500/10">
            {{ $t('待審核帳號：{count}', { count: pendingCount }) }}
          </span>
          <span v-if="unmountedUsbCount > 0" class="text-[11px] font-mono px-2 py-0.5 rounded-full border border-sky-500/40 text-sky-400 bg-sky-500/10">
            {{ $t('發現未掛載 USB 硬碟：{count}', { count: unmountedUsbCount }) }}
          </span>
        </div>
        <p class="text-xs rm-text-muted">{{ $t('集中控管獨立 NAS 登入註冊驗證、群組與資料夾 ACL、空間配額及全機櫃 PCIe/USB 硬碟自動掛載') }}</p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <span v-if="lastSyncedAt" class="text-[11px] font-mono rm-text-muted">
          {{ $t('已同步') }} {{ lastSyncedAt }}
        </span>
        <button @click="loadOverview(false)" :disabled="loading" class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-rack-border text-xs">
          {{ loading ? $t('掃描中...') : $t('重新掃描全機櫃磁碟') }}
        </button>
        <a :href="portalHref" target="_blank" class="px-4 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold">
          {{ $t('開啟獨立 NAS 網頁 ↗') }}
        </a>
      </div>
    </div>

    <!-- 5 分頁導覽列 -->
    <div class="flex flex-wrap gap-2">
      <button v-for="tb in tabs" :key="tb.id" @click="activeTab = tb.id"
        class="px-3.5 py-2 rounded-xl text-xs font-semibold border transition"
        :class="activeTab === tb.id ? 'rm-btn-primary border-transparent' : 'rm-inset border-rack-border rm-text-secondary hover:border-sky-400/50'">
        {{ tb.label }}
        <span v-if="tb.badge" class="ml-1.5 px-1.5 py-0.5 rounded-full text-[10px] font-mono bg-black/20">{{ tb.badge }}</span>
      </button>
    </div>

    <!-- ==================== TAB 1: 全機櫃磁碟與 USB 掛載 ==================== -->
    <div v-if="activeTab === 'disks'" class="space-y-4">
      <!-- 個人 Home 預設儲存策略橫幅：HDD 優先 -> SSD -> 嚴禁 SD 卡 -->
      <div class="p-3.5 rounded-xl border border-emerald-500/35 bg-emerald-500/10 text-xs flex flex-wrap items-center justify-between gap-2">
        <div class="space-y-0.5">
          <div class="font-semibold text-emerald-300">{{ $t('個人 Home 儲存策略：HDD 優先 → 無 HDD 用 SSD → 禁用 SD 卡') }}</div>
          <div class="font-mono rm-text-secondary">
            {{ $t('目前預設 Home 磁碟') }}：
            <span class="rm-text font-semibold">{{ storage.default_home_disk?.label || $t('尚未掛載 HDD / SSD') }}</span>
            <span v-if="settings.default_home_root_path" class="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300">{{ $t('手動指定') }}</span>
            <span v-else class="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300">{{ $t('自動優選') }}</span>
          </div>
        </div>
        <button v-if="settings.default_home_root_path" @click="setDefaultHomeDisk('', '', '')" :disabled="busy"
          class="px-3 py-1 rounded-lg rm-btn-ghost border border-rack-border text-xs">
          {{ $t('切回自動 (HDD 優先 → SSD)') }}
        </button>
      </div>

      <div v-if="unmountedUsbCount > 0" class="p-3.5 rounded-xl border border-sky-500/40 bg-sky-500/10 text-xs text-sky-300 flex flex-wrap items-center justify-between gap-2">
        <span>{{ $t('偵測到 {count} 顆尚未掛載的外接 USB 硬碟／隨身碟，可直接於下方一鍵掛載並加入 NAS 共享空間！', { count: unmountedUsbCount }) }}</span>
      </div>

      <div class="flex flex-wrap gap-2 text-[11px] font-mono">
        <span v-for="n in storage.nodes" :key="n.node_id" class="px-2.5 py-1 rounded-lg border"
          :class="n.online ? 'border-emerald-500/35 text-emerald-400 bg-emerald-500/10' : 'border-rack-border rm-text-muted'">
          {{ n.node_name }}: {{ n.online ? $t('已連線 ({count} 磁碟)', { count: n.disk_count }) : $t('離線') }}
        </span>
      </div>

      <div v-if="!storage.disks.length" class="rm-inset p-8 text-center text-xs rm-text-muted">
        {{ $t('目前全機櫃尚未偵測到外接 USB 或擴充資料硬碟；插入 USB 硬碟後點擊上方「重新掃描全機櫃磁碟」即可立即顯示。') }}
      </div>

      <div v-else class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div v-for="d in storage.disks" :key="d.node_id + d.device" class="rm-inset p-4 space-y-3">
          <div class="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div class="flex items-center gap-2 flex-wrap">
                <span class="text-sm font-semibold rm-text">{{ d.model }}</span>
                <span class="text-[11px] font-mono px-2 py-0.5 rounded bg-rack-panel border border-rack-border rm-text-secondary">{{ d.device }}</span>
                <span v-if="d.media_type === 'HDD'" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40">HDD ★</span>
                <span v-else-if="d.media_type === 'SSD'" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/35">SSD</span>
                <span v-if="d.is_usb" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-400 border border-sky-500/30">USB</span>
                <span v-else-if="d.is_nvme" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400 border border-indigo-500/30">PCIe NVMe</span>
              </div>
              <div class="text-[11px] rm-text-muted font-mono mt-1">
                {{ d.node_name }} · {{ d.size_gb }} GB · {{ d.fstype || $t('未格式化') }}
                <span v-if="d.label"> · {{ d.label }}</span>
              </div>
            </div>
            <span class="text-[11px] font-mono px-2 py-0.5 rounded border"
              :class="d.mounted ? 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10' : 'border-amber-500/40 text-amber-400 bg-amber-500/10'">
              {{ d.mounted ? $t('已掛載') : $t('未掛載') }}
            </span>
          </div>

          <div v-if="d.mounted" class="text-xs font-mono space-y-1 bg-rack-panel rounded-lg p-2.5 border border-rack-border">
            <div class="flex justify-between gap-2">
              <span class="rm-text-muted">{{ $t('掛載點') }}</span>
              <span class="rm-text">{{ d.mountpoint }}</span>
            </div>
            <div class="flex justify-between gap-2">
              <span class="rm-text-muted">{{ $t('開機自動掛載') }}</span>
              <span :class="d.auto_mount ? 'text-emerald-400' : 'text-amber-400'">{{ d.auto_mount ? $t('已寫入 fstab') : $t('僅本次掛載') }}</span>
            </div>
            <div v-if="d.total_gb" class="flex justify-between gap-2">
              <span class="rm-text-muted">{{ $t('已用 / 總計') }}</span>
              <span class="rm-text">{{ d.used_gb }} / {{ d.total_gb }} GB ({{ d.use_pct }}%)</span>
            </div>
          </div>

          <!-- 已掛載操作：可自訂撥出容量 (GB) 與隔離子目錄匯入為 NAS 共享 -->
          <div v-if="d.mounted" class="space-y-2.5">
            <div class="flex flex-wrap items-center gap-2">
              <button @click="toggleImportBox(d)" :disabled="busy"
                class="px-3 py-1.5 rounded-lg rm-btn-primary text-xs font-semibold">
                {{ importOpen[diskKey(d)] ? $t('收合撥出設定') : (d.share_count > 0 ? $t('＋ 再撥出空間建立共享') : $t('＋ 匯入為 NAS 共享資料夾')) }}
              </button>
              <span v-if="d.share_count > 0" class="px-2.5 py-1.5 rounded-lg text-xs border border-emerald-500/35 text-emerald-400 bg-emerald-500/10 font-mono">
                {{ $t('已建 {count} 個共享', { count: d.share_count }) }}
                <span v-if="d.allocated_share_gb > 0"> · {{ d.allocated_share_gb }} GB</span>
              </span>
              <button v-if="d.media_type !== 'SD' && !isCurrentDefaultHome(d)"
                @click="setDefaultHomeDisk(d.node_id, d.mountpoint, `[${d.media_type || 'SSD'}] ${d.node_name} · ${d.mountpoint}`)" :disabled="busy"
                class="px-3 py-1.5 rounded-lg rm-btn-ghost border border-emerald-500/40 text-emerald-400 text-xs">
                {{ $t('設為預設 Home 磁碟') }}
              </button>
              <span v-else-if="isCurrentDefaultHome(d)" class="px-2.5 py-1.5 rounded-lg text-xs border border-sky-500/40 text-sky-300 bg-sky-500/10 font-mono">
                {{ $t('★ 預設 Home 磁碟') }}
              </span>
              <button v-if="d.can_unmount" @click="unmountDisk(d)" :disabled="busy"
                class="px-3 py-1.5 rounded-lg text-xs border border-rose-500/40 text-rose-400 hover:bg-rose-500/10">
                {{ $t('安全退出卸載') }}
              </button>
            </div>

            <!-- 自訂配額 GB ＋ 安全隔離子目錄匯入面板 -->
            <div v-if="importOpen[diskKey(d)]" class="bg-rack-panel rounded-xl p-3.5 border border-sky-500/35 space-y-3 text-xs">
              <div class="font-semibold text-sky-400">{{ $t('設定要從此硬碟撥出多少空間作為 NAS 共享資料夾') }}</div>
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <label class="space-y-1">
                  <span class="rm-text-muted">{{ $t('共享資料夾名稱') }}</span>
                  <input v-model="importForm(d).name" class="w-full bg-rack-bg border border-rack-border rounded-lg px-2.5 py-1.5 rm-text outline-none" />
                </label>
                <label class="space-y-1">
                  <span class="rm-text-muted">{{ $t('撥出配額容量 (GB，0 = 不限制)') }}</span>
                  <input v-model.number="importForm(d).quota_gb" type="number" min="0" :max="Math.ceil(d.free_gb || d.size_gb || 1000)" step="10"
                    class="w-full bg-rack-bg border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
                </label>
              </div>
              <div class="space-y-1">
                <div class="flex justify-between text-[11px] font-mono rm-text-muted">
                  <span>0 GB ({{ $t('無上限') }})</span>
                  <span class="text-sky-400 font-semibold">
                    {{ importForm(d).quota_gb > 0 ? importForm(d).quota_gb + ' GB' : $t('整顆可用空間不限') }}
                  </span>
                  <span>{{ $t('可用 {gb} GB', { gb: Math.floor(d.free_gb || d.size_gb || 0) }) }}</span>
                </div>
                <input type="range" min="0" :max="Math.max(50, Math.floor(d.free_gb || d.size_gb || 500))" step="10"
                  v-model.number="importForm(d).quota_gb" class="w-full accent-sky-500" />
              </div>
              <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
                <label class="inline-flex items-center gap-2 cursor-pointer rm-text-secondary">
                  <input type="checkbox" v-model="importForm(d).isolate_subdir" />
                  <span>{{ $t('建立獨立隔離子目錄 (nas_shares/名稱，不影響硬碟原有 AI 模型或檔案)') }}</span>
                </label>
                <button @click="submitImportShare(d)" :disabled="busy || !importForm(d).name.trim()"
                  class="px-4 py-1.5 rounded-lg rm-btn-primary font-semibold">
                  {{ $t('確認匯入共享') }}
                </button>
              </div>
            </div>
          </div>

          <!-- 未掛載操作：一鍵掛載與選配格式化 -->
          <div v-else class="space-y-2.5 pt-1">
            <div v-if="d.can_mount" class="space-y-2 bg-rack-panel rounded-lg p-3 border border-rack-border text-xs">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <input v-model="mountForm(d).mount_name" :placeholder="$t('掛載點名稱 (英數, 如 usb_data1)')"
                  class="bg-rack-bg border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
                <input v-model="mountForm(d).share_name" :placeholder="$t('NAS 共享名稱 (選填)')"
                  class="bg-rack-bg border border-rack-border rounded-lg px-2.5 py-1.5 rm-text outline-none" />
              </div>
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex flex-wrap gap-3 rm-text-secondary">
                  <label class="inline-flex items-center gap-1.5 cursor-pointer">
                    <input type="checkbox" v-model="mountForm(d).auto_mount" />
                    <span>{{ $t('開機自動掛載') }}</span>
                  </label>
                  <label class="inline-flex items-center gap-1.5 cursor-pointer">
                    <input type="checkbox" v-model="mountForm(d).register_share" />
                    <span>{{ $t('同步加入 NAS 共享') }}</span>
                  </label>
                </div>
                <button @click="mountDisk(d)" :disabled="busy" class="px-3.5 py-1.5 rounded-lg rm-btn-primary font-semibold">
                  {{ $t('立即掛載磁碟') }}
                </button>
              </div>
            </div>

            <div v-if="d.can_format" class="flex flex-wrap items-center gap-2 text-xs">
              <button @click="formatDisk(d)" :disabled="busy" class="px-3 py-1 rounded-lg border border-amber-500/40 text-amber-400 hover:bg-amber-500/10">
                {{ $t('安全格式化此磁碟 (ext4/exfat)') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== TAB 2: 共享資料夾與 ACL ==================== -->
    <div v-if="activeTab === 'shares'" class="space-y-4">
      <div class="rm-inset p-4 space-y-3 text-xs">
        <div class="font-semibold rm-text">{{ $t('新增 NAS 共享資料夾') }}</div>
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
          <input v-model="newShare.name" :placeholder="$t('共享名稱 (如 Photos / AGX_1TB)')"
            class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 rm-text outline-none" />
          <select v-model="newShare.node_id" class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 rm-text outline-none">
            <option v-for="n in storage.nodes" :key="n.node_id" :value="n.node_id">{{ n.node_name }}</option>
          </select>
          <input v-model="newShare.root_path" placeholder="/mnt/Xavier"
            class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          <input v-model="newShare.sub_path" :placeholder="$t('子目錄 (選填，如 nas_shares/data)')"
            class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          <input v-model.number="newShare.quota_gb" type="number" min="0" :placeholder="$t('配額 GB (0=無限)')"
            class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
        </div>
        <div class="flex justify-end">
          <button @click="createShare" :disabled="busy || !newShare.name.trim()" class="px-4 py-1.5 rounded-lg rm-btn-primary font-semibold">
            {{ $t('建立共享資料夾') }}
          </button>
        </div>
      </div>

      <div class="space-y-3">
        <div v-for="sh in shares" :key="sh.id" class="rm-inset p-4 space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div class="text-sm font-semibold rm-text">
                {{ sh.name }}
                <span class="text-xs font-mono rm-text-muted">({{ sh.node_name }} · {{ sh.root_path }}{{ sh.sub_path ? '/' + sh.sub_path : '' }})</span>
              </div>
              <div class="text-xs rm-text-muted">{{ sh.description || $t('無說明') }}</div>
            </div>
            <div class="flex flex-wrap items-center gap-2 text-xs">
              <label class="inline-flex items-center gap-1.5 bg-rack-panel border border-rack-border rounded-lg px-2 py-1 font-mono">
                <span class="rm-text-muted">{{ $t('上限 GB') }}</span>
                <input v-model.number="sh.quota_gb" type="number" min="0" step="10" class="w-16 bg-transparent rm-text outline-none text-right" />
              </label>
              <button @click="saveShareAcl(sh)" :disabled="busy" class="px-3 py-1 rounded-lg rm-btn-primary font-semibold">{{ $t('儲存配額與 ACL') }}</button>
              <button v-if="sh.id !== 'sh_public'" @click="deleteShare(sh)" :disabled="busy" class="px-2.5 py-1 rounded-lg border border-rose-500/40 text-rose-400">{{ $t('移除共享') }}</button>
            </div>
          </div>

          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div v-for="g in groups" :key="g.id" class="bg-rack-panel border border-rack-border rounded-lg p-2.5 flex items-center justify-between gap-2">
              <span class="font-mono rm-text truncate">{{ g.name }}</span>
              <select :value="getGroupPerm(sh, g.id)" @change="setGroupPerm(sh, g.id, $event.target.value)"
                class="bg-rack-bg border border-rack-border rounded px-1.5 py-1 font-mono text-[11px] rm-text outline-none">
                <option value="none">{{ $t('無權限') }}</option>
                <option value="ro">{{ $t('唯讀 RO') }}</option>
                <option value="rw">{{ $t('讀寫 RW') }}</option>
              </select>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== TAB 3: NAS 帳號、審核與邀請碼 ==================== -->
    <div v-if="activeTab === 'users'" class="space-y-5">
      <!-- 手動新增 NAS 帳號 -->
      <div class="rm-inset p-4 space-y-3 text-xs">
        <div class="font-semibold rm-text">{{ $t('由機櫃後台直接建立 NAS 帳號（立即啟用）') }}</div>
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
          <input v-model="newUser.username" autocomplete="off" :placeholder="$t('帳號 (3-32 英數)')" class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
          <input v-model="newUser.display_name" autocomplete="off" :placeholder="$t('顯示名稱')" class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 rm-text outline-none" />
          <input v-model="newUser.password" type="password" autocomplete="new-password" :placeholder="$t('密碼 (≥8 碼含英數)')" class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 rm-text outline-none" />
          <select v-model="newUser.group_id" class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 rm-text outline-none">
            <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.name }}</option>
          </select>
          <input v-model.number="newUser.quota_gb" type="number" min="0" :placeholder="$t('配額 GB (0=無限)')" class="bg-rack-panel border border-rack-border rounded-lg px-2.5 py-1.5 font-mono rm-text outline-none" />
        </div>
        <div class="flex justify-end">
          <button @click="createNasUser" :disabled="busy || !newUser.username.trim() || !newUser.password" class="px-4 py-1.5 rounded-lg rm-btn-primary font-semibold">
            {{ $t('建立 NAS 帳號') }}
          </button>
        </div>
      </div>

      <!-- NAS 帳號與待審核列表 -->
      <div class="space-y-2.5">
        <div v-if="!users.length" class="rm-inset p-6 text-center text-xs rm-text-muted">{{ $t('尚未建立任何 NAS 使用者帳號。') }}</div>
        <div v-for="u in users" :key="u.id" class="rm-inset p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div class="space-y-1">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="text-sm font-semibold rm-text">{{ u.username }}</span>
              <span v-if="u.display_name && u.display_name !== u.username" class="rm-text-muted">({{ u.display_name }})</span>
              <span class="font-mono text-[10px] px-2 py-0.5 rounded-full border uppercase"
                :class="u.status === 'active' ? 'border-emerald-500/40 text-emerald-400 bg-emerald-500/10' : (u.status === 'disabled' ? 'border-rose-500/40 text-rose-400 bg-rose-500/10' : 'border-amber-500/40 text-amber-400 bg-amber-500/10')">
                {{ u.status }}
              </span>
              <span v-if="u.totp_enabled" class="font-mono text-[10px] px-1.5 py-0.5 rounded border border-sky-500/40 text-sky-400">2FA</span>
              <span v-if="u.pending_otp" class="font-mono text-[11px] px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/40">
                OTP: {{ u.pending_otp }}
              </span>
            </div>
            <div class="rm-text-muted font-mono">
              {{ u.email || '—' }} · {{ $t('群組') }}: {{ (u.groups || []).map(g => g.name).join(', ') || 'users' }} ·
              {{ $t('配額') }}: {{ fmtBytes(u.used_bytes) }} / {{ u.quota_gb > 0 ? u.quota_gb + ' GB' : $t('無上限') }}
            </div>
            <div class="text-[11px] font-mono text-sky-400">
              {{ $t('個人 Home 磁碟') }}：{{ u.home_disk?.label || $t('尚未指定 HDD/SSD') }}
              <span v-if="u.home_disk?.sub_path" class="rm-text-muted"> ({{ u.home_disk.sub_path }})</span>
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <select :value="userHomeKey(u)"
              @change="changeUserHomeDisk(u, $event.target.value)"
              :disabled="busy"
              :title="$t('指定此使用者的個人 Home 磁碟（僅限 HDD / SSD，禁用 SD 卡）')"
              class="bg-rack-panel border border-sky-500/35 rounded-lg px-2 py-1 font-mono text-xs rm-text outline-none max-w-[230px]">
              <option value="">{{ $t('自動（HDD 優先 → SSD）') }}</option>
              <option v-for="hd in (storage.eligible_home_disks || [])" :key="hd.node_id + '::' + hd.mountpoint"
                :value="hd.node_id + '::' + hd.mountpoint">
                [{{ hd.media_type }}] {{ hd.node_name }} · {{ hd.mountpoint }} ({{ Math.floor(hd.free_gb) }}G)
              </option>
            </select>
            <select :value="(u.groups && u.groups[0] && u.groups[0].id) || 'grp_users'"
              @change="updateNasUser(u, { group_ids: [$event.target.value] })"
              :disabled="busy"
              :title="$t('切換使用者所屬群組')"
              class="bg-rack-panel border border-rack-border rounded-lg px-2 py-1 font-mono text-xs rm-text outline-none">
              <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.name }}</option>
            </select>
            <button v-if="u.status !== 'active'" @click="updateNasUser(u, { status: 'active' })" :disabled="busy"
              class="px-3 py-1 rounded-lg rm-btn-primary font-semibold">{{ $t('核准啟用') }}</button>
            <button v-else @click="updateNasUser(u, { status: 'disabled' })" :disabled="busy"
              class="px-2.5 py-1 rounded-lg border border-amber-500/40 text-amber-400">{{ $t('停用') }}</button>
            <button @click="editUserQuota(u)" :disabled="busy" class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border">{{ $t('調配額') }}</button>
            <button @click="resetUserPw(u)" :disabled="busy" class="px-2.5 py-1 rounded-lg rm-btn-ghost border border-rack-border">{{ $t('重設密碼') }}</button>
            <button @click="deleteNasUser(u)" :disabled="busy" class="px-2.5 py-1 rounded-lg border border-rose-500/40 text-rose-400">{{ $t('刪除') }}</button>
          </div>
        </div>
      </div>

      <!-- 邀請碼管理 -->
      <div class="rm-inset p-4 space-y-3 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="font-semibold rm-text">{{ $t('註冊邀請碼管理（自動配額與群組）') }}</div>
          <div class="flex flex-wrap items-center gap-2">
            <select v-model="newInvite.default_group" class="bg-rack-panel border border-rack-border rounded-lg px-2 py-1 rm-text outline-none">
              <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.name }}</option>
            </select>
            <input v-model.number="newInvite.default_quota_gb" type="number" class="w-20 bg-rack-panel border border-rack-border rounded-lg px-2 py-1 font-mono rm-text" placeholder="GB" />
            <input v-model.number="newInvite.max_uses" type="number" min="1" class="w-16 bg-rack-panel border border-rack-border rounded-lg px-2 py-1 font-mono rm-text" :placeholder="$t('次數')" />
            <button @click="createInvite" :disabled="busy" class="px-3 py-1 rounded-lg rm-btn-primary font-semibold">{{ $t('＋ 產生邀請碼') }}</button>
          </div>
        </div>
        <div v-if="invites.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
          <div v-for="inv in invites" :key="inv.code" class="bg-rack-panel border border-rack-border rounded-lg p-2.5 flex items-center justify-between gap-2">
            <div class="font-mono">
              <div class="font-semibold rm-text">{{ inv.code }}</div>
              <div class="text-[10px] rm-text-muted">{{ inv.used_count }}/{{ inv.max_uses }} · {{ inv.default_quota_gb }}GB</div>
            </div>
            <button @click="deleteInvite(inv.code)" class="px-2 py-0.5 rounded border border-rose-500/40 text-rose-400 text-[11px]">{{ $t('撤銷') }}</button>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== TAB 4: 獨立 NAS 網頁與安全設定 ==================== -->
    <div v-if="activeTab === 'settings'" class="rm-inset p-5 space-y-4 text-xs">
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('NAS 網站名稱') }}</span>
          <input v-model="settingsForm.site_name" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('網站副標題') }}</span>
          <input v-model="settingsForm.subtitle" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('獨立服務埠 (預設 8090)') }}</span>
          <input v-model.number="settingsForm.port" type="number" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('自助註冊安全策略') }}</span>
          <select v-model="settingsForm.registration_mode" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 rm-text outline-none">
            <option value="approval">{{ $t('審核制（驗證碼＋管理員核准）') }}</option>
            <option value="invite_only">{{ $t('邀請碼制（持邀請碼自動開通）') }}</option>
            <option value="closed">{{ $t('關閉公開註冊（僅管理員建帳）') }}</option>
          </select>
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('新帳號預設配額 (GB)') }}</span>
          <input v-model.number="settingsForm.default_quota_gb" type="number" min="0" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('單檔上傳上限 (MB)') }}</span>
          <input v-model.number="settingsForm.max_upload_mb" type="number" min="10" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('防暴破失敗鎖定次數') }}</span>
          <input v-model.number="settingsForm.lockout_threshold" type="number" min="3" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('鎖定分鐘數') }}</span>
          <input v-model.number="settingsForm.lockout_minutes" type="number" min="1" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('對外顯示網址（選填，如 Cloudflare 網域）') }}</span>
          <input v-model="settingsForm.public_url" placeholder="https://nas.yourdomain.com" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('SMTP 驗證信主機（選填）') }}</span>
          <input v-model="settingsForm.smtp_host" name="nas_smtp_host" autocomplete="off" placeholder="smtp.gmail.com" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('SMTP 帳號') }}</span>
          <input v-model="settingsForm.smtp_user" name="nas_smtp_user" autocomplete="off" placeholder="yourname@gmail.com" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
        <label class="space-y-1">
          <span class="rm-text-muted">{{ $t('SMTP 應用程式密碼') }}</span>
          <input v-model="settingsForm.smtp_password" name="nas_smtp_app_pwd" type="password" autocomplete="new-password" placeholder="********" class="w-full bg-rack-panel border border-rack-border rounded-lg px-3 py-2 font-mono rm-text outline-none" />
        </label>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-rack-border">
        <div class="flex flex-wrap gap-4 rm-text-secondary">
          <label class="inline-flex items-center gap-2 cursor-pointer">
            <input type="checkbox" v-model="settingsForm.enabled" />
            <span>{{ $t('啟用獨立 NAS 網頁服務') }}</span>
          </label>
          <label class="inline-flex items-center gap-2 cursor-pointer">
            <input type="checkbox" v-model="settingsForm.require_email_verify" />
            <span>{{ $t('註冊需通過 6 碼 OTP 驗證') }}</span>
          </label>
        </div>
        <button @click="saveSettings" :disabled="busy" class="px-5 py-2 rounded-xl rm-btn-primary font-semibold">
          {{ $t('儲存 NAS 網頁與安全設定') }}
        </button>
      </div>
    </div>

    <!-- ==================== TAB 5: 活躍連線與安全稽核 ==================== -->
    <div v-if="activeTab === 'audit'" class="space-y-4 text-xs">
      <div class="rm-inset p-4 space-y-2.5">
        <div class="font-semibold rm-text">{{ $t('目前活躍 NAS 登入裝置 ({count})', { count: sessions.length }) }}</div>
        <div v-if="!sessions.length" class="rm-text-muted">{{ $t('目前無活躍連線。') }}</div>
        <div v-for="s in sessions" :key="s.session_id" class="flex flex-wrap items-center justify-between gap-2 bg-rack-panel border border-rack-border rounded-lg px-3 py-2">
          <div class="font-mono">
            <span class="font-semibold rm-text">{{ s.username }}</span> · {{ s.device_label }} · {{ s.ip }}
          </div>
          <button @click="revokeSession(s.session_id)" class="px-2.5 py-1 rounded border border-rose-500/40 text-rose-400">{{ $t('強制踢除') }}</button>
        </div>
      </div>

      <div class="rm-inset p-4 space-y-2">
        <div class="font-semibold rm-text">{{ $t('NAS 安全稽核紀錄') }}</div>
        <div class="max-h-72 overflow-y-auto space-y-1.5 font-mono text-[11px]">
          <div v-for="lg in auditLogs" :key="lg.id" class="flex flex-wrap justify-between gap-2 border-b border-rack-border/60 pb-1">
            <span>
              <span :class="lg.status === 'success' ? 'text-emerald-400' : 'text-rose-400'">[{{ lg.status }}]</span>
              <span class="rm-text ml-1">{{ lg.actor }}</span> · {{ lg.action }} · {{ lg.target }}
              <span v-if="lg.detail" class="rm-text-muted">({{ lg.detail }})</span>
            </span>
            <span class="rm-text-muted">{{ lg.ip }} · {{ fmtTime(lg.created_at) }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- ==================== TAB 6: 3-2-1 跨碟時光機快照與 Cloudflare R2 ==================== -->
    <V80SnapshotTimeMachineCard v-if="activeTab === 'snapshots'" @toast="(m, tp) => $emit('toast', m, tp)" />
  </section>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { apiFetch } from '../api'
import { useI18n } from '../i18n'
import V80SnapshotTimeMachineCard from './V80SnapshotTimeMachineCard.vue'

const { t } = useI18n()
const emit = defineEmits(['toast'])

const loading = ref(false)
const busy = ref(false)
const lastSyncedAt = ref('')
const activeTab = ref('disks')
const settings = ref({ enabled: true, site_name: 'Nono Cloud NAS', port: 8090, public_url: '' })
const settingsForm = reactive({
  enabled: true, site_name: 'Nono Cloud NAS', subtitle: '', port: 8090, public_url: '',
  registration_mode: 'approval', default_group: 'grp_users', default_quota_gb: 50,
  max_upload_mb: 2048, lockout_threshold: 5, lockout_minutes: 15, require_email_verify: true,
  smtp_host: '', smtp_port: 587, smtp_user: '', smtp_password: '', smtp_from: '', smtp_use_tls: true,
})
const storage = ref({ nodes: [], disks: [], unmounted_usb_count: 0 })
const shares = ref([])
const users = ref([])
const groups = ref([])
const invites = ref([])
const sessions = ref([])
const auditLogs = ref([])
const pendingCount = ref(0)
const mountForms = reactive({})
const importOpen = reactive({})
const importForms = reactive({})

const newShare = reactive({ name: '', node_id: 'local_master', root_path: '', sub_path: '', quota_gb: 0, description: '' })
const newUser = reactive({ username: '', display_name: '', password: '', group_id: 'grp_users', quota_gb: 50 })
const newInvite = reactive({ default_group: 'grp_users', default_quota_gb: 50, max_uses: 1, valid_days: 7 })

const unmountedUsbCount = computed(() => storage.value.unmounted_usb_count || 0)
const portalHref = computed(() => {
  if (settings.value.public_url) return settings.value.public_url
  const host = window.location.hostname || '192.168.50.105'
  return `http://${host}:${settings.value.port || 8090}`
})

const tabs = computed(() => [
  { id: 'disks', label: t('磁碟與 USB 掛載'), badge: unmountedUsbCount.value || '' },
  { id: 'shares', label: t('共享資料夾與 ACL'), badge: shares.value.length || '' },
  { id: 'users', label: t('帳號、審核與邀請碼'), badge: pendingCount.value || '' },
  { id: 'snapshots', label: t('時光機快照與 R2'), badge: '' },
  { id: 'settings', label: t('獨立網頁與安全設定'), badge: '' },
  { id: 'audit', label: t('連線與稽核日誌'), badge: sessions.value.length || '' },
])

function mountForm(d) {
  const k = `${d.node_id}:${d.device}`
  if (!mountForms[k]) {
    const cleanLbl = (d.label || d.kname || 'usb_disk').replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 24) || d.kname
    mountForms[k] = { mount_name: cleanLbl, share_name: cleanLbl, auto_mount: true, register_share: true }
  }
  return mountForms[k]
}

function fmtTime(ts) {
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString('zh-TW', { hour12: false })
}

function fmtBytes(b) {
  const n = Number(b || 0)
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  if (n < 1024 ** 3) return `${(n / (1024 ** 2)).toFixed(1)} MB`
  return `${(n / (1024 ** 3)).toFixed(2)} GB`
}

function isCurrentDefaultHome(d) {
  const dh = storage.value.default_home_disk
  return Boolean(dh && dh.node_id === d.node_id && dh.mountpoint === d.mountpoint)
}

function userHomeKey(u) {
  if (u.home_disk?.is_custom && u.home_disk.node_id && u.home_disk.root_path) {
    return `${u.home_disk.node_id}::${u.home_disk.root_path}`
  }
  return ''
}

async function setDefaultHomeDisk(nodeId, rootPath, label) {
  busy.value = true
  try {
    await apiFetch('/api/nas-admin/settings', {
      method: 'POST',
      body: { default_home_node_id: nodeId, default_home_root_path: rootPath, default_home_disk_label: label },
    })
    emit('toast', rootPath ? `${t('已將預設個人 Home 磁碟設為')} ${label}` : t('已切回自動策略（HDD 優先 → SSD → 禁用 SD 卡）'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function changeUserHomeDisk(u, compositeKey) {
  if (!compositeKey) {
    await updateNasUser(u, { home_node_id: '', home_root_path: '', home_disk_label: '' })
    return
  }
  const [nodeId, rootPath] = compositeKey.split('::')
  const found = (storage.value.eligible_home_disks || []).find(x => x.node_id === nodeId && x.mountpoint === rootPath)
  await updateNasUser(u, { home_node_id: nodeId, home_root_path: rootPath, home_disk_label: found ? found.label : `${nodeId} · ${rootPath}` })
}

async function loadOverview(silent = false) {
  if (silent && (busy.value || loading.value)) return
  if (!silent) loading.value = true
  try {
    const d = await apiFetch('/api/nas-admin/overview')
    settings.value = d.settings || settings.value
    if (!silent || activeTab.value !== 'settings') {
      Object.assign(settingsForm, d.settings || {}, { smtp_password: '' })
    }
    storage.value = d.storage || { nodes: [], disks: [], unmounted_usb_count: 0 }
    shares.value = d.shares || []
    users.value = d.users || []
    groups.value = d.groups || []
    invites.value = d.invites || []
    sessions.value = d.sessions || []
    auditLogs.value = d.audit_logs || []
    pendingCount.value = d.pending_count || 0
    lastSyncedAt.value = new Date().toLocaleTimeString('zh-TW', { hour12: false })
  } catch (e) {
    if (!silent) emit('toast', e.message, 'error')
  } finally {
    if (!silent) loading.value = false
  }
}

function handleAutoRefresh(ev) {
  const manual = Boolean(ev?.detail?.manual)
  loadOverview(!manual)
}

async function mountDisk(d) {
  const f = mountForm(d)
  busy.value = true
  try {
    const res = await apiFetch('/api/nas-admin/disks/mount', {
      method: 'POST',
      body: { node_id: d.node_id, device: d.device, mount_name: f.mount_name, auto_mount: f.auto_mount, register_share: f.register_share, share_name: f.share_name },
    })
    emit('toast', `${t('磁碟掛載成功')} (${res.mountpoint})`)
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function unmountDisk(d) {
  if (!confirm(`${t('確定安全卸載')} ${d.mountpoint} (${d.node_name})？`)) return
  busy.value = true
  try {
    await apiFetch('/api/nas-admin/disks/unmount', { method: 'POST', body: { node_id: d.node_id, mountpoint: d.mountpoint, remove_fstab: true } })
    emit('toast', t('已安全卸載磁碟'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function formatDisk(d) {
  const conf = prompt(`${t('警告：格式化將清除全部資料！請輸入裝置代號確認')} (${d.kname})：`)
  if (conf !== d.kname) return
  const fs = prompt('請輸入目標檔案系統 (ext4 或 exfat)：', 'ext4') || 'ext4'
  busy.value = true
  try {
    await apiFetch('/api/nas-admin/disks/format', { method: 'POST', body: { node_id: d.node_id, device: d.device, fstype: fs, confirm_name: conf } })
    emit('toast', t('格式化完成，現在可立即掛載'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

function diskKey(d) {
  return `${d.node_id}:${d.device}`
}

function importForm(d) {
  const k = diskKey(d)
  if (!importForms[k]) {
    const base = (d.mountpoint.split('/').pop() || d.kname).replace(/[^a-zA-Z0-9_-]/g, '_')
    const defaultName = d.share_count > 0 ? `${base}_${d.share_count + 1}` : `${base}_NAS`
    const freeGb = Math.floor(d.free_gb || d.size_gb || 0)
    const suggestedGb = freeGb >= 200 ? Math.min(300, Math.floor(freeGb / 2 / 10) * 10) : 0
    importForms[k] = { name: defaultName, quota_gb: suggestedGb, isolate_subdir: true }
  }
  return importForms[k]
}

function toggleImportBox(d) {
  const k = diskKey(d)
  importOpen[k] = !importOpen[k]
}

async function submitImportShare(d) {
  const f = importForm(d)
  const cleanName = f.name.trim()
  if (!cleanName) return
  const subPath = f.isolate_subdir ? `nas_shares/${cleanName.replace(/[^a-zA-Z0-9_-]/g, '_')}` : ''
  busy.value = true
  try {
    await apiFetch('/api/nas-admin/shares', {
      method: 'POST',
      body: {
        name: cleanName,
        node_id: d.node_id,
        node_name: d.node_name,
        root_path: d.mountpoint,
        sub_path: subPath,
        quota_gb: Number(f.quota_gb || 0),
        description: `${d.model} · ${f.quota_gb > 0 ? f.quota_gb + 'GB 配額' : '整碟共享'}`,
      },
    })
    importOpen[diskKey(d)] = false
    delete importForms[diskKey(d)]
    emit('toast', t('已匯入為 NAS 共享資料夾'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function createShare() {
  busy.value = true
  try {
    await apiFetch('/api/nas-admin/shares', { method: 'POST', body: { ...newShare } })
    newShare.name = ''; newShare.root_path = ''; newShare.sub_path = ''; newShare.quota_gb = 0; newShare.description = ''
    emit('toast', t('已建立 NAS 共享資料夾'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

function getGroupPerm(sh, gid) {
  const found = (sh.acl || []).find(a => a.target_type === 'group' && a.target_id === gid)
  return found ? found.perm : 'none'
}

function setGroupPerm(sh, gid, perm) {
  const list = (sh.acl || []).filter(a => !(a.target_type === 'group' && a.target_id === gid))
  list.push({ target_type: 'group', target_id: gid, perm })
  sh.acl = list
}

async function saveShareAcl(sh) {
  busy.value = true
  try {
    await apiFetch(`/api/nas-admin/shares/${sh.id}`, {
      method: 'PUT',
      body: { acl: sh.acl, quota_gb: Number(sh.quota_gb || 0), description: sh.description, recycle_bin: sh.recycle_bin, enabled: sh.enabled },
    })
    emit('toast', t('已更新共享資料夾權限與配額'))
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function deleteShare(sh) {
  if (!confirm(`${t('確定移除共享對應')} ${sh.name}？（不會刪除硬碟實體檔案）`)) return
  busy.value = true
  try {
    await apiFetch(`/api/nas-admin/shares/${sh.id}`, { method: 'DELETE' })
    emit('toast', t('已移除共享資料夾'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function createNasUser() {
  busy.value = true
  try {
    await apiFetch('/api/nas-admin/users', {
      method: 'POST',
      body: { username: newUser.username, display_name: newUser.display_name, password: newUser.password, quota_gb: newUser.quota_gb, group_ids: [newUser.group_id] },
    })
    newUser.username = ''; newUser.display_name = ''; newUser.password = ''
    emit('toast', t('已建立 NAS 帳號'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function updateNasUser(u, patch) {
  busy.value = true
  try {
    await apiFetch(`/api/nas-admin/users/${u.id}`, { method: 'PUT', body: patch })
    emit('toast', t('已更新 NAS 帳號狀態'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function editUserQuota(u) {
  const v = prompt(t('請輸入新空間配額 (GB，0 代表無上限)：'), String(u.quota_gb))
  if (v === null) return
  await updateNasUser(u, { quota_gb: Number(v || 0) })
}

async function resetUserPw(u) {
  const pw = prompt(t('請輸入新密碼（≥8 碼且含英文字母與數字）：'))
  if (!pw) return
  await updateNasUser(u, { new_password: pw })
}

async function deleteNasUser(u) {
  if (!confirm(`${t('確定刪除 NAS 帳號')} ${u.username}？`)) return
  busy.value = true
  try {
    await apiFetch(`/api/nas-admin/users/${u.id}`, { method: 'DELETE' })
    emit('toast', t('已刪除 NAS 帳號'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function createInvite() {
  busy.value = true
  try {
    const res = await apiFetch('/api/nas-admin/invites', { method: 'POST', body: { ...newInvite } })
    try { await navigator.clipboard.writeText(res.invite.code) } catch {}
    emit('toast', `${t('已產生邀請碼')}：${res.invite.code}`)
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function deleteInvite(code) {
  busy.value = true
  try {
    await apiFetch(`/api/nas-admin/invites/${encodeURIComponent(code)}`, { method: 'DELETE' })
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function saveSettings() {
  busy.value = true
  try {
    const res = await apiFetch('/api/nas-admin/settings', { method: 'POST', body: { ...settingsForm } })
    settings.value = res.settings
    emit('toast', t('已儲存獨立 NAS 網頁與安全設定'))
  } catch (e) { emit('toast', e.message, 'error') }
  finally { busy.value = false }
}

async function revokeSession(sid) {
  try {
    await apiFetch(`/api/nas-admin/sessions/${encodeURIComponent(sid)}/revoke`, { method: 'POST' })
    emit('toast', t('已強制踢除該 NAS 連線'))
    await loadOverview()
  } catch (e) { emit('toast', e.message, 'error') }
}

onMounted(() => {
  loadOverview(false)
  window.addEventListener('rm:auto-refresh', handleAutoRefresh)
})

onBeforeUnmount(() => {
  window.removeEventListener('rm:auto-refresh', handleAutoRefresh)
})
</script>
