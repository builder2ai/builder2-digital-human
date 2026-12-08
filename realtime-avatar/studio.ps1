<#
打开口播工作台：studio.cmd
  浏览器里点着用：1 形象和声音（照片、录音、资料），2 出片（竖屏口播 / 横屏课程 / 产品介绍 / 只出数字人）。
  声音服务没开会先打开它。关掉这个窗口就停止。只在本机能打开。
#>
param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$settings = Get-Content -Raw -Encoding UTF8 (Join-Path $Root 'settings.json') | ConvertFrom-Json

function Test-Port([int]$port) {
    try { (New-Object Net.Sockets.TcpClient('127.0.0.1', $port)).Close(); return $true } catch { return $false }
}
$ttsPort = [int]$settings.tts_port
if ((Test-Path (Join-Path $Root 'voice\voice.pt')) -and -not (Test-Port $ttsPort)) {
    Write-Host "打开声音服务（端口 $ttsPort）..."
    $env:TTS_PORT = "$ttsPort"
    Start-Process -FilePath (Join-Path $Root 'tts\.venv\Scripts\python.exe') -ArgumentList 'tts_server.py' `
        -WorkingDirectory (Join-Path $Root 'tts') -WindowStyle Minimized
}
Write-Host '打开口播工作台：http://127.0.0.1:8290（第一次出片要先加载数字人模型，稍等）' -ForegroundColor Cyan
$a = @((Join-Path $Root 'studio_app.py'))
if ($NoBrowser) { $a += '--no-browser' }
& (Join-Path $Root 'OpenAvatarChat\.venv\Scripts\python.exe') @a