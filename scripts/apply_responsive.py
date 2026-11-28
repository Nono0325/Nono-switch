import re

file_path = "master/static/index.html"
with open(file_path, "r", encoding="utf-8") as f:
    html = f.read()

# 1. Update Viewport and meta tags
old_head = """    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Rack Master | 機架控制、PCIe NAS、Tailscale、Pi-hole & Home Assistant</title>"""

new_head = """    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, viewport-fit=cover">
    <meta name="theme-color" content="#0a0f1d">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <title>Rack Master | 機架控制、PCIe NAS、Tailscale、Pi-hole & Home Assistant</title>"""

assert old_head in html, "Head meta not found"
html = html.replace(old_head, new_head)

# 2. Add responsive scroll and touch CSS
old_style = """        [v-cloak] { display: none; }
        .led-pulse {
            animation: pulse 1.5s cubic-bezier(0.4, 0, 0.6, 1) infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.3; }
        }
        .terminal-container .xterm {
            padding: 8px;
        }"""

new_style = """        [v-cloak] { display: none; }
        .led-pulse {
            animation: pulse 1.5s cubic-bezier(0.4, 0, 0.6, 1) infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.3; }
        }
        /* 隱藏原生捲軸但保留觸控滑動 (適合手機橫向滾動標籤與表格) */
        .no-scrollbar::-webkit-scrollbar { display: none; }
        .no-scrollbar { -ms-overflow-style: none; scrollbar-width: none; }

        html {
            -webkit-tap-highlight-color: transparent;
            scroll-behavior: smooth;
        }
        .touch-scroll {
            -webkit-overflow-scrolling: touch;
        }
        .terminal-container .xterm {
            padding: 8px;
            height: 100%;
        }
        .terminal-container .xterm-screen {
            width: 100% !important;
        }"""

assert old_style in html, "Style block not found"
html = html.replace(old_style, new_style)

# 3. Responsive Header & Navigation
old_header_start = """        <!-- 頂部導航列 -->
        <header class="bg-rack-panel border-b border-rack-border px-6 py-4 flex flex-wrap justify-between items-center gap-4 sticky top-0 z-40 shadow-lg">
            <div class="flex items-center gap-4">
                <div class="w-3.5 h-8 bg-sky-500 rounded-sm"></div>
                <div>
                    <h1 class="text-xl font-bold tracking-wider text-sky-400 flex items-center gap-2">
                        RACK MASTER
                        <span class="text-[11px] font-normal px-2 py-0.5 rounded bg-sky-500/10 text-sky-300 border border-sky-500/30">旗艦全功能版</span>
                    </h1>
                    <p class="text-xs text-slate-400">樹莓派 4 控制樞紐 | PCIe NAS | Tailscale | Pi-hole | Home Assistant</p>
                </div>
            </div>

            <!-- 標籤導航 -->
            <nav class="flex items-center gap-1 bg-slate-900/80 p-1 rounded-lg border border-rack-border">"""

