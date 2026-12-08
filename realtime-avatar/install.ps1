<#
Builder² 实时数字人 一键安装（Windows 10/11 + NVIDIA 显卡）

用法（在这个文件夹里打开 PowerShell）：
  powershell -ExecutionPolicy Bypass -File install.ps1
  powershell -ExecutionPolicy Bypass -File install.ps1 -Root D:\realtime-avatar
  powershell -ExecutionPolicy Bypass -File install.ps1 -LlmUrl http://192.168.1.20:11434/v1   # 大模型在另一台电脑上

参数：
  -Root       装到哪个文件夹（默认 用户文件夹\realtime-avatar）
  -LlmUrl     大模型的地址（默认本机 Ollama：http://127.0.0.1:11434/v1）
  -LlmModel   大模型名字（默认 qwen3.6:35b）
  -SkipLlmPull  不用 Ollama 下载大模型（大模型已经有了，或者在别的电脑上）
  -Python     指定 Python 3.11 的 python.exe（默认让 uv 自己找）
  -CheckOnly  只做第一步：检查需要的软件，缺的用 winget 装上
第一步发现缺 Git、uv、FFmpeg、Python 3.11（本机跑大模型还有 Ollama），会用 winget 自己装上，不用先手动装。
中途断了可以直接再运行一次，做完的步骤会跳过。
#>
param(
    [string]$Root = (Join-Path $HOME 'realtime-avatar'),
    [string]$LlmUrl = 'http://127.0.0.1:11434/v1',
    [string]$LlmModel = 'qwen3.6:35b',
    [switch]$SkipLlmPull,
    [string]$Python = '',
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$Pack = $PSScriptRoot
$T0 = Get-Date
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

# 固定版本：我们实测能用的提交
$OacUrl = 'https://github.com/HumanAIGC-Engineering/OpenAvatarChat.git'
$OacCommit = '8b7b3b45bca28ae9ab5fa72ee31bc03c5a99b08b'
$Submodules = @('src/handlers/avatar/flashhead/SoulX-FlashHead',   # 数字人 SoulX-FlashHead
                'src/handlers/vad/silerovad/silero_vad',           # 判断你什么时候说完 Silero VAD
                'src/service/frontend_service/frontend')           # 网页界面
$TorchIndex = 'https://download.pytorch.org/whl/cu128'

function Write-Step([int]$n, [string]$title) {
    $t = (Get-Date) - $T0
    Write-Host ''
    Write-Host ('==== 第 {0} 步  {1}    [{2:hh\:mm\:ss}]' -f $n, $title, $t) -ForegroundColor Cyan
}
function Write-Done([string]$msg) { Write-Host "  √ $msg" -ForegroundColor Green }
function Stop-Install([string]$msg) { Write-Host "  × $msg" -ForegroundColor Red; exit 1 }
function Copy-Tree([string]$from, [string]$to) {
    # 把一个文件夹里的文件按原来的位置复制过去（已有的文件覆盖）
    $base = (Resolve-Path $from).Path.TrimEnd('\')
    foreach ($f in Get-ChildItem $base -Recurse -File) {
        $dst = Join-Path $to $f.FullName.Substring($base.Length + 1)
        New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
        Copy-Item -Force $f.FullName $dst
    }
}
function Invoke-Native {
    # 运行一个命令，失败就停下
    param([string]$Exe, [string[]]$ArgList)
    Write-Host ("  > {0} {1}" -f (Split-Path $Exe -Leaf), ($ArgList -join ' ')) -ForegroundColor DarkGray
    & $Exe @ArgList
    if ($LASTEXITCODE -ne 0) { Stop-Install "命令失败（退出码 $LASTEXITCODE）：$Exe" }
}
function Reset-BrokenVenv([string]$venv) {
    # 上次装到一半、或者被系统拦下的运行环境：能不能跑起来，跑不起来就删掉重建
    $exe = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path $exe)) { return }
    $ok = $false
    try { & $exe -c 'print(1)' *> $null; $ok = ($LASTEXITCODE -eq 0) } catch { $ok = $false }
    if (-not $ok) {
        Write-Host "  上次的运行环境用不了，删掉重建：$venv" -ForegroundColor Yellow
        Remove-Item -Recurse -Force $venv
    }
}
function Update-SessionPath {
    # winget 刚装的软件只写进了系统设置里的 PATH，这个窗口还不知道。把系统和用户的 PATH 重新读进来，不用关窗口重开
    $seen = @{}; $parts = @()
    $all = @($env:Path, [Environment]::GetEnvironmentVariable('Path', 'Machine'),
             [Environment]::GetEnvironmentVariable('Path', 'User')) -join ';'
    foreach ($p in ($all -split ';')) {
        $k = $p.Trim().TrimEnd('\').ToLowerInvariant()
        if ($k -and -not $seen.ContainsKey($k)) { $seen[$k] = $true; $parts += $p.Trim() }
    }
    $env:Path = $parts -join ';'
}
function Find-Missing([object[]]$items) {
    return @($items | Where-Object { -not (Get-Command $_.Name -ErrorAction SilentlyContinue) })
}
function Install-WithWinget([object[]]$items) {
    # 缺的软件用 winget（Windows 10/11 自带的「应用安装程序」）装上，装完重新读 PATH。
    # winget 的退出码不可靠（装过了、要重启都不是 0），装没装上以装完后重新检查为准
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Host '  这台电脑找不到 winget（微软商店里的「应用安装程序」），没法自动装。' -ForegroundColor Yellow
        return
    }
    Write-Host '  中间如果弹出「你要允许此应用对你的设备进行更改吗」，点「是」。' -ForegroundColor Yellow
    foreach ($t in $items) {
        Write-Host ("  这台电脑还没有 {0}（{1}），用 winget 装上" -f $t.Name, $t.Why) -ForegroundColor Yellow
        & winget install --id $t.Winget -e --source winget --accept-package-agreements --accept-source-agreements
    }
    Update-SessionPath
}
function Find-Python311 {
    # 先找系统里装的 Python 3.11（winget / python.org 的版本有签名）。uv 自己下载的 Python 没有签名，
    # 开着“智能应用控制”的 Windows 11 会拦下用它建的运行环境（12-05 全新安装实测）
    $p = $null
    try { $p = (& uv python find 3.11 --python-preference only-system 2>$null) } catch { $p = $null }
    if (-not $p) { try { $p = (& uv python find 3.11 2>$null) } catch { $p = $null } }
    if ($p -and (Test-Path $p)) { return $p }
    return $null
}
function Get-FolderGB([string]$path) {
    if (-not (Test-Path $path)) { return 0 }
    $b = (Get-ChildItem $path -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    return [math]::Round($b / 1GB, 2)
}

Write-Host "Builder² 实时数字人安装  →  $Root" -ForegroundColor Yellow
New-Item -ItemType Directory -Force $Root | Out-Null
$Oac = Join-Path $Root 'OpenAvatarChat'
$Tts = Join-Path $Root 'tts'

# ---------------------------------------------------------------------------------------------------------------
Write-Step 1 '检查需要的软件（缺的自动装上）'
$need = @(
    @{ Name = 'git';    Winget = 'Git.Git';         Why = '下载代码' },
    @{ Name = 'uv';     Winget = 'astral-sh.uv';    Why = '装 Python 运行环境' },
    @{ Name = 'ffmpeg'; Winget = 'Gyan.FFmpeg';     Why = '处理录音、保存录像' }
)
$localLlm = $LlmUrl -match '^https?://(127\.0\.0\.1|localhost)[:/]'
if ($localLlm -and -not $SkipLlmPull) { $need += @{ Name = 'ollama'; Winget = 'Ollama.Ollama'; Why = '在本机跑大模型' } }
$missing = @()
$found = @{}
foreach ($t in $need) {
    $c = Get-Command $t.Name -ErrorAction SilentlyContinue
    if ($c) { Write-Done ("{0,-7} {1}" -f $t.Name, $c.Source); $found[$t.Name] = $true } else { $missing += $t }
}
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
    $gpu = (& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader) -join '; '
    Write-Done "显卡   $gpu"
} else { Stop-Install '没找到 NVIDIA 显卡驱动（nvidia-smi）。这套系统需要 NVIDIA 显卡。' }
if ($missing.Count -gt 0) {
    Update-SessionPath                      # 也许刚装过，只是这个窗口还不知道
    $missing = Find-Missing $missing
}
if ($missing.Count -gt 0) {
    Install-WithWinget $missing
    $missing = Find-Missing $missing
}
if ($missing.Count -gt 0) {
    Write-Host '  还缺这些软件，手动装好后再运行一次同样的命令：' -ForegroundColor Yellow
    foreach ($t in $missing) { Write-Host ("    winget install {0}    # {1}（{2}）" -f $t.Winget, $t.Name, $t.Why) }
    exit 1
}
foreach ($t in $need) {
    $c = Get-Command $t.Name -ErrorAction SilentlyContinue
    if ($c -and $c.Source -and -not $found.ContainsKey($t.Name)) { Write-Done ("{0,-7} {1}（刚装上）" -f $t.Name, $c.Source) }
}
$py = $Python
if (-not $py) { $py = Find-Python311 }
if (-not $py) {
    Install-WithWinget @(@{ Name = 'Python 3.11'; Winget = 'Python.Python.3.11'; Why = '建运行环境用，系统装的版本不会被拦' })
    $py = Find-Python311
}
if (-not $py -or -not (Test-Path $py)) {
    Write-Host '  没找到 Python 3.11。手动装好后再运行一次同样的命令：' -ForegroundColor Yellow
    Write-Host '    winget install Python.Python.3.11'
    exit 1
}
Write-Done ("Python  {0}  ({1})" -f $py, ((& $py --version) -join ''))
if ($CheckOnly) { Write-Host '  只检查软件（-CheckOnly），到这里结束。' -ForegroundColor Yellow; exit 0 }

