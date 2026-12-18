param(
  [Parameter(ValueFromRemainingArguments = $true)]
  [string[]]$CliArgs
)

# Compass launcher. Prefer COMPASS_PYTHON, then the DSH-bundled Python,
# then python on PATH. Set COMPASS_PYTHON to override.
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$py = $env:COMPASS_PYTHON
if (-not $py) {
  $bundled = Join-Path $env:USERPROFILE ".dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
  if (Test-Path -LiteralPath $bundled) { $py = $bundled }
}
if (-not $py) {
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd) { $py = $cmd.Source }
}
if (-not $py -or -not (Test-Path -LiteralPath $py)) {
  Write-Error "Python not found. Set COMPASS_PYTHON to a Python 3.12 interpreter."
  exit 1
}
Set-Location -LiteralPath $PSScriptRoot
if (-not $CliArgs -or $CliArgs.Count -eq 0) { $CliArgs = @("serve") }
$first = $CliArgs[0]
$rest = @()
if ($CliArgs.Count -gt 1) { $rest = @($CliArgs | Select-Object -Skip 1) }
# 现行版本 v4：build / verify 直接走分域多库；serve / trace / stats 仍是 v3 只读终端
if ($first -eq "build") {
  & $py -m 数据存储模块.warehouse.build @rest
  exit $LASTEXITCODE
}
if ($first -eq "verify") {
  & $py -m 数据存储模块.warehouse.verify @rest
  exit $LASTEXITCODE
}
# 采集层（v4 正式入口）：pipe 透传到 数据获取模块.pipeline；daily = 每日增量 + 重建 + 自检
if ($first -eq "pipe") {
  & $py -m 数据获取模块.pipeline @rest
  exit $LASTEXITCODE
}
if ($first -eq "daily") {
  & $py -m 数据获取模块.pipeline run-day @rest --build --verify
  exit $LASTEXITCODE
}
& $py -m 数据分析模块.core.cli @CliArgs
exit $LASTEXITCODE