new_header_start = """        <!-- 頂部導航列 (全裝置響應式適配) -->
        <header class="bg-rack-panel/95 backdrop-blur-md border-b border-rack-border px-3 sm:px-6 py-2.5 sm:py-3.5 sticky top-0 z-40 shadow-xl transition-all">
            <div class="max-w-7xl mx-auto flex flex-col md:flex-row md:items-center justify-between gap-2.5 sm:gap-4">
                <!-- 品牌區與行動裝置狀態膠囊 -->
                <div class="flex items-center justify-between gap-3 w-full md:w-auto">
                    <div class="flex items-center gap-2.5 sm:gap-3">
                        <div class="w-2.5 sm:w-3.5 h-7 sm:h-8 bg-sky-500 rounded-sm shrink-0"></div>
                        <div>
                            <h1 class="text-base sm:text-xl font-bold tracking-wider text-sky-400 flex items-center gap-1.5 sm:gap-2">
                                RACK MASTER
                                <span class="text-[10px] sm:text-[11px] font-normal px-1.5 py-0.5 rounded bg-sky-500/10 text-sky-300 border border-sky-500/30">旗艦全功能版</span>
                            </h1>
                            <p class="hidden sm:block text-[11px] sm:text-xs text-slate-400">樹莓派 4 控制樞紐 | PCIe NAS | Tailscale | Pi-hole | Home Assistant | 邊緣 AI</p>
                        </div>
                    </div>

                    <!-- 手機端狀態指示器 (與品牌同列，省空間) -->
                    <div class="flex items-center gap-1.5 text-xs md:hidden">
                        <div v-if="tailscale?.ipv4"
                             @click="copyText(tailscale.ipv4)"
                             class="bg-slate-900/80 text-sky-300 px-2 py-0.5 rounded-full border border-rack-border flex items-center gap-1 font-mono text-[10px]"
                             title="點擊複製 Tailscale IP">
                            <span class="w-1.5 h-1.5 rounded-full bg-sky-400"></span>
                            <span>{{ tailscale.ipv4 }}</span>
                        </div>
                        <div class="flex items-center gap-1 bg-slate-900/80 px-2 py-0.5 rounded-full border border-rack-border text-[10px]">
                            <span class="w-1.5 h-1.5 rounded-full" :class="connected ? 'bg-emerald-500 led-pulse' : 'bg-rose-500'"></span>
                            <span>{{ connected ? '在線' : '離線' }}</span>
                        </div>
                    </div>
                </div>

                <!-- 標籤導航：手機端支援水平流暢滑動 (Swipeable Pills) -->
                <nav class="w-full md:w-auto flex items-center gap-1 bg-slate-900/90 p-1 rounded-xl border border-rack-border overflow-x-auto no-scrollbar touch-scroll flex-nowrap shrink-0">"""

assert old_header_start in html, "Header start not found"
html = html.replace(old_header_start, new_header_start)

# Add shrink-0 whitespace-nowrap to all nav buttons
html = re.sub(
    r'(<nav class="w-full md:w-auto[^>]*>[\s\S]*?)(class="px-3 py-1\.5 rounded-md text-xs transition)',
    r'\1class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-lg text-xs transition',
    html
)
html = html.replace(
    'class="px-3 py-1.5 rounded-md text-xs transition',
    'class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-lg text-xs transition'
)

# Replace the status bar block on right of header
old_header_end = """            <!-- 狀態欄 -->
            <div class="flex items-center gap-3 text-xs">
                <div v-if="tailscale?.ipv4"
                     @click="copyText(tailscale.ipv4)"
                     class="cursor-pointer bg-slate-900/80 hover:bg-slate-800 text-slate-300 px-2.5 py-1 rounded-full border border-rack-border flex items-center gap-1.5 transition"
                     title="點擊複製 Tailscale 專屬 IP">
                    <span class="w-2 h-2 rounded-full bg-sky-400"></span>
                    <span class="font-mono">{{ tailscale.ipv4 }}</span>
                </div>

                <div class="flex items-center gap-2 bg-slate-900/60 px-3 py-1.5 rounded-full border border-rack-border">
                    <span class="w-2.5 h-2.5 rounded-full" :class="connected ? 'bg-emerald-500 led-pulse' : 'bg-rose-500'"></span>
                    <span>{{ connected ? '即時更新中' : '重試連線' }}</span>
                </div>
            </div>
        </header>"""

new_header_end = """            <!-- 桌機版右側狀態欄 -->
            <div class="hidden md:flex items-center gap-3 text-xs shrink-0">
                <div v-if="tailscale?.ipv4"
                     @click="copyText(tailscale.ipv4)"
                     class="cursor-pointer bg-slate-900/80 hover:bg-slate-800 text-slate-300 px-3 py-1.5 rounded-full border border-rack-border flex items-center gap-1.5 transition"
                     title="點擊複製 Tailscale 專屬 IP">
                    <span class="w-2 h-2 rounded-full bg-sky-400"></span>
                    <span class="font-mono">{{ tailscale.ipv4 }}</span>
                </div>

                <div class="flex items-center gap-2 bg-slate-900/60 px-3.5 py-1.5 rounded-full border border-rack-border">
                    <span class="w-2.5 h-2.5 rounded-full" :class="connected ? 'bg-emerald-500 led-pulse' : 'bg-rose-500'"></span>
                    <span>{{ connected ? '即時更新中' : '重試連線' }}</span>
                </div>
            </div>
        </div>
    </header>"""