# ---------------------------------------------------------------------------------------------------------------
Write-Step 2 '下载 OpenAvatarChat 代码（固定在测过的版本）'
if (-not (Test-Path (Join-Path $Oac '.git'))) {
    Invoke-Native 'git' @('-c', 'core.autocrlf=false', 'clone', '--progress', '--filter=blob:none', '--no-checkout', $OacUrl, $Oac)
}
Push-Location $Oac
try {
    Invoke-Native 'git' @('-c', 'core.autocrlf=false', 'checkout', '-q', $OacCommit)
    Invoke-Native 'git' (@('-c', 'core.autocrlf=false', 'submodule', 'update', '--init', '--progress', '--depth', '1', '--') + $Submodules)
} finally { Pop-Location }
Write-Done "代码在 $Oac"

# ---------------------------------------------------------------------------------------------------------------
Write-Step 3 '安装 OpenAvatarChat 的运行环境（Python 包，约 9 GB）'
$oacPy = Join-Path $Oac '.venv\Scripts\python.exe'
Reset-BrokenVenv (Join-Path $Oac '.venv')
if (-not (Test-Path $oacPy)) { Invoke-Native 'uv' @('venv', (Join-Path $Oac '.venv'), '--python', $py) }
Invoke-Native 'uv' @('pip', 'install', '--python', $oacPy, '-r', (Join-Path $Pack 'env\oac.txt'),
                     '--extra-index-url', $TorchIndex, '--index-strategy', 'unsafe-best-match')
