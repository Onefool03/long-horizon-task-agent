[CmdletBinding()]
param(
  [string]$AppId = 'cn.edu.thesis.scheduler',
  [string]$Title = '长周期定时任务 · 光砚',
  [string]$OutDir = (Join-Path $PSScriptRoot 'out'),
  [string]$SdkDir = '',
  [switch]$Offline
)
# 受限适配构建脚本：以 desktop-glass 的透明窗/合成材质源码为底座，
# 仅放行本机 FastAPI（127.0.0.1:8000）作为应用页面，其余外壳能力（置顶/外观/拖拽/透明合成）保持原样。
$ErrorActionPreference = 'Stop'
if (![Environment]::Is64BitProcess -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw '请在 64 位 Windows PowerShell 中运行。' }
$fx = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
if (!(Test-Path -LiteralPath "$fx\csc.exe")) { throw '缺少 .NET Framework 4.x csc.exe' }
$src = Join-Path $PSScriptRoot 'src'
if (!(Test-Path -LiteralPath (Join-Path $src 'Window.cs'))) { throw "找不到源码目录 $src" }
$skill = 'C:\Users\admin01\.dsh\skills\desktop-glass'
if (!$SdkDir) {
  if (Test-Path -LiteralPath "$skill\scripts\prepare.ps1") {
    $SdkDir = & "$skill\scripts\prepare.ps1" -Offline:$Offline
  } else { throw '未找到 WebView2 SDK。请用 -SdkDir 指向已解压的 Microsoft.Web.WebView2 1.0.4402.50。' }
}
$SdkDir = (Resolve-Path -LiteralPath $SdkDir).Path
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
$utf = [Text.UTF8Encoding]::new($false, $true)
Add-Type -AssemblyName System.IO.Compression.FileSystem
$work = Join-Path ([IO.Path]::GetTempPath()) ('glass-build-' + [guid]::NewGuid().ToString('N'))
try {
  New-Item -ItemType Directory -Force -Path $work, "$work\site\_dg", "$work\licenses" | Out-Null
  # 1) 壳页面（只含壳自己的静态资源）
  foreach ($f in 'shell.html', 'shell.css', 'shell.js', 'glass.css') {
    Copy-Item -LiteralPath "$src\web\$f" -Destination "$work\site\_dg\$f"
  }
  [IO.Compression.ZipFile]::CreateFromDirectory("$work\site", "$work\site.zip", [IO.Compression.CompressionLevel]::Optimal, $false, $utf)
  # 2) 配置：AppId / 标题 / 分卡模式=false / 无衬景图 / 系统字体
  [IO.File]::WriteAllLines("$work\config.txt", [string[]]@($AppId, $Title, 'False', '', 'system'), $utf)
  # 3) SDK 与许可证（随包分发）
  Copy-Item -LiteralPath "$SdkDir\lib\net462\Microsoft.Web.WebView2.Core.dll" -Destination "$work\Microsoft.Web.WebView2.Core.dll"
  Copy-Item -LiteralPath "$SdkDir\runtimes\win-x64\native\WebView2Loader.dll" -Destination "$work\WebView2Loader.dll"
  foreach ($n in 'LICENSE.txt', 'NOTICE.txt') { Copy-Item -LiteralPath "$SdkDir\$n" -Destination "$work\licenses\WebView2-$n" }
  if (Test-Path -LiteralPath "$skill\LICENSE") { Copy-Item -LiteralPath "$skill\LICENSE" -Destination "$work\licenses\desktop-glass-MIT.txt" }
  elseif (Test-Path -LiteralPath "$PSScriptRoot\LICENSE") { Copy-Item -LiteralPath "$PSScriptRoot\LICENSE" -Destination "$work\licenses\desktop-glass-MIT.txt" }
  else { [IO.File]::WriteAllText("$work\licenses\desktop-glass-MIT.txt", "Desktop Glass (MIT) - adapted shell source; see https://github.com/ for upstream license.") }
  # 4) 复制 C# 源与清单
  Copy-Item -Path "$src\*.cs", "$src\app.manifest" -Destination $work
  $refs = @('System', 'System.Core', 'System.Drawing', 'System.Windows.Forms', 'System.Runtime', 'System.Runtime.InteropServices.WindowsRuntime', 'System.Runtime.WindowsRuntime', 'System.Numerics', 'System.Numerics.Vectors', 'System.ObjectModel', 'System.IO.Compression', 'System.Web.Extensions')
  $asm = @('/reference:Microsoft.Web.WebView2.Core.dll')
  foreach ($r in $refs) { if (Test-Path "$fx\$r.dll") { $asm += "/reference:$fx\$r.dll" } }
  foreach ($r in 'Foundation', 'UI', 'System', 'Graphics', 'ApplicationModel', 'Services', 'Storage', 'Data', 'Devices', 'Media') { $asm += "/reference:$env:WINDIR\System32\WinMetadata\Windows.$r.winmd" }
  $resources = @()
  foreach ($r in 'site.zip', 'config.txt', 'Microsoft.Web.WebView2.Core.dll', 'WebView2Loader.dll') { $resources += "/resource:$r,$r" }
  foreach ($f in Get-ChildItem -LiteralPath "$work\licenses") { $resources += "/resource:licenses\$($f.Name),license.$($f.Name)" }
  Push-Location -LiteralPath $work
  try {
    $sources = @(Get-ChildItem -File -Filter '*.cs' | ForEach-Object { $_.Name })
    & "$fx\csc.exe" /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ /win32manifest:app.manifest /out:host.exe $asm $resources $sources | Out-Host
    if ($LASTEXITCODE) { throw 'C# 编译失败。' }
  } finally { Pop-Location }
  [IO.Directory]::CreateDirectory($out) | Out-Null
  $exe = Join-Path $out '长周期定时任务_桌面玻璃版.exe'
  [IO.File]::Copy("$work\host.exe", $exe, $true)
  [IO.Directory]::CreateDirectory("$out\licenses") | Out-Null
  foreach ($f in Get-ChildItem -LiteralPath "$work\licenses") { [IO.File]::Copy($f.FullName, "$out\licenses\$($f.Name)", $true) }
  Write-Host "Built $exe"
  Get-Item -LiteralPath $exe | Select-Object FullName, Length, LastWriteTime
} finally { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