assert old_header_end in html, "Header end not found"
html = html.replace(old_header_end, new_header_end)

# 4. Main container
old_main = '<main class="flex-1 max-w-7xl w-full mx-auto p-4 sm:p-6 space-y-6">'
new_main = '<main class="flex-1 max-w-7xl w-full mx-auto p-3 sm:p-5 md:p-6 space-y-4 sm:space-y-6">'
assert old_main in html, "Main tag not found"
html = html.replace(old_main, new_main)

# 5. Filter bar in Overview tab
old_filter = """                <!-- 搜尋與過濾 -->
                <div class="flex flex-wrap items-center justify-between gap-3 bg-rack-panel/60 p-3 rounded-xl border border-rack-border">
                    <div class="flex flex-wrap items-center gap-2">
                        <button v-for="cat in categories" :key="cat"
                                @click="selectedCategory = cat"
                                :class="selectedCategory === cat ? 'bg-sky-600 text-white font-semibold' : 'bg-slate-900/80 text-slate-400 hover:text-slate-200'"
                                class="px-3 py-1 rounded-md text-xs border border-slate-800 transition">
                            {{ cat }}
                        </button>
                    </div>

                    <input type="text" v-model="searchQuery" placeholder="搜尋設備名稱、IP 或 ID..."
                           class="bg-slate-900 border border-slate-800 px-3 py-1 text-xs rounded-md w-56 text-slate-200 placeholder-slate-500 focus:outline-none focus:border-sky-500 font-mono">
                </div>"""

new_filter = """                <!-- 搜尋與過濾 (響應式滑動分類與自適應搜尋框) -->
                <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-rack-panel/60 p-3 rounded-xl border border-rack-border">
                    <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar touch-scroll pb-1 sm:pb-0 shrink-0">
                        <button v-for="cat in categories" :key="cat"
                                @click="selectedCategory = cat"
                                :class="selectedCategory === cat ? 'bg-sky-600 text-white font-semibold shadow-sm' : 'bg-slate-900/80 text-slate-400 hover:text-slate-200'"
                                class="shrink-0 whitespace-nowrap px-3 py-1 rounded-lg text-xs border border-slate-800 transition">
                            {{ cat }}
                        </button>
                    </div>

                    <div class="w-full sm:w-auto">
                        <input type="text" v-model="searchQuery" placeholder="搜尋設備名稱、IP 或 ID..."
                               class="w-full sm:w-56 bg-slate-900 border border-slate-800 px-3 py-1.5 text-xs rounded-lg text-slate-200 placeholder-slate-500 focus:outline-none focus:border-sky-500 font-mono">
                    </div>
                </div>"""

assert old_filter in html, "Filter bar not found"
html = html.replace(old_filter, new_filter)

# 6. Device card grid: 1 col on mobile, 2 on md
old_card_grid = '<div class="grid grid-cols-1 md:grid-cols-2 gap-6">'
new_card_grid = '<div class="grid grid-cols-1 md:grid-cols-2 gap-4 sm:gap-6">'
assert old_card_grid in html, "Card grid not found"
html = html.replace(old_card_grid, new_card_grid, 1)

# 7. Device card internal metrics: 2 cols on mobile, 3 on sm
old_metrics_grid = '<div class="grid grid-cols-3 gap-3 mb-4 text-center">'
new_metrics_grid = '<div class="grid grid-cols-2 sm:grid-cols-3 gap-2 sm:gap-3 mb-3 sm:mb-4 text-center">'
html = html.replace(old_metrics_grid, new_metrics_grid)

# 8. Device card action buttons
old_card_actions = """                        <div class="pt-4 border-t border-slate-800 flex flex-wrap gap-2 justify-between items-center">
                            <div class="flex flex-wrap items-center gap-1.5">"""

