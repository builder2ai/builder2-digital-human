<#
用你的一段录音做声音文件：make_voice.cmd 你的录音.wav  ["录音里说的话"]
  录音：10 到 20 秒，一个人说话，没有背景音乐和杂音。wav、mp3、m4a 都可以。
  录音里说的话不写的话，用语音识别自动听写一遍，打出来给你核对。
做好的文件在 voice\：voice.pt（声音文件）、ref.wav（转好格式的录音），
还有三句试听 voice_say_t1..t3.wav。换声音就再运行一次。
#>
param([Parameter(Mandatory = $true)][string]$Recording, [string]$Text = '')
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$voice = Join-Path $Root 'voice'
New-Item -ItemType Directory -Force $voice | Out-Null
$ref = Join-Path $voice 'ref.wav'

& ffmpeg -v error -y -i $Recording -ac 1 -ar 24000 $ref
if ($LASTEXITCODE -ne 0) { Write-Host "读不了这个录音：$Recording" -ForegroundColor Red; exit 1 }
$sec = [math]::Round((Get-Item $ref).Length / 2 / 24000, 1)
Write-Host "录音 $sec 秒"

if (-not $Text) {
    Write-Host '自动听写录音里的话...'
    $out = & (Join-Path $Root 'OpenAvatarChat\.venv\Scripts\python.exe') (Join-Path $Root 'transcribe.py') $Root $ref
    $Text = (($out | Where-Object { $_ -like 'TEXT=*' }) -replace '^TEXT=', '') -join ''
    Write-Host "听写结果：$Text" -ForegroundColor Cyan
    Write-Host '（有错字的话，把正确的话加在命令后面再运行一次，用引号括起来）'
}
Set-Content -Encoding UTF8 (Join-Path $voice 'ref.txt') $Text

$env:QWEN_TTS_BASE = Join-Path $Root 'tts\models\Qwen3-TTS-12Hz-1.7B-Base'
& (Join-Path $Root 'tts\.venv\Scripts\python.exe') (Join-Path $Root 'tts\voice_profile.py') $ref $Text `
    (Join-Path $voice 'voice.pt') --say '你好，这是用我的声音生成的一句试听，听听像不像。'
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host "做好了。听一下 $voice\voice_say_t1.wav 到 t3.wav，像你的话就可以启动了。" -ForegroundColor Green
Write-Host '（声音服务如果已经开着，关掉它的窗口，下次启动时会换上新声音）'
