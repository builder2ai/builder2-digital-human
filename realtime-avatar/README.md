# 实时数字人主播：一键安装包

在自己的 Windows 电脑上搭一个能实时语音问答的数字人：你对着麦克风提问，她按你给的资料回答，用你的声音说出来，照片里的人跟着开口。全部用开源模型，在本地运行。准备的东西只有三样：一张照片、一段十几秒的录音、一份资料。

- 视频：YouTube 频道 https://www.youtube.com/@builder2ai （实时数字人主播搭建 2.0 那一期）
- 视频里的王渔鱼是 AI 数字人，不是真人。这个安装包里不带她的脸和声音，你要用自己的照片和录音。

## 整套系统

| 环节 | 用的模型 | 谁做的 | 大小 |
|---|---|---|---|
| 把这些串起来、网页界面 | OpenAvatarChat | 阿里巴巴 HumanAIGC 团队 | 代码 |
| 听：语音识别 | SenseVoiceSmall | 阿里通义实验室 FunAudioLLM | 0.9 GB |
| 判断你说完没有 | Silero VAD | Silero | 2 MB |
| 想：大模型 | 千问 3.6（qwen3.6:35b），用 Ollama 运行 | 阿里通义千问 | 22 GB |
| 说：你的声音 | Qwen3-TTS-12Hz-1.7B-Base | 阿里通义千问 | 4.5 GB |
| 动：照片开口 | SoulX-FlashHead Lite | Soul AI Lab | 7.8 GB（含配套模型） |
| 检查声音像不像 | CAM++ | 阿里通义实验室 | 27 MB |

## 需要什么电脑

- Windows 10 或 11，NVIDIA 显卡。我们实测的是一台 RTX 4090 笔记本（16 GB 显存，64 GB 内存），数字人每秒四十多帧。
- 16 GB 显存放得下数字人、声音和语音识别，再加 22 GB 的大模型就放不下了。我们把大模型放在另一台电脑（NVIDIA DGX Spark）上，用局域网连过去。只有一台电脑的话，可以换一个小一点的大模型，或者让大模型在另一台有显卡的电脑上跑。
- 硬盘：装好的文件夹约 30 GB，另外大模型 22 GB。
- 要能上网下载（GitHub、Hugging Face、PyTorch，本机跑大模型还要 Ollama；Hugging Face 下载失败时语音识别模型改从 ModelScope 下载）。

## 安装

**1. 要用的几个免费软件不用先装**：Git、uv、FFmpeg、Python 3.11（本机跑大模型还有 Ollama）。安装脚本第一步发现缺哪个，就用 winget 自己装上，并重新读取 PATH，不用关窗口重开。自动装不上时，它会列出要手动运行的命令：

```
winget install Git.Git
winget install astral-sh.uv
winget install Gyan.FFmpeg
winget install Ollama.Ollama
winget install Python.Python.3.11
```

大模型在另一台电脑上的话，加 `-SkipLlmPull`，就不会装 Ollama。只想先检查、装好这几个软件，加 `-CheckOnly`。

**2. 下载工具包**：在资料页 https://github.com/builder2ai/builder2-digital-human/tree/main/studio 下载 `builder2-studio-pack.zip`，解压。

**3. 运行安装脚本**：打开 `realtime-avatar` 文件夹，在地址栏输入 `powershell` 回车，再运行：

```
powershell -ExecutionPolicy Bypass -File install.ps1
```

默认装到 `用户文件夹\realtime-avatar`。想装到别处，加上 `-Root D:\realtime-avatar`。大模型在另一台电脑上，加上 `-LlmUrl http://那台电脑的地址:11434/v1 -SkipLlmPull`。

脚本按顺序做八步，每一步都会打印出来：