new_card_actions = """                        <div class="pt-3 sm:pt-4 border-t border-slate-800 flex flex-col sm:flex-row gap-2 justify-between items-stretch sm:items-center">
                            <div class="flex flex-wrap items-center gap-1.5 w-full sm:w-auto">"""

assert old_card_actions in html, "Card actions not found"
html = html.replace(old_card_actions, new_card_actions)

old_card_right_actions = """                            <div class="flex flex-wrap gap-1.5">
                                <button v-if="dev.has_gpio_relay"
"""

new_card_right_actions = """                            <div class="flex flex-wrap items-center gap-1.5 w-full sm:w-auto justify-start sm:justify-end">
                                <button v-if="dev.has_gpio_relay"
"""

assert old_card_right_actions in html, "Card right actions not found"
html = html.replace(old_card_right_actions, new_card_right_actions)

# 9. Settings tab device table: add horizontal scroll wrapper and min-width
old_settings_table = """                    <div class="overflow-x-auto">
                        <table class="w-full text-left text-xs font-mono">"""

new_settings_table = """                    <div class="overflow-x-auto -mx-2 sm:mx-0 rounded-xl border border-slate-800 touch-scroll">
                        <div class="text-[11px] text-slate-500 sm:hidden flex items-center justify-center gap-1 py-1.5 bg-slate-950/80 border-b border-slate-800 font-sans">
                            <span>👈 左右滑動以檢視完整設備欄位 👉</span>
                        </div>
                        <table class="w-full min-w-[780px] text-left text-xs font-mono">"""

assert old_settings_table in html, "Settings table not found"
html = html.replace(old_settings_table, new_settings_table)

# 10. AI Tab prompt textarea & button responsiveness
old_ai_textarea = """                            <div class="flex gap-2">
                                <textarea v-model="aiTestPrompt" rows="2" placeholder="請輸入想對模型說的話..."
                                          class="flex-1 bg-slate-900 border border-slate-800 rounded-lg p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"></textarea>
                                <button @click="runAiPromptTest" :disabled="aiGenerating || !aiTestPrompt"
                                        class="px-5 bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 disabled:opacity-50 text-white rounded-lg text-xs font-semibold transition flex flex-col items-center justify-center gap-1 shadow-lg shadow-indigo-600/30">
                                    <span v-if="aiGenerating" class="animate-spin text-base">⏳</span>
                                    <span v-else class="text-base">🚀</span>
                                    <span>{{ aiGenerating ? '推論運算中...' : '發送推論' }}</span>
                                </button>
                            </div>"""

new_ai_textarea = """                            <div class="flex flex-col sm:flex-row gap-2.5">
                                <textarea v-model="aiTestPrompt" rows="2" placeholder="請輸入想對模型說的話..."
                                          class="flex-1 bg-slate-900 border border-slate-800 rounded-lg p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"></textarea>
                                <button @click="runAiPromptTest" :disabled="aiGenerating || !aiTestPrompt"
                                        class="w-full sm:w-auto px-5 py-2.5 sm:py-0 bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 disabled:opacity-50 text-white rounded-lg text-xs font-semibold transition flex sm:flex-col items-center justify-center gap-1.5 shadow-lg shadow-indigo-600/30 shrink-0">
                                    <span v-if="aiGenerating" class="animate-spin text-base">⏳</span>
                                    <span v-else class="text-base">🚀</span>
                                    <span>{{ aiGenerating ? '推論運算中...' : '發送推論' }}</span>
                                </button>
                            </div>"""

assert old_ai_textarea in html, "AI textarea not found"
html = html.replace(old_ai_textarea, new_ai_textarea)

# 11. AI Tab Iframe embed height
old_ai_iframe = '<div class="w-full h-[650px] rounded-lg overflow-hidden border border-slate-800 bg-slate-950">'
new_ai_iframe = '<div class="w-full h-[60vh] sm:h-[650px] min-h-[420px] rounded-lg overflow-hidden border border-slate-800 bg-slate-950">'
assert old_ai_iframe in html, "AI iframe container not found"
html = html.replace(old_ai_iframe, new_ai_iframe)

