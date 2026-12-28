/* Rack Master v7.0 Standalone Cloud NAS Web Portal (:8090) */
(() => {
  const CHUNK_SIZE = 2 * 1024 * 1024;
  const state = {
    theme: localStorage.getItem('nas_theme') || 'dark',
    portal: { enabled: true, site_name: 'Nono Cloud NAS', subtitle: 'Rack Master 私有雲端儲存中心', registration_mode: 'approval', require_email_verify: true, max_upload_mb: 2048 },
    token: localStorage.getItem('nas_access_token') || '',
    user: null,
    shares: [],
    favorites: [],
    links: [],
    sessions: [],
    authTab: 'login', // login | register | verify | mfa
    mfaTicket: '',
    mfaUsername: '',
    verifyUsername: '',
    captcha: null,
    authMsg: null, // { type: 'err'|'ok'|'info', text }
    // Workspace state
    view: 'files', // files | favorites | links | trash | security | tgbackup
    shareId: '__home__',
    path: '',
    tgStatus: null,
    previewList: [],
    previewIdx: -1,
    videoEndMode: localStorage.getItem('rm_nas_video_end_mode') || 'auto_next', // auto_next | loop_one | stop
    entries: [],
    perm: 'rw',
    layout: localStorage.getItem('nas_layout') || 'list',
    search: '',
    loading: false,
    uploadProgress: null, // { name, pct }
    totpSetup: null,
    // Public share link (?share=TOKEN)
    publicToken: new URLSearchParams(window.location.search).get('share') || '',
    publicMeta: null,
    publicErr: '',
    publicPassword: '',
    publicUnlocked: false,
    publicSubpath: '',
    publicEntries: [],
    publicLoading: false,
  };

  document.documentElement.setAttribute('data-theme', state.theme);

  function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function fmtBytes(b) {
    const n = Number(b || 0);
    if (n < 1024) return `${n} B`;
    if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
    return `${(n / 1024 ** 3).toFixed(2)} GB`;
  }
  function fmtTime(ts) {
    if (!ts) return '—';
    return new Date(ts * 1000).toLocaleString('zh-TW', { hour12: false });
  }
  function fmtEta(secs) {
    if (!isFinite(secs) || secs < 0) return '計算中...';
    const s = Math.round(secs);
    if (s < 60) return `約 ${Math.max(1, s)} 秒`;
    const m = Math.floor(s / 60);
    const rs = s % 60;
    if (m < 60) return `約 ${m} 分 ${rs} 秒`;
    const h = Math.floor(m / 60);
    const rm = m % 60;
    return `約 ${h} 小時 ${rm} 分`;
  }
  function renderUploadBannerHtml(p) {
    if (!p) return '';
    return `
      <div class="alert alert-info" style="display:flex;flex-direction:column;gap:8px">
        <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px">
          <div style="font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:70%">
            ⬆️ 正在上傳 (${p.doneFiles}/${p.totalFiles}) ${esc(p.currentName)}
          </div>
          <div style="display:flex;align-items:center;gap:10px;font-size:12px" class="mono">
            <span><b>${p.overallPct}%</b></span>
            <span>速度：${esc(p.speedText)}</span>
            <span>預估剩餘：<b>${esc(p.etaText)}</b></span>
            <button type="button" class="btn btn-sm btn-danger" onclick="window._nasCancelUpload()">取消</button>
          </div>
        </div>
        <div style="height:7px;border-radius:99px;background:rgba(148,163,184,0.22);overflow:hidden">
          <div style="height:100%;width:${p.overallPct}%;background:linear-gradient(90deg,#38bdf8,#34d399);transition:width 0.18s"></div>
        </div>
        <div class="muted mono" style="font-size:11px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px">
          <span>已傳輸：${fmtBytes(p.uploadedBytes)} / ${fmtBytes(p.totalBytes)}</span>
          <span>已耗時：${fmtEta(p.elapsedSecs)}</span>
        </div>
      </div>`;
  }
  function paintUploadBanner() {
    const el = document.getElementById('nas-upload-banner');
    if (el) el.innerHTML = renderUploadBannerHtml(state.uploadProgress);
    else render();
  }
  function fileIcon(e) {
    if (e.is_dir) return '📁';
    const ext = (e.name.split('.').pop() || '').toLowerCase();
    if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg'].includes(ext)) return '🖼️';
    if (['mp4', 'webm', 'mov', 'mkv', 'avi'].includes(ext)) return '🎬';
    if (['mp3', 'wav', 'flac', 'ogg', 'm4a'].includes(ext)) return '🎵';
    if (['pdf'].includes(ext)) return '📕';
    if (['zip', 'tar', 'gz', '7z', 'rar'].includes(ext)) return '🗜️';
    if (['txt', 'md', 'json', 'py', 'js', 'ts', 'vue', 'html', 'css', 'yaml', 'yml', 'csv', 'log'].includes(ext)) return '📝';
    return '📄';
  }
  function toast(text, isErr = false) {
    const el = document.getElementById('toast-root');
    el.innerHTML = `<div class="toast" style="border-color:${isErr ? 'var(--err)' : 'var(--accent)'}">${esc(text)}</div>`;
    clearTimeout(toast._t);
    toast._t = setTimeout(() => { el.innerHTML = ''; }, 3600);
  }
  let _previewKeyHandler = null;
  function closeModal() {
    if (_previewKeyHandler) {
      window.removeEventListener('keydown', _previewKeyHandler);
      _previewKeyHandler = null;
    }
    state.previewList = [];
    state.previewIdx = -1;
    document.getElementById('modal-root').innerHTML = '';
  }

  async function api(url, opts = {}) {
    const headers = Object.assign({}, opts.headers || {});
    if (state.token) headers['Authorization'] = `Bearer ${state.token}`;
    let body = opts.body;
    if (body && !(body instanceof Blob) && !(body instanceof ArrayBuffer) && typeof body !== 'string') {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    let res = await fetch(url, { method: opts.method || 'GET', headers, body, credentials: 'include' });
    if (res.status === 401 && state.user && !url.includes('/auth/')) {
      // 嘗試靜默 Refresh Session
      const rf = await fetch('/nas-api/auth/refresh', { method: 'POST', credentials: 'include' });
      if (rf.ok) {
        const d = await rf.json();
        state.token = d.access_token;
        localStorage.setItem('nas_access_token', state.token);
        headers['Authorization'] = `Bearer ${state.token}`;
        res = await fetch(url, { method: opts.method || 'GET', headers, body, credentials: 'include' });
      } else {
        logoutLocal();
        throw new Error('登入憑證已過期，請重新登入');
      }
    }
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { const j = await res.json(); msg = j.detail || msg; } catch {}
      throw new Error(msg);
    }
    return opts.raw ? res : res.json();
  }

  function logoutLocal() {
    state.token = '';
    state.user = null;
    localStorage.removeItem('nas_access_token');
    render();
  }

  async function loadCaptcha() {
    try {
      state.captcha = await api('/nas-api/auth/captcha');
    } catch {
      state.captcha = null;
    }
    render();
  }

  async function loadMeAndFiles() {
    const me = await api('/nas-api/me');
    state.user = me.user;
    state.shares = me.shares || [];
    state.favorites = me.favorites || [];
    await loadCurrentView();
  }

  async function loadCurrentView() {
    state.loading = true;
    render();
    try {
      if (state.view === 'files') {
        const res = await api(`/nas-api/fs/list?share_id=${encodeURIComponent(state.shareId)}&path=${encodeURIComponent(state.path)}`);
        state.entries = res.entries || [];
        state.perm = res.perm || 'ro';
      } else if (state.view === 'trash') {
        const res = await api(`/nas-api/fs/list?share_id=${encodeURIComponent(state.shareId)}&trash=true`);
        state.entries = res.entries || [];
        state.perm = res.perm || 'ro';
      } else if (state.view === 'links') {
        const res = await api('/nas-api/links');
        state.links = res.links || [];
      } else if (state.view === 'security') {
        const res = await api('/nas-api/me/sessions');
        state.sessions = res.sessions || [];
      } else if (state.view === 'tgbackup') {
        state.tgStatus = await api('/nas-api/telegram-backup/status');
      } else if (state.view === 'favorites') {
        const me = await api('/nas-api/me');
        state.favorites = me.favorites || [];
      }
    } catch (e) {
      toast(e.message, true);
    } finally {
      state.loading = false;
      render();
    }
  }

  function fileUrl(shareId, relPath, inline = false) {
    // 透過 HttpOnly Cookie 驗證，避免 JWT 出現在 URL / 瀏覽器紀錄 / 伺服器存取日誌
    return `/nas-api/fs/download?share_id=${encodeURIComponent(shareId)}&path=${encodeURIComponent(relPath)}&inline=${inline ? 'true' : 'false'}`;
  }

  async function collectDroppedFiles(dataTransfer) {
    const items = Array.from(dataTransfer?.items || []);
    const collected = [];
    async function walkEntry(entry, prefix) {
      if (!entry) return;
      if (entry.isFile) {
        await new Promise((resolve) => {
          entry.file((f) => {
            collected.push({ file: f, relPath: prefix ? `${prefix}/${f.name}` : f.name });
            resolve();
          }, () => resolve());
        });
      } else if (entry.isDirectory) {
        const dirRel = prefix ? `${prefix}/${entry.name}` : entry.name;
        const reader = entry.createReader();
        const readAll = async () => {
          const batch = await new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
          if (!batch || !batch.length) return;
          for (const child of batch) {
            await walkEntry(child, dirRel);
          }
          await readAll();
        };
        await readAll();
      }
    }
    const hasEntries = items.some((it) => typeof it.webkitGetAsEntry === 'function');
    if (hasEntries) {
      for (const it of items) {
        const entry = it.webkitGetAsEntry();
        if (entry) await walkEntry(entry, '');
      }
      if (collected.length) return collected;
    }
    return Array.from(dataTransfer?.files || []).map((f) => ({
      file: f,
      relPath: (f.webkitRelativePath || f.name).replace(/^\/+/, ''),
    }));
  }

  async function uploadEntries(entriesList) {
    if (!entriesList || !entriesList.length) return;
    if (state.perm !== 'rw') { toast('目前共享空間為唯讀權限，無法上傳', true); return; }
    let okCount = 0;
    const totalCount = entriesList.length;
    const totalBytes = entriesList.reduce((acc, it) => acc + (it.file?.size || 0), 0);
    let uploadedBytes = 0;
    const startTs = performance.now();
    let lastPaintTs = 0;
    state.uploadCancelled = false;

    const updateBanner = (doneFiles, currentName, force = false) => {
      const now = performance.now();
      if (!force && now - lastPaintTs < 120) return;
      lastPaintTs = now;
      const elapsedSecs = Math.max(0.1, (now - startTs) / 1000);
      const bps = uploadedBytes / elapsedSecs;
      const fps = doneFiles / elapsedSecs;
      // 混合位元組進度與檔案筆數進度（兼顧大檔與數千個小檔的預估準確度）
      const byteFrac = totalBytes > 0 ? Math.min(1, uploadedBytes / totalBytes) : 0;
      const fileFrac = totalCount > 0 ? Math.min(1, doneFiles / totalCount) : 0;
      const overallPct = Math.min(99, Math.round((totalCount > 20 ? (byteFrac * 0.6 + fileFrac * 0.4) : byteFrac) * 100));
      let etaSecs = -1;
      if (elapsedSecs >= 0.8 && (uploadedBytes > 0 || doneFiles > 0)) {
        const etaByBytes = bps > 0 ? Math.max(0, totalBytes - uploadedBytes) / bps : -1;
        const etaByFiles = fps > 0 ? Math.max(0, totalCount - doneFiles) / fps : -1;
        if (totalCount > 20 && etaByBytes >= 0 && etaByFiles >= 0) {
          etaSecs = etaByBytes * 0.5 + etaByFiles * 0.5;
        } else {
          etaSecs = etaByBytes >= 0 ? etaByBytes : etaByFiles;
        }
      }
      state.uploadProgress = {
        doneFiles,
        totalFiles: totalCount,
        currentName,
        uploadedBytes,
        totalBytes,
        overallPct,
        elapsedSecs,
        speedText: `${fmtBytes(bps)}/s${totalCount > 20 ? ` · ${fps.toFixed(1)} 檔/s` : ''}`,
        etaText: etaSecs >= 0 ? fmtEta(etaSecs) : '計算中...',
      };
      paintUploadBanner();
    };

    for (let idx = 0; idx < totalCount; idx++) {
      if (state.uploadCancelled) break;
      const { file, relPath } = entriesList[idx];
      const cleanRel = String(relPath || file.name).replace(/\\/g, '/').replace(/^\/+/, '');
      if (!cleanRel || cleanRel.includes('..')) continue;
      const targetPath = state.path ? `${state.path}/${cleanRel}` : cleanRel;
      let offset = 0;
      updateBanner(idx, cleanRel, idx === 0);
      try {
        while (offset < file.size || (file.size === 0 && offset === 0)) {
          if (state.uploadCancelled) break;
          const slice = file.slice(offset, offset + CHUNK_SIZE);
          await api(
            `/nas-api/fs/upload?share_id=${encodeURIComponent(state.shareId)}&path=${encodeURIComponent(targetPath)}&offset=${offset}&truncate=${offset === 0 ? 'true' : 'false'}`,
            { method: 'POST', body: slice }
          );
          offset += slice.size;
          uploadedBytes += slice.size;
          updateBanner(idx, cleanRel, false);
          if (file.size === 0) break;
        }
        if (!state.uploadCancelled) okCount++;
      } catch (e) {
        toast(`上傳失敗 (${cleanRel})：${e.message}`, true);
      }
    }
    const wasCancelled = state.uploadCancelled;
    state.uploadProgress = null;
    state.uploadCancelled = false;
    paintUploadBanner();
    if (wasCancelled) {
      toast(`已取消上傳（已完成 ${okCount} / ${totalCount} 個檔案）`, true);
    } else if (okCount > 0) {
      toast(totalCount > 1 ? `已完成上傳 ${okCount} / ${totalCount} 個檔案（保留完整資料夾結構）` : `已上傳 ${entriesList[0].file.name}`);
    }
    await loadMeAndFiles();
  }

  async function uploadFiles(fileList) {
    if (!fileList || !fileList.length) return;
    const mapped = Array.from(fileList).map((f) => ({
      file: f,
      relPath: (f.webkitRelativePath || f.name).replace(/^\/+/, ''),
    }));
    await uploadEntries(mapped);
  }

  const IMG_EXTS = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'jfif', 'avif'];
  const VID_EXTS = ['mp4', 'webm', 'mov', 'm4v', 'mkv', 'avi', 'flv', 'wmv', 'ts', '3gp', 'mpg', 'mpeg', 'ogv'];
  const TRANSCODE_FIRST_VID_EXTS = ['mkv', 'avi', 'flv', 'wmv', 'ts', '3gp', 'mpg', 'mpeg'];
  function getExt(name) { return ((name || '').split('.').pop() || '').toLowerCase(); }
  function isImageEntry(e) { return e && !e.is_dir && IMG_EXTS.includes(getExt(e.name)); }
  function isVideoEntry(e) { return e && !e.is_dir && VID_EXTS.includes(getExt(e.name)); }

  function thumbUrl(shareId, e, w = 240) {
    const mt = Math.floor(Number(e.mtime) || 0);
    const sz = Math.floor(Number(e.size_bytes) || 0);
    return `/nas-api/fs/thumb?share_id=${encodeURIComponent(shareId)}&path=${encodeURIComponent(e.path)}&w=${w}&mt=${mt}&sz=${sz}`;
  }
  function videoCompatUrl(shareId, relPath) {
    return `/nas-api/fs/video-compat?share_id=${encodeURIComponent(shareId)}&path=${encodeURIComponent(relPath)}`;
  }

  // 瀏覽器端嚴格限流縮圖載入器（可視範圍才載入 + 同時最多 3 張 + 切目錄秒取消，絕不卡死網頁）
  let _thumbObserver = null;
  let _thumbQueue = [];
  let _thumbActive = 0;
  let _thumbGen = 0;
  const _thumbCacheOk = new Set();

  function resetThumbLoader() {
    _thumbGen++;
    _thumbQueue = [];
    if (_thumbObserver) { _thumbObserver.disconnect(); _thumbObserver = null; }
  }

  function pumpThumbQueue() {
    const gen = _thumbGen;
    while (_thumbActive < 3 && _thumbQueue.length > 0) {
      const img = _thumbQueue.shift();
      if (!img || !img.isConnected) continue;
      const src = img.dataset.thumbSrc;
      if (!src) continue;
      _thumbActive++;
      const done = () => {
        _thumbActive = Math.max(0, _thumbActive - 1);
        if (gen === _thumbGen) pumpThumbQueue();
      };
      img.onload = () => { _thumbCacheOk.add(src); img.style.opacity = '1'; done(); };
      img.onerror = () => {
        if (!img.dataset.retried) {
          img.dataset.retried = '1';
          setTimeout(() => {
            if (gen === _thumbGen && img.isConnected) {
              _thumbQueue.push(img);
              pumpThumbQueue();
            }
          }, 900);
        } else {
          img.style.display = 'none';
        }
        done();
      };
      img.src = src;
    }
  }

  function attachThumbObserver() {
    resetThumbLoader();
    const imgs = Array.from(document.querySelectorAll('img[data-thumb-src]'));
    if (!imgs.length) return;
    if ('IntersectionObserver' in window) {
      _thumbObserver = new IntersectionObserver((entries) => {
        for (const ent of entries) {
          if (ent.isIntersecting) {
            const img = ent.target;
            _thumbObserver.unobserve(img);
            if (_thumbCacheOk.has(img.dataset.thumbSrc)) {
              img.src = img.dataset.thumbSrc;
              img.style.opacity = '1';
            } else {
              _thumbQueue.push(img);
            }
          }
        }
        pumpThumbQueue();
      }, { rootMargin: '220px 0px' });
      imgs.forEach(img => _thumbObserver.observe(img));
    } else {
      imgs.forEach(img => _thumbQueue.push(img));
      pumpThumbQueue();
    }
  }

  function renderGridThumb(e) {
    if (isImageEntry(e)) {
      const u = thumbUrl(state.shareId, e, 240);
      return `<div class="grid-thumb-box" data-act="open" data-path="${esc(e.path)}" data-isdir="0"><img class="grid-thumb-media" style="opacity:0;transition:opacity .15s" decoding="async" data-thumb-src="${u}" alt="${esc(e.name)}" /></div>`;
    }
    if (isVideoEntry(e)) {
      const u = thumbUrl(state.shareId, e, 240);
      return `<div class="grid-thumb-box" data-act="open" data-path="${esc(e.path)}" data-isdir="0"><img class="grid-thumb-media" style="opacity:0;transition:opacity .15s" decoding="async" data-thumb-src="${u}" alt="${esc(e.name)}" /><span class="grid-vid-badge">▶ 影片</span></div>`;
    }
    return `<div class="grid-icon" data-act="open" data-path="${esc(e.path)}" data-isdir="${e.is_dir ? '1' : '0'}">${fileIcon(e)}</div>`;
  }

  function renderListThumb(e) {
    if (isImageEntry(e)) {
      const u = thumbUrl(state.shareId, e, 120);
      return `<span class="list-thumb-box"><img class="list-thumb-media" style="opacity:0;transition:opacity .15s" decoding="async" data-thumb-src="${u}" alt="" /></span>`;
    }
    if (isVideoEntry(e)) {
      const u = thumbUrl(state.shareId, e, 120);
      return `<span class="list-thumb-box"><img class="list-thumb-media" style="opacity:0;transition:opacity .15s" decoding="async" data-thumb-src="${u}" alt="" /><span class="list-vid-dot">▶</span></span>`;
    }
    return `<span>${fileIcon(e)}</span>`;
  }

  function videoEndModeLabel() {
    if (state.videoEndMode === 'loop_one') return '播完：單支重播';
    if (state.videoEndMode === 'stop') return '播完：停止';
    return '播完：自動播下一個';
  }

  function openPreview(entry, customList = null) {
    const list = customList || state.entries.filter(x => !x.is_dir && (!state.search || x.name.toLowerCase().includes(state.search.toLowerCase())));
    let idx = list.findIndex(x => x.path === entry.path);
    if (idx < 0) { list.unshift(entry); idx = 0; }
    state.previewList = list;
    state.previewIdx = idx;
    renderPreviewModal();
  }

  function stepPreview(delta, preferVideo = false) {
    const list = state.previewList || [];
    if (list.length <= 1) return;
    if (preferVideo) {
      for (let step = 1; step <= list.length; step++) {
        const cand = (state.previewIdx + delta * step + list.length) % list.length;
        if (isVideoEntry(list[cand])) {
          state.previewIdx = cand;
          renderPreviewModal();
          return;
        }
      }
    }
    state.previewIdx = (state.previewIdx + delta + list.length) % list.length;
    renderPreviewModal();
  }

  function renderPreviewModal() {
    const list = state.previewList || [];
    const entry = list[state.previewIdx];
    if (!entry) return;
    const shareId = entry.share_id || state.shareId;
    const ext = getExt(entry.name);
    const url = fileUrl(shareId, entry.path, true);
    const dlUrl = fileUrl(shareId, entry.path, false);
    const isVid = VID_EXTS.includes(ext);
    const hasMulti = list.length > 1;
    const forceCompat = TRANSCODE_FIRST_VID_EXTS.includes(ext) || Boolean(state._forceCompatVid);
    const vidSrc = forceCompat ? videoCompatUrl(shareId, entry.path) : url;

    let bodyHtml = `<div class="muted" style="padding:24px 0">此格式暫不支援直接預覽，請點擊上方按鈕下載檔案。</div>`;
    if (IMG_EXTS.includes(ext) || ext === 'svg') {
      bodyHtml = `<img class="preview-media" src="${url}" alt="${esc(entry.name)}" />`;
    } else if (isVid) {
      const loopAttr = state.videoEndMode === 'loop_one' ? 'loop' : '';
      bodyHtml = `<video id="nas-preview-video" class="preview-media" controls autoplay playsinline ${loopAttr} src="${vidSrc}"></video>`;
    } else if (['mp3', 'wav', 'ogg', 'm4a', 'flac'].includes(ext)) {
      bodyHtml = `<audio id="nas-preview-audio" controls autoplay style="width:100%;margin:20px 0" src="${url}"></audio>`;
    } else if (ext === 'pdf') {
      bodyHtml = `<iframe src="${url}" style="width:100%;height:65vh;border:none;border-radius:10px;background:#fff"></iframe>`;
    } else if (['txt', 'md', 'json', 'py', 'js', 'ts', 'vue', 'html', 'css', 'yaml', 'yml', 'csv', 'log'].includes(ext)) {
      bodyHtml = `<pre id="txt-preview-pre" class="mono" style="max-height:60vh;overflow:auto;background:var(--panel-2);padding:14px;border-radius:10px;font-size:12.5px;white-space:pre-wrap">讀取文字內容中...</pre>`;
      fetch(url).then(r => r.text()).then(t => {
        const pre = document.getElementById('txt-preview-pre');
        if (pre) pre.textContent = t.slice(0, 120000);
      });
    }

    document.getElementById('modal-root').innerHTML = `
      <div class="modal-backdrop" onclick="if(event.target===this)window._nasCloseModal()">
        <div class="modal-box" style="max-width:900px">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">
            <div style="min-width:0;flex:1">
              <div style="font-weight:700;font-size:14.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(entry.name)}</div>
              <div class="muted mono" style="font-size:11.5px;margin-top:2px">${state.previewIdx + 1} / ${list.length}${entry.size_bytes ? ' · ' + fmtBytes(entry.size_bytes) : ''}</div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
              ${isVid ? `<button class="btn btn-sm" onclick="window._nasToggleCompatVid()">${forceCompat ? '轉碼相容中' : '相容轉碼'}</button>` : ''}
              ${isVid ? `<button class="btn btn-sm" id="nas-btn-endmode" onclick="window._nasCycleVideoEndMode()">${videoEndModeLabel()}</button>` : ''}
              ${hasMulti ? `<button class="btn btn-sm" onclick="window._nasStepPreview(-1)">← 上一個</button><button class="btn btn-sm" onclick="window._nasStepPreview(1)">下一個 →</button>` : ''}
              <a class="btn btn-primary btn-sm" href="${dlUrl}" download>下載</a>
              <button class="btn btn-sm" onclick="window._nasCloseModal()">關閉</button>
            </div>
          </div>
          <div id="nas-preview-stage" class="preview-stage">
            ${hasMulti ? `<button class="preview-nav-btn preview-nav-prev" onclick="window._nasStepPreview(-1)" title="上一個 (←)">‹</button>` : ''}
            ${bodyHtml}
            ${hasMulti ? `<button class="preview-nav-btn preview-nav-next" onclick="window._nasStepPreview(1)" title="下一個 (→)">›</button>` : ''}
          </div>
        </div>
      </div>`;

    const vid = document.getElementById('nas-preview-video');
    if (vid) {
      vid.onerror = () => {
        if (!vid.dataset.compatTried && !forceCompat) {
          vid.dataset.compatTried = '1';
          toast('偵測到非原生編碼，自動切換相容轉碼串流...');
          vid.src = videoCompatUrl(shareId, entry.path);
          vid.load();
          vid.play().catch(() => {});
        }
      };
      vid.onended = () => {
        if (state.videoEndMode === 'loop_one') {
          vid.currentTime = 0;
          vid.play().catch(() => {});
        } else if (state.videoEndMode === 'auto_next' && list.length > 1) {
          stepPreview(1, true);
        }
      };
    }

    // 背景預載下一張圖片，讓按「下一個」時零延遲秒切
    if (hasMulti) {
      const nextEntry = list[(state.previewIdx + 1) % list.length];
      if (nextEntry && isImageEntry(nextEntry)) {
        const preImg = new Image();
        preImg.src = fileUrl(nextEntry.share_id || state.shareId, nextEntry.path, true);
      }
    }

    // Touch swipe for mobile/iPad
    const stage = document.getElementById('nas-preview-stage');
    if (stage && hasMulti) {
      let sx = 0;
      stage.addEventListener('touchstart', ev => { sx = ev.touches?.[0]?.clientX || 0; }, { passive: true });
      stage.addEventListener('touchend', ev => {
        const dx = (ev.changedTouches?.[0]?.clientX || 0) - sx;
        if (Math.abs(dx) > 55) stepPreview(dx < 0 ? 1 : -1);
      }, { passive: true });
    }

    if (_previewKeyHandler) window.removeEventListener('keydown', _previewKeyHandler);
    _previewKeyHandler = (ev) => {
      if (ev.key === 'Escape') closeModal();
      else if (ev.key === 'ArrowLeft' && hasMulti) stepPreview(-1);
      else if (ev.key === 'ArrowRight' && hasMulti) stepPreview(1);
    };
    window.addEventListener('keydown', _previewKeyHandler);
  }

  function shareLinkBaseUrl() {
    const pub = (state.portal.public_url || '').trim().replace(/\/+$/, '');
    if (pub && (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1' || window.location.hostname.startsWith('192.168.') || window.location.hostname.startsWith('10.'))) {
      return pub;
    }
    return window.location.origin;
  }

  function openShareModal(entry) {
    const isDir = Boolean(entry.is_dir);
    document.getElementById('modal-root').innerHTML = `
      <div class="modal-backdrop" onclick="if(event.target===this)window._nasCloseModal()">
        <div class="modal-box" style="max-width:480px">
          <h3 style="margin:0 0 6px">🔗 ${isDir ? '建立加密資料夾分享連結' : '建立加密檔案分享連結'}</h3>
          <div class="muted" style="margin-bottom:14px">${isDir ? '📁 資料夾' : '📄 檔案'}：${esc(entry.name)}</div>
          ${isDir ? `<div class="alert alert-info" style="font-size:12px;margin-bottom:12px">接收者可瀏覽此資料夾與所有子目錄、線上預覽圖片/影片/文件、單檔下載，或一鍵打包下載整個資料夾 (.zip)。</div>` : ''}
          <div class="field"><label>提取密碼（選填，留空則免密碼）</label><input id="sl-pw" class="input" type="password" autocomplete="new-password" placeholder="建議設定 4–16 碼分享密碼" /></div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
            <div class="field"><label>有效天數（0=永久）</label><input id="sl-days" class="input" type="number" value="${state.portal.link_default_days || 7}" min="0" max="365" /></div>
            <div class="field"><label>下載次數上限（0=不限）</label><input id="sl-max" class="input" type="number" value="0" min="0" max="999" /></div>
          </div>
          <div id="sl-result"></div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px">
            <button class="btn" onclick="window._nasCloseModal()">關閉</button>
            <button class="btn btn-primary" id="sl-create-btn">產生分享連結</button>
          </div>
        </div>
      </div>`;
    document.getElementById('sl-create-btn').onclick = async () => {
      try {
        const res = await api('/nas-api/links', {
          method: 'POST',
          body: {
            share_id: state.shareId,
            rel_path: entry.path || '',
            is_dir: isDir,
            password: document.getElementById('sl-pw').value,
            expires_days: Number(document.getElementById('sl-days').value || 0),
            max_downloads: Number(document.getElementById('sl-max').value || 0),
          },
        });
        const fullUrl = res.share_url || `${shareLinkBaseUrl()}/?share=${encodeURIComponent(res.token)}`;
        const qrHtml = res.qr_data_uri ? `
          <div style="display:flex;flex-direction:column;align-items:center;gap:8px;margin-top:12px">
            <div style="background:#fff;padding:10px;border-radius:12px;display:inline-flex;box-shadow:0 4px 16px rgba(0,0,0,.25)">
              <img src="${res.qr_data_uri}" alt="Share QR Code" style="width:176px;height:176px;display:block" />
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center">
              <button type="button" class="btn btn-sm" id="sl-copy-btn">📋 複製連結</button>
              <a class="btn btn-sm btn-primary" href="${res.qr_data_uri}" download="share-qr-${esc(res.token)}.svg">⬇️ 下載 QR Code</a>
            </div>
          </div>` : '';
        document.getElementById('sl-result').innerHTML = `
          <div class="alert alert-ok" style="margin-top:10px">
            ${isDir ? '資料夾' : '檔案'}分享連結與 QR Code 已自動產生！<br/>
            <input class="input mono" style="margin-top:6px;font-size:12px" value="${esc(fullUrl)}" readonly onclick="this.select()" />
            ${qrHtml}
          </div>`;
        const cpBtn = document.getElementById('sl-copy-btn');
        if (cpBtn) cpBtn.onclick = async () => { try { await navigator.clipboard.writeText(fullUrl); toast('分享連結已複製到剪貼簿'); } catch {} };
        try { await navigator.clipboard.writeText(fullUrl); toast('分享連結與 QR Code 已產生（連結已自動複製）'); } catch {}
      } catch (e) {
        toast(e.message, true);
      }
    };
  }

  async function loadPublicFolder(subpath = '', password = null) {
    if (password !== null) state.publicPassword = password;
    state.publicLoading = true;
    state.publicErr = '';
    renderPublicShare();
    try {
      const res = await api(`/nas-api/public/share/${encodeURIComponent(state.publicToken)}/list`, {
        method: 'POST',
        body: { password: state.publicPassword, path: subpath },
      });
      state.publicUnlocked = true;
      state.publicSubpath = res.current_path || '';
      state.publicEntries = res.entries || [];
      if (state.publicMeta) {
        state.publicMeta.download_count = res.download_count;
      }
    } catch (e) {
      state.publicErr = e.message;
      if (!state.publicUnlocked) state.publicEntries = [];
    } finally {
      state.publicLoading = false;
      renderPublicShare();
    }
  }

  async function downloadPublicItem(subpath = '', filename = '', isPreview = false) {
    try {
      toast(subpath ? (isPreview ? '正在載入預覽...' : `開始下載 ${filename}...`) : '正在打包資料夾為 ZIP，請稍候...');
      const res = await fetch(`/nas-api/public/share/${encodeURIComponent(state.publicToken)}/download`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: state.publicPassword || (document.getElementById('pub-pw')?.value || ''), path: subpath, preview: isPreview }),
      });
      if (!res.ok) { const j = await res.json().catch(() => ({})); throw new Error(j.detail || '下載失敗'); }
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      if (isPreview) {
        const ext = (filename.split('.').pop() || '').toLowerCase();
        let bodyHtml = `<div class="muted" style="padding:20px 0">此格式暫不支援直接預覽，請改用下載按鈕。</div>`;
        if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'].includes(ext)) {
          bodyHtml = `<img class="preview-media" src="${objUrl}" alt="${esc(filename)}" />`;
        } else if (['mp4', 'webm', 'mov'].includes(ext)) {
          bodyHtml = `<video class="preview-media" controls autoplay src="${objUrl}"></video>`;
        } else if (['mp3', 'wav', 'ogg', 'm4a', 'flac'].includes(ext)) {
          bodyHtml = `<audio controls style="width:100%;margin:20px 0" src="${objUrl}"></audio>`;
        } else if (ext === 'pdf') {
          bodyHtml = `<iframe src="${objUrl}" style="width:100%;height:65vh;border:none;border-radius:10px;background:#fff"></iframe>`;
        } else if (['txt', 'md', 'json', 'py', 'js', 'ts', 'vue', 'html', 'css', 'yaml', 'yml', 'csv', 'log', 'svg'].includes(ext)) {
          const txt = await blob.text();
          bodyHtml = `<pre class="mono" style="max-height:60vh;overflow:auto;background:var(--panel-2);padding:14px;border-radius:10px;font-size:12.5px;white-space:pre-wrap">${esc(txt.slice(0, 120000))}</pre>`;
        }
        document.getElementById('modal-root').innerHTML = `
          <div class="modal-backdrop" onclick="if(event.target===this)window._nasCloseModal()">
            <div class="modal-box">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px">
                <div style="font-weight:700;font-size:15px;overflow:hidden;text-overflow:ellipsis">📄 ${esc(filename)}</div>
                <div style="display:flex;gap:8px">
                  <a class="btn btn-primary btn-sm" href="${objUrl}" download="${esc(filename)}">⬇️ 下載</a>
                  <button class="btn btn-sm" onclick="window._nasCloseModal()">關閉</button>
                </div>
              </div>
              ${bodyHtml}
            </div>
          </div>`;
        return;
      }
      const a = document.createElement('a');
      a.href = objUrl;
      a.download = filename || (state.publicMeta?.is_dir ? `${state.publicMeta.filename}.zip` : (state.publicMeta?.filename || 'download'));
      a.click();
      toast('下載已開始');
    } catch (e) {
      toast(e.message, true);
    }
  }

  function renderPublicShare() {
    const m = state.publicMeta;
    const isDir = Boolean(m && m.is_dir);
    const crumbs = state.publicSubpath ? state.publicSubpath.split('/') : [];

    let folderBodyHtml = '';
    if (m && isDir) {
      if (m.has_password && !state.publicUnlocked) {
        folderBodyHtml = `
          <div class="field"><label>此分享資料夾受密碼保護，請輸入提取密碼</label><input id="pub-pw" class="input" type="password" value="${esc(state.publicPassword)}" placeholder="輸入分享密碼" /></div>
          <button id="pub-unlock-btn" class="btn btn-primary btn-block">🔓 解鎖並瀏覽分享資料夾</button>`;
      } else {
        const crumbsHtml = `<button class="crumb-btn" data-pub-crumb="">📁 ${esc(m.filename)}</button>` +
          crumbs.map((c, i) => ` / <button class="crumb-btn" data-pub-crumb="${esc(crumbs.slice(0, i + 1).join('/'))}">${esc(c)}</button>`).join('');
        const rowsHtml = state.publicLoading
          ? `<div class="muted" style="text-align:center;padding:36px 12px">正在載入資料夾內容...</div>`
          : (state.publicEntries.length === 0
            ? `<div class="muted" style="text-align:center;padding:36px 12px">此資料夾目前沒有檔案</div>`
            : `<table class="file-table">
                <thead><tr><th>名稱</th><th>大小</th><th>修改時間</th><th style="text-align:right">操作</th></tr></thead>
                <tbody>${state.publicEntries.map(e => `
                  <tr>
                    <td><button class="file-name-btn" data-pub-act="open" data-path="${esc(e.path)}" data-name="${esc(e.name)}" data-isdir="${e.is_dir ? '1' : '0'}">${fileIcon(e)} ${esc(e.name)}</button></td>
                    <td class="mono muted">${e.is_dir ? '—' : fmtBytes(e.size_bytes)}</td>
                    <td class="mono muted">${fmtTime(e.mtime)}</td>
                    <td><div class="actions-cell">
                      ${e.is_dir
                        ? `<button class="btn btn-sm" data-pub-act="open" data-path="${esc(e.path)}" data-name="${esc(e.name)}" data-isdir="1">開啟</button>`
                        : `<button class="btn btn-sm" data-pub-act="preview" data-path="${esc(e.path)}" data-name="${esc(e.name)}">預覽</button>
                           <button class="btn btn-sm btn-primary" data-pub-act="download" data-path="${esc(e.path)}" data-name="${esc(e.name)}">下載</button>`}
                    </div></td>
                  </tr>`).join('')}</tbody></table>`);
        folderBodyHtml = `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">
            <div class="crumbs">${crumbsHtml}</div>
            <button id="pub-zip-btn" class="btn btn-primary btn-sm">📦 打包下載整個資料夾 (.zip)</button>
          </div>
          <div id="pub-folder-box" style="border:1px solid var(--border);border-radius:12px;overflow:auto;max-height:58vh">${rowsHtml}</div>`;
      }
    }

    document.getElementById('app').innerHTML = `
      <div class="auth-wrap">
        <div class="auth-card" style="${isDir && state.publicUnlocked ? 'max-width:820px;width:100%' : ''}">
          <div class="brand-row">
            <div class="brand-logo">☁</div>
            <div><h1 class="brand-title">${esc(state.portal.site_name)}</h1><p class="brand-sub">${isDir ? '外部分享資料夾瀏覽與下載' : '外部分享檔案提取'}</p></div>
          </div>
          ${state.publicErr ? `<div class="alert alert-err">${esc(state.publicErr)}</div>` : ''}
          ${m ? `
            <div class="card" style="background:var(--panel-2);margin-bottom:16px">
              <div style="font-size:15px;font-weight:700">${isDir ? '📁' : '📄'} ${esc(m.filename)}</div>
              <div class="muted" style="margin-top:6px">
                下載次數：${m.download_count}${m.max_downloads ? ' / ' + m.max_downloads : '（不限）'} ·
                到期：${m.expires_at ? fmtTime(m.expires_at) : '永久有效'}
              </div>
            </div>
            ${isDir ? folderBodyHtml : `
              ${m.has_password ? `<div class="field"><label>此分享受密碼保護，請輸入提取密碼</label><input id="pub-pw" class="input" type="password" placeholder="輸入分享密碼" /></div>` : ''}
              <button id="pub-dl-btn" class="btn btn-primary btn-block">⬇️ 立即安全下載檔案</button>
            `}
          ` : ''}
          <div style="text-align:center;margin-top:16px"><a href="/">← 返回 NAS 登入頁</a></div>
        </div>
      </div>`;

    const unlockBtn = document.getElementById('pub-unlock-btn');
    if (unlockBtn) {
      const doUnlock = () => loadPublicFolder('', document.getElementById('pub-pw')?.value || '');
      unlockBtn.onclick = doUnlock;
      const pwInp = document.getElementById('pub-pw');
      if (pwInp) pwInp.onkeydown = (ev) => { if (ev.key === 'Enter') doUnlock(); };
    }
    const zipBtn = document.getElementById('pub-zip-btn');
    if (zipBtn) zipBtn.onclick = () => downloadPublicItem('', `${m.filename}.zip`, false);

    document.querySelectorAll('[data-pub-crumb]').forEach(el => {
      el.onclick = () => loadPublicFolder(el.dataset.pubCrumb || '');
    });
    const fbox = document.getElementById('pub-folder-box');
    if (fbox) {
      fbox.onclick = (ev) => {
        const el = ev.target.closest('[data-pub-act]');
        if (!el) return;
        const act = el.dataset.pubAct;
        const p = el.dataset.path || '';
        const nm = el.dataset.name || '';
        if (act === 'open') {
          if (el.dataset.isdir === '1') loadPublicFolder(p);
          else downloadPublicItem(p, nm, true);
        } else if (act === 'preview') {
          downloadPublicItem(p, nm, true);
        } else if (act === 'download') {
          downloadPublicItem(p, nm, false);
        }
      };
    }

    const btn = document.getElementById('pub-dl-btn');
    if (btn) {
      btn.onclick = () => downloadPublicItem('', m.filename, false);
    }
  }

  function renderAuth() {
    const p = state.portal;
    const regClosed = p.registration_mode === 'closed';
    const msgHtml = state.authMsg ? `<div class="alert alert-${state.authMsg.type}">${esc(state.authMsg.text)}</div>` : '';
    let formHtml = '';

    if (!p.enabled) {
      formHtml = `<div class="alert alert-err">此 NAS 網頁目前由機櫃管理員暫停維護中，請稍後再試。</div>`;
    } else if (state.authTab === 'mfa') {
      formHtml = `
        <div class="alert alert-info">帳號 <b>${esc(state.mfaUsername)}</b> 已啟用雙重驗證（2FA），請輸入手機驗證器 6 碼動態碼或緊急救援碼。</div>
        <form id="f-mfa">
          <div class="field"><label>6 碼動態驗證碼 / 救援碼</label><input id="mfa-code" class="input mono" placeholder="123456" autofocus required /></div>
          <button class="btn btn-primary btn-block" type="submit">驗證並安全登入</button>
          <button type="button" class="btn btn-block" style="margin-top:8px" onclick="window._nasSetTab('login')">返回重新登入</button>
        </form>`;
    } else if (state.authTab === 'login') {
      formHtml = `
        <form id="f-login">
          <div class="field"><label>NAS 帳號名稱</label><input id="l-user" class="input" autocomplete="username" placeholder="輸入帳號" required /></div>
          <div class="field"><label>密碼</label><input id="l-pw" class="input" type="password" autocomplete="current-password" placeholder="輸入密碼" required /></div>
          <button class="btn btn-primary btn-block" type="submit">🔐 安全登入私有雲端</button>
        </form>
        <div class="muted" style="margin-top:14px;text-align:center">連續錯誤達門檻將自動安全鎖定 · 所有權限由機櫃中心控管</div>`;
    } else if (state.authTab === 'register') {
      if (regClosed) {
        formHtml = `<div class="alert alert-info">機櫃管理員已關閉公開自助註冊，請向機櫃管理員申請建立 NAS 帳號。</div>`;
      } else {
        const capHtml = state.captcha
          ? `<img class="captcha-img" src="${state.captcha.svg_data_uri}" title="點擊重新整理驗證碼" onclick="window._nasReloadCaptcha()" />`
          : `<button type="button" class="btn btn-sm" onclick="window._nasReloadCaptcha()">載入驗證碼</button>`;
        formHtml = `
          <form id="f-reg">
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
              <div class="field"><label>帳號 (3–32 英數)</label><input id="r-user" class="input" required /></div>
              <div class="field"><label>顯示暱稱</label><input id="r-name" class="input" placeholder="例如：Nono" /></div>
            </div>
            <div class="field"><label>電子信箱（接收 6 碼驗證碼）</label><input id="r-email" class="input" type="email" placeholder="you@example.com" /></div>
            <div class="field">
              <label>密碼（≥8 碼，須含英文字母與數字）</label>
              <input id="r-pw" class="input" type="password" required oninput="window._nasPwCheck(this.value)" />
              <div class="pw-meter"><div id="pw-bar" style="width:0%;background:var(--err)"></div></div>
            </div>
            <div class="field"><label>確認密碼</label><input id="r-pw2" class="input" type="password" required /></div>
            <div class="field">
              <label>邀請碼（選填，持邀請碼驗證後自動開通；未填則須管理員核准）</label>
              <input id="r-inv" class="input mono" placeholder="選填，例如：NAS-XXXXXXXX" />
            </div>
            <div class="field">
              <label>防機器人驗證（點擊圖片可換題）</label>
              <div class="captcha-row">${capHtml}<input id="r-cap" class="input mono" placeholder="輸入算式結果" required /></div>
            </div>
            <button class="btn btn-primary btn-block" type="submit">送出安全註冊申請</button>
          </form>`;
      }
    } else if (state.authTab === 'verify') {
      formHtml = `
        <form id="f-verify">
          <div class="field"><label>註冊帳號名稱</label><input id="v-user" class="input" value="${esc(state.verifyUsername)}" required /></div>
          <div class="field"><label>6 碼一次性驗證碼（OTP）</label><input id="v-otp" class="input mono" placeholder="輸入 6 位數字" maxlength="6" required /></div>
          <button class="btn btn-primary btn-block" type="submit">完成帳號驗證</button>
          <button type="button" class="btn btn-block" style="margin-top:8px" id="v-resend-btn">重新寄發 / 產生驗證碼</button>
        </form>
        <div class="muted" style="margin-top:12px">若未設定 SMTP 郵件伺服器，機櫃管理員可直接於機櫃管理網頁檢視您的 6 碼驗證碼並協助核准。</div>`;
    }

    document.getElementById('app').innerHTML = `
      <div class="auth-wrap">
        <div class="auth-card">
          <div class="brand-row">
            <div class="brand-logo">☁</div>
            <div>
              <h1 class="brand-title">${esc(p.site_name)}</h1>
              <p class="brand-sub">${esc(p.subtitle)}</p>
            </div>
          </div>
          ${state.authTab !== 'mfa' ? `
            <div class="auth-tabs">
              <button class="auth-tab ${state.authTab === 'login' ? 'active' : ''}" onclick="window._nasSetTab('login')">安全登入</button>
              <button class="auth-tab ${state.authTab === 'register' ? 'active' : ''}" onclick="window._nasSetTab('register')">註冊帳號</button>
              <button class="auth-tab ${state.authTab === 'verify' ? 'active' : ''}" onclick="window._nasSetTab('verify')">輸入驗證碼</button>
            </div>` : ''}
          ${msgHtml}
          ${formHtml}
        </div>
      </div>`;

    const fl = document.getElementById('f-login');
    if (fl) fl.onsubmit = async (ev) => {
      ev.preventDefault();
      state.authMsg = null;
      try {
        const res = await api('/nas-api/auth/login', {
          method: 'POST',
          body: { username: document.getElementById('l-user').value, password: document.getElementById('l-pw').value },
        });
        if (res.mfa_required) {
          state.mfaTicket = res.mfa_ticket;
          state.mfaUsername = res.username;
          state.authTab = 'mfa';
          render();
          return;
        }
        state.token = res.access_token;
        localStorage.setItem('nas_access_token', state.token);
        await loadMeAndFiles();
      } catch (e) {
        state.authMsg = { type: 'err', text: e.message };
        render();
      }
    };

    const fm = document.getElementById('f-mfa');
    if (fm) fm.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const res = await api('/nas-api/auth/login/mfa', {
          method: 'POST',
          body: { mfa_ticket: state.mfaTicket, code: document.getElementById('mfa-code').value },
        });
        state.token = res.access_token;
        localStorage.setItem('nas_access_token', state.token);
        state.authTab = 'login';
        await loadMeAndFiles();
      } catch (e) {
        state.authMsg = { type: 'err', text: e.message };
        render();
      }
    };

    const fr = document.getElementById('f-reg');
    if (fr) fr.onsubmit = async (ev) => {
      ev.preventDefault();
      const pw = document.getElementById('r-pw').value;
      if (pw !== document.getElementById('r-pw2').value) {
        state.authMsg = { type: 'err', text: '兩次輸入的密碼不一致' };
        render(); return;
      }
      try {
        const uname = document.getElementById('r-user').value.trim();
        const res = await api('/nas-api/auth/register', {
          method: 'POST',
          body: {
            username: uname,
            display_name: document.getElementById('r-name').value.trim(),
            email: document.getElementById('r-email').value.trim(),
            password: pw,
            invite_code: document.getElementById('r-inv').value.trim(),
            captcha_token: state.captcha?.captcha_token || '',
            captcha_answer: document.getElementById('r-cap').value.trim(),
          },
        });
        state.verifyUsername = uname;
        state.authMsg = { type: 'ok', text: res.message };
        state.authTab = res.require_verification ? 'verify' : 'login';
        render();
      } catch (e) {
        state.authMsg = { type: 'err', text: e.message };
        await loadCaptcha();
      }
    };

    const fv = document.getElementById('f-verify');
    if (fv) fv.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const res = await api('/nas-api/auth/verify', {
          method: 'POST',
          body: { username: document.getElementById('v-user').value.trim(), otp_code: document.getElementById('v-otp').value.trim() },
        });
        state.authMsg = { type: 'ok', text: res.message };
        state.authTab = 'login';
        render();
      } catch (e) {
        state.authMsg = { type: 'err', text: e.message };
        render();
      }
    };
    const vrb = document.getElementById('v-resend-btn');
    if (vrb) vrb.onclick = async () => {
      try {
        const res = await api('/nas-api/auth/resend-otp', { method: 'POST', body: { username: document.getElementById('v-user').value.trim() } });
        state.authMsg = { type: 'info', text: res.message };
        render();
      } catch (e) {
        state.authMsg = { type: 'err', text: e.message };
        render();
      }
    };
  }

  function renderApp() {
    const u = state.user;
    const quotaBytes = (u.quota_gb || 0) * (1024 ** 3);
    const pct = quotaBytes > 0 ? Math.min(100, Math.round((u.used_bytes / quotaBytes) * 100)) : 0;
    const curShare = state.shares.find(s => s.id === state.shareId) || state.shares[0];

    const filteredEntries = state.entries.filter(e => !state.search || e.name.toLowerCase().includes(state.search.toLowerCase()));
    const crumbs = state.path ? state.path.split('/') : [];
    const favSet = new Set(state.favorites.map(f => `${f.share_id}::${f.rel_path}`));

    let mainHtml = '';
    if (state.view === 'files' || state.view === 'trash') {
      const isTrash = state.view === 'trash';
      const crumbsHtml = isTrash
        ? `<span style="font-weight:700">🗑️ 資源回收桶 — ${esc(curShare?.name || '')}</span>`
        : `<button class="crumb-btn" data-crumb="">${esc(curShare?.name || '空間')}</button>` +
          crumbs.map((c, i) => ` / <button class="crumb-btn" data-crumb="${esc(crumbs.slice(0, i + 1).join('/'))}">${esc(c)}</button>`).join('');

      const progressHtml = `<div id="nas-upload-banner">${renderUploadBannerHtml(state.uploadProgress)}</div>`;

      const rowsHtml = filteredEntries.length === 0
        ? `<div class="muted" style="text-align:center;padding:48px 16px">${state.loading ? '載入中...' : (isTrash ? '資源回收桶是空的' : '此目錄尚無檔案，可直接拖曳檔案或整個資料夾至此上傳')}</div>`
        : (state.layout === 'grid' && !isTrash
          ? `<div class="file-grid">${filteredEntries.map(e => `
              <div class="grid-card">
                ${renderGridThumb(e)}
                <div style="font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(e.name)}">${esc(e.name)}</div>
                <div class="muted mono" style="font-size:11px">${e.is_dir ? '資料夾' : fmtBytes(e.size_bytes)}</div>
                <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:auto">
                  ${!e.is_dir ? `<a class="btn btn-sm" href="${fileUrl(state.shareId, e.path)}" download>下載</a>` : ''}
                  <button class="btn btn-sm" data-act="share" data-path="${esc(e.path)}" title="${e.is_dir ? '分享資料夾' : '分享檔案'}">分享</button>
                  ${state.perm === 'rw' ? `<button class="btn btn-sm btn-danger" data-act="delete" data-path="${esc(e.path)}" data-perm="0">刪除</button>` : ''}
                </div>
              </div>`).join('')}</div>`
          : `<table class="file-table">
              <thead><tr><th>名稱</th><th>大小</th><th>修改時間</th><th style="text-align:right">操作</th></tr></thead>
              <tbody>${filteredEntries.map(e => {
                const isFav = favSet.has(`${state.shareId}::${e.path}`);
                return `<tr>
                  <td><button class="file-name-btn" ${isTrash ? '' : `data-act="open" data-path="${esc(e.path)}" data-isdir="${e.is_dir ? '1' : '0'}"`}>${renderListThumb(e)} <span>${esc(e.name)}</span></button></td>
                  <td class="mono muted">${e.is_dir ? '—' : fmtBytes(e.size_bytes)}</td>
                  <td class="mono muted">${fmtTime(e.mtime)}</td>
                  <td><div class="actions-cell">
                    ${isTrash ? `
                      <button class="btn btn-sm btn-primary" data-act="restore" data-name="${esc(e.name)}">♻️ 還原</button>
                      <button class="btn btn-sm btn-danger" data-act="delete" data-path=".rack_trash/${esc(e.name)}" data-perm="1">永久刪除</button>
                    ` : `
                      <button class="btn btn-sm" title="收藏" data-act="fav" data-path="${esc(e.path)}">${isFav ? '⭐' : '☆'}</button>
                      ${!e.is_dir ? `<button class="btn btn-sm" data-act="open" data-path="${esc(e.path)}" data-isdir="0">預覽</button>` : ''}
                      ${!e.is_dir ? `<a class="btn btn-sm" href="${fileUrl(state.shareId, e.path)}" download>下載</a>` : ''}
                      <button class="btn btn-sm" data-act="share" data-path="${esc(e.path)}">${e.is_dir ? '🔗 分享資料夾' : '分享'}</button>
                      ${state.perm === 'rw' ? `<button class="btn btn-sm" data-act="rename" data-path="${esc(e.path)}" data-name="${esc(e.name)}">改名</button>` : ''}
                      ${state.perm === 'rw' ? `<button class="btn btn-sm btn-danger" data-act="delete" data-path="${esc(e.path)}" data-perm="0">刪除</button>` : ''}
                    `}
                  </div></td>
                </tr>`;
              }).join('')}</tbody></table>`);

      mainHtml = `
        <div class="toolbar">
          <div class="crumbs">${crumbsHtml}</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            ${!isTrash && state.perm === 'rw' ? `
              <button class="btn btn-sm" onclick="window._nasMkdir()">＋ 新增資料夾</button>
              <label class="btn btn-primary btn-sm" style="cursor:pointer">⬆️ 上傳檔案<input id="file-upload-inp" type="file" multiple class="hidden" /></label>
              <label class="btn btn-sm" style="cursor:pointer">📁 上傳資料夾<input id="folder-upload-inp" type="file" webkitdirectory directory multiple class="hidden" /></label>
            ` : ''}
            ${!isTrash ? `<button class="btn btn-sm" onclick="window._nasScanDuplicates()">掃描重複檔案</button>` : ''}
            ${!isTrash ? `<button class="btn btn-sm" onclick="window._nasShareCurrentFolder()">🔗 分享此資料夾</button>` : ''}
            ${!isTrash ? `<button class="btn btn-sm" onclick="window._nasToggleLayout()">${state.layout === 'grid' ? '☰ 清單' : '⊞ 網格'}</button>` : ''}
            <button class="btn btn-sm" onclick="window._nasRefresh()">↻ 重新整理</button>
          </div>
        </div>
        ${progressHtml}
        <div id="nas-dropzone" class="dropzone">${rowsHtml}</div>`;
    } else if (state.view === 'favorites') {
      mainHtml = `
        <div class="card">
          <h3>⭐ 星號收藏檔案</h3>
          <div class="muted" style="margin-bottom:14px">快速存取您標記的重要文件與影音</div>
          ${state.favorites.length === 0 ? '<div class="muted">尚無收藏項目</div>' : `
            <table class="file-table"><thead><tr><th>名稱</th><th>路徑</th><th style="text-align:right">操作</th></tr></thead><tbody>
              ${state.favorites.map(f => `<tr>
                <td><b>${esc(f.name)}</b></td>
                <td class="mono muted">${esc(f.share_id)} / ${esc(f.rel_path)}</td>
                <td style="text-align:right"><a class="btn btn-sm btn-primary" href="${fileUrl(f.share_id, f.rel_path)}" download>下載</a></td>
              </tr>`).join('')}
            </tbody></table>`}
        </div>`;
    } else if (state.view === 'links') {
      mainHtml = `
        <div class="card">
          <h3>🔗 我建立的分享連結</h3>
          <div class="muted" style="margin-bottom:14px">可隨時撤銷公開分享連結或檢視下載次數</div>
          ${state.links.length === 0 ? '<div class="muted">尚未建立任何分享連結</div>' : `
            <table class="file-table"><thead><tr><th>分享項目</th><th>保護</th><th>下載次數</th><th>到期日</th><th style="text-align:right">操作</th></tr></thead><tbody>
              ${state.links.map(l => {
                const u = l.share_url || `${shareLinkBaseUrl()}/?share=${encodeURIComponent(l.token)}`;
                return `<tr>
                  <td class="mono">${l.is_dir ? '📁' : '📄'} ${esc(l.rel_path || l.name || '/')}</td>
                  <td>${l.has_password ? '🔒 密碼保護' : '🌐 公開'}</td>
                  <td class="mono">${l.download_count}${l.max_downloads ? ' / ' + l.max_downloads : ''}</td>
                  <td class="mono muted">${l.expires_at ? fmtTime(l.expires_at) : '永久'}</td>
                  <td style="text-align:right;display:flex;gap:6px;justify-content:flex-end">
                    <button class="btn btn-sm" onclick="window._nasShowLinkQr('${esc(l.token)}')">📱 QR Code</button>
                    <button class="btn btn-sm" onclick="navigator.clipboard?.writeText('${esc(u)}');window._nasToast('已複製連結')">複製連結</button>
                    <button class="btn btn-sm btn-danger" onclick="window._nasDelLink('${esc(l.token)}')">撤銷</button>
                  </td>
                </tr>`;
              }).join('')}
            </tbody></table>`}
        </div>`;
    } else if (state.view === 'security') {
      const ts = state.totpSetup;
      mainHtml = `
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px">
          <div class="card">
            <h3>🔑 變更登入密碼</h3>
            <div class="muted" style="margin-bottom:12px">變更密碼後將立即強制登出所有其他裝置</div>
            <form id="f-chpw">
              <div class="field"><label>目前密碼</label><input id="cp-old" class="input" type="password" required /></div>
              <div class="field"><label>新密碼（≥8 碼含英數）</label><input id="cp-new" class="input" type="password" required /></div>
              <button class="btn btn-primary" type="submit">更新密碼</button>
            </form>
          </div>
          <div class="card">
            <h3>🛡️ 雙重驗證 (TOTP 2FA)</h3>
            <div class="muted" style="margin-bottom:12px">支援 Google Authenticator / Authy，大幅提升雲端帳號安全性</div>
            ${u.totp_enabled ? `
              <div class="alert alert-ok">✅ 已啟用 TOTP 雙重驗證保護</div>
              <form id="f-dis2fa">
                <div class="field"><label>輸入目前密碼以停用 2FA</label><input id="d2-pw" class="input" type="password" required /></div>
                <button class="btn btn-danger" type="submit">停用雙重驗證</button>
              </form>
            ` : (ts ? `
              <div class="alert alert-info">請於手機驗證器新增金鑰（Secret）：<br/><b class="mono" style="font-size:14px">${esc(ts.secret)}</b></div>
              <div class="muted" style="margin-bottom:8px">一次性緊急救援碼（請妥善保存）：</div>
              <div class="mono" style="background:var(--panel-2);padding:10px;border-radius:10px;font-size:12px;margin-bottom:12px">${ts.recovery_codes.map(esc).join(' · ')}</div>
              <form id="f-cf2fa">
                <div class="field"><label>輸入驗證器顯示之 6 碼動態碼</label><input id="c2-code" class="input mono" maxlength="6" required /></div>
                <button class="btn btn-primary" type="submit">確認啟用 2FA</button>
              </form>
            ` : `<button class="btn btn-primary" onclick="window._nasSetup2FA()">開始設定 TOTP 雙重驗證</button>`)}
          </div>
        </div>
        <div class="card">
          <h3>💻 活躍登入裝置與工作階段</h3>
          <div class="muted" style="margin-bottom:12px">若發現異常裝置登入可立即單筆踢除</div>
          <table class="file-table"><thead><tr><th>裝置</th><th>來源 IP</th><th>最後活躍</th><th style="text-align:right">操作</th></tr></thead><tbody>
            ${state.sessions.map(s => `<tr>
              <td><b>${esc(s.device_label)}</b><div class="muted" style="font-size:11px;max-width:320px;overflow:hidden;text-overflow:ellipsis">${esc(s.user_agent)}</div></td>
              <td class="mono">${esc(s.ip)}</td>
              <td class="mono muted">${fmtTime(s.last_seen_at)}</td>
              <td style="text-align:right"><button class="btn btn-sm btn-danger" onclick="window._nasRevokeSess('${esc(s.session_id)}')">踢除登出</button></td>
            </tr>`).join('')}
          </tbody></table>
        </div>`;
    } else if (state.view === 'tgbackup') {
      const tg = state.tgStatus || { enabled: false, running: false, bot_token: '', bot_username: '', allowed_chat_ids: '', share_id: '__home__', subfolder: 'Telegram_Backup', total_backed_up: 0, recent_logs: [] };
      mainHtml = `
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px">
          <div class="card">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
              <h3>Telegram 影音與檔案自動備份</h3>
              <span class="badge ${tg.running ? 'badge-rw' : ''}">${tg.running ? '運行中' : '已停止'}</span>
            </div>
            <div class="muted" style="margin-bottom:14px">凡是傳送或轉發給機器人的照片（最高畫質）、影片與檔案，皆會自動依年月歸檔至 NAS（支援 20 MB 內檔案）。</div>
            ${tg.last_error ? `<div class="alert alert-err">${esc(tg.last_error)}</div>` : ''}
            <div class="field">
              <label>Telegram Bot Token（向 @BotFather 申請）</label>
              <div style="display:flex;gap:8px">
                <input id="tg-token" class="input mono" type="text" placeholder="123456789:ABC..." value="${esc(tg.bot_token || '')}" />
                <button class="btn btn-sm" type="button" onclick="window._nasTgTest()">測試連線</button>
              </div>
              ${tg.bot_username ? `<div class="muted" style="margin-top:4px">已連結機器人：<b>@${esc(tg.bot_username)}</b></div>` : ''}
            </div>
            <div class="field">
              <label>允許備份的 Chat ID 白名單（留空表示不限；可傳 /id 給機器人查詢）</label>
              <input id="tg-chats" class="input mono" type="text" placeholder="例如 123456789（多組以逗號分隔）" value="${esc(tg.allowed_chat_ids || '')}" />
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
              <div class="field">
                <label>目標儲存空間</label>
                <select id="tg-share" class="input">
                  ${state.shares.map(s => `<option value="${esc(s.id)}" ${tg.share_id === s.id ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}
                </select>
              </div>
              <div class="field">
                <label>備份資料夾名稱</label>
                <input id="tg-sub" class="input mono" type="text" value="${esc(tg.subfolder || 'Telegram_Backup')}" />
              </div>
            </div>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:12px;flex-wrap:wrap">
              <label style="display:inline-flex;align-items:center;gap:8px;cursor:pointer;font-size:13px">
                <input id="tg-enabled" type="checkbox" ${tg.enabled ? 'checked' : ''} />
                <span>啟用背景自動備份</span>
              </label>
              <div style="display:flex;gap:8px">
                <button class="btn btn-sm" type="button" onclick="window._nasOpenTgFolder('${esc(tg.share_id || '__home__')}','${esc(tg.subfolder || 'Telegram_Backup')}')">開啟備份資料夾</button>
                <button class="btn btn-primary btn-sm" type="button" onclick="window._nasTgSave()">儲存並套用</button>
              </div>
            </div>
          </div>

          <div class="card">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
              <h3>最近自動備份紀錄（累計 ${tg.total_backed_up || 0} 筆）</h3>
              <button class="btn btn-sm" onclick="window._nasRefresh()">重新整理</button>
            </div>
            ${!(tg.recent_logs || []).length ? '<div class="muted" style="padding:28px 0;text-align:center">尚無備份紀錄。儲存並啟用後，直接把照片、影片或檔案傳給機器人即可自動存入 NAS。</div>' : `
              <table class="file-table"><thead><tr><th>檔名</th><th>大小</th><th>時間</th><th style="text-align:right">檢視</th></tr></thead><tbody>
                ${(tg.recent_logs || []).map((r, i) => `<tr>
                  <td style="max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(r.path)}">${esc(r.name)}</td>
                  <td class="mono muted">${fmtBytes(r.size_bytes)}</td>
                  <td class="mono muted">${fmtTime(r.ts)}</td>
                  <td style="text-align:right"><button class="btn btn-sm" onclick="window._nasPreviewTgItem(${i})">預覽</button></td>
                </tr>`).join('')}
              </tbody></table>`}
          </div>
        </div>`;
    }

    document.getElementById('app').innerHTML = `
      <div class="app-shell">
        <aside class="sidebar">
          <div class="brand-row" style="margin-bottom:4px">
            <div class="brand-logo" style="width:36px;height:36px;font-size:18px">☁</div>
            <div style="min-width:0">
              <div style="font-weight:700;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(state.portal.site_name)}</div>
              <div class="muted" style="font-size:11px">${esc(u.display_name || u.username)}</div>
            </div>
          </div>

          <div>
            <div class="nav-section">雲端儲存空間</div>
            ${state.shares.map(s => `
              <button class="nav-item ${state.view === 'files' && state.shareId === s.id ? 'active' : ''}" onclick="window._nasPickShare('${esc(s.id)}')">
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${s.is_home ? '🏠' : '📂'} ${esc(s.name)}${s.quota_gb > 0 ? ` <small class="muted">(${s.quota_gb}G)</small>` : ''}</span>
                <span class="badge ${s.perm === 'rw' ? 'badge-rw' : 'badge-ro'}">${s.perm.toUpperCase()}</span>
              </button>`).join('')}
          </div>

          <div>
            <div class="nav-section">快捷與安全</div>
            <button class="nav-item ${state.view === 'tgbackup' ? 'active' : ''}" onclick="window._nasSetView('tgbackup')"><span>Telegram 自動備份</span></button>
            <button class="nav-item ${state.view === 'favorites' ? 'active' : ''}" onclick="window._nasSetView('favorites')"><span>⭐ 星號收藏</span><span class="badge">${state.favorites.length}</span></button>
            <button class="nav-item ${state.view === 'links' ? 'active' : ''}" onclick="window._nasSetView('links')"><span>🔗 分享連結</span></button>
            <button class="nav-item ${state.view === 'trash' ? 'active' : ''}" onclick="window._nasSetView('trash')"><span>🗑️ 資源回收桶</span></button>
            <button class="nav-item ${state.view === 'security' ? 'active' : ''}" onclick="window._nasSetView('security')"><span>🛡️ 帳號安全與 2FA</span>${u.totp_enabled ? '<span class="badge badge-rw">2FA</span>' : ''}</button>
          </div>

          <div class="quota-box">
            <div style="display:flex;justify-content:space-between"><span>個人 Home 配額</span><span class="mono">${u.quota_gb > 0 ? pct + '%' : '無上限'}</span></div>
            <div class="quota-bar"><div style="width:${u.quota_gb > 0 ? pct : 12}%"></div></div>
            <div class="muted mono">${fmtBytes(u.used_bytes)} / ${u.quota_gb > 0 ? u.quota_gb + ' GB' : '∞'}</div>
            ${u.home_disk?.label ? `<div class="muted mono" style="font-size:10.5px;margin-top:5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(u.home_disk.label)}">💾 ${esc(u.home_disk.label)}</div>` : ''}
          </div>
        </aside>

        <div class="main-col">
          <header class="topbar">
            <input id="nas-search" class="input search-input" placeholder="🔍 搜尋目前目錄檔案名稱..." value="${esc(state.search)}" />
            <div style="display:flex;align-items:center;gap:8px">
              <button class="btn btn-sm" onclick="window._nasToggleTheme()">${state.theme === 'dark' ? '☀️ 淺色' : '🌙 深色'}</button>
              <button class="btn btn-sm btn-danger" onclick="window._nasLogout()">登出</button>
            </div>
          </header>
          <main class="workspace">${mainHtml}</main>
        </div>
      </div>`;

    const si = document.getElementById('nas-search');
    if (si) si.oninput = (ev) => { state.search = ev.target.value; render(); };

    const crumbsEl = document.querySelector('.crumbs');
    if (crumbsEl) {
      crumbsEl.onclick = (e) => {
        const b = e.target.closest('[data-crumb]');
        if (b) window._nasGoPath(b.dataset.crumb || '');
      };
    }

    const fu = document.getElementById('file-upload-inp');
    if (fu) fu.onchange = (ev) => uploadFiles(ev.target.files);

    const fdu = document.getElementById('folder-upload-inp');
    if (fdu) fdu.onchange = (ev) => uploadFiles(ev.target.files);

    const dz = document.getElementById('nas-dropzone');
    if (dz) {
      dz.ondragover = (e) => { e.preventDefault(); dz.classList.add('drag-over'); };
      dz.ondragleave = () => dz.classList.remove('drag-over');
      dz.ondrop = async (e) => {
        e.preventDefault();
        dz.classList.remove('drag-over');
        const entries = await collectDroppedFiles(e.dataTransfer);
        await uploadEntries(entries);
      };
      dz.onclick = (e) => {
        const el = e.target.closest('[data-act]');
        if (!el) return;
        const act = el.dataset.act;
        const p = el.dataset.path || '';
        const nm = el.dataset.name || '';
        if (act === 'open') window._nasOpenEntry(p, el.dataset.isdir === '1');
        else if (act === 'share') window._nasShareEntry(p);
        else if (act === 'rename') window._nasRenameEntry(p, nm);
        else if (act === 'delete') window._nasDelEntry(p, el.dataset.perm === '1');
        else if (act === 'restore') window._nasRestoreTrash(nm);
        else if (act === 'fav') window._nasToggleFav(p);
      };
    }

    const fcp = document.getElementById('f-chpw');
    if (fcp) fcp.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const res = await api('/nas-api/me/password', {
          method: 'POST',
          body: { old_password: document.getElementById('cp-old').value, new_password: document.getElementById('cp-new').value },
        });
        toast(res.message);
        logoutLocal();
      } catch (e) { toast(e.message, true); }
    };
    const fcf = document.getElementById('f-cf2fa');
    if (fcf) fcf.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await api('/nas-api/me/2fa/confirm', { method: 'POST', body: { code: document.getElementById('c2-code').value } });
        state.totpSetup = null;
        toast('已成功啟用 TOTP 2FA 雙重驗證！');
        await loadMeAndFiles();
      } catch (e) { toast(e.message, true); }
    };
    const fdis = document.getElementById('f-dis2fa');
    if (fdis) fdis.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await api('/nas-api/me/2fa/disable', { method: 'POST', body: { password: document.getElementById('d2-pw').value } });
        toast('已停用 2FA');
        await loadMeAndFiles();
      } catch (e) { toast(e.message, true); }
    };
  }

  function render() {
    if (state.publicToken) return renderPublicShare();
    if (!state.user) return renderAuth();
    renderApp();
    attachThumbObserver();
  }

  // Global handlers
  window._nasCloseModal = closeModal;
  window._nasStepPreview = (delta) => { state._forceCompatVid = false; stepPreview(delta, false); };
  window._nasToggleCompatVid = () => { state._forceCompatVid = !state._forceCompatVid; renderPreviewModal(); };
  window._nasCycleVideoEndMode = () => {
    const order = ['auto_next', 'loop_one', 'stop'];
    const next = order[(order.indexOf(state.videoEndMode) + 1) % order.length];
    state.videoEndMode = next;
    localStorage.setItem('rm_nas_video_end_mode', next);
    const btn = document.getElementById('nas-btn-endmode');
    if (btn) btn.textContent = videoEndModeLabel();
    const vid = document.getElementById('nas-preview-video');
    if (vid) vid.loop = (next === 'loop_one');
    toast(videoEndModeLabel());
  };
  window._nasTgTest = async () => {
    const tok = document.getElementById('tg-token')?.value || '';
    try {
      const r = await api('/nas-api/telegram-backup/test', { method: 'POST', body: { bot_token: tok } });
      if (r.ok) { toast(`連線成功：@${r.username}`); loadCurrentView(); }
      else toast(r.error || '測試失敗', true);
    } catch (e) { toast(e.message, true); }
  };
  window._nasTgSave = async () => {
    const payload = {
      bot_token: document.getElementById('tg-token')?.value || '',
      allowed_chat_ids: document.getElementById('tg-chats')?.value || '',
      share_id: document.getElementById('tg-share')?.value || '__home__',
      subfolder: document.getElementById('tg-sub')?.value || 'Telegram_Backup',
      enabled: Boolean(document.getElementById('tg-enabled')?.checked),
    };
    try {
      state.tgStatus = await api('/nas-api/telegram-backup/config', { method: 'POST', body: payload });
      toast(payload.enabled ? 'Telegram 自動備份已儲存並啟動' : 'Telegram 備份設定已儲存');
      render();
    } catch (e) { toast(e.message, true); }
  };
  window._nasOpenTgFolder = (sid, sub) => {
    state.shareId = sid || '__home__';
    state.path = sub || 'Telegram_Backup';
    state.view = 'files';
    loadCurrentView();
  };
  window._nasPreviewTgItem = (idx) => {
    const logs = (state.tgStatus && state.tgStatus.recent_logs) || [];
    const item = logs[idx];
    if (!item) return;
    const mapped = logs.map(r => ({ name: r.name, path: r.path, share_id: r.share_id, size_bytes: r.size_bytes, is_dir: false }));
    openPreview(mapped[idx], mapped);
  };

  window._nasScanDuplicates = async () => {
    toast('正在掃描重複檔案（比對大小與 SHA-256 內容）...');
    try {
      const res = await api(`/nas-api/fs/duplicates?share_id=${encodeURIComponent(state.shareId)}&path=${encodeURIComponent(state.path)}`);
      if (!res.duplicate_groups) {
        toast(`未發現重複檔案（共掃描 ${res.scanned_files || 0} 個檔案）`);
        return;
      }
      state._lastDupRes = res;
      const groupsHtml = (res.groups || []).map((g, gi) => `
        <div style="border:1px solid var(--border);border-radius:8px;padding:10px 12px;margin-bottom:10px;background:var(--panel-2)">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px">
            <b>第 ${gi + 1} 組重複（共 ${g.files.length} 份完全相同）</b>
            <span class="mono muted">單檔 ${fmtBytes(g.size_bytes)} · SHA ${esc(g.hash)}</span>
          </div>
          ${g.files.map((f, fi) => `
            <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 4px;border-top:1px solid var(--border);cursor:pointer;font-size:12.5px">
              <span style="display:flex;align-items:center;gap:8px;min-width:0;flex:1">
                <input type="checkbox" class="nas-dup-chk" value="${esc(f.path)}" ${f.keep_recommended ? '' : 'checked'} />
                <span class="mono" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(f.path)}">${esc(f.path)}</span>
              </span>
              <span style="display:flex;align-items:center;gap:6px;flex-shrink:0">
                <span class="badge ${f.keep_recommended ? 'badge-rw' : ''}">${f.keep_recommended ? '建議保留' : '重複副本'}</span>
                <button type="button" class="btn btn-sm" onclick="event.preventDefault();window._nasPreviewDupPath('${esc(f.path)}','${esc(f.name)}',${f.size_bytes})">預覽</button>
              </span>
            </label>`).join('')}
        </div>`).join('');

      document.getElementById('modal-root').innerHTML = `
        <div class="modal-backdrop" onclick="if(event.target===this)window._nasCloseModal()">
          <div class="modal-box" style="max-width:760px">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:12px">
              <div>
                <h3 style="margin:0 0 4px">發現 ${res.duplicate_groups} 組重複檔案，是否要刪除？</h3>
                <div class="muted mono">已掃描 ${res.scanned_files} 個檔案 · 共 ${res.duplicate_files} 個多餘副本 · 預計可釋放 ${fmtBytes(res.reclaimable_bytes)}</div>
              </div>
              <button class="btn btn-sm" onclick="window._nasCloseModal()">關閉</button>
            </div>
            <div style="max-height:52vh;overflow:auto;margin-bottom:14px">${groupsHtml}</div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <span class="muted">預設已勾選多餘副本並保留最舊原檔；刪除會先移至資源回收桶，安全可還原。</span>
              <div style="display:flex;gap:8px">
                <button class="btn btn-sm" onclick="window._nasCloseModal()">取消（全部保留）</button>
                <button class="btn btn-danger btn-sm" onclick="window._nasConfirmDeleteDups()">刪除已勾選檔案</button>
              </div>
            </div>
          </div>
        </div>`;
    } catch (e) { toast(e.message, true); }
  };

  window._nasPreviewDupPath = (relPath, name, sizeBytes) => {
    openPreview({ name, path: relPath, share_id: state.shareId, size_bytes: sizeBytes, is_dir: false }, [{ name, path: relPath, share_id: state.shareId, size_bytes: sizeBytes, is_dir: false }]);
  };

  window._nasConfirmDeleteDups = async () => {
    const chks = Array.from(document.querySelectorAll('.nas-dup-chk:checked'));
    const paths = chks.map(c => c.value).filter(Boolean);
    if (!paths.length) { toast('未勾選任何要刪除的檔案'); return; }
    if (!confirm(`確定要將這 ${paths.length} 個重複檔案移至資源回收桶嗎？`)) return;
    try {
      const r = await api('/nas-api/fs/duplicates/delete', { method: 'POST', body: { share_id: state.shareId, paths, permanent: false } });
      closeModal();
      toast(`已將 ${r.deleted} 個重複檔案移至資源回收桶`);
      loadMeAndFiles();
    } catch (e) { toast(e.message, true); }
  };
  window._nasCancelUpload = () => { state.uploadCancelled = true; };
  window._nasToast = toast;
  window._nasSetTab = (t) => { state.authTab = t; state.authMsg = null; if (t === 'register') loadCaptcha(); else render(); };
  window._nasReloadCaptcha = () => loadCaptcha();
  window._nasPwCheck = (v) => {
    const bar = document.getElementById('pw-bar');
    if (!bar) return;
    let score = 0;
    if (v.length >= 8) score += 35;
    if (/[A-Za-z]/.test(v) && /\d/.test(v)) score += 35;
    if (v.length >= 12 || /[^A-Za-z0-9]/.test(v)) score += 30;
    bar.style.width = `${score}%`;
    bar.style.background = score >= 70 ? 'var(--ok)' : (score >= 40 ? 'var(--warn)' : 'var(--err)');
  };
  window._nasToggleTheme = () => {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    localStorage.setItem('nas_theme', state.theme);
    document.documentElement.setAttribute('data-theme', state.theme);
    render();
  };
  window._nasToggleLayout = () => {
    state.layout = state.layout === 'list' ? 'grid' : 'list';
    localStorage.setItem('nas_layout', state.layout);
    render();
  };
  window._nasPickShare = (sid) => { state.shareId = sid; state.path = ''; state.view = 'files'; loadCurrentView(); };
  window._nasSetView = (v) => { state.view = v; loadCurrentView(); };
  window._nasGoPath = (p) => { state.path = p; loadCurrentView(); };
  window._nasRefresh = () => loadCurrentView();
  window._nasOpenEntry = (relPath, isDir) => {
    if (isDir) { state.path = relPath; loadCurrentView(); return; }
    const e = state.entries.find(x => x.path === relPath);
    if (e) openPreview(e);
  };
  window._nasShareEntry = (relPath) => {
    const e = state.entries.find(x => x.path === relPath);
    if (e) openShareModal(e);
  };
  window._nasShareCurrentFolder = () => {
    const curShare = state.shares.find(s => s.id === state.shareId) || state.shares[0];
    const name = state.path ? state.path.split('/').pop() : (curShare?.name || '目前資料夾');
    openShareModal({ path: state.path || '', name, is_dir: true });
  };
  window._nasMkdir = async () => {
    const name = prompt('請輸入新資料夾名稱：');
    if (!name || !name.trim()) return;
    const p = state.path ? `${state.path}/${name.trim()}` : name.trim();
    try { await api('/nas-api/fs/mkdir', { method: 'POST', body: { share_id: state.shareId, path: p } }); toast('已建立資料夾'); loadCurrentView(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasRenameEntry = async (oldPath, oldName) => {
    const nn = prompt('請輸入新名稱：', oldName);
    if (!nn || !nn.trim() || nn.trim() === oldName) return;
    const dir = oldPath.includes('/') ? oldPath.slice(0, oldPath.lastIndexOf('/')) : '';
    const newPath = dir ? `${dir}/${nn.trim()}` : nn.trim();
    try { await api('/nas-api/fs/rename', { method: 'POST', body: { share_id: state.shareId, old_path: oldPath, new_path: newPath } }); toast('已重新命名'); loadCurrentView(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasDelEntry = async (relPath, perm) => {
    if (!confirm(perm ? `確定永久刪除 ${relPath}？（無法復原）` : `確定移至資源回收桶：${relPath}？`)) return;
    try { await api(`/nas-api/fs/delete?share_id=${encodeURIComponent(state.shareId)}&path=${encodeURIComponent(relPath)}&permanent=${perm}`, { method: 'DELETE' }); toast(perm ? '已永久刪除' : '已移至資源回收桶'); loadMeAndFiles(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasRestoreTrash = async (tname) => {
    try { await api('/nas-api/fs/trash/restore', { method: 'POST', body: { share_id: state.shareId, trash_name: tname } }); toast('已還原至原目錄'); loadCurrentView(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasToggleFav = async (relPath) => {
    try { await api('/nas-api/favorites/toggle', { method: 'POST', body: { share_id: state.shareId, path: relPath } }); const me = await api('/nas-api/me'); state.favorites = me.favorites || []; render(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasDelLink = async (tok) => {
    try { await api(`/nas-api/links/${encodeURIComponent(tok)}`, { method: 'DELETE' }); toast('已撤銷分享連結'); loadCurrentView(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasShowLinkQr = (tok) => {
    const l = state.links.find(x => x.token === tok);
    if (!l) return;
    const fullUrl = l.share_url || `${shareLinkBaseUrl()}/?share=${encodeURIComponent(l.token)}`;
    document.getElementById('modal-root').innerHTML = `
      <div class="modal-backdrop" onclick="if(event.target===this)window._nasCloseModal()">
        <div class="modal-box" style="max-width:400px;text-align:center">
          <h3 style="margin:0 0 6px">📱 掃描 QR Code 存取分享</h3>
          <div class="muted" style="margin-bottom:14px">${l.is_dir ? '📁' : '📄'} ${esc(l.rel_path || l.name || '/')}</div>
          ${l.qr_data_uri ? `
            <div style="background:#fff;padding:12px;border-radius:14px;display:inline-flex;margin-bottom:12px;box-shadow:0 4px 16px rgba(0,0,0,.25)">
              <img src="${l.qr_data_uri}" alt="QR Code" style="width:200px;height:200px;display:block" />
            </div>` : '<div class="alert alert-err">無法產生 QR Code</div>'}
          <input class="input mono" style="font-size:12px;margin-bottom:12px" value="${esc(fullUrl)}" readonly onclick="this.select()" />
          <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap">
            <button class="btn btn-sm" id="qr-copy-btn">📋 複製連結</button>
            ${l.qr_data_uri ? `<a class="btn btn-sm btn-primary" href="${l.qr_data_uri}" download="share-qr-${esc(l.token)}.svg">⬇️ 下載 QR Code</a>` : ''}
            <button class="btn btn-sm" onclick="window._nasCloseModal()">關閉</button>
          </div>
        </div>
      </div>`;
    const cp = document.getElementById('qr-copy-btn');
    if (cp) cp.onclick = async () => { try { await navigator.clipboard.writeText(fullUrl); toast('分享連結已複製到剪貼簿'); } catch {} };
  };
  window._nasSetup2FA = async () => {
    try { state.totpSetup = await api('/nas-api/me/2fa/setup', { method: 'POST' }); render(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasRevokeSess = async (sid) => {
    try { await api(`/nas-api/me/sessions/${encodeURIComponent(sid)}/revoke`, { method: 'POST' }); toast('已踢除該裝置工作階段'); loadCurrentView(); }
    catch (e) { toast(e.message, true); }
  };
  window._nasLogout = async () => {
    try { await api('/nas-api/auth/logout', { method: 'POST' }); } catch {}
    logoutLocal();
  };

  async function boot() {
    try { state.portal = await api('/nas-api/portal/info'); document.title = `${state.portal.site_name} · 私有雲端儲存中心`; } catch {}
    if (state.publicToken) {
      try {
        state.publicMeta = await api(`/nas-api/public/share/${encodeURIComponent(state.publicToken)}`);
        if (state.publicMeta.is_dir && !state.publicMeta.has_password) {
          await loadPublicFolder('', '');
          return;
        }
      } catch (e) { state.publicErr = e.message; }
      render(); return;
    }
    try { await loadMeAndFiles(); }
    catch { state.user = null; render(); }
  }
  boot();
})();