1. 检查上面几个软件和显卡。
2. 下载 OpenAvatarChat 的代码，固定在我们测过的版本，只取用得到的三个子项目（FlashHead、Silero VAD、网页界面）。
3. 装 OpenAvatarChat 的 Python 运行环境，约 9 GB。版本号全部写死在 `env\oac.txt`。
4. 打上我们的改动（见下面「我们改了什么」）。
5. 单独装声音服务的运行环境（Qwen3-TTS 要更新的 transformers，和 OpenAvatarChat 的版本冲突，所以分开装），版本在 `env\tts.txt`。
6. 下载语音识别、数字人、声音三套模型，约 13.6 GB。
7. 用 Ollama 下载千问 3.6，22 GB。
8. 放好场景文件夹、启动文件和设置。

我们在一个空文件夹里从头装过，连下载千问 3.6 一共用了 30 分钟，其中大模型 15 分钟，其余 14 分钟（网速每秒 25 MB 左右，网速不同会差很多）。中途断了，直接再运行一次，做完的步骤会跳过。

## 换成你自己的

装好的文件夹里是这样的：

```
realtime-avatar\
├── make_voice.cmd        做你的声音
├── start.cmd             启动
├── settings.json         大模型的地址和名字、网页端口
├── voice\                你的声音文件放这里（make_voice 自动生成）
├── scenarios\
│   ├── persona.txt       她是谁（名字、身份），所有场景共用
│   ├── product\          产品讲解（示例，虚构的便携咖啡机）
│   │   ├── kb.md         资料：她只按这里面的内容回答
│   │   ├── role.txt      她在这个场景里做什么，资料里没有的问题让对方去问谁
│   │   └── face.png      这个场景用的照片（自己放进去）
│   └── training\         员工培训（示例，虚构的咖啡店）
└── recordings\           每次对话的录像
```

**声音**：录一段 10 到 20 秒的清晰录音，一个人说话，没有背景音乐。然后运行：

```
make_voice.cmd 我的录音.wav
```

它会先把录音里的话自动听写出来给你核对，再做成声音文件，最后生成三句试听（`voice\voice_say_t1.wav` 到 `t3.wav`）。听写有错字，就把正确的话用引号加在后面再运行一次：`make_voice.cmd 我的录音.wav "录音里说的话"`。

**照片**：一张正脸、胸口以上的照片，裁成正方形，命名成 `face.png`，放进场景文件夹。脸在画面里大一些、光线均匀，效果最好。没放照片的话，用 OpenAvatarChat 自带的示例形象。

**资料**：写在场景文件夹的 `kb.md` 里，普通文字就行。资料要写得具体：顾客常问的问题，最好把答案直接写进去。资料里没写的，她有时会自己推一个说法出来。

**新场景**：复制一个场景文件夹，改个名字，换掉里面的三个文件。

## 用网页制作讲解视频

安装完成后，双击安装目录里的 `studio.cmd`，浏览器会打开本机工作台。声音、产品介绍和课程视频都在这个页面里操作。

### 保存服装和场景形象

1. 在「1 形象和声音」里上传准备好的照片。
2. 展开「工作形象（服装和场景）」，填写「形象名称」，例如“产品展厅”或“新人培训”，点击「保存工作形象」。保存时自动裁图，并显示预览。
3. 可以继续上传其他照片保存。每次保存都会新建一份；同名形象会自动加序号，不覆盖旧图。
4. 点击图库缩略图，或在「工作形象」里选择已保存的形象。到「2 出片」中核对「本次出片使用的形象」，然后选模板、填稿子并生成。

岗位保存业务资料，工作形象保存照片，两者独立选择。换衣服和背景时不用重写岗位资料，也不用重新制作声音；当前声音仍由全部岗位共用。图库保存在安装目录的 `looks/` 中，重启后仍在，备份时一并复制这个文件夹。

「沿用岗位照片」使用原来的 `scenarios/<岗位>/face.png`，旧工作方式继续有效。网页里选工作形象只影响这次网页出片；实时问答和命令行出片仍使用岗位默认照片。要修改默认照片，填好对应岗位名后，重新上传照片（上传后自动裁好）。

每个工作形象是一张已经准备好服装和背景的照片。

### AI 换装

在「工作形象」里选「换成什么场景」：产品展厅、培训室、办公室、直播间四个现成的，或者选「自定义」，写清楚要换的衣服、背景、发型、妆容或眼镜。点「AI 换装」，脸保持原样，换好的照片自动存进形象库。