Write-Done ("运行环境 {0} GB" -f (Get-FolderGB (Join-Path $Oac '.venv')))

# ---------------------------------------------------------------------------------------------------------------
Write-Step 4 '加上我们的改动（口型对齐、防回声、录像、本地声音）'
Push-Location $Oac
try {
    $patched = (& git diff --name-only) -contains 'src/handlers/vad/silerovad/vad_handler_silero.py'
    if (-not $patched) { Invoke-Native 'git' @('apply', '-v', (Join-Path $Pack 'patches\openavatarchat.patch')) }
    else { Write-Done 'OpenAvatarChat 已经改过' }
    $fh = Join-Path $Oac 'src\handlers\avatar\flashhead\SoulX-FlashHead'
    $fhPatched = (& git -C $fh diff --name-only) -contains 'flash_head/src/pipeline/flash_head_pipeline.py'
    if (-not $fhPatched) { Invoke-Native 'git' @('-C', $fh, 'apply', '-v', (Join-Path $Pack 'patches\soulx-flashhead.patch')) }
    else { Write-Done 'SoulX-FlashHead 已经改过' }
} finally { Pop-Location }
Copy-Tree (Join-Path $Pack 'files\OpenAvatarChat') $Oac
# FlashHead 的代码会引用多显卡用的 xfuser；一张显卡用不到，放一个替身，省得装它
Copy-Tree (Join-Path $Pack 'files\xfuser_shim') (Join-Path $Oac '.venv\Lib\site-packages')
Write-Done '补丁、新增的两个模块（本地声音、录像）、基础配置都放好了'

