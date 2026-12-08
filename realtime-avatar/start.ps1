<#
启动一个场景：start.cmd product   （不写场景名就列出来让你选）
  1 声音服务（Qwen3-TTS + 你的声音），没开就在新窗口里打开
  2 按 scenarios\<场景> 里的资料、角色、照片生成配置
  3 启动 OpenAvatarChat，准备好以后自动打开网页
关掉窗口就停止。每次对话结束，录像存在 recordings\<场景>\。
#>
param([string]$Scene = '', [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$settings = Get-Content -Raw -Encoding UTF8 (Join-Path $Root 'settings.json') | ConvertFrom-Json

function Test-Port([int]$port) {
    try { (New-Object Net.Sockets.TcpClient('127.0.0.1', $port)).Close(); return $true } catch { return $false }
}

$scenes = Get-ChildItem (Join-Path $Root 'scenarios') -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'kb.md') }
if (-not $Scene) {
    for ($i = 0; $i -lt $scenes.Count; $i++) { Write-Host ("  {0}. {1}" -f ($i + 1), $scenes[$i].Name) }
    $k = Read-Host '选哪个场景（输入数字）'
    $Scene = $scenes[[int]$k - 1].Name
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
Write-Host '声音服务已就绪' -ForegroundColor Green

$oac = Join-Path $Root 'OpenAvatarChat'
$py = Join-Path $oac '.venv\Scripts\python.exe'
& $py (Join-Path $Root 'scenarios\make_scenario.py') $Scene
if ($LASTEXITCODE -ne 0) { exit 1 }

$port = [int]$settings.port
if (-not $NoBrowser) {
    Start-Job -ScriptBlock {
        param($port)
        for ($i = 0; $i -lt 300; $i++) {
            try { (New-Object Net.Sockets.TcpClient('127.0.0.1', $port)).Close(); Start-Process "http://127.0.0.1:$port"; return } catch { Start-Sleep 2 }
        }
    } -ArgumentList $port | Out-Null
}
Write-Host "启动数字人，第一次要几分钟准备。准备好后会自动打开 http://127.0.0.1:$port" -ForegroundColor Cyan
Set-Location $oac
& $py 'src\demo.py' '--config' "config\scene_$Scene.yaml"
