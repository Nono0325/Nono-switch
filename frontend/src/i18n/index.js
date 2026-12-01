import { ref, watchEffect } from 'vue'
import en from './locales/en'
import ja from './locales/ja'

export const LOCALES = [
  { code: 'zh-TW', label: '繁體中文', short: '繁中' },
  { code: 'en', label: 'English', short: 'EN' },
  { code: 'ja', label: '日本語', short: '日本語' }
]

const STORAGE_KEY = 'rack_master_lang'
const VALID_CODES = new Set(LOCALES.map(l => l.code))

function detectInitialLocale() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved && VALID_CODES.has(saved)) return saved
  } catch {}
  try {
    const nav = (navigator.language || navigator.userLanguage || '').toLowerCase()
    if (nav.startsWith('ja')) return 'ja'
    if (nav.startsWith('en')) return 'en'
  } catch {}
  return 'zh-TW'
}

export const locale = ref(detectInitialLocale())

const DICTIONARIES = { en, ja }

const PAGE_TITLES = {
  'zh-TW': 'Rack Master · 智慧機櫃控制中心',
  en: 'Rack Master · Smart Rack Console',
  ja: 'Rack Master · スマートラック管理コンソール'
}

watchEffect(() => {
  const code = locale.value
  try {
    document.documentElement.lang = code
    document.title = PAGE_TITLES[code] || PAGE_TITLES['zh-TW']
  } catch {}
})

export function setLocale(code) {
  if (!VALID_CODES.has(code)) return
  locale.value = code
  try {
    localStorage.setItem(STORAGE_KEY, code)
  } catch {}
}

function interpolate(str, params) {
  if (!params || typeof str !== 'string') return str
  return str.replace(/\{(\w+)\}/g, (_, k) => (params[k] !== undefined && params[k] !== null ? String(params[k]) : `{${k}}`))
}

export function t(key, params = null) {
  const code = locale.value
  let out = key
  if (code !== 'zh-TW') {
    const dict = DICTIONARIES[code]
    if (dict && Object.prototype.hasOwnProperty.call(dict, key)) {
      out = dict[key]
    }
  }
  return interpolate(out, params)
}

// Dynamic phrase translator for backend-returned status text, audit details, workload titles & toasts
const DYNAMIC_PHRASES = {
  en: [
    ['管理員登入成功（已驗證 2FA）', 'Admin login succeeded (2FA verified)'],
    ['管理員登入成功', 'Admin login succeeded'],
    ['帳號或密碼錯誤', 'Invalid username or password'],
    ['啟用 Google Authenticator 2FA', 'Enabled Google Authenticator 2FA'],
    ['停用兩步驟驗證', 'Disabled two-factor authentication'],
    ['Pro 專業旗艦版', 'Pro Edition'],
    ['Community 社群開源版', 'Community Edition'],
    ['未啟用', 'Disabled'],
    ['已啟用', 'Enabled'],
    ['運行中', 'Running'],
    ['待命中', 'Standby'],
    ['待命', 'Standby'],
    ['離線', 'Offline'],
    ['在線', 'Online'],
    ['休眠中', 'Sleeping'],
    ['休眠', 'Sleep'],
    ['正常', 'Healthy'],
    ['異常', 'Abnormal'],
    ['雙層智慧防火牆', 'Dual-Layer Firewall'],
    ['量化模擬引擎', 'Quant Sim Engine'],
    ['模型訓練器', 'Model Trainer'],
    ['每週自動喚醒排程', 'Weekly Auto-Wake Schedule'],
    ['每日國際新聞', 'Global News Hub'],
    ['智慧家庭橋接', 'Smart Home Bridge'],
    ['跨機容器', 'Container Fleet'],
    ['邊緣推論', 'Edge Inference'],
    ['排程待命', 'Scheduled'],
    ['主控台', 'Controller'],
    ['中控', 'Controller'],
    ['算力', 'Compute'],
    ['網路', 'Network'],
    ['淨值', 'Equity'],
    ['考核', 'Eval'],
    ['筆)', ' trades)'],
    ['本機備份', 'Local Backup'],
    ['已同步至', 'Synced to'],
    ['尚未設定', 'Not Configured'],
    ['無異常', 'Normal']
  ],
  ja: [
    ['管理員登入成功（已驗證 2FA）', '管理者ログイン成功（2FA 認証済み）'],
    ['管理員登入成功', '管理者ログイン成功'],
    ['帳號或密碼錯誤', 'ユーザー名またはパスワードが正しくありません'],
    ['啟用 Google Authenticator 2FA', 'Google Authenticator 2FA を有効化'],
    ['停用兩步驟驗證', '二段階認証を無効化'],
    ['Pro 專業旗艦版', 'Pro エディション'],
    ['Community 社群開源版', 'Community エディション'],
    ['未啟用', '無効'],
    ['已啟用', '有効'],
    ['運行中', '稼働中'],
    ['待命中', '待機中'],
    ['待命', '待機'],
    ['離線', 'オフライン'],
    ['在線', 'オンライン'],
    ['休眠中', 'スリープ中'],
    ['休眠', 'スリープ'],
    ['正常', '正常'],
    ['異常', '異常'],
    ['雙層智慧防火牆', '二層スマートファイアウォール'],
    ['量化模擬引擎', 'クオンツ模擬エンジン'],
    ['模型訓練器', 'モデル学習器'],
    ['每週自動喚醒排程', '毎週自動起動スケジュール'],
    ['每日國際新聞', '毎日国際ニュース'],
    ['智慧家庭橋接', 'スマートホーム連携'],
    ['跨機容器', 'コンテナ管理'],
    ['邊緣推論', 'エッジ推論'],
    ['排程待命', 'スケジュール待機'],
    ['主控台', 'コントローラ'],
    ['中控', 'コントローラ'],
    ['算力', '計算ノード'],
    ['網路', 'ネットワーク'],
    ['淨值', '資産'],
    ['考核', '検証'],
    ['筆)', ' 件)'],
    ['本機備份', 'ローカルバックアップ'],
    ['已同步至', '同期完了:'],
    ['尚未設定', '未設定'],
    ['無異常', '異常なし']
  ]
}

export function translateDynamic(text) {
  if (text === null || text === undefined) return ''
  const str = String(text)
  const code = locale.value
  if (code === 'zh-TW') return str
  const dict = DICTIONARIES[code]
  if (dict && Object.prototype.hasOwnProperty.call(dict, str)) {
    return dict[str]
  }
  let res = str
  const phrases = DYNAMIC_PHRASES[code] || []
  for (const [src, dst] of phrases) {
    if (res.includes(src)) {
      res = res.split(src).join(dst)
    }
  }
  return res
}

export function useI18n() {
  return {
    locale,
    locales: LOCALES,
    setLocale,
    t,
    td: translateDynamic
  }
}

export const i18nPlugin = {
  install(app) {
    app.config.globalProperties.$t = t
    app.config.globalProperties.$td = translateDynamic
    app.config.globalProperties.$locale = locale
    app.config.globalProperties.$setLocale = setLocale
  }
}

export default i18nPlugin