# ---------------------------------------------------------------------------------------------------------------
Write-Step 5 '安装声音服务的运行环境（Qwen3-TTS，单独一套）'
New-Item -ItemType Directory -Force $Tts | Out-Null
Copy-Item -Force (Join-Path $Pack 'files\tts\*.py') $Tts
$ttsPy = Join-Path $Tts '.venv\Scripts\python.exe'
Reset-BrokenVenv (Join-Path $Tts '.venv')
if (-not (Test-Path $ttsPy)) { Invoke-Native 'uv' @('venv', (Join-Path $Tts '.venv'), '--python', $py) }
Invoke-Native 'uv' @('pip', 'install', '--python', $ttsPy, '-r', (Join-Path $Pack 'env\tts.txt'),
                     '--extra-index-url', $TorchIndex, '--index-strategy', 'unsafe-best-match')
Write-Done ("声音服务环境 {0} GB" -f (Get-FolderGB (Join-Path $Tts '.venv')))

# ---------------------------------------------------------------------------------------------------------------
Write-Step 6 '下载模型（语音识别、数字人、声音，约 14 GB）'
Copy-Item -Force (Join-Path $Pack 'files\download_models.py'), (Join-Path $Pack 'files\transcribe.py') $Root
Invoke-Native $oacPy @((Join-Path $Root 'download_models.py'), $Root)

# ---------------------------------------------------------------------------------------------------------------
Write-Step 7 "大模型 $LlmModel"
if ($localLlm -and -not $SkipLlmPull) {
    $hostPort = ($LlmUrl -replace '^https?://', '' -replace '/v1/?$', '')
    $env:OLLAMA_HOST = $hostPort
    Invoke-Native 'ollama' @('pull', $LlmModel)
    Invoke-Native 'ollama' @('list')
} else {
    Write-Done "不在本机下载，用 $LlmUrl 上的 $LlmModel"
}

# ---------------------------------------------------------------------------------------------------------------
Write-Step 8 '放好场景、启动文件和设置'
$sc = Join-Path $Root 'scenarios'
if (-not (Test-Path $sc)) { Copy-Item -Recurse (Join-Path $Pack 'files\scenarios') $Root }
else { Copy-Item -Force (Join-Path $Pack 'files\scenarios\make_scenario.py') $sc }
foreach ($f in 'start.ps1', 'start.cmd', 'make_voice.ps1', 'make_voice.cmd', 'make_video.ps1', 'make_video.cmd', 'studio.ps1', 'studio.cmd') { Copy-Item -Force (Join-Path $Pack $f) $Root }
foreach ($f in 'make_video.py', 'studio.py', 'studio_app.py', 'studio_looks.py', 'studio_dress.py') { Copy-Item -Force (Join-Path $Pack "files\$f") $Root }
New-Item -ItemType Directory -Force (Join-Path $Root 'voice'), (Join-Path $Root 'recordings') | Out-Null
$settings = Join-Path $Root 'settings.json'
if (-not (Test-Path $settings)) {
    [ordered]@{ llm_url = $LlmUrl; llm_model = $LlmModel; port = 8282; tts_port = 8283 } |
        ConvertTo-Json | Set-Content -Encoding utf8 $settings
}
Write-Done "设置在 $settings"

$t = (Get-Date) - $T0
Write-Host ''
Write-Host ('==== 安装完成，用时 {0:hh\:mm\:ss}' -f $t) -ForegroundColor Cyan
Write-Host ("  OpenAvatarChat 运行环境 {0} GB，模型 {1} GB；声音服务环境 {2} GB，模型 {3} GB" -f `
    (Get-FolderGB (Join-Path $Oac '.venv')), (Get-FolderGB (Join-Path $Oac 'models')),
    (Get-FolderGB (Join-Path $Tts '.venv')), (Get-FolderGB (Join-Path $Tts 'models')))
Write-Host '接下来：'
Write-Host "  1. 做你的声音：  $Root\make_voice.cmd 你的录音.wav"
Write-Host "  2. 放你的照片：  $Root\scenarios\<场景>\face.png（正脸、胸口以上、正方形）"
Write-Host "  3. 启动：        $Root\start.cmd product"
Write-Host "  （不要实时，只出讲解视频：双击 $Root\studio.cmd 打开口播工作台）"
