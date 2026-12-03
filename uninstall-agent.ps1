# ==============================================================================
#  Rack Master (Universal Agent) - Windows 移除開機自啟動與背景服務
# ==============================================================================

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$taskName = "RackMasterAgent"

Write-Host "正在停止並移除 Rack Master Windows Agent 背景排程與開機自啟動..." -ForegroundColor Yellow

# 1. 清理 Task Scheduler
$existingTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existingTask) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "✓ 成功停止並刪除 Windows 工作排程: $taskName" -ForegroundColor Green
}

# 2. 清理 Startup 資料夾捷徑與舊版 VBS
$startupFolder = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Startup)
foreach ($fname in @("RackMasterAgent.vbs", "RackMasterAgent.lnk")) {
    $p = Join-Path $startupFolder $fname
    if (Test-Path $p) {
        Remove-Item $p -Force -ErrorAction SilentlyContinue
        Write-Host "✓ 成功移除 Windows Startup 開機自啟動項目: $p" -ForegroundColor Green
    }
}

# 3. 停止正在運行的 Agent 進程
Get-Process -Name python, pythonw -ErrorAction SilentlyContinue | ForEach-Object {
    try {
        $p = Get-CimInstance Win32_Process -Filter "ProcessId = $($_.Id)" -ErrorAction SilentlyContinue
        if ($p -and $p.CommandLine -match "agent\.py") {
            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
            Write-Host "✓ 已終止殘留的 Agent 背景處理程序 (PID: $($_.Id))" -ForegroundColor Green
        }
    } catch {}
}

Write-Host "`n🎉 Rack Master Windows Agent 開機自啟動已徹底解除安裝！`n" -ForegroundColor Green
