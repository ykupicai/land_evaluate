# 專案資料夾改名：大量圖資轉換工具 → 大量圖資轉換工具_land-evaluate（2026-12-03 使用者同意）
#
# 為什麼：Claude 以「路徑中非英數字元換成 -」命名記憶資料夾，純中文 8 字的專案會共用同一個記憶資料夾。
# 加上英文代號後記憶獨立（全域 CLAUDE.md「中文名_英文代號」規則）。
#
# 執行前：關掉所有開在本專案的 Claude 工作階段、QGIS、終端機與檔案總管視窗（Windows 不能改名使用中的資料夾）。
# 執行方式（在「任何其他位置」開 PowerShell）：
#   pwsh -NoProfile -File "C:\Users\user\Documents\Claude\Projects\大量圖資轉換工具\scripts\rename_project_folder.ps1"
#   （先加 -DryRun 只檢查不動作）
# 做的事：①檢查 ②改名 ③更新兩個 Windows 排程的路徑 ④git 檢查與 worktree repair
#         ⑤複製記憶到新記憶資料夾（舊的不動，留給其他共用的專案） ⑥驗證
param([switch]$DryRun)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$base   = 'C:\Users\user\Documents\Claude\Projects'
$oldDir = Join-Path $base '大量圖資轉換工具'
$newDir = Join-Path $base '大量圖資轉換工具_land-evaluate'
function MemDir([string]$p) { Join-Path "$env:USERPROFILE\.claude\projects" (($p -replace '[^A-Za-z0-9]', '-')) }
$oldMem = Join-Path (MemDir $oldDir) 'memory'
$newMem = Join-Path (MemDir $newDir) 'memory'

Write-Host "== ① 檢查 =="
if (-not (Test-Path -LiteralPath $oldDir)) { throw "找不到舊資料夾：$oldDir（是否已改名？）" }
if (Test-Path -LiteralPath $newDir) { throw "新資料夾已存在：$newDir，為避免覆蓋而中止" }
Set-Location $env:USERPROFILE
$busy = Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and (($_.CommandLine -and $_.CommandLine -like "*$oldDir*") -or ($_.ExecutablePath -and $_.ExecutablePath -like "$oldDir*"))
}
if ($busy) {
    Write-Host "以下程式仍在使用本專案，請先關閉後再執行：" -ForegroundColor Yellow
    $busy | ForEach-Object { Write-Host ("  PID {0} {1}" -f $_.ProcessId, $_.Name) }
    if (-not $DryRun) { throw "有程式使用中，未改名" }
}
$tasks = Get-ScheduledTask | Where-Object { $_.TaskName -like '大量圖資轉換工具*' }
Write-Host ("排程 {0} 個：{1}" -f $tasks.Count, (($tasks | ForEach-Object TaskName) -join '、'))
Write-Host "舊記憶：$oldMem（存在：$(Test-Path -LiteralPath $oldMem)）"
Write-Host "新記憶：$newMem"
if ($DryRun) { Write-Host "`n[DryRun] 只檢查，未改動任何東西" -ForegroundColor Cyan; return }

Write-Host "`n== ② 改名 =="
try { Rename-Item -LiteralPath $oldDir -NewName (Split-Path $newDir -Leaf) }
catch { throw "改名失敗（多半是仍有程式開著本專案：Claude 工作階段、QGIS、終端機、檔案總管、VS Code）：$($_.Exception.Message)" }
if (-not (Test-Path -LiteralPath $newDir)) { throw "改名後找不到 $newDir" }
Write-Host "已改名：$newDir"

Write-Host "`n== ③ 更新排程路徑 =="
foreach ($t in $tasks) {
    $acts = foreach ($a in $t.Actions) {
        New-ScheduledTaskAction -Execute $a.Execute `
            -Argument ($a.Arguments -replace [regex]::Escape($oldDir + '\'), ($newDir + '\')) `
            -WorkingDirectory ($(if ($a.WorkingDirectory -eq $oldDir) { $newDir } else { $a.WorkingDirectory -replace [regex]::Escape($oldDir + '\'), ($newDir + '\') }))
    }
    Set-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -Action $acts | Out-Null
    $chk = (Get-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath).Actions
    $stale = $chk | Where-Object { ($_.Arguments + $_.WorkingDirectory) -like "*$oldDir\*" -or $_.WorkingDirectory -eq $oldDir }
    Write-Host ("  {0}：{1}" -f $t.TaskName, $(if ($stale) { '✖ 仍含舊路徑' } else { '已更新' }))
}

Write-Host "`n== ④ git =="
git -C $newDir worktree repair 2>&1 | Out-Host
git -C $newDir status -sb 2>&1 | Select-Object -First 3 | Out-Host

Write-Host "`n== ⑤ 複製記憶（舊資料夾不動） =="
if (Test-Path -LiteralPath $oldMem) {
    New-Item -ItemType Directory -Force -Path $newMem | Out-Null
    $n = 0
    Get-ChildItem -LiteralPath $oldMem -File | ForEach-Object {
        $dst = Join-Path $newMem $_.Name
        if (-not (Test-Path -LiteralPath $dst)) { Copy-Item -LiteralPath $_.FullName -Destination $dst; $n++ }
    }
    $bad = Get-ChildItem -LiteralPath $oldMem -File | Where-Object {
        (Get-FileHash -LiteralPath $_.FullName -Algorithm MD5).Hash -ne (Get-FileHash -LiteralPath (Join-Path $newMem $_.Name) -Algorithm MD5).Hash
    }
    Write-Host ("  複製 {0} 檔；與舊檔內容不同 {1} 檔" -f $n, @($bad).Count)
} else { Write-Host "  舊記憶資料夾不存在，略過" }

Write-Host "`n== ⑥ 驗證 =="
Push-Location $newDir
try { python -X utf8 -m pytest tests/test_rule_ids.py -q 2>&1 | Select-Object -Last 1 | Out-Host } finally { Pop-Location }
Write-Host "`n完成。接下來：在 Claude 桌面版以新資料夾 $newDir 開新工作階段（舊工作階段的工作目錄已不存在）。"
Write-Host "其他專案（土地使用計畫產線、fishpv-pipeline、NAS整理、herdr）引用舊路徑，請在新工作階段請 Claude 通知各工作階段更新。"
