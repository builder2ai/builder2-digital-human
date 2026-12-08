<#
用资料录一条讲解视频（不是实时）：make_video.cmd course "这门课适合谁" [-Pro] [-Script 我的稿子.txt]
  1 大模型按 scenarios\<场景>\kb.md 写一段口播稿（-Script 就用你自己的稿子）
  2 用你的声音念出来（和实时数字人同一个声音服务）
  3 FlashHead 让这个场景的 face.png 开口说话
  -Pro：用更清楚的 FlashHead Pro，慢很多，第一次会先下载约 6 GB
  -Chars 220：稿子大约多少字（220 字约一分钟）
做好的视频、字幕（.srt）和稿子（.txt）在 videos\。
#>
param([Parameter(Mandatory = $true)][string]$Scene, [Parameter(Mandatory = $true)][string]$Topic,
      [switch]$Pro, [int]$Chars = 220, [string]$Script = '', [switch]$NoMaterial)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$settings = Get-Content -Raw -Encoding UTF8 (Join-Path $Root 'settings.json') | ConvertFrom-Json

function Test-Port([int]$port) {
    try { (New-Object Net.Sockets.TcpClient('127.0.0.1', $port)).Close(); return $true } catch { return $false }
}
if (-not (Test-Path (Join-Path $Root 'voice\voice.pt'))) {
    Write-Host '还没有你的声音文件。先运行：make_voice.cmd 你的录音.wav' -ForegroundColor Yellow
    exit 1
}
$ttsPort = [int]$settings.tts_port
if (-not (Test-Port $ttsPort)) {
    Write-Host "打开声音服务（端口 $ttsPort）..."
    $env:TTS_PORT = "$ttsPort"
    Start-Process -FilePath (Join-Path $Root 'tts\.venv\Scripts\python.exe') -ArgumentList 'tts_server.py' `
        -WorkingDirectory (Join-Path $Root 'tts')
    $t0 = Get-Date
    while (-not (Test-Port $ttsPort)) {
        if (((Get-Date) - $t0).TotalSeconds -gt 600) { Write-Host '声音服务 10 分钟没起来，看看它的窗口里报了什么错。' -ForegroundColor Red; exit 1 }
        Start-Sleep 3
    }
}
$a = @((Join-Path $Root 'make_video.py'), $Scene, $Topic, '--chars', "$Chars")
if ($Pro) { $a += '--pro' }
if ($Script) { $a += @('--script', (Resolve-Path $Script).Path) }
if ($NoMaterial) { $a += '--no-material' }
& (Join-Path $Root 'OpenAvatarChat\.venv\Scripts\python.exe') @a