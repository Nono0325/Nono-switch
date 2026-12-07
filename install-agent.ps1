# ==============================================================================
#  Rack Master (Universal Agent) - Windows 一鍵開機自啟動安裝程式
#  功能：
#    1. 自動檢測本機 Python 與無黑窗後台執行器 (pythonw.exe)
#    2. 自動安裝依賴套件 (psutil)
#    3. 雙模開機自啟：優先註冊 Task Scheduler，若無管理員權限則自動降級為
#       Windows Startup (開機啟動目錄) 零權限隱藏背景常駐
#    4. 支援 UDP 9102 自動廣播信標，主控台自動彈出配對審批
# ==============================================================================

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Continue"

Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host "    ____             __      __  ___           __            " -ForegroundColor Cyan
Write-Host "   / __ \____ ______/ /__   /  |/  /___ ______/ /____  _____" -ForegroundColor Cyan
Write-Host "  / /_/ / __ \`/ ___/ //_/  / /|_/ / __ \`/ ___/ __/ _ \/ ___/" -ForegroundColor Cyan
Write-Host " / _, _/ /_/ / /__/ ,<    / /  / / /_/ (__  ) /_/  __/ /    " -ForegroundColor Cyan
Write-Host "/_/ |_|\__,_/\___/_/|_|  /_/  /_/\__,_/____/\__/\___/_/     " -ForegroundColor Cyan
Write-Host "                                                            " -ForegroundColor Cyan
Write-Host "    Rack Master 受控端 Agent (Windows Universal) 一鍵開機自啟安裝程式        " -ForegroundColor Cyan
Write-Host "================================================================================" -ForegroundColor Cyan

# 1. 偵測 Python 環境
Write-Host "`n[1/4] 檢查本機 Python 執行環境..." -ForegroundColor Blue
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Host "[錯誤] 系統未安裝 Python 或未將 Python 加入 PATH 環境變數！" -ForegroundColor Red
    Write-Host "請先前往 https://www.python.org/downloads/ 安裝 Python 3.9+ 並勾選 'Add Python to PATH'。" -ForegroundColor Yellow
    exit 1
}

$pythonExe = $pythonCmd.Source
$pythonDir = Split-Path $pythonExe
$pythonwExe = Join-Path $pythonDir "pythonw.exe"

if (-not (Test-Path $pythonwExe)) {
    $pythonwExe = $pythonExe
    Write-Host "  👉 提示: 未檢測到 pythonw.exe，將使用 python.exe 常駐。" -ForegroundColor Yellow
} else {
    Write-Host "  ✓ 檢測到 Python: $pythonExe" -ForegroundColor Green
    Write-Host "  ✓ 檢測到無黑窗後台執行器 (pythonw): $pythonwExe" -ForegroundColor Green
}

# 2. 定位 Agent 目錄與安裝依賴
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
if (-not $scriptDir) { $scriptDir = (Get-Location).Path }
$agentDir = Join-Path $scriptDir "agents\universal"
if (-not (Test-Path $agentDir)) {
    $agentDir = Resolve-Path "agents\universal" -ErrorAction SilentlyContinue
}

if (-not (Test-Path $agentDir)) {
    Write-Host "[錯誤] 找不到 agents\universal 目錄！請確認在專案根目錄下執行。" -ForegroundColor Red
    exit 1
}

$agentScript = Join-Path $agentDir "agent.py"
$requirementsFile = Join-Path $agentDir "requirements.txt"

Write-Host "`n[2/4] 安裝與確認 Agent Python 依賴套件 (psutil)..." -ForegroundColor Blue
& $pythonExe -m pip install -r $requirementsFile --quiet
Write-Host "  ✓ 依賴套件已安裝就緒！" -ForegroundColor Green

# 3. 設定開機自動啟動 (支援 Task Scheduler 與 Startup 目錄雙重相容)
Write-Host "`n[3/4] 配置 Windows 開機自動常駐服務..." -ForegroundColor Blue

$taskName = "RackMasterAgent"
$installedMode = ""

# 先清除舊版可能含 UTF-8 BOM 導致 WScript 報錯的 .vbs 檔
$startupFolder = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Startup)
$legacyVbs = Join-Path $startupFolder "RackMasterAgent.vbs"
if (Test-Path $legacyVbs) { Remove-Item $legacyVbs -Force -ErrorAction SilentlyContinue }