第一次点会先自动装好 ComfyUI 和换装模型（Qwen-Image-Edit-2511 加 4 步加速 LoRA，约 31 GB），装在安装目录的 `ComfyUI\` 里。之后在 16 GB 显卡上每换一套半分钟左右。换装时会先把数字人模型从显卡里卸下来，下一次出片自动再加载。

已经装过 ComfyUI 的，可以在 `settings.json` 里加一行 `"comfyui_url": "http://127.0.0.1:8188"`（换成你的地址），工作台就直接用它，不再另装一份。那边要有这四个模型文件（放在对应 models 子文件夹里，名字对得上就行）：`qwen_image_edit_2511_fp8mixed.safetensors`（diffusion_models）、`Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors`（loras）、`qwen_2.5_vl_7b_fp8_scaled.safetensors`（text_encoders）、`qwen_image_vae.safetensors`（vae）。

已有安装需要更新工作台时，先退出 `studio.cmd`，备份原来的 `studio.py`、`studio_app.py`，再把工具包 `files/` 下的 `studio.py`、`studio_app.py`、`studio_looks.py`、`studio_dress.py` 复制到安装目录，重新启动。保留原有 `looks/`、`scenarios/`、`voice/` 和 `settings.json`。

## 启动实时问答

```
start.cmd product
```

不写场景名，会列出来让你选。它会先打开声音服务（一个新窗口），再按场景生成配置，启动数字人，准备好以后自动打开 http://127.0.0.1:8282 。第一次启动要几分钟。网页上点「开始对话」，允许使用麦克风，就可以提问了。

- 问完要等 8 到 10 秒她才开口：大模型想、声音生成、数字人渲染都要时间。
- 每次对话结束，录像自动存到 `recordings\<场景名>\`。录像里只有她的画面和声音，提问的声音不在里面。
- 网页只在这台电脑上能打开，局域网里的其他设备连不上。

## 我们改了什么

OpenAvatarChat 原版能直接跑，我们在实测中改了几处，都在 `patches\` 里，安装时自动打上：

- **口型对齐**：实时推流时嘴会比声音早开口约 0.4 秒。数字人的画面整体往后挪 10 帧（`lip_delay_frames`），录像就对齐了；浏览器播放还会再早一点，网页上的画面再延后 5 帧（`rtc_video_delay_frames`）。你的电脑和音箱不一样，觉得嘴还是快，就把装好的 `OpenAvatarChat\config\builder2_base.yaml` 里这个数调大，重新启动。
- **防回声**：用笔记本外放时，她回答的最后一两秒会被麦克风收进去，当成新问题。现在回答播完后麦克风多关 2.5 秒（`playback_tail_ms`）。戴耳机最稳。
- **你自己的声音**：新增一个声音模块，交给本地的 Qwen3-TTS 服务去说。每句话都和你的录音比一下像不像，不像就换个随机数重说，最多三次。一句话说不完的情况会被截住，不会卡住整个对话。
- **录像**：新增一个录像模块，每次对话自动存一个 mp4，画面和声音是同步的。
- **大模型**：可以关掉千问的思考模式（第一个字出来快很多），超时从 5 秒改成 60 秒，开场先把模型加载好。
- 还有几处小修：对话流保留时间从 10 秒改成 60 秒（整段回答先合成好再交给数字人，等太久会被丢掉）；Edge TTS 的结束判断；FlashHead 不需要的人脸裁剪库改成用到才加载；多显卡用的 xfuser 换成一个替身。

## 踩过的坑

- **Windows 智能应用控制**：它会拦住一些刚发布的新版本组件，报错是 `An Application Control policy has blocked this file`。`env\` 里写死的版本号是我们在开着智能应用控制的电脑上测过能用的，照着装就行，不用关掉它。
- **不要用 `uv run`**：它会按项目原来的设置重新同步环境，把我们锁好的版本换掉。启动都用 `start.cmd`。
- **大模型和数字人抢显卡**：我们把一个 90 亿参数的千问和数字人、声音放在同一张 16 GB 显卡上，显存几乎占满，所有东西都慢下来，声音一句要等二十秒以上。大模型放到另一台电脑，或者换更小的模型。
- **SoX could not be found**：做声音和打开声音服务的时候会出现这行提示，不影响使用，可以不管。
- **第一个问题被切成两段**：说话中间停顿太久，会被当成说完了。说得连贯一点，或者把 `builder2_base.yaml` 里的 `end_delay` 调大（12800 = 0.8 秒）。

## 用到的工具和模型

- **OpenAvatarChat**（阿里巴巴 HumanAIGC）：https://github.com/HumanAIGC-Engineering/OpenAvatarChat ，代码 Apache 2.0。网页界面 https://github.com/HumanAIGC-Engineering/OpenAvatarChat-WebUI ，Apache 2.0。
- **SenseVoiceSmall**（阿里 FunAudioLLM）：https://github.com/FunAudioLLM/SenseVoice ，代码 MIT；模型 https://huggingface.co/FunAudioLLM/SenseVoiceSmall （安装时从这里下载；下载失败才改用 ModelScope 的 iic/SenseVoiceSmall），用的是 FunASR 模型开源协议：可以使用、复制、修改、分享，要注明出处和作者，保留模型名称。
- **Silero VAD**：https://github.com/snakers4/silero-vad ，MIT。
- **Ollama**：https://ollama.com ，MIT。千问 3.6：https://ollama.com/library/qwen3.6 ，原模型 https://huggingface.co/Qwen/Qwen3.6-35B-A3B ，Apache 2.0。
- **Qwen3-TTS**（阿里通义千问）：https://github.com/QwenLM/Qwen3-TTS ，模型 https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base ，都是 Apache 2.0。加速用的 faster-qwen3-tts：https://github.com/andimarafioti/faster-qwen3-tts ，MIT。
- **SoulX-FlashHead**（Soul AI Lab）：https://github.com/Soul-AILab/SoulX-FlashHead ，代码 Apache 2.0；模型 https://huggingface.co/Soul-AILab/SoulX-FlashHead-1_3B 。模型页写的各部分许可：主模型 Apache 2.0；Lite 版用到的 LTX-Video 0.9 VAE 是 Open RAIL-M（有使用限制，用之前看清楚条款）；Pro 版用的 Wan 2.1 VAE 是 Apache 2.0。
- **wav2vec2-base-960h**（Meta）：https://huggingface.co/facebook/wav2vec2-base-960h ，Apache 2.0。
- **CAM++**（阿里通义实验室 3D-Speaker）：https://github.com/modelscope/3D-Speaker ，Apache 2.0。我们用的是 CosyVoice2 里带的那份 `campplus.onnx`：https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B ，Apache 2.0。
- **Qwen-Image-Edit-2511**（阿里通义千问，AI 换装）：https://huggingface.co/Qwen/Qwen-Image-Edit-2511 ，Apache 2.0。工作台下载的是 ComfyUI 打包的 fp8 版 https://huggingface.co/Comfy-Org/Qwen-Image-Edit_ComfyUI ，文字编码器和 VAE 来自 https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI ，模型页都标 Apache 2.0。4 步加速 LoRA：https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning ，Apache 2.0。
- **ComfyUI**：https://github.com/comfyanonymous/ComfyUI ，GPL-3.0。第一次 AI 换装时自动装到安装目录里，固定在我们测过的版本。
- **uv**：https://github.com/astral-sh/uv 。**FFmpeg**：https://ffmpeg.org 。**Git**：https://git-scm.com 。

这个文件夹里的脚本、补丁和文档用 MIT 许可证（见仓库根目录的 LICENSE）。补丁改的是 OpenAvatarChat 和 SoulX-FlashHead 的代码，它们本身是 Apache 2.0。

许可证最后核对日期：AI 换装用到的模型 2026 年 12 月 8 日，其余 2026 年 11 月 28 日。我们只在上面那台 Windows 笔记本上完整测过。