# 12. Remote desktop noVNC iframe height
old_vnc_iframe = '<div class="w-full bg-black flex items-center justify-center min-h-[640px] relative">\n                        <iframe id="vnc-iframe" :src="\'http://\' + (nodes.master_pi?.ip || \'192.168.50.105\') + \':6080/vnc.html?autoconnect=true&resize=scale\'"\n                                class="w-full h-[640px] border-0"'
new_vnc_iframe = '<div class="w-full bg-black flex items-center justify-center min-h-[360px] sm:min-h-[500px] md:min-h-[640px] relative">\n                        <iframe id="vnc-iframe" :src="\'http://\' + (nodes.master_pi?.ip || \'192.168.50.105\') + \':6080/vnc.html?autoconnect=true&resize=scale\'"\n                                class="w-full h-[55vh] sm:h-[65vh] md:h-[640px] border-0"'
assert old_vnc_iframe in html, "VNC iframe not found"
html = html.replace(old_vnc_iframe, new_vnc_iframe)

# 13. Web SSH Modal responsiveness
old_ssh_modal = """        <!-- Web SSH 彈窗 -->
        <div v-if="sshModalOpen" class="fixed inset-0 bg-slate-950/80 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-slate-900 border border-rack-border rounded-xl w-full max-w-4xl shadow-2xl overflow-hidden flex flex-col h-[600px]">
                <div class="bg-slate-950 px-4 py-3 border-b border-slate-800 flex justify-between items-center">
                    <div class="flex items-center gap-2">
                        <span class="w-3 h-3 rounded-full bg-rose-500 inline-block"></span>
                        <span class="w-3 h-3 rounded-full bg-amber-500 inline-block"></span>
                        <span class="w-3 h-3 rounded-full bg-emerald-500 inline-block"></span>
                        <span class="text-xs font-mono text-slate-300 ml-2">SSH 會話: {{ currentSshTarget.name }}</span>
                    </div>

                    <div class="flex items-center gap-3">
                        <div class="flex items-center gap-1.5 text-xs">
                            <span class="text-slate-400">帳號:</span>
                            <input v-model="sshUsername" type="text" class="bg-slate-800 border border-slate-700 px-2 py-0.5 rounded text-xs w-24 font-mono text-center">
                        </div>
                        <div class="flex items-center gap-1.5 text-xs">
                            <span class="text-slate-400">密碼:</span>
                            <input v-model="sshPassword" type="password" class="bg-slate-800 border border-slate-700 px-2 py-0.5 rounded text-xs w-24 font-mono text-center" placeholder="密碼">
                        </div>
                        <button @click="startSshSession" class="px-3 py-1 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold rounded">
                            連線
                        </button>
                        <button @click="closeSshModal" class="text-slate-400 hover:text-white text-lg font-bold">
                            ✕
                        </button>
                    </div>
                </div>

                <div id="terminal-container" class="terminal-container flex-1 bg-black p-2 overflow-hidden"></div>
            </div>
        </div>"""

