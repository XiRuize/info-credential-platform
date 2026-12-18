<#
.SYNOPSIS
  出海罗盘 · 每日增量采集一键脚本（Windows 本机）。

.DESCRIPTION
  1) 逐源跑增量采集（单源失败不阻塞其他源，单源有软超时）；
  2) 结果写入 数据存储模块/exports/runs/<YYYY-MM-DD>.json；
  3) 可选重建 v4 分域库（约 30 s）并自检；
  4) 打印当日摘要，异常时以非 0 退出，便于任务计划程序告警。

.PARAMETER Date
  运行日期（默认今天），同时作为日志与摘要的文件名。

.PARAMETER Sources
  逗号分隔的源 id；缺省跑 spec 里 auto=True 的源。

.PARAMETER Limit
  每源最多处理 N 条（调试/限流用）。

.PARAMETER NoBuild
  只采集，不重建 v4。

.PARAMETER NoVerify
  不跑自检。

.EXAMPLE
  .\数据获取模块\scripts\daily_update.ps1
  .\数据获取模块\scripts\daily_update.ps1 -Sources cninfo_ann,f10_org -Limit 5
  .\数据获取模块\scripts\daily_update.ps1 -NoBuild

.NOTES
  注册到任务计划程序（每天 07:30，需自行确认后再执行；本脚本不修改系统计划任务）：

    schtasks /Create /TN "CompassDaily" /SC DAILY /ST 07:30 ^
      /TR "powershell -NoProfile -ExecutionPolicy Bypass -File \"C:\Users\生升\Desktop\花旗杯\数据获取模块\scripts\daily_update.ps1\"" ^
      /F

  删除：schtasks /Delete /TN "CompassDaily" /F
#>
param(
  [string]$Date = "",
  [string]$Sources = "",
  [int]$Limit = 0,
  [int]$TimeoutSec = 1800,
  [switch]$NoBuild,
  [switch]$NoVerify
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if ((Get-Location).Path -ne $root) {
  try { Set-Location -LiteralPath $root }
  catch { Write-Warning ("无法切换到 $root，改用 PYTHONPATH 继续：" + $_.Exception.Message) }
}
$env:PYTHONPATH = if ($env:PYTHONPATH) { "$root;$env:PYTHONPATH" } else { $root }

$py = $env:COMPASS_PYTHON
if (-not $py) {
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd) { $py = $cmd.Source }
}
if (-not $py -or -not (Test-Path -LiteralPath $py)) {
  Write-Error "Python not found. 设置 COMPASS_PYTHON 指向 Python 3.12。"
  exit 1
}

$cliArgs = @("-m", "数据获取模块.pipeline", "run-day", "--timeout", "$TimeoutSec")
if ($Date) { $cliArgs += @("--date", $Date) }
if ($Sources) { $cliArgs += @("--sources", $Sources) }
if ($Limit -gt 0) { $cliArgs += @("--limit", "$Limit") }
if (-not $NoBuild) { $cliArgs += "--build" }
if (-not $NoVerify) { $cliArgs += "--verify" }

Write-Host "== 出海罗盘每日增量 ==" -ForegroundColor Cyan
Write-Host ("python " + ($cliArgs -join " "))
& $py @cliArgs
$code = $LASTEXITCODE

$day = if ($Date) { $Date } else { Get-Date -Format "yyyy-MM-dd" }
$summary = Join-Path $root "数据存储模块\exports\runs\$day.json"
if (Test-Path -LiteralPath $summary) {
  Write-Host "运行摘要：$summary" -ForegroundColor Green
} else {
  Write-Host "未找到运行摘要：$summary" -ForegroundColor Yellow
}
exit $code