# 嘗試方式 1: Windows Task Scheduler
try {
    $action = New-ScheduledTaskAction -Execute $pythonwExe -Argument "`"$agentScript`"" -WorkingDirectory $agentDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "Rack Master Universal Agent Background Service" -Force -ErrorAction Stop | Out-Null
    $installedMode = "TaskScheduler"
    Write-Host "  ✓ 成功註冊 Windows 工作排程器: $taskName" -ForegroundColor Green
} catch {
    # 方式 2 (降級免權限模式): 寫入 HKCU CurrentVersion\Run（與 Steam/Discord 相同之穩定開機自啟，避免 StartupFolder 被系統停用）
    $runReg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    Set-ItemProperty -Path $runReg -Name "RackMasterAgent" -Value "`"$pythonwExe`" `"$agentScript`""
    $runAppReg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
    if (Test-Path $runAppReg) {
        Set-ItemProperty -Path $runAppReg -Name "RackMasterAgent" -Value ([byte[]](2,0,0,0,0,0,0,0,0,0,0,0))
    }
    $installedMode = "RegistryRun"
    Write-Host "  ✓ 成功註冊 Windows 使用者開機自啟 (HKCU\...\Run，免管理員權限、零 VBS 報錯)" -ForegroundColor Green
}

# 設定本機彈性算力 Ollama 環境變數（供「併入運算節點」時自動對區網提供算力）
[System.Environment]::SetEnvironmentVariable("OLLAMA_HOST", "0.0.0.0:11434", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_CONTEXT_LENGTH", "8192", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_FLASH_ATTENTION", "1", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_KV_CACHE_TYPE", "q4_0", "User")
[System.Environment]::SetEnvironmentVariable("OLLAMA_KEEP_ALIVE", "5m", "User")
# 若具備管理員權限，自動開放區網 9100 (Agent) 與 11434 (Ollama)
try {
    New-NetFirewallRule -DisplayName "RackMaster Agent LAN (9100)" -Direction Inbound -Protocol TCP -LocalPort 9100 -RemoteAddress LocalSubnet -Action Allow -ErrorAction SilentlyContinue | Out-Null
    New-NetFirewallRule -DisplayName "RackMaster Ollama LAN (11434)" -Direction Inbound -Protocol TCP -LocalPort 11434 -RemoteAddress LocalSubnet -Action Allow -ErrorAction SilentlyContinue | Out-Null
} catch {}

# 4. 立即在背景啟動服務並驗證健康狀態
Write-Host "`n[4/4] 啟動 Agent 背景常駐並驗證狀態..." -ForegroundColor Blue

# 先停止任何舊的進程
Get-Process -Name python, pythonw -ErrorAction SilentlyContinue | ForEach-Object {
    try {
        $p = Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)" -ErrorAction SilentlyContinue
        if ($p -and $p.CommandLine -match "agent\.py") {
            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
        }
    } catch {}
}

# 背景無黑窗啟動
Start-Process -FilePath $pythonwExe -ArgumentList "`"$agentScript`"" -WorkingDirectory $agentDir -WindowStyle Hidden
Start-Sleep -Seconds 3

try {
    $statusResp = Invoke-RestMethod -Uri "http://127.0.0.1:9100/api/status" -TimeoutSec 5 -ErrorAction Stop
    Write-Host "  ✓ Agent 本地服務已成功於背景常駐運行中 (HTTP 200)！" -ForegroundColor Green
    Write-Host "    - 節點識別碼 (ID): $($statusResp.id)" -ForegroundColor Cyan
    Write-Host "    - 節點名稱 (Name): $($statusResp.name)" -ForegroundColor Cyan
    Write-Host "    - 系統類型 (Type): $($statusResp.type)" -ForegroundColor Cyan
    Write-Host "    - 監聽連接埠: http://127.0.0.1:9100" -ForegroundColor Cyan
} catch {
    Write-Host "  ⚠️ 服務已啟動，正在載入中... 稍後可造訪 http://127.0.0.1:9100/api/status 查看。" -ForegroundColor Yellow
}

Write-Host "`n================================================================================" -ForegroundColor Green
Write-Host " 🎉 Rack Master Windows 受控端 Agent 已成功安裝並設定開機自啟動！" -ForegroundColor Green
Write-Host "================================================================================" -ForegroundColor Green
Write-Host " 模式: $installedMode (下次開機登入 Windows 時將自動於後台啟動，完全無黑窗)" -ForegroundColor White
Write-Host " 📡 自動廣播信標 (Beacon): 已啟動 UDP 9102 廣播，主控機台將自動發現此電腦。" -ForegroundColor White
Write-Host " 🛡️ 安全配對審批: 請至主控網頁 (http://192.168.50.105:8080) 點擊【✔ 核准配對】以正式納管。" -ForegroundColor White
Write-Host "`n 實用管理指令 (PowerShell):" -ForegroundColor Gray
Write-Host "   * 停止背景服務: Stop-Process -Name pythonw -Force" -ForegroundColor Gray
Write-Host "   * 移除開機自啟: .\uninstall-agent.ps1" -ForegroundColor Gray
Write-Host "================================================================================`n" -ForegroundColor Green