new_ssh_modal = """        <!-- Web SSH 彈窗 (全裝置螢幕適配) -->
        <div v-if="sshModalOpen" class="fixed inset-0 bg-slate-950/85 backdrop-blur-sm z-50 flex items-center justify-center p-2 sm:p-4">
            <div class="bg-slate-900 border border-rack-border rounded-xl w-full max-w-4xl shadow-2xl overflow-hidden flex flex-col h-[92vh] sm:h-[620px]">
                <div class="bg-slate-950 px-3 sm:px-4 py-2.5 sm:py-3 border-b border-slate-800 flex flex-col sm:flex-row justify-between items-stretch sm:items-center gap-2">
                    <div class="flex items-center justify-between sm:justify-start gap-2">
                        <div class="flex items-center gap-1.5">
                            <span class="w-3 h-3 rounded-full bg-rose-500 inline-block"></span>
                            <span class="w-3 h-3 rounded-full bg-amber-500 inline-block"></span>
                            <span class="w-3 h-3 rounded-full bg-emerald-500 inline-block"></span>
                        </div>
                        <span class="text-xs font-mono text-slate-300 ml-1 font-bold truncate">SSH: {{ currentSshTarget.name }}</span>
                        <button @click="closeSshModal" class="sm:hidden text-slate-400 hover:text-white text-base px-2">✕</button>
                    </div>

                    <div class="flex items-center gap-2 text-xs">
                        <div class="flex items-center gap-1 flex-1 sm:flex-none">
                            <span class="text-slate-400 text-[11px] sm:text-xs">帳號:</span>
                            <input v-model="sshUsername" type="text" class="w-full sm:w-24 bg-slate-800 border border-slate-700 px-2 py-1 rounded text-xs font-mono text-center">
                        </div>
                        <div class="flex items-center gap-1 flex-1 sm:flex-none">
                            <span class="text-slate-400 text-[11px] sm:text-xs">密碼:</span>
                            <input v-model="sshPassword" type="password" class="w-full sm:w-24 bg-slate-800 border border-slate-700 px-2 py-1 rounded text-xs font-mono text-center" placeholder="密碼">
                        </div>
                        <button @click="startSshSession" class="px-3 py-1 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold rounded shrink-0">
                            連線
                        </button>
                        <button @click="closeSshModal" class="hidden sm:block text-slate-400 hover:text-white text-lg font-bold ml-1">
                            ✕
                        </button>
                    </div>
                </div>

                <div id="terminal-container" class="terminal-container flex-1 bg-black p-1 sm:p-2 overflow-hidden"></div>
            </div>
        </div>"""

assert old_ssh_modal in html, "SSH modal not found"
html = html.replace(old_ssh_modal, new_ssh_modal)

# 14. Device modal max-h and scroll
old_dev_modal = """        <!-- 新增 / 編輯設備彈窗 -->
        <div v-if="deviceModalOpen" class="fixed inset-0 bg-slate-950/80 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-slate-900 border border-rack-border rounded-xl w-full max-w-lg shadow-2xl overflow-hidden flex flex-col">"""

new_dev_modal = """        <!-- 新增 / 編輯設備彈窗 (適配各尺寸與直橫向螢幕) -->
        <div v-if="deviceModalOpen" class="fixed inset-0 bg-slate-950/85 backdrop-blur-sm z-50 flex items-center justify-center p-2 sm:p-4">
            <div class="bg-slate-900 border border-rack-border rounded-xl w-full max-w-lg shadow-2xl overflow-hidden flex flex-col max-h-[92vh] my-auto">"""

assert old_dev_modal in html, "Device modal not found"
html = html.replace(old_dev_modal, new_dev_modal)

old_dev_modal_body = '<div class="p-6 space-y-4">'
new_dev_modal_body = '<div class="p-4 sm:p-6 space-y-3 sm:space-y-4 overflow-y-auto">'
assert old_dev_modal_body in html, "Device modal body not found"
html = html.replace(old_dev_modal_body, new_dev_modal_body)

# 15. Window resize & orientation change handler
old_mounted = """                onMounted(() => {
                    loadSavedDeviceOrder();
                    fetchInitialData();
                    fetchSettings();
                    fetchSystemVersion();
                    fetchAiStatus();
                    connectWS();
                    setInterval(fetchAiStatus, 10000);
                });"""

new_mounted = """                function handleWindowResize() {
                    if (sshModalOpen.value && fitAddon) {
                        try { fitAddon.fit(); } catch (e) {}
                    }
                }

                onMounted(() => {
                    loadSavedDeviceOrder();
                    fetchInitialData();
                    fetchSettings();
                    fetchSystemVersion();
                    fetchAiStatus();
                    connectWS();
                    setInterval(fetchAiStatus, 10000);

                    // 監聽螢幕旋轉與視窗縮放，動態調適終端機
                    window.addEventListener('resize', handleWindowResize);
                    window.addEventListener('orientationchange', () => {
                        setTimeout(handleWindowResize, 200);
                    });
                });"""

assert old_mounted in html, "onMounted not found"
html = html.replace(old_mounted, new_mounted)

with open(file_path, "w", encoding="utf-8") as f:
    f.write(html)

print("Successfully applied responsive upgrades to master/static/index.html!")
