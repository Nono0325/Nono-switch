# ==============================================================================
#  Rack Master - 公開靜態展示與合規政策頁模組 (/showcase, /about, /privacy, /terms)
#  全面遵循 GEMINI.md 黑白灰極簡編輯風，零私密資料曝露
# ==============================================================================

import html as _html
from fastapi import APIRouter
from fastapi.responses import HTMLResponse


def create_public_pages_router(listener) -> APIRouter:
    router = APIRouter(tags=["PublicPages"])

    def _render_editorial_legal_page(title: str, subtitle: str, body_html: str) -> HTMLResponse:
        rack_title = _html.escape(str(listener.db.get_meta("rack_name") or "Rack Master"))
        ver = _html.escape(str(listener.ota.get_local_version()))
        doc = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_html.escape(title)} · {rack_title}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 48px 20px; background: #F8F9FA; color: #111827;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans TC", sans-serif;
      line-height: 1.75; font-variant-numeric: tabular-nums;
    }}
    .wrap {{
      max-width: 740px; margin: 0 auto; background: #FFFFFF;
      border: 1px solid #E5E7EB; border-radius: 8px; padding: 40px 36px;
    }}
    .eyebrow {{
      font-size: 11px; letter-spacing: 0.1em; text-transform: uppercase;
      color: #6B7280; margin-bottom: 10px;
    }}
    h1 {{ font-size: 24px; font-weight: 600; margin: 0 0 8px 0; letter-spacing: -0.02em; }}
    .sub {{ font-size: 14px; color: #4B5563; margin: 0 0 28px 0; padding-bottom: 20px; border-bottom: 1px solid #E5E7EB; }}
    h2 {{ font-size: 15px; font-weight: 600; margin: 26px 0 8px 0; color: #111827; }}
    p, li {{ font-size: 14px; color: #374151; margin: 0 0 10px 0; }}
    ul {{ padding-left: 20px; margin: 0 0 12px 0; }}
    a {{ color: #111827; text-underline-offset: 3px; }}
    .foot {{
      margin-top: 32px; padding-top: 18px; border-top: 1px solid #E5E7EB;
      display: flex; justify-content: space-between; flex-wrap: wrap; gap: 12px;
      font-size: 12px; color: #6B7280;
    }}
  </style>
</head>
<body>
  <main class="wrap">
    <div class="eyebrow">{rack_title} · v{ver}</div>
    <h1>{_html.escape(title)}</h1>
    <p class="sub">{_html.escape(subtitle)}</p>
    {body_html}
    <footer class="foot">
      <span>{rack_title} (Self-Hosted Private Instance)</span>
      <span><a href="/showcase">產品展示</a> · <a href="/about">簡介</a> · <a href="/privacy">隱私權政策</a> · <a href="/terms">服務條款</a></span>
    </footer>
  </main>
</body>
</html>"""
        return HTMLResponse(content=doc, headers={"Cache-Control": "public, max-age=300"})

    @router.get("/showcase", response_class=HTMLResponse)
    @router.get("/showcase/", response_class=HTMLResponse)
    def public_product_showcase():
        body = """
        <h2>核心能力總覽</h2>
        <ul>
          <li><strong>跨平台異質算力池</strong>：整合 Raspberry Pi 4、Jetson AGX Xavier、桌機 RTX GPU 與異地電腦（內建免 VPN WSS 反向加密通道），單一 <code>/api/ollama-pool</code> 智慧調度與批次佇列。</li>
          <li><strong>企業級本機資安</strong>：AES-GCM 加密 Vault、RBAC 最小權限角色、Layer 1 自動封鎖防火牆、2FA 與雙 SD 熱備援鏡像。</li>
          <li><strong>極簡編輯風全端工作台</strong>：硬體遙測、OKX 量化風控與期現套利雷達、NAS 私有雲與 Restic/R2 3-2-1 備份、iOS 12 舊機床頭終端與智慧音箱中控。</li>
        </ul>
        <h2>Open-Core 社群版 vs Pro 專業版</h2>
        <table style="width:100%;border-collapse:collapse;font-size:13px;margin:12px 0 18px 0;">
          <thead>
            <tr style="border-bottom:1px solid #111827;text-align:left;">
              <th style="padding:8px 6px;">功能項目</th>
              <th style="padding:8px 6px;">Community 開源版（免費）</th>
              <th style="padding:8px 6px;">Pro 專業版（離線買斷授權）</th>
            </tr>
          </thead>
          <tbody>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">單機櫃監控與彈性 Ollama 算力池</td><td style="padding:8px 6px;">支援（上限 8 節點）</td><td style="padding:8px 6px;">無節點與多機櫃上限</td></tr>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">外網免 VPN 反向加密通道與遠端畫面</td><td style="padding:8px 6px;">單節點基礎支援</td><td style="padding:8px 6px;">多異地節點＋跨節點批次排程</td></tr>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">全機櫃一鍵批量 OTA 升級與自動回滾</td><td style="padding:8px 6px;">單台手動更新</td><td style="padding:8px 6px;">支援 Canary 灰階＋自動回滾</td></tr>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">主動推播告警與合規稽核報表</td><td style="padding:8px 6px;">站內紀錄</td><td style="padding:8px 6px;">完整外部推播＋定期備援演練</td></tr>
          </tbody>
        </table>
        <h2>一鍵部署（MIT Open Source）</h2>
        <p style="font-family:ui-monospace,Consolas,monospace;font-size:12px;background:#F8F9FA;border:1px solid #E5E7EB;border-radius:6px;padding:10px 12px;overflow-x:auto;">curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash</p>
        <p>開源專案位置：<a href="https://github.com/Nono0325/Nono-switch" target="_blank" rel="noopener">github.com/Nono0325/Nono-switch</a>。所有 Pro 授權金鑰採 100% 離線非對稱簽章驗證，無雲端追蹤、無訂閱綁架。</p>
        """
        return _render_editorial_legal_page(
            "Rack Master · Modular Edge AI & Rack OS",
            "把樹莓派、Jetson 與閒置電腦整合成極簡、安全、可自架的邊緣 AI 算力與機櫃作業系統。",
            body,
        )

    @router.get("/about", response_class=HTMLResponse)
    @router.get("/about/", response_class=HTMLResponse)
    def public_app_about():
        body = """
        <h2>應用程式用途說明 (Application Purpose)</h2>
        <p>本系統為個人自建之家庭伺服器與機櫃管理平台（Rack Master / Home Assistant Private Companion），部署於擁有者自有之樹莓派與區域網路設備，用於硬體監控、智慧家庭控制與自有裝置之個人音樂播放整合。</p>
        <h2>Google OAuth 2.0 與 YouTube API 整合說明</h2>
        <ul>
          <li>本應用程式僅在擁有者主動完成 Google OAuth 2.0 授權後，使用唯讀權限讀取擁有者本人的 YouTube / YouTube Music 按讚清單與個人歌單，以便於家用區域網路內之自有裝置（如床頭控制終端與客廳音箱）同步顯示與播放。</li>
          <li>本應用程式不向公眾開放註冊、不收集第三方使用者資料，且嚴格遵守 Google API Services User Data Policy（含 Limited Use 規範）。</li>
        </ul>
        <h2>About This Application (English)</h2>
        <p>This is a private, self-hosted homelab and smart-home companion application operated solely by its owner on local hardware. When authorized via Google OAuth 2.0, it reads the owner's own YouTube / YouTube Music liked tracks and personal playlists for playback on local household devices. It does not offer public accounts, does not collect third-party user data, and strictly complies with the Google API Services User Data Policy (Limited Use).</p>
        <p>Review our <a href="/privacy">Privacy Policy (隱私權政策)</a> and <a href="/terms">Terms of Service (服務條款)</a> for full details on local AES-GCM credential storage and one-click revocation.</p>
        """
        return _render_editorial_legal_page(
            "Home Assistant · 應用程式簡介",
            "私人自建家庭機櫃與個人音樂整合系統之公開說明頁。",
            body,
        )

    @router.get("/privacy", response_class=HTMLResponse)
    @router.get("/privacy/", response_class=HTMLResponse)
    def public_privacy_policy():
        body = """
        <h2>1. 適用範圍與部署模式</h2>
        <p>本系統為私人自建部署之機櫃與家庭伺服器管理介面（Self-Hosted），所有運算、資料庫與設定皆保存於系統擁有者自有硬體中，不對不特定公眾提供雲端代管服務。</p>
        <h2>2. Google API 與 YouTube 資料使用說明</h2>
        <ul>
          <li>本系統僅在系統擁有者主動完成 Google OAuth 2.0 授權後，透過 YouTube Data API 讀取該帳號之個人化音樂推薦、按讚曲目與播放清單，以便於區域網路內自有裝置播放與同步顯示。</li>
          <li>本系統嚴格遵守 <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank" rel="noopener">Google API Services User Data Policy</a>（含 Limited Use 規範），不將任何 Google 使用者資料用於廣告投放、第三方分析、資料轉售或模型訓練。</li>
        </ul>
        <h2>3. 資料儲存、加密與存取控制</h2>
        <p>所有 OAuth 權杖（Access Token / Refresh Token）與系統憑證皆以 AES-GCM 加密儲存於本機 SQLite Vault 資料庫中，並受 JWT 與最小權限角色控管（RBAC）保護，絕不以明文傳輸或分享予第三方。</p>
        <h2>4. 資料刪除與權限撤銷</h2>
        <p>您可隨時透過下列任一方式立即撤銷授權並刪除本機保存之憑證：</p>
        <ul>
          <li>在系統內「YouTube Music 沉浸音樂 → Google 帳號」點擊「解除綁定」，立即清除本機加密憑證。</li>
          <li>前往 <a href="https://myaccount.google.com/permissions" target="_blank" rel="noopener">Google 帳戶安全性與第三方存取權</a> 移除本應用程式授權。</li>
        </ul>
        <h2>Privacy Policy Summary (English)</h2>
        <p>This is a private self-hosted homelab dashboard operated solely by its owner. Google OAuth credentials are encrypted locally using AES-GCM to read the owner's personal YouTube Music library and playlists on local devices. No user data is sold, shared with third parties, or used for advertising. Access may be revoked at any time inside the dashboard or via Google Account Permissions.</p>
        """
        return _render_editorial_legal_page(
            "隱私權政策 (Privacy Policy)",
            "說明本自建系統如何保護本機資料與 Google OAuth 2.0 授權權杖。",
            body,
        )

    @router.get("/terms", response_class=HTMLResponse)
    @router.get("/terms/", response_class=HTMLResponse)
    def public_terms_of_service():
        body = """
        <h2>1. 服務性質</h2>
        <p>本系統為開源（MIT License）且由使用者自行架設於自有設備之機櫃與家庭伺服器管理工具，僅限系統擁有者與其授權之個人裝置存取使用。</p>
        <h2>2. 第三方平台規範</h2>
        <p>使用本系統連結 Google / YouTube 服務時，使用者應同時遵守 <a href="https://www.youtube.com/t/terms" target="_blank" rel="noopener">YouTube 服務條款</a> 與 Google 相關使用規範，不得將本系統用於未經授權之自動化抓取或商業再散播。</p>
        <h2>3. 系統運作與免責聲明</h2>
        <ul>
          <li>本系統所有硬體監控、電源排程與量化工具均依現狀（AS IS）提供，僅供個人設備管理與研究用途，不構成任何形式之財務或投資建議。</li>
          <li>系統擁有者應自行妥善保管管理員密碼、API 金鑰與備援硬體，並對自有網路與操作行為負責。</li>
        </ul>
        <h2>Terms of Service Summary (English)</h2>
        <p>This self-hosted dashboard is provided under the MIT License on an "AS IS" basis for private, authorized hardware management only. Integrations with Google/YouTube services are subject to YouTube's Terms of Service. Nothing in this software constitutes financial or investment advice.</p>
        """
        return _render_editorial_legal_page(
            "服務條款 (Terms of Service)",
            "說明本自建開源系統之使用範圍、第三方平台規範與免責聲明。",
            body,
        )

    return router
